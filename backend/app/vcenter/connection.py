"""SOAP session: pinned transport, login, automatic re-login and error classification."""
import functools

from pyVmomi import SoapStubAdapter, vim, vmodl

from .errors import BadCredentials, MissingPrivileges, VCenterError
from .tls import PinnedHTTPSConnection, TlsPolicy

API_VERSION = "vim.version.v7_0"  # understood by vSphere 7.0 and newer


class SoapConnection:
    def __init__(self, host: str, port: int, username: str, password: str, policy: TlsPolicy):
        self.host, self.port, self.policy = host, port, policy
        self._username, self._password = username, password
        self._content = None
        self.stub = None

    @property
    def content(self):
        if self._content is None:
            self.connect()
        return self._content

    def connect(self) -> None:
        stub = SoapStubAdapter(host=self.host, port=self.port, version=API_VERSION, path="/sdk",
                               httpConnectionTimeout=120)
        stub.scheme = PinnedHTTPSConnection
        stub.schemeArgs = {"policy": self.policy, "timeout": 120}
        content = vim.ServiceInstance("ServiceInstance", stub).RetrieveContent()
        content.sessionManager.Login(self._username, self._password)
        self.stub, self._content = stub, content

    def reset(self) -> None:
        self._content = None

    def managed(self, kind, moid: str):
        self.content  # ensure connected
        return kind(moid, self.stub)


def translated(method):
    """Map vSphere faults to domain errors; re-login once when the session expired."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            try:
                return method(self, *args, **kwargs)
            except vim.fault.NotAuthenticated:
                self.soap.reset()
                return method(self, *args, **kwargs)
        except vim.fault.InvalidLogin:
            raise BadCredentials() from None
        except vim.fault.NoPermission as fault:
            raise MissingPrivileges(f"Brak: {fault.privilegeId}.") from None
        except vmodl.MethodFault as fault:
            raise VCenterError(f"Błąd vCenter: {fault.msg}") from None
    return wrapper
