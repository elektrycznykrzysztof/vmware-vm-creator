"""ISO files on the persistent volume. Disk names are random; client names are only metadata."""
import hashlib
import shutil
import uuid
from collections.abc import AsyncIterator, Iterable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import AppError, conflict
from ..models import Iso, Job
from .detect import inspect_iso, is_iso9660

ACTIVE_STATUSES = ("queued", "running", "needs_attention", "failed", "waiting_console")


def iso_path(storage_key: str) -> Path:
    if not storage_key.isalnum():
        raise AppError("Nieprawidłowy klucz pliku.")
    return get_settings().iso_dir / f"{storage_key}.iso"


def clean_name(name: str) -> str:
    name = "".join(c for c in name.replace("\\", "/").split("/")[-1] if c.isprintable()).strip()
    if not name.lower().endswith(".iso"):
        raise AppError("Dozwolone są wyłącznie pliki .iso.", field="file")
    return name[:200]


def ensure_space(expected: int) -> None:
    settings = get_settings()
    settings.iso_dir.mkdir(parents=True, exist_ok=True)
    if expected > settings.max_iso_bytes:
        raise AppError(f"Plik przekracza limit {settings.max_iso_bytes // 1024**3} GiB.", 413, "too_large")
    if shutil.disk_usage(settings.iso_dir).free - expected < settings.min_free_bytes:
        raise AppError("Za mało wolnego miejsca na serwerze aplikacji.", 507, "no_space")


class Writer:
    """Stream to a temporary file while hashing; publish only through `commit`."""

    def __init__(self):
        self.key = uuid.uuid4().hex
        self.partial = get_settings().iso_dir / f"{self.key}.part"
        self.digest = hashlib.sha256()
        self.size = 0
        self._handle = open(self.partial, "wb")

    def write(self, chunk: bytes) -> None:
        self.size += len(chunk)
        if self.size > get_settings().max_iso_bytes:
            raise AppError("Plik przekracza dozwolony rozmiar.", 413, "too_large")
        self.digest.update(chunk)
        self._handle.write(chunk)

    def abort(self) -> None:
        self._handle.close()
        self.partial.unlink(missing_ok=True)

    def commit(self, db: Session, name: str, expected_sha256: str | None = None, **metadata) -> Iso:
        self._handle.close()
        try:
            sha256 = self.digest.hexdigest()
            if expected_sha256 and sha256 != expected_sha256:
                raise AppError("Suma SHA-256 pobranego pliku nie zgadza się z manifestem.", 502, "bad_checksum")
            existing = db.scalar(select(Iso).where(Iso.sha256 == sha256))
            if existing:
                raise conflict(f"Taki sam obraz już istnieje: „{existing.name}”.")
            if not is_iso9660(self.partial):
                raise AppError("Plik nie jest obrazem ISO 9660.", field="file")
            detected = inspect_iso(self.partial)
            detected.update({k: v for k, v in metadata.items() if v})
            record = Iso(name=name, storage_key=self.key, size=self.size, sha256=sha256, **detected)
            self.partial.replace(iso_path(self.key))
            db.add(record)
            db.flush()
            return record
        finally:
            self.partial.unlink(missing_ok=True)


async def save_stream(db: Session, chunks: AsyncIterator[bytes], name: str, expected_size: int) -> Iso:
    name = clean_name(name)
    ensure_space(expected_size)
    writer = Writer()
    try:
        async for chunk in chunks:
            writer.write(chunk)
        return writer.commit(db, name)
    except BaseException:  # includes client cancellation
        writer.abort()
        raise


def save_iterable(db: Session, chunks: Iterable[bytes], name: str, expected_sha256: str, **metadata) -> Iso:
    writer = Writer()
    try:
        for chunk in chunks:
            writer.write(chunk)
        return writer.commit(db, name, expected_sha256, **metadata)
    except BaseException:
        writer.abort()
        raise


def is_in_use(db: Session, iso_id: str) -> bool:
    jobs = db.scalars(select(Job).where(Job.kind == "deploy", Job.status.in_(ACTIVE_STATUSES)))
    return any(job.params.get("iso", {}).get("id") == iso_id for job in jobs)


def delete(db: Session, record: Iso) -> None:
    if is_in_use(db, record.id):
        raise conflict("Obraz jest używany przez zadanie i nie można go usunąć.")
    iso_path(record.storage_key).unlink(missing_ok=True)
    db.delete(record)
