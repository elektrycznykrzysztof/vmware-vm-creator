"""Application settings. Secrets are read from files (Docker secrets), never from the database."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_mode: str = "vcenter"  # "vcenter" or "simulation"; never switched automatically
    database_url: str = ""
    database_host: str = "db"
    database_name: str = "vmcreator"
    database_user: str = "vmcreator"
    database_password_file: str = "/run/secrets/db_password"
    app_key_file: str = "/run/secrets/app_key"
    data_dir: Path = Path("/data")
    max_iso_bytes: int = 8 * 1024**3
    min_free_bytes: int = 5 * 1024**3
    session_hours: int = 12
    cookie_secure: bool = True
    install_timeout_minutes: int = 90
    verify_timeout_minutes: int = 15
    worker_threads: int = 3
    keyring_dir: Path = Path("/usr/share/keyrings")

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        password = Path(self.database_password_file).read_text().strip()
        from urllib.parse import quote
        return (f"postgresql+psycopg://{self.database_user}:{quote(password, safe='')}"
                f"@{self.database_host}:5432/{self.database_name}")

    @property
    def iso_dir(self) -> Path:
        return self.data_dir / "iso"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def simulation(self) -> bool:
        return self.app_mode == "simulation"


@lru_cache
def get_settings() -> Settings:
    return Settings()
