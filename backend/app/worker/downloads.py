"""Download job: resolve the newest release, verify the signed manifest, then publish the file."""
from sqlalchemy import select

from ..errors import AppError
from ..images import catalog, store
from ..models import Iso, Job


class Cancelled(AppError):
    def __init__(self):
        super().__init__("Pobieranie anulowano.", 409, "cancelled")


def run_download(db, job: Job, progress) -> None:
    import httpx

    with httpx.Client(timeout=120, follow_redirects=False) as client:
        release = catalog.resolve(job.params["product"], job.params["channel"], client)
        existing = db.scalar(select(Iso).where(Iso.sha256 == release["sha256"]))
        if existing:
            job.result = {"iso_id": existing.id, "message": f"Aktualny obraz {release['filename']} już jest."}
            return
        response = catalog.open_stream(client, release["url"])
        try:
            total = int(response.headers.get("content-length", 0))
            store.ensure_space(total)

            def chunks():
                received = 0
                for chunk in response.iter_bytes(4 * 1024 * 1024):
                    received += len(chunk)
                    if total:
                        progress(int(received * 100 / total))
                    yield chunk

            record = store.save_iterable(
                db, chunks(), release["filename"], release["sha256"], source=release["url"],
                checksum_status="ok", origin_status="signed", distribution=release["distribution"],
                variant=release["variant"], version=release["version"], codename=release["codename"],
                architecture="amd64")
        finally:
            response.close()
    job.result = {"iso_id": record.id, "message": f"Pobrano i zweryfikowano {release['filename']}."}
