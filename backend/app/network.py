"""IPv4 validation for the guest configuration."""
import ipaddress
import re

from .errors import AppError

HOSTNAME = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")


def _address(value: str, field: str) -> ipaddress.IPv4Address:
    try:
        return ipaddress.IPv4Address(value.strip())
    except ValueError:
        raise AppError(f"Nieprawidłowy adres IPv4: „{value}”.", field=field) from None


def parse_prefix(mask: str) -> int:
    text = mask.strip().lstrip("/")
    try:
        if "." in text:
            bits = int(ipaddress.IPv4Address(text))
            inverted = ~bits & 0xFFFFFFFF
            if inverted & (inverted + 1):
                raise ValueError("non-contiguous")
            return bin(bits).count("1")
        prefix = int(text)
        if not 0 <= prefix <= 32:
            raise ValueError
        return prefix
    except ValueError:
        raise AppError("Maska musi być ciągła, np. 255.255.255.0 lub /24.", field="network.mask") from None


def normalise_network(data: dict) -> dict:
    """Return the canonical configuration. In DHCP mode stale static values are dropped."""
    if data.get("mode") == "dhcp":
        return {"mode": "dhcp"}
    if data.get("mode") != "static":
        raise AppError("Wybierz DHCP lub konfigurację statyczną.", field="network.mode")
    raw, mask = str(data.get("address") or "").strip(), str(data.get("mask") or "").strip()
    if "/" in raw:
        raw, cidr = raw.split("/", 1)
        if mask and parse_prefix(mask) != parse_prefix(cidr):
            raise AppError("Maska jest sprzeczna z prefiksem w adresie CIDR.", field="network.mask")
        mask = cidr
    if not mask:
        raise AppError("Podaj maskę lub prefiks.", field="network.mask")
    prefix = parse_prefix(mask)
    if not 8 <= prefix <= 30:
        raise AppError("Dla sieci LAN wymagany jest prefiks od /8 do /30.", field="network.mask")
    address = _address(raw, "network.address")
    if address.is_loopback or address.is_multicast or address.is_link_local or address.is_unspecified \
            or address.is_reserved:
        raise AppError("Ten adres nie może być przypisany do serwera.", field="network.address")
    subnet = ipaddress.IPv4Network(f"{address}/{prefix}", strict=False)
    if address in (subnet.network_address, subnet.broadcast_address):
        raise AppError("Adres sieci lub rozgłoszeniowy nie może być adresem hosta.", field="network.address")
    gateway = _address(str(data.get("gateway") or ""), "network.gateway")
    if gateway not in subnet or gateway in (subnet.network_address, subnet.broadcast_address):
        raise AppError(f"Brama musi być adresem hosta w sieci {subnet}.", field="network.gateway")
    if gateway == address:
        raise AppError("Adres serwera nie może być taki sam jak brama.", field="network.address")
    dns = data.get("dns") or []
    if isinstance(dns, str):
        dns = [item for item in re.split(r"[\s,;]+", dns) if item]
    if not 1 <= len(dns) <= 3:
        raise AppError("Podaj od jednego do trzech serwerów DNS.", field="network.dns")
    return {"mode": "static", "address": str(address), "prefix": prefix, "netmask": str(subnet.netmask),
            "gateway": str(gateway), "dns": [str(_address(item, "network.dns")) for item in dns]}


def check_hostname(value: str) -> str:
    value = value.strip().lower()
    if not HOSTNAME.fullmatch(value):
        raise AppError("Hostname: 1–63 znaki (a–z, 0–9, myślnik), bez myślnika na końcach.", field="hostname")
    return value


def check_domain(value: str) -> str:
    value = value.strip().lower().rstrip(".")
    if value and (len(value) > 190 or not all(HOSTNAME.fullmatch(part) for part in value.split("."))):
        raise AppError("Nieprawidłowa nazwa domeny.", field="domain")
    return value


def hostname_from_name(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:63] or "server"
