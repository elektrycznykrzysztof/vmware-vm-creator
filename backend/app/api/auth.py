import time
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..audit import record
from ..config import get_settings
from ..db import get_db
from ..errors import AppError, conflict, not_found
from ..models import AuditLog, User, UserSession, now
from ..security import hash_password, new_token, token_hash, verify_password
from .deps import COOKIE, admin, current_user

router = APIRouter()
_failures: dict[str, list[float]] = {}
_DUMMY_HASH = hash_password("not-a-real-password")


class Login(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=200)


class NewUser(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9._@-]{3,64}$")
    password: str = Field(min_length=12, max_length=200)
    role: Literal["admin", "operator"] = "operator"


def public(user: User) -> dict:
    return {"id": user.id, "username": user.username, "role": user.role, "active": user.active}


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    key = f"{request.client.host if request.client else ''}:{body.username.lower()}"
    recent = [t for t in _failures.get(key, []) if time.time() - t < 300]
    if len(recent) >= 5:
        raise AppError("Zbyt wiele nieudanych prób. Spróbuj za kilka minut.", 429, "rate_limited")
    user = db.scalar(select(User).where(User.username == body.username, User.active))
    if not verify_password(user.password_hash if user else _DUMMY_HASH, body.password) or not user:
        _failures[key] = recent + [time.time()]
        record(db, body.username, "auth.failed")
        db.commit()
        raise AppError("Nieprawidłowy login lub hasło.", 401, "unauthenticated")
    _failures.pop(key, None)
    token = new_token()
    hours = get_settings().session_hours
    db.add(UserSession(token_hash=token_hash(token), user_id=user.id, expires_at=now() + timedelta(hours=hours)))
    db.execute(delete(UserSession).where(UserSession.expires_at < now()))
    record(db, user.username, "auth.login")
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=get_settings().cookie_secure,
                        max_age=hours * 3600, path="/api")
    return public(user)


@router.post("/auth/logout")
def logout(response: Response, db: Session = Depends(get_db), user: User = Depends(current_user),
           vmc_session: str | None = Cookie(None)):
    db.execute(delete(UserSession).where(UserSession.token_hash == token_hash(vmc_session or "")))
    response.delete_cookie(COOKIE, path="/api")
    return {}


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return {**public(user), "simulation": get_settings().simulation}


@router.get("/users")
def users(db: Session = Depends(get_db), _: User = Depends(admin)):
    return [public(u) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/users", status_code=201)
def create_user(body: NewUser, db: Session = Depends(get_db), actor: User = Depends(admin)):
    if db.scalar(select(User).where(User.username == body.username)):
        raise conflict("Taki użytkownik już istnieje.")
    user = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.flush()
    record(db, actor.username, "user.create", username=body.username, role=body.role)
    return public(user)


@router.post("/users/{user_id}/toggle")
def toggle_user(user_id: str, db: Session = Depends(get_db), actor: User = Depends(admin)):
    user = db.get(User, user_id)
    if not user:
        raise not_found()
    if user.id == actor.id:
        raise conflict("Nie możesz wyłączyć własnego konta.")
    user.active = not user.active
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    record(db, actor.username, "user.toggle", username=user.username, active=user.active)
    return public(user)


@router.get("/audit")
def audit_log(db: Session = Depends(get_db), _: User = Depends(admin)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.at.desc()).limit(200))
    return [{"at": r.at, "actor": r.actor, "action": r.action, "details": r.details} for r in rows]
