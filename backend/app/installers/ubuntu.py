"""Subiquity autoinstall.yaml and boot menu adjustment."""
import re

import yaml

from .common import packages


def autoinstall(params: dict, password_hash: str, mac: str) -> bytes:
    network, services = params["network"], params["services"]
    nic: dict = {"match": {"macaddress": mac.lower()}}
    if network["mode"] == "dhcp":
        nic["dhcp4"] = True
    else:
        nic.update(dhcp4=False, addresses=[f"{network['address']}/{network['prefix']}"],
                   routes=[{"to": "default", "via": network["gateway"]}],
                   nameservers={"addresses": network["dns"]})
        if params["domain"]:
            nic["nameservers"]["search"] = [params["domain"]]
    config: dict = {
        "version": 1,
        "locale": "pl_PL.UTF-8",
        "keyboard": {"layout": "pl"},
        "refresh-installer": {"update": False},
        "source": {"id": params["install_source"], "search_drivers": False},
        "network": {"version": 2, "ethernets": {"nic0": nic}},
        "storage": {"layout": {"name": "direct"}},
        "identity": {"hostname": params["hostname"], "username": params["username"],
                     "password": password_hash},
        "ssh": {"install-server": bool(services.get("ssh")),
                "allow-pw": bool(services.get("ssh_password_auth"))},
        "packages": packages(services),
        "late-commands": [
            "cp -r /cdrom/vmc /target/root/vmc-setup",
            "curtin in-target --target=/target -- sh /root/vmc-setup/postinstall.sh",
        ],
        "shutdown": "poweroff",
    }
    if services.get("ssh"):
        config["ssh"]["authorized-keys"] = params.get("ssh_keys", [])
    if params.get("proxy_url"):
        config["proxy"] = params["proxy_url"]
    if params.get("mirror_url"):
        config["apt"] = {"mirror-selection": {"primary": [{"uri": params["mirror_url"]}]},
                         "fallback": "abort", "geoip": False}
    return b"#cloud-config\n" + yaml.safe_dump({"autoinstall": config}, sort_keys=False).encode()


def patch_grub(original: str) -> str:
    patched, count = re.subn(r"(?m)^(\s*linux\s+/casper/\S*vmlinuz)\b", r"\1 autoinstall", original)
    if not count:
        raise ValueError("no casper boot entry")
    patched, timeouts = re.subn(r"(?m)^set timeout=\d+", "set timeout=5", patched)
    return patched if timeouts else "set timeout=5\n" + patched
