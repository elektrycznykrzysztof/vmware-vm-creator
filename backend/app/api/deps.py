from fastapi import Cookie, Depends, Header, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import AppError
from ..models import User, UserSession, now
from ..security import token_hash

COOKIE = "vmc_session"


def current_user(request: Request, db: Session = Depends(get_db), vmc_session: str | None = Cookie(None),
                 x_requested_with: str | None = Header(None)) -> User:
    session = db.get(UserSession, token_hash(vmc_session)) if vmc_session else None
    if session is None or session.expires_at.replace(tzinfo=session.expires_at.tzinfo or now().tzinfo) < now() \
            or not session.user.active:
        raise AppError("Zaloguj się ponownie.", 401, "unauthenticated")
    # A custom header cannot be sent cross-origin without CORS, which the API does not allow.
    if request.method not in ("GET", "HEAD") and x_requested_with != "vmcreator":
        raise AppError("Odrzucono żądanie (brak nagłówka ochrony CSRF).", 403, "csrf")
    return session.user


def admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise AppError("Ta operacja wymaga uprawnień administratora.", 403, "forbidden")
    return user
