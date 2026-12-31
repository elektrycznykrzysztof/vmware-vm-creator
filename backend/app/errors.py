class AppError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "bad_request",
                 field: str | None = None, extra: dict | None = None):
        super().__init__(message)
        self.message, self.status, self.code, self.field = message, status, code, field
        self.extra = extra or {}


def not_found(what: str = "Nie znaleziono zasobu.") -> AppError:
    return AppError(what, 404, "not_found")


def conflict(message: str, field: str | None = None) -> AppError:
    return AppError(message, 409, "conflict", field)
