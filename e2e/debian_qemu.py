"""Install Debian netinst from media built by the application, then inspect the result over SSH.

Steps (argument): download | build | install | check.  State lives in /work (a Docker volume).
Differences from vSphere: emulated PVSCSI/VMXNET3, user-mode network 192.168.10.0/24, no GuestInfo channel
(the guest report is captured by a stand-in vmware-rpctool).
"""
import base64
import hashlib
import json
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from app.images import catalog
from app.images.detect import inspect_iso, install_modes
from app.installers import media
from app.installers.common import crypt_password
from app.network import normalise_network
from app.worker.pipeline import evaluate

WORK = Path("/work")
ISO = WORK / "download" / "debian-netinst.iso"
RUN = WORK / "run"


def download() -> None:
    import httpx

    with httpx.Client(timeout=120, follow_redirects=False) as client:
        release = catalog.resolve("debian-netinst", "lts", client)  # verifies the signed manifest
        ISO.parent.mkdir(parents=True, exist_ok=True)
        if not ISO.exists():
            digest = hashlib.sha256()
            response = catalog.open_stream(client, release["url"])
            with open(ISO.with_suffix(".part"), "wb") as target:
                for chunk in response.iter_bytes(4 * 1024 * 1024):
                    digest.update(chunk)
                    target.write(chunk)
            response.close()
            assert digest.hexdigest() == release["sha256"], "checksum mismatch"
            ISO.with_suffix(".part").rename(ISO)
    with open(ISO, "rb") as handle:
        assert hashlib.file_digest(handle, "sha256").hexdigest() == release["sha256"]
    info = inspect_iso(ISO)
    modes = install_modes(info["distribution"], info["variant"], info["version"], info["install_sources"], True)
    print("signature and SHA-256 verified:", release["filename"], ISO.stat().st_size, "bytes")
    print("detected:", info["distribution"], info["variant"], info["version"], "automatic:", modes["automatic"])
    assert modes["automatic"], modes


def build(firmware: str) -> None:
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True, mode=0o700)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(RUN / "key")], check=True)
    password = secrets.token_urlsafe(18)
    (RUN / "password").write_text(password)
    params = {
        "hostname": "db-01", "domain": "lab.test", "username": "serwis", "nonce": secrets.token_hex(16),
        "network": normalise_network({"mode": "static", "address": "192.168.10.30", "mask": "255.255.255.0",
                                      "gateway": "192.168.10.1", "dns": ["192.168.10.2"]}),
        "services": {"ssh": True, "ssh_password_auth": False, "web": "none", "postgresql": True},
        "ssh_keys": [(RUN / "key.pub").read_text().strip()], "mirror_url": "", "proxy_url": "",
        "iso": {"distribution": "debian"}, "firmware": firmware,
    }
    (RUN / "params.json").write_text(json.dumps(params))
    output = media.build(ISO, RUN / "media", params, crypt_password(password), "52:54:00:12:34:56")
    print("personalised media built:", output, output.stat().st_size, "bytes")


def qemu(params: dict, with_cd: bool) -> list[str]:
    # Debian's OVMF build does not see a PVSCSI disk (VMware firmware has its own driver), so the UEFI
    # boot of the installed system uses virtio-scsi here. SeaBIOS boots from PVSCSI directly.
    controller = "virtio-scsi-pci" if params["firmware"] == "efi" and not with_cd else "pvscsi"
    command = [
        "qemu-system-x86_64", "-machine", "q35", "-accel", "tcg,thread=multi,tb-size=512", "-cpu", "max",
        "-smp", "4", "-m", "2048", "-display", "none", "-vga", "std", "-no-reboot",
        "-qmp", "unix:/tmp/qmp.sock,server=on,wait=off",
        "-smbios", "type=1,manufacturer=VMware,, Inc.,product=VMware Virtual Platform",
        "-device", f"{controller},id=scsi0", "-drive", f"file={RUN}/disk.qcow2,if=none,id=disk",
        "-device", "scsi-hd,drive=disk,bus=scsi0.0,bootindex=1",
        "-netdev", "user,id=net,net=192.168.10.0/24,host=192.168.10.1,dns=192.168.10.2,"
                   "hostfwd=tcp:127.0.0.1:2222-192.168.10.30:22",
        "-device", "vmxnet3,netdev=net,mac=52:54:00:12:34:56",
    ]
    if with_cd:
        command += ["-drive", f"file={RUN}/media/install.iso,if=none,id=cd,media=cdrom,readonly=on",
                    "-device", "ide-cd,drive=cd,bootindex=2"]
    if params["firmware"] == "efi":
        command += ["-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                    "-drive", f"if=pflash,format=raw,file={RUN}/vars.fd"]
    return command


def install() -> None:
    params = json.loads((RUN / "params.json").read_text())
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(RUN / "disk.qcow2"), "30G"], check=True)
    if params["firmware"] == "efi":
        shutil.copy("/usr/share/OVMF/OVMF_VARS_4M.fd", RUN / "vars.fd")
    started = time.monotonic()
    print("installer started", flush=True)
    subprocess.run(qemu(params, with_cd=True), check=True, timeout=4 * 3600)  # returns on guest poweroff
    print(f"guest powered off after {(time.monotonic() - started) / 60:.1f} min", flush=True)


