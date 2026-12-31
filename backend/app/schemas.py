"""Request models shared by the wizard, profiles and validation."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SSH_KEY = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com) "
                     r"[A-Za-z0-9+/]+=*( [A-Za-z0-9 ._@:+-]{0,100})?")
RESERVED_USERS = {"root", "admin", "daemon", "bin", "sys", "sync", "games", "man", "nobody", "sshd",
                  "www-data", "postgres", "sudo", "adm", "mail", "backup", "operator"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Placement(Strict):
    datacenter_id: str = ""
    cluster_id: str = ""
    resource_pool_id: str = ""
    folder_id: str = ""
    host_id: str | None = None


class Disk(Strict):
    size_gib: int = Field(ge=1, le=62000)
    datastore_id: str = ""
    provisioning: Literal["thin", "thick_lazy", "thick_eager"] = "thin"


class Hardware(Strict):
    cpus: int = Field(2, ge=1, le=256)
    cores_per_socket: int = Field(1, ge=1, le=256)
    memory_mib: int = Field(4096, ge=512, le=6 * 1024 * 1024)
    firmware: Literal["efi", "bios"] = "efi"
    controller: Literal["pvscsi", "lsilogic_sas"] = "pvscsi"
    nic_type: Literal["vmxnet3", "e1000e"] = "vmxnet3"
    disks: list[Disk] = Field(min_length=1, max_length=8)


class NetworkInput(Strict):
    mode: Literal["dhcp", "static"] = "dhcp"
    address: str = ""
    mask: str = ""
    gateway: str = ""
    dns: list[str] | str = []


class Services(Strict):
    ssh: bool = True
    ssh_password_auth: bool = False
    web: Literal["none", "nginx", "apache"] = "none"
    postgresql: bool = False


class Account(Strict):
    username: str = ""
    password: str = Field("", max_length=128)
    ssh_keys: list[str] = Field([], max_length=10)

    @field_validator("ssh_keys")
    @classmethod
    def keys_look_valid(cls, keys: list[str]) -> list[str]:
        cleaned = [key.strip() for key in keys if key.strip()]
        if not all(SSH_KEY.fullmatch(key) for key in cleaned):
            raise ValueError("Nieprawidłowy publiczny klucz SSH (format OpenSSH, jeden klucz w wierszu).")
        return cleaned


class DeploymentRequest(Strict):
    client_request_id: str = Field("", max_length=64)
    name: str = Field("", max_length=80)
    hostname: str = ""
    domain: str = ""
    iso_id: str = ""
    iso_rule: Literal["", "ubuntu-server", "debian-netinst"] = ""
    mode: Literal["automatic", "manual"] = "automatic"
    guest_id: str = "ubuntu64Guest"
    placement: Placement = Placement()
    hardware: Hardware
    network_id: str = ""
    network: NetworkInput = NetworkInput()
    mirror_url: str = ""
    proxy_url: str = ""
    account: Account = Account()
    services: Services = Services()


class ProfileData(Strict):
    """Reusable settings only: no name, hostname, static IP, MAC, password or token."""
    iso_id: str = ""
    iso_rule: Literal["", "ubuntu-server", "debian-netinst"] = ""
    mode: Literal["automatic", "manual"] = "automatic"
    guest_id: str = "ubuntu64Guest"
    domain: str = ""
    placement: Placement = Placement()
    hardware: Hardware
    network_id: str = ""
    network_mode: Literal["dhcp", "static"] = "dhcp"
    mask: str = ""
    gateway: str = ""
    dns: list[str] = []
    mirror_url: str = ""
    proxy_url: str = ""
    services: Services = Services()


class ProfileInput(Strict):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field("", max_length=1000)
    data: ProfileData
