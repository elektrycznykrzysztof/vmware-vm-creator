import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..audit import record
from ..config import get_settings
from ..db import get_db
from ..errors import AppError
from ..models import TrustedCertificate, User, VCenterConnection, now
from ..security import encrypt
from ..vcenter import tls
from ..vcenter.errors import TlsUntrusted, VCenterError
from ..vcenter.factory import get_vcenter
from .deps import admin, current_user

router = APIRouter()
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}|[0-9a-fA-F:]{2,45}")


class Connection(BaseModel):
    host: str = Field(max_length=253)
    port: int = Field(443, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=255)
    password: str = Field("", max_length=256)
    ca_pem: str = Field("", max_length=65536)


class Trust(BaseModel):
    sha256: str = Field(max_length=100)


def check_host(host: str) -> str:
    host = host.strip().lower()
    if not HOST.fullmatch(host):
        raise AppError("Podaj sam adres IP lub nazwę DNS (bez https:// i ścieżki).", field="host")
    return host


def configured(db: Session) -> VCenterConnection:
    config = db.get(VCenterConnection, 1)
    if not config:
        raise AppError("Najpierw zapisz dane połączenia.", 409, "vcenter_not_configured")
    return config


def trusted_for(db: Session, host: str, port: int) -> TrustedCertificate | None:
    return db.scalar(select(TrustedCertificate).where(
        TrustedCertificate.host == host, TrustedCertificate.port == port))


@router.get("/vcenter")
def read(db: Session = Depends(get_db), user: User = Depends(current_user)):
    config = db.get(VCenterConnection, 1)
    if get_settings().simulation:
        return {"configured": True, "status": "ok", "status_message": "Tryb symulacji", "host": "symulator",
                "port": 443, "username": "", "api_version": "symulacja", "checked_at": None}
    if not config:
        return {"configured": False, "status": "not_configured", "status_message": ""}
    trusted = trusted_for(db, config.host, config.port)
    public = {"configured": True, "status": config.status, "status_message": config.status_message,
              "api_version": config.api_version, "checked_at": config.checked_at, "host": config.host}
    if user.role == "admin":  # the password is never returned to anyone
        public.update(port=config.port, username=config.username, has_ca=bool(config.ca_pem),
                      trusted_sha256=trusted and tls.format_fingerprint(trusted.sha256),
                      trusted_by=trusted and trusted.approved_by)
    return public


@router.put("/vcenter")
def save(body: Connection, db: Session = Depends(get_db), actor: User = Depends(admin)):
    host = check_host(body.host)
    config = db.get(VCenterConnection, 1)
    moved = config is None or (config.host, config.port) != (host, body.port) or config.username != body.username
    if moved and not body.password:
        raise AppError("Po zmianie adresu lub loginu podaj hasło ponownie.", field="password")
    if body.ca_pem and "BEGIN CERTIFICATE" not in body.ca_pem:
        raise AppError("CA musi być w formacie PEM.", field="ca_pem")
    if config is None:
        config = VCenterConnection(id=1, host=host, port=body.port, username=body.username, password_enc="")
        db.add(config)
    config.host, config.port, config.username = host, body.port, body.username
    if body.password:
        config.password_enc = encrypt(body.password)
    if body.ca_pem or moved:
        config.ca_pem = body.ca_pem or None
    config.status, config.status_message = "untested", ""
    record(db, actor.username, "vcenter.save", host=host, port=body.port, username=body.username)
    return {}


@router.delete("/vcenter/ca")
def remove_ca(db: Session = Depends(get_db), actor: User = Depends(admin)):
    configured(db).ca_pem = None
    record(db, actor.username, "vcenter.ca_removed")
    return {}


@router.post("/vcenter/test")
def test(db: Session = Depends(get_db), actor: User = Depends(admin)):
    config = None if get_settings().simulation else configured(db)
    try:
        result = get_vcenter(db).test()
    except VCenterError as error:
        if config:
            config.status, config.status_message, config.checked_at = error.code, error.message, now()
            db.commit()
        raise
    missing = result["missing_privileges"]
    if config:
        config.status = "no_permission" if missing else "ok"
        config.status_message = ("Brakuje uprawnień: " + ", ".join(missing)) if missing else "Połączono"
        config.api_version, config.instance_uuid = result["api_version"], result["instance_uuid"]
        config.checked_at = now()
    record(db, actor.username, "vcenter.test", ok=not missing)
    return result


@router.get("/vcenter/certificate")
def certificate(db: Session = Depends(get_db), _: User = Depends(admin)):
    """Handshake only; no credentials are sent."""
    config = configured(db)
    details = tls.fetch_certificate(config.host, config.port)
    trusted = trusted_for(db, config.host, config.port)
    details["publicly_trusted"] = tls.is_publicly_trusted(config.host, config.port, config.ca_pem)
    details["pinned_sha256_display"] = trusted and tls.format_fingerprint(trusted.sha256)
    details["changed"] = bool(trusted and trusted.sha256 != details["sha256"])
    return details


@router.post("/vcenter/trust")
def trust(body: Trust, db: Session = Depends(get_db), actor: User = Depends(admin)):
    config = configured(db)
    details = tls.fetch_certificate(config.host, config.port)
    if tls.normalise_fingerprint(body.sha256) != details["sha256"]:
        raise TlsUntrusted("Certyfikat zmienił się od momentu wyświetlenia. Sprawdź go ponownie.")
    db.execute(delete(TrustedCertificate).where(
        TrustedCertificate.host == config.host, TrustedCertificate.port == config.port))
    db.add(TrustedCertificate(
        host=config.host, port=config.port, sha256=details["sha256"], subject=details["subject"],
        issuer=details["issuer"], not_before=details["not_before"], not_after=details["not_after"],
        approved_by=actor.username))
    config.status, config.status_message = "untested", ""
    record(db, actor.username, "vcenter.trust", host=config.host, fingerprint=details["sha256_display"])
    return {}


@router.delete("/vcenter/trust")
def untrust(db: Session = Depends(get_db), actor: User = Depends(admin)):
    config = configured(db)
    db.execute(delete(TrustedCertificate).where(
        TrustedCertificate.host == config.host, TrustedCertificate.port == config.port))
    record(db, actor.username, "vcenter.untrust", host=config.host)
    return {}


@router.get("/inventory")
def inventory(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return get_vcenter(db).inventory()
