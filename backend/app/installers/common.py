"""Values shared by both automated installers. Inputs are validated before they reach this module."""
from pathlib import Path

from passlib.hash import sha512_crypt

GUEST_DIR = Path(__file__).parent / "guest"
SERVICE_PACKAGES = {"ssh": "openssh-server", "nginx": "nginx", "apache": "apache2", "postgresql": "postgresql"}
BASE_PACKAGES = ["open-vm-tools", "curl", "iproute2", "sudo"]


def crypt_password(password: str) -> str:
    return sha512_crypt.using(rounds=100_000).hash(password)


def service_list(services: dict) -> list[str]:
    result = ["ssh"] if services.get("ssh") else []
    if services.get("web") in ("nginx", "apache"):
        result.append(services["web"])
    if services.get("postgresql"):
        result.append("postgresql")
    return result


def packages(services: dict) -> list[str]:
    return BASE_PACKAGES + [SERVICE_PACKAGES[name] for name in service_list(services)]


def guest_files(params: dict) -> dict[str, bytes]:
    services = params["services"]
    expected = (f"NONCE='{params['nonce']}'\nADMIN_USER='{params['username']}'\n"
                f"DOMAIN='{params['domain']}'\nSERVICES='{' '.join(service_list(services))}'\n")
    password_auth = "yes" if services.get("ssh_password_auth") else "no"
    files = {name: (GUEST_DIR / name).read_bytes().replace(b"\r\n", b"\n")
             for name in ("postinstall.sh", "vmc-verify.sh", "vmc-verify.service")}
    files["expected"] = expected.encode()
    files["sshd.conf"] = f"PermitRootLogin no\nPasswordAuthentication {password_auth}\n".encode()
    files["authorized_keys"] = "".join(key + "\n" for key in params.get("ssh_keys", [])).encode()
    return files
