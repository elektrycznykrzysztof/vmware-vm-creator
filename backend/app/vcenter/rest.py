"""Minimal vSphere Automation API client: session token, re-login on expiry, same TLS policy."""
import base64
import json

from .errors import BadCredentials, MissingPrivileges, VCenterError
from .tls import PinnedHTTPSConnection, TlsPolicy


class RestClient:
    def __init__(self, host: str, port: int, username: str, password: str, policy: TlsPolicy):
        self.host, self.port, self.policy = host, port, policy
        self._basic = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._token: str | None = None
        self.legacy = False  # vCenter older than 7.0 U2 uses /rest

    def _send(self, method: str, path: str, headers: dict) -> tuple[int, object]:
        connection = PinnedHTTPSConnection(self.host, self.port, policy=self.policy)
        try:
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            try:
                body = json.loads(raw) if raw else None
            except ValueError:
                body = None
            return response.status, body
        finally:
            connection.close()

    def login(self) -> None:
        headers = {"Authorization": f"Basic {self._basic}"}
        status, body = self._send("POST", "/api/session", headers)
        if status == 404:
            self.legacy = True
            status, body = self._send("POST", "/rest/com/vmware/cis/session", headers)
        if status == 401:
            raise BadCredentials()
        if status == 403:
            raise MissingPrivileges()
        if status not in (200, 201):
            raise VCenterError(f"Logowanie do REST API nie powiodło się (HTTP {status}).")
        self._token = body["value"] if isinstance(body, dict) else body

    def session_info(self) -> object:
        """A token-authenticated request; an expired session is renewed once."""
        if self._token is None:
            self.login()
        for attempt in (1, 2):
            headers = {"vmware-api-session-id": self._token}
            if self.legacy:
                status, body = self._send("POST", "/rest/com/vmware/cis/session?~action=get", headers)
            else:
                status, body = self._send("GET", "/api/session", headers)
            if status == 401 and attempt == 1:
                self.login()  # session expired
                continue
            if status == 403:
                raise MissingPrivileges()
            if status != 200:
                raise VCenterError(f"REST API zwróciło HTTP {status}.")
            return body["value"] if self.legacy and isinstance(body, dict) else body

    def close(self) -> None:
        if self._token:
            path = "/rest/com/vmware/cis/session" if self.legacy else "/api/session"
            self._send("DELETE", path, {"vmware-api-session-id": self._token})
            self._token = None
