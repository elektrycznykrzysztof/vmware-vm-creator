from sqlalchemy.orm import Session

from .models import AuditLog

_SECRET_KEYS = ("password", "token", "secret", "hash", "cookie")


def redact(details: dict) -> dict:
    return {key: "***" if any(part in key.lower() for part in _SECRET_KEYS) else
            redact(value) if isinstance(value, dict) else value
            for key, value in details.items()}


def record(db: Session, actor: str, action: str, **details) -> None:
    db.add(AuditLog(actor=actor, action=action, details=redact(details)))