def ssh(command: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["ssh", "-i", str(RUN / "key"), "-p", "2222", "-o", "StrictHostKeyChecking=no",
         "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=20", "-o", "LogLevel=ERROR",
         "serwis@127.0.0.1", command], input=stdin, capture_output=True, text=True, timeout=900)


def check() -> None:
    params = json.loads((RUN / "params.json").read_text())
    password = (RUN / "password").read_text() + "\n"
    machine = subprocess.Popen(qemu(params, with_cd=False))  # boots the installed disk only
    try:
        for _ in range(180):
            if ssh("true").returncode == 0:
                break
            time.sleep(10)
        else:
            raise SystemExit("SSH did not come up")
        for title, command in [
            ("hostname", "hostname; hostname -f"), ("address", "ip -4 -o addr show scope global"),
            ("route", "ip route"), ("dns", "cat /etc/resolv.conf"), ("interfaces", "cat /etc/network/interfaces"),
            ("virtualization", "systemd-detect-virt"),
            ("postgresql", "pg_isready; ss -ltn"),
        ]:
            print(f"--- {title}\n{ssh(command).stdout.strip()}", flush=True)
        root = lambda command: ssh(f"sudo -S -p '' sh -c \"{command}\"", password)
        print("--- leftovers\n" + root(
            "ls /root/vmc-setup 2>/dev/null; test -e /preseed.cfg && echo PRESEED-LEFT; "
            "echo files with a password hash:; grep -rlaE '[$]6[$]rounds' /var/log /root /etc/vmc 2>/dev/null | "
            "xargs -r stat -c '%a %U %n'").stdout)
        print("--- units\n" + root(
            "systemctl is-enabled vmc-verify open-vm-tools ssh postgresql; "
            "systemctl is-active ssh postgresql; systemctl --failed --no-legend").stdout)
        print("--- as the admin user\n" + ssh("systemctl is-active ssh postgresql 2>&1; hostnamectl --static 2>&1").stdout)
        print("--- sshd\n" + root("sshd -T | grep -E '^(permitrootlogin|passwordauthentication)'").stdout)
        print("--- verify journal\n" + root("journalctl -u vmc-verify -b --no-pager | tail -8").stdout)
        print("--- disk\n" + root("lsblk -o NAME,SIZE,TYPE,MOUNTPOINT; test -d /sys/firmware/efi "
                                  "&& echo UEFI || echo BIOS").stdout)
        # Run the real verification script, capturing what it would publish to GuestInfo.
        stub = "#!/bin/sh\necho \\$1 > /root/report\n"
        run = root(f"printf '{stub}' > /usr/local/sbin/vmware-rpctool; chmod 755 /usr/local/sbin/vmware-rpctool; "
                   "rm -f /var/lib/vmc-verified; /bin/sh /usr/local/sbin/vmc-verify; cat /root/report; "
                   "rm -f /usr/local/sbin/vmware-rpctool /root/report")
        words = run.stdout.split()
        assert words and "guestinfo.vmcreator.result" in words, run.stdout + run.stderr
        report = json.loads(base64.b64decode(words[-1]))
        print("--- guest report\n" + json.dumps({**report, "nonce": report["nonce"] == params["nonce"]}))
        problems = evaluate(params, report)
        print("--- application verdict:", "READY" if not problems and report["nonce"] == params["nonce"] else problems)
        root("poweroff")
        machine.wait(timeout=600)
    finally:
        machine.kill()


if __name__ == "__main__":
    step = sys.argv[1]
    if step == "build":
        build(sys.argv[2] if len(sys.argv) > 2 else "efi")
    else:
        {"download": download, "install": install, "check": check}[step]()
