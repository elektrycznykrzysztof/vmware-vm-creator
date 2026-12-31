import os
import shutil
import subprocess

import httpx
import pytest

from app.config import get_settings
from app.errors import AppError
from app.images import catalog

META = """Dist: noble
Version: 24.04.1 LTS
Supported: 1

Dist: oracular
Version: 24.10
Supported: 1

Dist: mantic
Version: 23.10
Supported: 0
"""


def test_release_channels_and_file_selection():
    releases = catalog.parse_meta_release(META)
    assert [r["codename"] for r in releases] == ["oracular", "noble"]
    assert [r["codename"] for r in releases if r["lts"]] == ["noble"]
    sums = catalog.parse_checksums(("a" * 64 + " *ubuntu-24.04-live-server-amd64.iso\n" + "b" * 64 +
                                    " *ubuntu-24.04.1-live-server-amd64.iso\n" + "c" * 64 +
                                    " *ubuntu-26.04-beta-live-server-amd64.iso\n").encode())
    assert catalog.pick_file(sums, catalog.PATTERNS["ubuntu-server"])[1] == "b" * 64


@pytest.mark.parametrize("url", ["http://releases.ubuntu.com/x", "https://evil.example/x",
                                 "https://releases.ubuntu.com.evil.example/x", "https://releases.ubuntu.com:8443/x"])
def test_only_official_https_sources(url):
    with pytest.raises(AppError):
        catalog.check_url(url)


def test_redirects_are_checked():
    transport = httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "https://evil.example/a"}))
    with pytest.raises(AppError, match="Niedozwolony"):
        catalog.fetch(httpx.Client(transport=transport), "https://cdimage.debian.org/a")


@pytest.mark.skipif(os.name == "nt" or not shutil.which("gpgv"), reason="requires Linux GnuPG (run in Docker)")
def test_signature_must_come_from_a_known_key(tmp_path, monkeypatch):
    gpg = ["gpg", "--homedir", str(tmp_path), "--batch", "--passphrase", "", "--pinentry-mode", "loopback"]
    subprocess.run([*gpg, "--quick-gen-key", "test@example.invalid", "rsa2048", "sign"], check=True)
    listing = subprocess.run([*gpg, "--list-keys", "--with-colons"], capture_output=True, text=True, check=True)
    fingerprint = next(l.split(":")[9] for l in listing.stdout.splitlines() if l.startswith("fpr"))
    keyring = subprocess.run([*gpg, "--export"], capture_output=True, check=True).stdout
    (tmp_path / "ubuntu-archive-keyring.gpg").write_bytes(keyring)
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_bytes(b"data\n")
    subprocess.run([*gpg, "--detach-sign", str(manifest)], check=True)
    signature = (tmp_path / "SHA256SUMS.sig").read_bytes()
    monkeypatch.setattr(get_settings(), "keyring_dir", tmp_path)
    with pytest.raises(AppError, match="Podpis"):  # valid signature, but not a pinned fingerprint
        catalog.verify_signature("ubuntu", b"data\n", signature)
    monkeypatch.setitem(catalog.SIGNING_KEYS, "ubuntu", {fingerprint})
    catalog.verify_signature("ubuntu", b"data\n", signature)
    with pytest.raises(AppError):
        catalog.verify_signature("ubuntu", b"tampered\n", signature)


def test_debian_cd_mirror_is_accepted_only_as_a_debian_redirect():
    mirror = "https://laotzu.ftp.acc.umu.se/debian-cd/x.iso"
    transport = httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": mirror})
                                    if r.url.host != "laotzu.ftp.acc.umu.se" else httpx.Response(200, content=b"iso"))
    client = httpx.Client(transport=transport)
    assert catalog.fetch(client, "https://cdimage.debian.org/x.iso") == b"iso"
    for start in (mirror, "https://releases.ubuntu.com/x.iso"):
        with pytest.raises(AppError, match="Niedozwolony"):
            catalog.fetch(client, start)
