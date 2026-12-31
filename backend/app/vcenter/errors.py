"""Distinct failure classes so the UI can tell TLS, credentials, privileges and reachability apart."""
from ..errors import AppError


class VCenterError(AppError):
    def __init__(self, message: str, code: str = "vcenter_error", extra: dict | None = None):
        super().__init__(message, 502, code, extra=extra)


class TlsUntrusted(VCenterError):
    def __init__(self, message: str | None = None, extra: dict | None = None):
        super().__init__(message or "Certyfikat serwera vCenter nie jest zaufany. Zweryfikuj jego odcisk "
                         "SHA-256 i zatwierdź go w ustawieniach.", "tls_untrusted", extra)


class TlsFingerprintChanged(VCenterError):
    def __init__(self, extra: dict | None = None):
        super().__init__("Certyfikat vCenter różni się od zatwierdzonego. Połączenie przerwano przed "
                         "wysłaniem danych. Wymagane jest ponowne potwierdzenie przez administratora.",
                         "tls_fingerprint_changed", extra)


class BadCredentials(VCenterError):
    def __init__(self):
        super().__init__("vCenter odrzucił login lub hasło. Sprawdź dane oraz czy polityka konta "
                         "(np. MFA lub federacja tożsamości) pozwala na logowanie hasłem do API.",
                         "bad_credentials")


class MissingPrivileges(VCenterError):
    def __init__(self, detail: str = ""):
        super().__init__(f"Konto nie ma wymaganych uprawnień w vCenter. {detail}".strip(), "no_permission")


class Unreachable(VCenterError):
    def __init__(self, detail: str = ""):
        super().__init__(f"Serwer vCenter jest niedostępny. {detail}".strip(), "unreachable")
