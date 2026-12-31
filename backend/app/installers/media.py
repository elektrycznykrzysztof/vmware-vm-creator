"""Build a personalised copy of an ISO with xorriso. The original is opened read-only."""
import hashlib
import re
import subprocess
from pathlib import Path

from ..errors import AppError
from . import debian, ubuntu
from .common import guest_files


def xorriso(*args: str) -> str:
    run = subprocess.run(["xorriso", *args], capture_output=True, text=True, timeout=1800)
    if run.returncode != 0:
        raise AppError("xorriso nie zdołał przetworzyć obrazu: " + run.stderr.strip()[-400:], 500, "media_error")
    return run.stdout + run.stderr


def extract(iso: Path, source: str, target: Path) -> bytes:
    xorriso("-osirrox", "on", "-indev", str(iso), "-extract", source, str(target))
    target.chmod(0o600)
    return target.read_bytes()


def update_md5sums(listing: str, files: dict[str, bytes]) -> str:
    kept = [line for line in listing.splitlines()
            if not any(re.fullmatch(rf"[0-9a-f]{{32}}\s+\.?{re.escape(path)}", line) for path in files)]
    kept += [f"{hashlib.md5(data).hexdigest()}  .{path}" for path, data in files.items()]
    return "\n".join(kept) + "\n"


def changed_files(original: Path, work: Path, params: dict, password_hash: str, mac: str) -> dict[str, bytes]:
    if params["iso"]["distribution"] == "ubuntu":
        grub = extract(original, "/boot/grub/grub.cfg", work / "grub.orig").decode()
        files = {"/autoinstall.yaml": ubuntu.autoinstall(params, password_hash, mac),
                 "/boot/grub/grub.cfg": ubuntu.patch_grub(grub).encode()}
        files.update({f"/vmc/{name}": data for name, data in guest_files(params).items()})
        return files
    initrd = extract(original, "/install.amd/initrd.gz", work / "initrd.orig")
    return {"/install.amd/initrd.gz": debian.extend_initrd(initrd, params, password_hash),
            "/boot/grub/grub.cfg": debian.GRUB_CFG.encode(),
            "/isolinux/isolinux.cfg": debian.ISOLINUX_CFG.encode()}


def build(original: Path, work: Path, params: dict, password_hash: str, mac: str) -> Path:
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    output = work / "install.iso"
    output.unlink(missing_ok=True)
    files = changed_files(original, work, params, password_hash, mac)
    listing = extract(original, "/md5sum.txt", work / "md5sum.orig").decode("utf-8", "replace")
    files["/md5sum.txt"] = update_md5sums(listing, files).encode()

    mapping: list[str] = []
    for index, (path, data) in enumerate(files.items()):
        local = work / f"file{index}"
        local.write_bytes(data)
        mapping += ["-map", str(local), path]
    xorriso("-indev", str(original), "-outdev", str(output), "-boot_image", "any", "replay",
            "-overwrite", "on", *mapping)
    verify(output, work, files)
    for item in work.iterdir():
        if item != output:
            item.unlink()
    return output


def verify(output: Path, work: Path, files: dict[str, bytes]) -> None:
    for index, (path, data) in enumerate(files.items()):
        if extract(output, path, work / f"check{index}") != data:
            raise AppError(f"Kontrola nośnika nie powiodła się dla {path}.", 500, "media_error")
    if "El Torito boot img" not in xorriso("-indev", str(output), "-report_el_torito", "plain"):
        raise AppError("Zbudowany nośnik utracił informacje rozruchowe.", 500, "media_error")
