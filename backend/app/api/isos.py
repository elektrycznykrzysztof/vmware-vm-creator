from typing import Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import jobs
from ..audit import record
from ..db import get_db
from ..errors import AppError, not_found
from ..images import catalog, store
from ..images.detect import install_modes
from ..models import Iso, KeyValue, User
from .deps import admin, current_user

router = APIRouter()
Product = Literal["debian-netinst", "ubuntu-mini", "ubuntu-server"]


class Download(BaseModel):
    product: Product
    channel: Literal["lts", "stable"] = "lts"


class Schedule(BaseModel):
    enabled: bool = False
    interval_hours: int = Field(24, ge=1, le=720)
    channel: Literal["lts", "stable"] = "lts"
    products: list[Product] = []


def view(iso: Iso, used: bool) -> dict:
    modes = install_modes(iso.distribution, iso.variant, iso.version, iso.install_sources,
                          iso.origin_status != "unconfirmed")
    fields = ("id", "name", "distribution", "variant", "version", "codename", "architecture", "size", "sha256",
              "source", "checksum_status", "origin_status", "pinned", "created_at", "install_sources")
    return {**{f: getattr(iso, f) for f in fields}, "modes": modes, "in_use": used}


def find(db: Session, iso_id: str) -> Iso:
    iso = db.get(Iso, iso_id)
    if not iso:
        raise not_found("Nie znaleziono obrazu.")
    return iso


@router.get("/isos")
def list_images(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [view(i, store.is_in_use(db, i.id)) for i in db.scalars(select(Iso).order_by(Iso.created_at.desc()))]


@router.post("/isos", status_code=201)
async def upload(request: Request, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    """The request body is the raw file, so it is streamed to disk without multipart buffering."""
    length = request.headers.get("content-length", "")
    if not length.isdigit():
        raise AppError("Brak rozmiaru pliku.", 411, "length_required")
    name = unquote(request.headers.get("x-file-name", ""))
    iso = await store.save_stream(db, request.stream(), name, int(length))
    record(db, actor.username, "iso.upload", name=iso.name, sha256=iso.sha256)
    return view(iso, False)


@router.delete("/isos/{iso_id}")
def remove(iso_id: str, db: Session = Depends(get_db), actor: User = Depends(admin)):
    iso = find(db, iso_id)
    store.delete(db, iso)
    record(db, actor.username, "iso.delete", name=iso.name)
    return {}


@router.post("/isos/{iso_id}/verify")
def verify_origin(iso_id: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    """Compare an uploaded image with the current officially signed manifest of its distribution."""
    iso = find(db, iso_id)
    products = {("ubuntu", "server-live"): "ubuntu-server", ("ubuntu", "mini"): "ubuntu-mini",
                ("debian", "netinst"): "debian-netinst"}
    product = products.get((iso.distribution, iso.variant))
    if not product:
        raise AppError("Nie rozpoznano obrazu, więc nie ma z czym go porównać.")
    for channel in ("lts", "stable"):
        if catalog.resolve(product, channel)["sha256"] == iso.sha256:
            iso.checksum_status, iso.origin_status = "ok", "signed"
            record(db, actor.username, "iso.verified", name=iso.name)
            return view(iso, store.is_in_use(db, iso.id))
    raise AppError("Suma nie występuje w aktualnym podpisanym manifeście (starsze wydanie lub zmieniony plik). "
                   "Administrator może oznaczyć obraz jako zaufany po niezależnej weryfikacji.", 409, "not_listed")


@router.post("/isos/{iso_id}/trust")
def trust(iso_id: str, db: Session = Depends(get_db), actor: User = Depends(admin)):
    iso = find(db, iso_id)
    if iso.origin_status != "signed":
        iso.origin_status = "unconfirmed" if iso.origin_status == "admin" else "admin"
    record(db, actor.username, "iso.trust", name=iso.name, status=iso.origin_status)
    return view(iso, store.is_in_use(db, iso.id))


@router.post("/isos/{iso_id}/pin")
def pin(iso_id: str, db: Session = Depends(get_db), actor: User = Depends(admin)):
    iso = find(db, iso_id)
    if not iso.pinned:
        for other in db.scalars(select(Iso).where(Iso.distribution == iso.distribution,
                                                  Iso.variant == iso.variant)):
            other.pinned = False
    iso.pinned = not iso.pinned
    record(db, actor.username, "iso.pin", name=iso.name, pinned=iso.pinned)
    return view(iso, store.is_in_use(db, iso.id))


@router.get("/updates")
def check_updates(channel: Literal["lts", "stable"] = "lts", db: Session = Depends(get_db),
                  _: User = Depends(current_user)):
    result = []
    for product in ("debian-netinst", "ubuntu-mini", "ubuntu-server"):
        try:
            release = catalog.resolve(product, channel)
            present = db.scalar(select(Iso.id).where(Iso.sha256 == release["sha256"])) is not None
            result.append({"product": product, **release, "present": present})
        except AppError as error:
            result.append({"product": product, "error": error.message})
        except Exception as error:  # network failure must not hide the other products
            result.append({"product": product, "error": f"Brak dostępu do źródła ({type(error).__name__})."})
    return result


@router.post("/downloads", status_code=202)
def download(body: Download, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    return {"job_id": jobs.create_download(db, body.product, body.channel, actor.username).id}


@router.get("/schedule")
def read_schedule(db: Session = Depends(get_db), _: User = Depends(current_user)):
    row = db.get(KeyValue, "schedule")
    return Schedule(**{k: v for k, v in (row.value if row else {}).items() if k != "last_run"})


@router.put("/schedule")
def save_schedule(body: Schedule, db: Session = Depends(get_db), actor: User = Depends(admin)):
    row = db.get(KeyValue, "schedule") or KeyValue(key="schedule", value={})
    row.value = {**body.model_dump(), "last_run": (row.value or {}).get("last_run", 0)}
    db.add(row)
    record(db, actor.username, "iso.schedule", enabled=body.enabled)
    return body
