import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


def _id() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=new_id)


def _time(**kwargs) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), **kwargs)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id()
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))  # admin | operator
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _time(default=now)


class UserSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = _time()
    user: Mapped[User] = relationship()


class VCenterConnection(Base):
    """Single configured vCenter (row id = 1). The password is encrypted with the key outside the DB."""
    __tablename__ = "vcenter_connection"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=443)
    username: Mapped[str] = mapped_column(String(255))
    password_enc: Mapped[str] = mapped_column(Text)
    ca_pem: Mapped[str | None] = mapped_column(Text, nullable=True)
    instance_uuid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    api_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="untested")
    status_message: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[datetime | None] = _time(nullable=True)


class TrustedCertificate(Base):
    __tablename__ = "trusted_certificates"
    __table_args__ = (UniqueConstraint("host", "port"),)
    id: Mapped[str] = _id()
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(Text, default="")
    issuer: Mapped[str] = mapped_column(Text, default="")
    not_before: Mapped[str] = mapped_column(String(40), default="")
    not_after: Mapped[str] = mapped_column(String(40), default="")
    approved_by: Mapped[str] = mapped_column(String(64), default="")
    approved_at: Mapped[datetime] = _time(default=now)


class Iso(Base):
    __tablename__ = "isos"
    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(64), unique=True)
    distribution: Mapped[str] = mapped_column(String(32), default="unknown")  # ubuntu | debian | unknown
    variant: Mapped[str] = mapped_column(String(32), default="unknown")  # server-live | mini | netinst | unknown
    version: Mapped[str] = mapped_column(String(32), default="")
    codename: Mapped[str] = mapped_column(String(32), default="")
    architecture: Mapped[str] = mapped_column(String(16), default="")
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    source: Mapped[str] = mapped_column(Text, default="upload")
    checksum_status: Mapped[str] = mapped_column(String(16), default="unchecked")  # ok | unchecked
    origin_status: Mapped[str] = mapped_column(String(16), default="unconfirmed")  # signed | admin | unconfirmed
    install_sources: Mapped[list] = mapped_column(JSON, default=list)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _time(default=now)


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = _time(default=now)
    updated_at: Mapped[datetime] = _time(default=now, onupdate=now)


class Job(Base):
    """Durable queue entry. `kind` is deploy | download."""
    __tablename__ = "jobs"
    id: Mapped[str] = _id()
    kind: Mapped[str] = mapped_column(String(16))
    client_request_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(32), default="")
    params: Mapped[dict] = mapped_column(JSON)  # immutable, contains no secrets
    state: Mapped[dict] = mapped_column(JSON, default=dict)  # vCenter identifiers, flags
    secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    hint: Mapped[str] = mapped_column(Text, default="")
    progress: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    run_after: Mapped[datetime] = _time(default=now)
    locked_until: Mapped[datetime | None] = _time(nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = _time(default=now)
    finished_at: Mapped[datetime | None] = _time(nullable=True)
    steps: Mapped[list["JobStep"]] = relationship(order_by="JobStep.position", cascade="all, delete-orphan")


class JobStep(Base):
    __tablename__ = "job_steps"
    __table_args__ = (UniqueConstraint("job_id", "name"),)
    id: Mapped[str] = _id()
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(32))
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = _time(nullable=True)
    finished_at: Mapped[datetime | None] = _time(nullable=True)


class Reservation(Base):
    """Unique claim on an IP address or a VM name; prevents parallel duplicates."""
    __tablename__ = "reservations"
    key: Mapped[str] = mapped_column(String(512), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)


class KeyValue(Base):
    __tablename__ = "key_values"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = _id()
    at: Mapped[datetime] = _time(default=now, index=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
