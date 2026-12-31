"""Debian Installer preseed, delivered inside the initrd so it applies before any network access."""
import gzip
from urllib.parse import urlsplit

from .common import guest_files, packages

# Recommends are skipped for a minimal system, but without these `systemctl` and logind break for the admin.
SESSION_PACKAGES = ["dbus", "libpam-systemd"]
GRUB_CFG = """set default=0
set timeout=3
menuentry "Instalacja automatyczna" {
    linux /install.amd/vmlinuz auto=true priority=critical vga=788 --- quiet
    initrd /install.amd/initrd.gz
}
"""
ISOLINUX_CFG = """default auto
prompt 0
timeout 30
label auto
    kernel /install.amd/vmlinuz
    append auto=true priority=critical vga=788 initrd=/install.amd/initrd.gz --- quiet
"""


def preseed(params: dict, password_hash: str) -> bytes:
    network = params["network"]
    mirror = urlsplit(params.get("mirror_url") or "http://deb.debian.org/debian")
    lines = [
        ("debian-installer/locale", "string", "pl_PL.UTF-8"),
        ("keyboard-configuration/xkb-keymap", "select", "pl"),
        ("netcfg/choose_interface", "select", "auto"),
    ]
    if network["mode"] == "static":
        lines += [
            ("netcfg/disable_autoconfig", "boolean", "true"),
            ("netcfg/get_ipaddress", "string", network["address"]),
            ("netcfg/get_netmask", "string", network["netmask"]),
            ("netcfg/get_gateway", "string", network["gateway"]),
            ("netcfg/get_nameservers", "string", " ".join(network["dns"])),
            ("netcfg/confirm_static", "boolean", "true"),
        ]
    lines += [
        ("netcfg/get_hostname", "string", params["hostname"]),
        ("netcfg/hostname", "string", params["hostname"]),
        ("netcfg/get_domain", "string", params["domain"]),
        ("netcfg/wireless_wep", "string", ""),
        ("mirror/country", "string", "manual"),
        ("mirror/protocol", "string", mirror.scheme),
        (f"mirror/{mirror.scheme}/hostname", "string", mirror.netloc),
        (f"mirror/{mirror.scheme}/directory", "string", mirror.path or "/"),
        (f"mirror/{mirror.scheme}/proxy", "string", params.get("proxy_url") or ""),
        ("apt-setup/cdrom/set-first", "boolean", "false"),
        ("apt-setup/services-select", "multiselect",
         "updates" if params.get("mirror_url") else "security, updates"),
        ("passwd/root-login", "boolean", "false"),
        ("passwd/user-fullname", "string", params["username"]),
        ("passwd/username", "string", params["username"]),
        ("passwd/user-password-crypted", "password", password_hash),
        ("clock-setup/utc", "boolean", "true"),
        ("time/zone", "string", "Europe/Warsaw"),
        ("partman-auto/disk", "string", "/dev/sda"),
        ("partman-auto/method", "string", "regular"),
        ("partman-auto/choose_recipe", "select", "atomic"),
        ("partman-partitioning/confirm_write_new_label", "boolean", "true"),
        ("partman/choose_partition", "select", "finish"),
        ("partman/confirm", "boolean", "true"),
        ("partman/confirm_nooverwrite", "boolean", "true"),
        ("base-installer/install-recommends", "boolean", "false"),
    ]
    text = [f"d-i {name} {kind} {value}" for name, kind, value in lines]
    text += [
        "tasksel tasksel/first multiselect",
        f"d-i pkgsel/include string {' '.join(packages(params['services']) + SESSION_PACKAGES)}",
        "d-i pkgsel/upgrade select none",
        "popularity-contest popularity-contest/participate boolean false",
        "d-i grub-installer/only_debian boolean true",
        "d-i grub-installer/bootdev string /dev/sda",
        "d-i grub-installer/force-efi-extra-removable boolean true",
        "d-i preseed/late_command string cp -r /vmc /target/root/vmc-setup; "
        "in-target sh /root/vmc-setup/postinstall.sh",
        "d-i finish-install/reboot_in_progress note",
        "d-i debian-installer/exit/poweroff boolean true",
    ]
    return ("\n".join(text) + "\n").encode()


def cpio_archive(files: dict[str, bytes], directories: list[str]) -> bytes:
    """A newc cpio archive; the kernel unpacks concatenated initramfs archives in order."""
    output = bytearray()

    def entry(name: str, data: bytes, mode: int, inode: int) -> None:
        encoded = name.encode() + b"\0"
        fields = [inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(encoded), 0]
        output.extend(b"070701" + b"".join(b"%08X" % value for value in fields))
        output.extend(encoded)
        output.extend(b"\0" * (-len(output) % 4))
        output.extend(data)
        output.extend(b"\0" * (-len(output) % 4))

    inode = 1
    for directory in directories:
        entry(directory, b"", 0o040700, inode)
        inode += 1
    for name, data in files.items():
        entry(name, data, 0o100600, inode)
        inode += 1
    entry("TRAILER!!!", b"", 0, 0)
    return bytes(output)


def extend_initrd(original: bytes, params: dict, password_hash: str) -> bytes:
    files = {"preseed.cfg": preseed(params, password_hash)}
    files.update({f"vmc/{name}": data for name, data in guest_files(params).items()})
    padding = b"\0" * (-len(original) % 4)
    return original + padding + gzip.compress(cpio_archive(files, ["vmc"]))
