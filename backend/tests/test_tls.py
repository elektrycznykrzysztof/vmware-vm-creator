"""A local TLS server records every byte it receives: nothing may arrive when trust fails."""
import datetime
import hashlib
import ipaddress
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.vcenter import tls
from app.vcenter.errors import TlsFingerprintChanged, TlsUntrusted
from app.vcenter.real import RealVCenter
from app.vcenter.rest import RestClient


def make_certificate(directory, name="vc"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
                   .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
                   .sign(key, hashes.SHA256()))
    pem = certificate.public_bytes(serialization.Encoding.PEM)
    (directory / f"{name}.pem").write_bytes(pem + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    der = certificate.public_bytes(serialization.Encoding.DER)
    return directory / f"{name}.pem", hashlib.sha256(der).hexdigest(), pem.decode()


class Server:
    def __init__(self, certificate):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate)
        self.context, self.received = context, b""
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                raw, _ = self.socket.accept()
            except OSError:
                return
            try:
                raw.settimeout(5)
                with self.context.wrap_socket(raw, server_side=True) as connection:
                    data = connection.recv(65536)
                    self.received += data
                    if data:
                        connection.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 7\r\n'
                                           b'Connection: close\r\n\r\n"token"')
            except OSError:
                pass


@pytest.fixture
def server(tmp_path):
    certificate, fingerprint, pem = make_certificate(tmp_path)
    instance = Server(certificate)
    instance.fingerprint, instance.pem = fingerprint, pem
    yield instance
    instance.socket.close()


def rest(server, policy):
    return RestClient("127.0.0.1", server.port, "administrator", "s3cret-password", policy)


def test_unknown_issuer_is_rejected_without_sending_credentials(server):
    with pytest.raises(TlsUntrusted):
        rest(server, tls.TlsPolicy()).login()
    assert server.received == b""


def test_pinned_certificate_is_accepted(server):
    client = rest(server, tls.TlsPolicy(pinned_sha256=server.fingerprint))
    client.login()
    assert client._token == "token" and b"Authorization: Basic" in server.received


def test_imported_ca_is_accepted(server):
    rest(server, tls.TlsPolicy(ca_pem=server.pem)).login()
    assert b"/api/session" in server.received


@pytest.mark.parametrize("transport", ["rest", "soap"])
def test_changed_certificate_blocks_rest_and_soap(server, transport):
    policy = tls.TlsPolicy(pinned_sha256="0" * 64)
    with pytest.raises(TlsFingerprintChanged):
        if transport == "rest":
            rest(server, policy).login()
        else:
            RealVCenter("127.0.0.1", server.port, "administrator", "s3cret-password", policy).inventory()
    assert server.received == b""


def test_certificate_can_be_read_without_credentials(server):
    details = tls.fetch_certificate("127.0.0.1", server.port)
    assert details["sha256"] == server.fingerprint and server.received == b""
    assert tls.is_publicly_trusted("127.0.0.1", server.port, None) is False
    assert tls.is_publicly_trusted("127.0.0.1", server.port, server.pem) is True


def test_expired_rest_session_is_renewed(monkeypatch):
    client = RestClient("vc", 443, "u", "p", tls.TlsPolicy())
    calls, answers = [], iter([(201, "t1"), (401, None), (201, "t2"), (200, {"user": "u"})])

    def send(method, path, headers):
        calls.append((method, path, headers.get("vmware-api-session-id")))
        return next(answers)

    monkeypatch.setattr(client, "_send", send)
    assert client.session_info() == {"user": "u"}
    assert calls[-1] == ("GET", "/api/session", "t2")
