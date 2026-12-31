from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record
from ..db import get_db
from ..errors import conflict, not_found
from ..models import Profile, User
from ..schemas import ProfileInput
from .deps import current_user

router = APIRouter()


def view(p: Profile) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "data": p.data, "updated_at": p.updated_at}


def find(db: Session, profile_id: str) -> Profile:
    profile = db.get(Profile, profile_id)
    if not profile:
        raise not_found("Nie znaleziono profilu.")
    return profile


def ensure_unique(db: Session, name: str, own_id: str = "") -> None:
    if db.scalar(select(Profile).where(Profile.name == name, Profile.id != own_id)):
        raise conflict("Profil o tej nazwie już istnieje.", "name")


@router.get("/profiles")
def list_profiles(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [view(p) for p in db.scalars(select(Profile).order_by(Profile.name))]


@router.post("/profiles", status_code=201)
def create(body: ProfileInput, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    ensure_unique(db, body.name)
    profile = Profile(name=body.name, description=body.description, data=body.data.model_dump())
    db.add(profile)
    db.flush()
    record(db, actor.username, "profile.create", name=body.name)
    return view(profile)


@router.put("/profiles/{profile_id}")
def update(profile_id: str, body: ProfileInput, db: Session = Depends(get_db),
           actor: User = Depends(current_user)):
    profile = find(db, profile_id)
    ensure_unique(db, body.name, profile.id)
    profile.name, profile.description, profile.data = body.name, body.description, body.data.model_dump()
    db.flush()
    record(db, actor.username, "profile.update", name=body.name)
    return view(profile)


@router.post("/profiles/{profile_id}/copy", status_code=201)
def copy(profile_id: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    source = find(db, profile_id)
    name, number = f"{source.name[:85]} (kopia)", 2
    while db.scalar(select(Profile).where(Profile.name == name)):
        name, number = f"{source.name[:85]} (kopia {number})", number + 1
    profile = Profile(name=name, description=source.description, data=source.data)
    db.add(profile)
    db.flush()
    record(db, actor.username, "profile.copy", name=name)
    return view(profile)


@router.delete("/profiles/{profile_id}")
def delete(profile_id: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    profile = find(db, profile_id)
    db.delete(profile)
    record(db, actor.username, "profile.delete", name=profile.name)
    return {}
