"""Creating, retrying and releasing durable jobs."""
import json
import secrets

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .audit import record
from .errors import AppError, conflict
from .installers.common import crypt_password
from .models import Iso, Job, JobStep, Reservation, new_id
from .security import encrypt
from .validation import reservation_keys
from .worker.pipeline import CONFIRM_BEFORE_RETRY, stages_for


def create_deployment(db: Session, request, checked: dict, actor: str) -> Job:
    """`checked` is the successful result of server-side validation."""
    params = checked["params"]
    job_id = new_id()
    iso = db.get(Iso, params["iso"]["id"])
    job = Job(id=job_id, kind="deploy", client_request_id=request.client_request_id or None,
              title=params["name"], params=params, created_by=actor,
              state={"nonce": secrets.token_hex(16), "iso_key": iso.storage_key})
    if params["mode"] == "automatic":
        job.secret_enc = encrypt(json.dumps({"password_hash": crypt_password(request.account.password)}))
    job.steps = [JobStep(name=name, position=index) for index, name in enumerate(stages_for(params))]
    db.add(job)
    try:
        db.flush()
        db.add_all(Reservation(key=key, job_id=job_id) for key in reservation_keys(params).values())
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("Nazwa lub adres IP zostały właśnie zarezerwowane, albo żądanie już wysłano.") from None
    record(db, actor, "deployment.create", job_id=job_id, name=params["name"])
    return job


def create_download(db: Session, product: str, channel: str, actor: str) -> Job:
    active = db.scalars(select(Job).where(Job.kind == "download", Job.status.in_(("queued", "running"))))
    for job in active:
        if job.params == {"product": product, "channel": channel}:
            return job
    job = Job(kind="download", title=f"Pobieranie: {product}", params={"product": product, "channel": channel},
              created_by=actor, state={}, steps=[JobStep(name="download", position=0)])
    db.add(job)
    db.flush()
    record(db, actor, "iso.download", product=product, channel=channel)
    return job


def retry(db: Session, job: Job, confirmed: bool, actor: str) -> None:
    if job.status not in ("failed", "needs_attention", "cancelled"):
        raise conflict("Tego zadania nie można teraz ponowić.")
    if job.stage in CONFIRM_BEFORE_RETRY and job.status == "needs_attention" and not confirmed:
        raise AppError("Potwierdź, że sprawdziłeś stan maszyny w vCenter.", 409, "confirmation_required")
    if confirmed:
        job.state = {**job.state, "create_requested": False, "create_task": None,
                     "power_requested": False, "power_task": None}
    for step in job.steps:
        if step.status != "done":
            step.status, step.message, step.started_at, step.finished_at = "pending", "", None, None
    job.status, job.error, job.hint, job.finished_at, job.cancel_requested = "queued", "", "", None, False
    record(db, actor, "job.retry", job_id=job.id, stage=job.stage)


def release(db: Session, job: Job) -> None:
    db.execute(delete(Reservation).where(Reservation.job_id == job.id))
