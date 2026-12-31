"""Real xorriso round trip on a synthetic bootable image (runs in the Docker test image)."""
import shutil

import pytest

from app.installers import media

from .test_network_installers import params

pytestmark = pytest.mark.skipif(not shutil.which("xorriso"), reason="requires xorriso (run in Docker)")


@pytest.mark.parametrize("distribution", ["ubuntu", "debian"])
def test_personalised_media(tmp_path, distribution):
    tree = tmp_path / "tree"
    files = {"md5sum.txt": b"", "boot.img": bytes(2048)}
    if distribution == "ubuntu":
        files["boot/grub/grub.cfg"] = b"set timeout=30\nmenuentry x {\n\tlinux /casper/vmlinuz ---\n}\n"
    else:
        files |= {"boot/grub/grub.cfg": b"x", "isolinux/isolinux.cfg": b"x", "install.amd/initrd.gz": b"initrd"}
    for name, data in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_bytes(data)
    original = tmp_path / "original.iso"
    media.xorriso("-as", "mkisofs", "-r", "-J", "-b", "boot.img", "-no-emul-boot", "-o", str(original), str(tree))
    before = original.read_bytes()
    values = {**params(ssh=True), "iso": {"distribution": distribution}}
    output = media.build(original, tmp_path / "work", values, "$6$hash", "00:50:56:00:00:01")
    assert original.read_bytes() == before
    checked = tmp_path / "out"
    media.extract(output, "/md5sum.txt", checked)
    assert "grub.cfg" in checked.read_text()
    assert list((tmp_path / "work").iterdir()) == [output]
