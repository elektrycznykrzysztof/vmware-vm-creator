"""Create the adapter from stored configuration, applying one TLS policy everywhere."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import AppError
from ..models import TrustedCertificate, VCenterConnection
from ..security import decrypt
from .base import VCenter
from .real import RealVCenter
from .simulator import SimulatedVCenter
from .tls import TlsPolicy


def policy_for(db: Session, host: str, port: int, ca_pem: str | None) -> TlsPolicy:
    pinned = db.scalar(select(TrustedCertificate.sha256).where(
        TrustedCertificate.host == host, TrustedCertificate.port == port))
    return TlsPolicy(pinned_sha256=pinned, ca_pem=ca_pem)


def get_vcenter(db: Session) -> VCenter:
    if get_settings().simulation:
        return SimulatedVCenter()
    config = db.get(VCenterConnection, 1)
    if config is None:
        raise AppError("Nie skonfigurowano połączenia z vCenter.", 409, "vcenter_not_configured")
    return RealVCenter(config.host, config.port, config.username, decrypt(config.password_enc),
                       policy_for(db, config.host, config.port, config.ca_pem))
