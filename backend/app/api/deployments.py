from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import jobs
from ..audit import record
from ..db import get_db
from ..errors import conflict, not_found
from ..models import Job, User
from ..schemas import DeploymentRequest
from ..validation import validate
from ..vcenter.factory import get_vcenter
from ..worker.pipeline import remove_media, Context
from .deps import current_user

router = APIRouter()


class Retry(BaseModel):
    confirmed: bool = False


def summary(job: Job) -> dict:
    return {"id": job.id, "kind": job.kind, "title": job.title, "status": job.status, "stage": job.stage,
            "progress": job.progress, "created_at": job.created_at, "finished_at": job.finished_at,
            "created_by": job.created_by, "error": job.error, "vm_id": job.state.get("vm_id"),
            "ip": (job.result or {}).get("ipv4", [])}


def detail(job: Job) -> dict:
    steps = [{"name": s.name, "status": s.status, "message": s.message, "started_at": s.started_at,
              "finished_at": s.finished_at} for s in job.steps]
    params = {k: v for k, v in job.params.items() if k != "ssh_keys"}
    return {**summary(job), "hint": job.hint, "params": params, "result": job.result, "steps": steps,
            "vm_url": job.state.get("vm_url"), "mac": job.state.get("mac"),
            "has_media": bool(job.state.get("media_path"))}


def find(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id, with_for_update=True)
    if not job:
        raise not_found("Nie znaleziono zadania.")
    return job


@router.post("/deployments/validate")
def check(body: DeploymentRequest, db: Session = Depends(get_db), _: User = Depends(current_user)):
    return validate(db, get_vcenter(db), body, require_password=True)


@router.post("/deployments", status_code=201)
def create(body: DeploymentRequest, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    if body.client_request_id:  # double click: return the job that already exists
        existing = db.scalar(select(Job).where(Job.client_request_id == body.client_request_id))
        if existing:
            return {"job_id": existing.id}
    checked = validate(db, get_vcenter(db), body, require_password=True)
    if not checked["valid"]:
        return JSONResponse({"code": "validation", "message": "Konfiguracja wymaga poprawek.", **checked}, 422)
    return {"job_id": jobs.create_deployment(db, body, checked, actor.username).id}


@router.get("/jobs")
def list_jobs(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [summary(j) for j in db.scalars(select(Job).order_by(Job.created_at.desc()).limit(200))]


@router.get("/jobs/{job_id}")
def read(job_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)):
    job = db.get(Job, job_id)
    if not job:
        raise not_found("Nie znaleziono zadania.")
    return detail(job)


@router.post("/jobs/{job_id}/retry")
def retry(job_id: str, body: Retry, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    job = find(db, job_id)
    if job.kind == "deploy" and not job.state.get("create_requested"):
        raise conflict("Nic nie zostało utworzone – uruchom nowe wdrożenie w kreatorze.")
    jobs.retry(db, job, body.confirmed, actor.username)
    return detail(job)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    job = find(db, job_id)
    if job.status not in ("queued", "running"):
        raise conflict("Zadanie nie jest aktywne.")
    job.cancel_requested = True
    record(db, actor.username, "job.cancel", job_id=job.id)
    return detail(job)


@router.post("/jobs/{job_id}/cleanup")
def cleanup(job_id: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    """Detach the ISO and delete this job's temporary media. The VM and its disks stay."""
    job = find(db, job_id)
    if job.kind != "deploy" or job.status in ("queued", "running"):
        raise conflict("Sprzątanie jest dostępne po zatrzymaniu zadania.")
    vcenter = get_vcenter(db)
    if job.state.get("vm_id") and vcenter.vm_info(job.state["vm_id"]):
        vcenter.detach_iso(job.state["vm_id"])
    remove_media(Context(db, job, vcenter, job.created_at, lambda _: None))
    job.secret_enc = None
    if job.status == "waiting_console":
        job.status = "completed"
    record(db, actor.username, "job.cleanup", job_id=job.id)
    return detail(job)


@router.post("/jobs/{job_id}/release")
def release(job_id: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    """Free the reserved name/IP once the VM no longer exists."""
    job = find(db, job_id)
    vcenter = get_vcenter(db)
    if job.status in ("queued", "running") or vcenter.find_vm_by_uuid(job.id):
        raise conflict("Adres i nazwę można zwolnić dopiero po usunięciu VM w vCenter.")
    jobs.release(db, job)
    record(db, actor.username, "job.release", job_id=job.id)
    return detail(job)
