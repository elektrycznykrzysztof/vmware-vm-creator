"""Recognise an ISO by reading its metadata. Nothing from the image is ever executed."""
import io
import re
from pathlib import Path

import pycdlib
import yaml

MAX_METADATA = 256 * 1024


def read_file(iso: pycdlib.PyCdlib, path: str) -> bytes | None:
    if iso.has_rock_ridge():
        key = "rr_path"
    elif iso.has_joliet():
        key = "joliet_path"
    else:
        return None
    try:
        record = iso.get_record(**{key: path})
        if record.get_data_length() > MAX_METADATA:
            return None
        output = io.BytesIO()
        iso.get_file_from_iso_fp(output, **{key: path})
        return output.getvalue()
    except (pycdlib.pycdlibexception.PyCdlibException, KeyError):
        return None


def parse_disk_info(text: str) -> dict:
    """Parse the `.disk/info` line that Debian and Ubuntu media carry."""
    result = {"distribution": "unknown", "variant": "unknown", "version": "", "codename": "", "architecture": ""}
    version = re.search(r"(\d+(?:\.\d+)+)", text)
    codename = re.search(r'"([A-Za-z]+)', text)
    architecture = re.search(r"\b(amd64|arm64)\b", text)
    lowered = text.lower()
    if lowered.startswith("ubuntu"):
        result["distribution"] = "ubuntu"
        if "server" in lowered:
            result["variant"] = "server-live"
        elif "mini" in lowered:
            result["variant"] = "mini"
    elif lowered.startswith("debian"):
        result["distribution"] = "debian"
        if "netinst" in lowered:
            result["variant"] = "netinst"
    result["version"] = version.group(1) if version else ""
    result["codename"] = codename.group(1).lower() if codename else ""
    result["architecture"] = architecture.group(1) if architecture else ""
    return result


def parse_install_sources(raw: bytes) -> list[dict]:
    try:
        entries = yaml.safe_load(raw)
        return [{"id": str(e["id"]), "variant": str(e.get("variant", "")), "default": bool(e.get("default"))}
                for e in entries if re.fullmatch(r"[A-Za-z0-9._-]+", str(e["id"]))]
    except (yaml.YAMLError, KeyError, TypeError):
        return []


def minimal_source(sources: list[dict]) -> str | None:
    """The minimised server variant id, as declared by this particular ISO."""
    for source in sources:
        if "minimal" in source["id"] or "minim" in source["variant"]:
            return source["id"]
    return None


def inspect_iso(path: Path) -> dict:
    result = parse_disk_info("")
    result["install_sources"] = []
    iso = pycdlib.PyCdlib()
    try:
        iso.open(str(path))
    except Exception:  # not an ISO 9660 image pycdlib understands
        return result
    try:
        info = read_file(iso, "/.disk/info")
        if info:
            result.update(parse_disk_info(info.decode("utf-8", "replace").strip()))
        sources = read_file(iso, "/casper/install-sources.yaml")
        if sources:
            result["install_sources"] = parse_install_sources(sources)
    finally:
        iso.close()
    return result


def is_iso9660(path: Path) -> bool:
    with open(path, "rb") as handle:
        handle.seek(32769)
        return handle.read(5) == b"CD001"


def install_modes(distribution: str, variant: str, version: str, sources: list, trusted: bool) -> dict:
    """Which modes are available, and why automation is disabled when it is."""
    reason = ""
    if (distribution, variant) not in (("ubuntu", "server-live"), ("debian", "netinst")):
        reason = "Automatyzacja obsługuje tylko Ubuntu Server Live ISO i Debian netinst."
    elif not trusted:
        reason = ("Pochodzenie obrazu nie jest potwierdzone. Zweryfikuj go z podpisanym manifestem "
                  "albo niech administrator oznaczy go jako zaufany.")
    elif distribution == "ubuntu":
        parts = [int(p) for p in re.findall(r"\d+", version)[:2]]
        if len(parts) < 2 or tuple(parts) < (24, 4):
            reason = "Automatyczna instalacja wymaga Ubuntu Server 24.04 lub nowszego."
        elif not minimal_source(sources):
            reason = "Ten obraz nie zawiera wariantu minimalnego (casper/install-sources.yaml)."
    elif not version.split(".")[0].isdigit() or int(version.split(".")[0]) < 12:
        reason = "Automatyczna instalacja wymaga Debiana 12 lub nowszego."
    return {"manual": True, "automatic": not reason, "reason": reason}
