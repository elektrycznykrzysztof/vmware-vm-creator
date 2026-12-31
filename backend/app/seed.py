"""Example profiles; the location is left empty and chosen on first use."""
from sqlalchemy import select

from .db import session_scope
from .models import KeyValue, Profile
from .schemas import ProfileData


def example(rule: str, guest: str, cpus: int, memory: int, disks: list[int], **services) -> dict:
    return ProfileData(
        iso_rule=rule, guest_id=guest, services=services,
        hardware={"cpus": cpus, "memory_mib": memory, "disks": [{"size_gib": size} for size in disks]},
    ).model_dump()


EXAMPLES = [
    ("Linux minimalny", "2 vCPU, 4 GiB RAM, 30 GiB Thin, DHCP, SSH.",
     example("ubuntu-server", "ubuntu64Guest", 2, 4096, [30], ssh=True)),
    ("Serwer WWW", "2 vCPU, 4 GiB RAM, 40 GiB Thin, SSH i Nginx.",
     example("ubuntu-server", "ubuntu64Guest", 2, 4096, [40], ssh=True, web="nginx")),
    ("PostgreSQL", "4 vCPU, 8 GiB RAM, 60 GiB system + pusty dysk 100 GiB, SSH i PostgreSQL. Baza pozostaje "
     "na dysku systemowym do czasu osobnej konfiguracji wolumenu danych.",
     example("debian-netinst", "debian12_64Guest", 4, 8192, [60, 100], ssh=True, postgresql=True)),
]


def seed() -> None:
    with session_scope() as db:
        if db.get(KeyValue, "seeded"):
            return
        for name, description, data in EXAMPLES:
            if not db.scalar(select(Profile).where(Profile.name == name)):
                db.add(Profile(name=name, description=description, data=data))
        db.add(KeyValue(key="seeded", value={}))


if __name__ == "__main__":
    seed()
