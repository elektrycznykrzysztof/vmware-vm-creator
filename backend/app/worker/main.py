"""Worker process: a durable queue in PostgreSQL (SKIP LOCKED + renewable lease)."""
import logging
import threading
import time
from datetime import timedelta

from sqlalchemy import or_, select, update

from .. import jobs
from ..config import get_settings
from ..db import session_scope
from ..errors import AppError
from ..models import Job, KeyValue, now
from ..vcenter.factory import get_vcenter
from .downloads import Cancelled, run_download
from .pipeline import STAGES, Context, Wait

log = logging.getLogger("worker")
LEASE = timedelta(seconds=90)


def claim() -> str | None:
    with session_scope() as db:
        job = db.scalar(select(Job).where(
            Job.status.in_(("queued", "running")), Job.run_after <= now(),
            or_(Job.locked_until.is_(None), Job.locked_until < now()),
        ).order_by(Job.run_after).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        job.status, job.locked_until = "running", now() + LEASE
        return job.id


class Heartbeat(threading.Thread):
    """Keeps the lease alive during long uploads and publishes progress."""

    def __init__(self, job_id: str):
        super().__init__(daemon=True)
        self.job_id, self.done, self.percent, self.cancelled = job_id, threading.Event(), None, False

    def progress(self, percent: int) -> None:
        self.percent = percent
        if self.cancelled:
            raise Cancelled()

    def run(self) -> None:
        while not self.done.wait(2):
            values = {"locked_until": now() + LEASE}
            if self.percent is not None:
                values["progress"] = self.percent
            with session_scope() as db:
                db.execute(update(Job).where(Job.id == self.job_id).values(**values))
                self.cancelled = bool(db.scalar(select(Job.cancel_requested).where(Job.id == self.job_id)))


def execute(job_id: str) -> None:
    """Run stages of one job until it finishes, fails or asks to wait."""
    heartbeat = Heartbeat(job_id)
    heartbeat.start()
    try:
        with session_scope() as db:
            job = db.get(Job, job_id)
            try:
                run_stages(db, job, heartbeat)
            except Exception as error:  # every failure must end up visible on the job
                db.rollback()
                fail(db, db.get(Job, job_id), error)
    finally:
        heartbeat.done.set()
        heartbeat.join()
        with session_scope() as db:
            db.execute(update(Job).where(Job.id == job_id).values(locked_until=None))


def run_stages(db, job: Job, heartbeat: Heartbeat) -> None:
    vcenter = get_vcenter(db) if job.kind == "deploy" else None
    for step in job.steps:
        if step.status == "done":
            continue
        db.refresh(job, attribute_names=["cancel_requested"])  # may be set by the API meanwhile
        if job.cancel_requested:
            raise Cancelled()
        step.status, job.stage = "running", step.name
        step.started_at = step.started_at or now()
        job.progress = heartbeat.percent = None
        db.commit()
        if job.kind == "download":
            run_download(db, job, heartbeat.progress)
            outcome = None
        else:
            outcome = STAGES[step.name](Context(db, job, vcenter, step.started_at, heartbeat.progress))
        if isinstance(outcome, Wait):
            step.message = outcome.message
            job.run_after = now() + timedelta(seconds=outcome.seconds)
            db.commit()
            return
        step.status, step.message, step.finished_at = "done", "", now()
        job.progress = None
        db.commit()
    if job.kind == "download":
        job.status = "completed"
    else:
        job.status = "ready" if job.params["mode"] == "automatic" else "waiting_console"
    job.finished_at, job.error, job.hint = now(), "", ""


def fail(db, job: Job, error: Exception) -> None:
    if isinstance(error, AppError):
        message, hint = error.message, error.extra.get("hint", "")
    else:
        log.error("job %s stage %s failed: %s", job.id, job.stage, type(error).__name__)
        message = f"Nieoczekiwany błąd ({type(error).__name__})."
        hint = "Szczegóły typu błędu są w logu usługi worker."
    code = getattr(error, "code", "")
    job.status = {"needs_attention": "needs_attention", "cancelled": "cancelled"}.get(code, "failed")
    job.error, job.hint, job.finished_at = message, hint or "Usuń przyczynę i użyj „Ponów etap”.", now()
    for step in job.steps:
        if step.status == "running":
            step.status, step.message, step.finished_at = "failed", message, now()
    if job.kind == "deploy" and not job.state.get("create_requested"):
        jobs.release(db, job)  # nothing was created, so the name and address are free again


def run_schedule() -> None:
    with session_scope() as db:
        row = db.get(KeyValue, "schedule", with_for_update=True)
        if not row or not row.value.get("enabled"):
            return
        value = dict(row.value)
        if time.time() - value.get("last_run", 0) < value.get("interval_hours", 24) * 3600:
            return
        for product in value.get("products", []):
            jobs.create_download(db, product, value.get("channel", "lts"), "harmonogram")
        row.value = {**value, "last_run": time.time()}


def loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            job_id = claim()
            if job_id:
                execute(job_id)
                continue
        except Exception as error:
            log.error("queue error: %s", type(error).__name__)
        stop.wait(1)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()
    for _ in range(get_settings().worker_threads):
        threading.Thread(target=loop, args=(stop,), daemon=True).start()
    log.info("worker started")
    heartbeat_file = get_settings().data_dir / "worker.alive"
    while True:
        heartbeat_file.touch()
        try:
            run_schedule()
        except Exception as error:
            log.error("schedule error: %s", type(error).__name__)
        time.sleep(15)


if __name__ == "__main__":
    main()
