"""Discover current releases from official distribution data and verify signed checksum manifests.

No version numbers or file names are hard-coded; only official hosts and signing key fingerprints.
"""
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from ..config import get_settings
from ..errors import AppError

ALLOWED_HOSTS = ("releases.ubuntu.com", "cdimage.ubuntu.com", "changelogs.ubuntu.com",
                 "cdimage.debian.org", "deb.debian.org")
# cdimage.debian.org redirects file downloads to Debian's CD image servers hosted by Umeå University.
# They are accepted only as redirect targets; the file must still match the signed checksum.
REDIRECT_SUFFIXES = {"cdimage.debian.org": ".ftp.acc.umu.se"}
SIGNING_KEYS = {
    "ubuntu": {"843938DF228D22F7B3742BC0D94AA3F0EFE21092"},  # Ubuntu CD Image Automatic Signing Key (2012)
    "debian": {"DF9B9C49EAA9298432589D76DA87E80D6294BE9B"},  # Debian CD signing key
}
KEYRINGS = {"ubuntu": ("ubuntu-archive-keyring.gpg",), "debian": ("debian-role-keys.gpg", "debian-role-keys.pgp")}
DEBIAN_BASE = "https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/"


def check_url(url: str, redirected_from: str = "") -> str:
    parts = urlsplit(url)
    suffix = REDIRECT_SUFFIXES.get(redirected_from)
    allowed = parts.hostname in ALLOWED_HOSTS or bool(suffix and (parts.hostname or "").endswith(suffix))
    if parts.scheme != "https" or not allowed or parts.port not in (None, 443):
        raise AppError(f"Niedozwolony adres pobierania: {parts.scheme}://{parts.hostname}", 400, "source_denied")
    return url


def open_stream(client: httpx.Client, url: str) -> httpx.Response:
    """Follow redirects manually so that every hop is checked against the allow list."""
    origin = urlsplit(check_url(url)).hostname
    for _ in range(5):
        response = client.send(client.build_request("GET", check_url(url, origin)), stream=True)
        if not response.is_redirect:
            if response.status_code != 200:
                response.close()
                raise AppError(f"Źródło zwróciło HTTP {response.status_code}.", 502, "source_error")
            return response
        url = urljoin(url, response.headers["location"])
        response.close()
    raise AppError("Zbyt wiele przekierowań.", 502, "source_error")


def fetch(client: httpx.Client, url: str, limit: int = 2 * 1024 * 1024) -> bytes:
    response = open_stream(client, url)
    try:
        data = b""
        for chunk in response.iter_bytes():
            data += chunk
            if len(data) > limit:
                raise AppError("Plik manifestu jest nieoczekiwanie duży.", 502, "source_error")
        return data
    finally:
        response.close()


def verify_signature(distribution: str, manifest: bytes, signature: bytes) -> None:
    directory = get_settings().keyring_dir
    keyring = next((directory / name for name in KEYRINGS[distribution] if (directory / name).exists()), None)
    if keyring is None:
        raise AppError("Brak zaufanego pęku kluczy dystrybucji w kontenerze.", 500, "keyring_missing")
    with tempfile.TemporaryDirectory() as temp:
        data, sig = Path(temp, "SHA256SUMS"), Path(temp, "SHA256SUMS.sig")
        data.write_bytes(manifest)
        sig.write_bytes(signature)
        run = subprocess.run(["gpgv", "--status-fd", "1", "--keyring", str(keyring), str(sig), str(data)],
                             capture_output=True, text=True, timeout=60)
    good = {line.split()[-1] for line in run.stdout.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")}
    if not good & SIGNING_KEYS[distribution]:
        raise AppError("Podpis manifestu sum kontrolnych jest nieprawidłowy lub pochodzi z nieznanego klucza.",
                       502, "bad_signature")


def parse_checksums(manifest: bytes) -> dict[str, str]:
    result = {}
    for line in manifest.decode("utf-8", "replace").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](?:\./)?([A-Za-z0-9._+-]+)", line.strip())
        if match:
            result[match.group(2)] = match.group(1)
    return result


def version_key(value: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", value))


def parse_meta_release(text: str) -> list[dict]:
    releases = []
    for block in text.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        version = fields.get("Version", "")
        if fields.get("Supported") == "1" and fields.get("Dist", "").isalpha() and version:
            releases.append({"codename": fields["Dist"], "version": version.split()[0], "lts": "LTS" in version})
    return sorted(releases, key=lambda r: version_key(r["version"]), reverse=True)


def pick_file(checksums: dict[str, str], pattern: str) -> tuple[str, str] | None:
    """Newest matching final release; daily, beta and RC names never match the patterns."""
    found = [(name, digest) for name, digest in checksums.items() if re.fullmatch(pattern, name)]
    return max(found, key=lambda item: version_key(re.search(r"\d+(\.\d+)*", item[0]).group(0))) if found else None


def signed_checksums(client, distribution: str, base: str, signature_name: str) -> dict[str, str]:
    manifest = fetch(client, base + "SHA256SUMS")
    verify_signature(distribution, manifest, fetch(client, base + signature_name))
    return parse_checksums(manifest)


PATTERNS = {
    "debian-netinst": r"debian-\d+(\.\d+)*-amd64-netinst\.iso",
    "ubuntu-mini": r"ubuntu(-mini-iso)?-?\d+\.\d+(\.\d+)?-mini-iso-amd64\.iso",
    "ubuntu-server": r"ubuntu-\d+\.\d+(\.\d+)?-live-server-amd64\.iso",
}


def resolve(product: str, channel: str = "lts", client: httpx.Client | None = None) -> dict:
    """Return {url, filename, sha256, version, codename, distribution, variant} for the newest release."""
    if product not in PATTERNS or channel not in ("lts", "stable"):
        raise AppError("Nieznany produkt lub kanał.")
    client = client or httpx.Client(timeout=60, follow_redirects=False)
    if product == "debian-netinst":
        found = pick_file(signed_checksums(client, "debian", DEBIAN_BASE, "SHA256SUMS.sign"), PATTERNS[product])
        if found:
            return {"url": DEBIAN_BASE + found[0], "filename": found[0], "sha256": found[1],
                    "version": re.search(r"\d+(\.\d+)*", found[0]).group(0), "codename": "",
                    "distribution": "debian", "variant": "netinst"}
    else:
        meta = fetch(client, "https://changelogs.ubuntu.com/meta-release").decode("utf-8", "replace")
        releases = parse_meta_release(meta)
        for release in [r for r in releases if channel == "stable" or r["lts"]]:
            if product == "ubuntu-server":
                base = f"https://releases.ubuntu.com/{release['codename']}/"
            else:
                base = f"https://cdimage.ubuntu.com/ubuntu-mini-iso/releases/{release['codename']}/release/"
            try:
                checksums = signed_checksums(client, "ubuntu", base, "SHA256SUMS.gpg")
            except AppError as error:
                if error.code == "source_error":  # not published for this release
                    continue
                raise
            found = pick_file(checksums, PATTERNS[product])
            if found:
                version = re.search(r"\d+\.\d+(\.\d+)?", found[0]).group(0)
                return {"url": base + found[0], "filename": found[0], "sha256": found[1], "version": version,
                        "codename": release["codename"], "distribution": "ubuntu",
                        "variant": "server-live" if product == "ubuntu-server" else "mini"}
    raise AppError("Nie znaleziono wydania w oficjalnych źródłach. Istniejące obrazy pozostają bez zmian.",
                   404, "release_not_found")
