import gzip

import pytest
import yaml

from app.errors import AppError
from app.installers import debian, ubuntu
from app.installers.common import crypt_password
from app.installers.media import update_md5sums
from app.network import normalise_network

STATIC = {"mode": "static", "address": "192.168.10.30", "mask": "255.255.255.0",
          "gateway": "192.168.10.1", "dns": "192.168.10.2"}


def test_static_network_accepts_mask_and_cidr():
    assert normalise_network(STATIC)["prefix"] == 24
    assert normalise_network({**STATIC, "address": "192.168.10.30/24", "mask": ""})["netmask"] == "255.255.255.0"


@pytest.mark.parametrize("change", [
    {"mask": "255.0.255.0"}, {"address": "192.168.10.30/25"}, {"address": "192.168.10.0"},
    {"address": "192.168.10.255"}, {"gateway": "192.168.11.1"}, {"gateway": "192.168.10.30"},
    {"dns": []}, {"address": "300.1.1.1"}])
def test_static_network_rejects_bad_values(change):
    with pytest.raises(AppError):
        normalise_network({**STATIC, **change})


def test_dhcp_drops_stale_static_values():
    assert normalise_network({**STATIC, "mode": "dhcp"}) == {"mode": "dhcp"}


def params(network=STATIC, **services):
    return {"hostname": "db-01", "domain": "", "username": "operator1", "nonce": "a" * 32,
            "network": normalise_network(network), "services": services, "ssh_keys": ["ssh-ed25519 AAAA x"],
            "install_source": "ubuntu-server-minimal", "mirror_url": "http://mirror.lan/debian", "proxy_url": ""}


def test_debian_preseed_static():
    text = debian.preseed(params(ssh=True, postgresql=True), "$6$hash").decode()
    for line in ("netcfg/disable_autoconfig boolean true", "netcfg/get_ipaddress string 192.168.10.30",
                 "netcfg/get_netmask string 255.255.255.0", "netcfg/get_nameservers string 192.168.10.2",
                 "mirror/http/hostname string mirror.lan", "debian-installer/exit/poweroff boolean true",
                 "openssh-server postgresql"):
        assert line in text
    assert "nginx" not in text
    assert "dbus libpam-systemd" in text


def test_debian_dhcp_has_no_static_answers():
    text = debian.preseed(params({"mode": "dhcp"}), "$6$hash").decode()
    assert "get_ipaddress" not in text and "disable_autoconfig" not in text and "openssh" not in text


def test_initrd_is_appended_not_rewritten():
    original = b"original-initrd-bytes"
    extended = debian.extend_initrd(original, params(ssh=True), "$6$hash")
    assert extended.startswith(original)
    archive = gzip.decompress(extended[len(original) + (-len(original) % 4):])
    assert archive.startswith(b"070701") and b"preseed.cfg\0" in archive and b"vmc/postinstall.sh\0" in archive


def test_ubuntu_autoinstall():
    raw = ubuntu.autoinstall(params(ssh=True, web="nginx"), "$6$hash", "00:50:56:AA:BB:CC")
    config = yaml.safe_load(raw)["autoinstall"]
    nic = config["network"]["ethernets"]["nic0"]
    assert nic["match"] == {"macaddress": "00:50:56:aa:bb:cc"} and nic["addresses"] == ["192.168.10.30/24"]
    assert config["shutdown"] == "poweroff" and config["source"]["id"] == "ubuntu-server-minimal"
    assert {"nginx", "openssh-server", "open-vm-tools"} <= set(config["packages"])
    assert config["ssh"]["allow-pw"] is False


def test_grub_patch_and_checksums():
    grub = "set timeout=30\nmenuentry x {\n\tlinux\t/casper/vmlinuz  ---\n}\n"
    assert "/casper/vmlinuz autoinstall" in ubuntu.patch_grub(grub)
    listing = "0" * 32 + "  ./boot/grub/grub.cfg\n" + "1" * 32 + "  ./keep\n"
    result = update_md5sums(listing, {"/boot/grub/grub.cfg": b"new"})
    assert "0" * 32 not in result and "./keep" in result and result.count("grub.cfg") == 1


def test_password_is_hashed_for_installers():
    hashed = crypt_password("Sekretne-haslo-1")
    assert hashed.startswith("$6$") and "Sekretne" not in hashed
