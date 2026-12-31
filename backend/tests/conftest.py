import os
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

_temp = Path(tempfile.mkdtemp(prefix="vmc-test-"))
(_temp / "app_key").write_text(Fernet.generate_key().decode())
os.environ.update(APP_MODE="simulation", APP_KEY_FILE=str(_temp / "app_key"), DATA_DIR=str(_temp / "data"),
                  COOKIE_SECURE="false", MIN_FREE_BYTES="0")
os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_temp / 'test.db'}")

import pycdlib  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, get_engine, session_scope  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = "Test-haslo-123456"


@pytest.fixture(autouse=True)
def database():
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_scope() as db:
        for name, role in (("admin", "admin"), ("operator", "operator")):
            db.add(User(username=name, password_hash=hash_password(PASSWORD), role=role))
    yield


def login(username: str) -> TestClient:
    client = TestClient(create_app(), headers={"X-Requested-With": "vmcreator"})
    assert client.post("/api/auth/login", json={"username": username, "password": PASSWORD}).status_code == 200
    return client


@pytest.fixture
def admin():
    return login("admin")


@pytest.fixture
def operator():
    return login("operator")


def make_iso(path: Path, info: str, sources: str | None = None, extra: dict | None = None) -> Path:
    """A tiny ISO carrying the metadata the application reads."""
    import io

    iso = pycdlib.PyCdlib()
    iso.new(rock_ridge="1.09", interchange_level=3)
    files = {"/.disk/info": info.encode(), **(extra or {})}
    if sources:
        files["/casper/install-sources.yaml"] = sources.encode()
    made: set[str] = set()
    for index, (name, data) in enumerate(files.items()):
        parts = name.strip("/").split("/")
        parent, rr_parent = "", ""
        for depth, part in enumerate(parts[:-1]):
            rr_parent += "/" + part
            parent_dir = parent + f"/D{len(rr_parent)}{depth}"
            if rr_parent not in made:
                iso.add_directory(parent_dir, rr_name=part)
                made.add(rr_parent)
            parent = parent_dir
        iso.add_fp(io.BytesIO(data), len(data), f"{parent}/F{index}.;1", rr_name=parts[-1])
    iso.write(str(path))
    iso.close()
    return path


UBUNTU_INFO = 'Ubuntu-Server 24.04.1 LTS "Noble Numbat" - Release amd64 (20240827)'
UBUNTU_SOURCES = "- id: ubuntu-server-minimal\n  variant: server\n- id: ubuntu-server\n  variant: server\n  default: true\n"
DEBIAN_INFO = 'Debian GNU/Linux 12.8.0 "Bookworm" - Official amd64 NETINST 20241109'


def upload(client: TestClient, path: Path, name: str) -> dict:
    response = client.post("/api/isos", content=path.read_bytes(), headers={"X-File-Name": name})
    assert response.status_code == 201, response.text
    return response.json()
