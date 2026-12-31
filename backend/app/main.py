import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .api import auth, deployments, isos, profiles, vcenter
from .db import session_scope
from .errors import AppError

log = logging.getLogger("api")


def create_app() -> FastAPI:
    app = FastAPI(title="VM Creator", docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    for module in (auth, vcenter, isos, profiles, deployments):
        app.include_router(module.router, prefix="/api")

    @app.exception_handler(AppError)
    def app_error(_: Request, error: AppError):
        body = {"code": error.code, "message": error.message, **error.extra}
        if error.field:
            body["errors"] = [{"field": error.field, "message": error.message}]
        return JSONResponse(body, error.status)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, error: RequestValidationError):
        # Never echo the submitted input: it may contain passwords.
        errors = [{"field": ".".join(str(p) for p in item["loc"][1:]),
                   "message": item["msg"].removeprefix("Value error, ")} for item in error.errors()]
        return JSONResponse({"code": "validation", "message": "Nieprawidłowe dane.", "errors": errors}, 422)

    @app.exception_handler(Exception)
    def unexpected(_: Request, error: Exception):
        log.error("unhandled %s", type(error).__name__)
        return JSONResponse({"code": "internal", "message": "Wewnętrzny błąd serwera."}, 500)

    @app.get("/api/health")
    def health():
        with session_scope() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app


app = create_app()
