"""One TLS trust policy shared by the connection test, SOAP, REST, datastore transfers and the worker.

Pinned mode: chain validation is replaced (for that host:port only) by an exact SHA-256 match of the
server certificate, checked right after the handshake and before any application data is written.
Verification is never disabled globally.
"""
import hashlib
import hmac
import http.client
import socket
import ssl
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from .errors import TlsFingerprintChanged, TlsUntrusted, Unreachable


@dataclass(frozen=True)
class TlsPolicy:
    pinned_sha256: str | None = None
    ca_pem: str | None = None


def normalise_fingerprint(value: str) -> str:
    return value.replace(":", "").replace(" ", "").lower()


def format_fingerprint(value: str) -> str:
    return ":".join(value[i:i + 2] for i in range(0, len(value), 2)).upper()


def _verified_context(ca_pem: str | None) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if ca_pem:
        context.load_verify_locations(cadata=ca_pem)
    return context


def _pinning_context() -> ssl.SSLContext:
    """Only used by PinnedHTTPSConnection, which enforces the fingerprint itself."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port=None, *, policy: TlsPolicy, timeout: float = 30, **_ignored):
        self.policy = policy
        context = _pinning_context() if policy.pinned_sha256 else _verified_context(policy.ca_pem)
        super().__init__(host, port, timeout=timeout, context=context)

    def connect(self) -> None:
        try:
            super().connect()
        except ssl.SSLCertVerificationError as error:
            raise TlsUntrusted(f"Nie można zweryfikować certyfikatu vCenter ({error.verify_message}).") from None
        except ssl.SSLError as error:
            raise TlsUntrusted(f"Błąd TLS: {error.reason}.") from None
        except OSError as error:
            raise Unreachable(str(error)) from None
        if self.policy.pinned_sha256:
            actual = hashlib.sha256(self.sock.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(actual, normalise_fingerprint(self.policy.pinned_sha256)):
                self.close()
                raise TlsFingerprintChanged({"actual": format_fingerprint(actual)})


def fetch_certificate(host: str, port: int) -> dict:
    """TLS handshake only: no HTTP request and no credentials are sent."""
    try:
        with socket.create_connection((host, port), timeout=15) as raw:
            with _pinning_context().wrap_socket(raw, server_hostname=host) as tls:
                der = tls.getpeercert(binary_form=True)
    except OSError as error:
        raise Unreachable(str(error)) from None
    certificate = x509.load_der_x509_certificate(der)
    fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
    return {
        "host": host, "port": port, "sha256": fingerprint,
        "sha256_display": format_fingerprint(fingerprint),
        "subject": certificate.subject.rfc4514_string(),
        "issuer": certificate.issuer.rfc4514_string(),
        "not_before": certificate.not_valid_before_utc.isoformat(),
        "not_after": certificate.not_valid_after_utc.isoformat(),
    }


def is_publicly_trusted(host: str, port: int, ca_pem: str | None) -> bool:
    try:
        with socket.create_connection((host, port), timeout=15) as raw:
            with _verified_context(ca_pem).wrap_socket(raw, server_hostname=host):
                return True
    except ssl.SSLError:
        return False
    except OSError as error:
        raise Unreachable(str(error)) from None
