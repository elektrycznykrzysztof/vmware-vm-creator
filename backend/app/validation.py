"""Server-side validation of a deployment against the live inventory. Run on preview and before creation."""
import re
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import AppError
from .images.catalog import version_key
from .images.detect import install_modes, minimal_source
from .models import Iso, Reservation
from .network import check_domain, check_hostname, hostname_from_name, normalise_network
from .schemas import RESERVED_USERS, DeploymentRequest

GIB = 1024**3


def select_iso(db: Session, iso_id: str, rule: str) -> Iso | None:
    if iso_id:
        return db.get(Iso, iso_id)
    if not rule:
        return None
    distribution, variant = ("ubuntu", "server-live") if rule == "ubuntu-server" else ("debian", "netinst")
    images = [iso for iso in db.scalars(select(Iso).where(Iso.distribution == distribution,
                                                          Iso.variant == variant))
              if install_modes(distribution, variant, iso.version, iso.install_sources,
                               iso.origin_status != "unconfirmed")["automatic"]]
    pinned = [iso for iso in images if iso.pinned]
    return max(pinned or images, key=lambda iso: version_key(iso.version), default=None)


def reservation_keys(params: dict) -> dict[str, str]:
    """Unique claims; the database primary key makes parallel duplicates impossible."""
    keys = {"name": f"name:{params['placement']['folder_id']}:{params['name'].lower()}"}
    if params["network"]["mode"] == "static":
        keys["network.address"] = f"ip:{params['network_id']}:{params['network']['address']}"
    return keys


class Validator:
    def __init__(self):
        self.errors: list[dict] = []
        self.warnings: list[str] = []

    def error(self, field: str, message: str) -> None:
        self.errors.append({"field": field, "message": message})

    def capture(self, function, *args):
        try:
            return function(*args)
        except AppError as error:
            self.error(error.field or "form", error.message)
            return None


def validate(db: Session, vcenter, request: DeploymentRequest, *, require_password: bool) -> dict:
    check = Validator()
    inventory = vcenter.inventory()
    by_id = {kind: {item["id"]: item for item in inventory[kind]} for kind in
             ("datacenters", "clusters", "hosts", "resource_pools", "folders", "datastores", "networks")}

    name = request.name.strip()
    if not name or re.search(r'[\\/%\x00-\x1f]', name):
        check.error("name", "Podaj nazwę VM (bez znaków / \\ %).")
    hostname = check.capture(check_hostname, request.hostname or hostname_from_name(name))
    domain = check.capture(check_domain, request.domain)
    network = check.capture(normalise_network, request.network.model_dump())

    place, hardware = request.placement, request.hardware
    datacenter = by_id["datacenters"].get(place.datacenter_id)
    cluster = by_id["clusters"].get(place.cluster_id)
    pool = by_id["resource_pools"].get(place.resource_pool_id)
    folder = by_id["folders"].get(place.folder_id)
    port_group = by_id["networks"].get(request.network_id)
    if not datacenter:
        check.error("placement.datacenter_id", "Wybierz centrum danych.")
    if not cluster or cluster["datacenter_id"] != place.datacenter_id:
        check.error("placement.cluster_id", "Wybierz klaster lub host z tego centrum danych.")
        cluster = None
    if not pool or pool.get("cluster_id") != place.cluster_id:
        check.error("placement.resource_pool_id", "Wybierz pulę zasobów z tego klastra.")
    if not folder or folder["datacenter_id"] != place.datacenter_id:
        check.error("placement.folder_id", "Wybierz folder VM.")

    usable = [h for h in inventory["hosts"] if h["cluster_id"] == place.cluster_id
              and h["connected"] and not h["maintenance"]]
    if place.host_id:
        usable = [h for h in usable if h["id"] == place.host_id]
        if not usable:
            check.error("placement.host_id", "Wybrany host jest niedostępny lub nie należy do klastra.")
    elif cluster and not cluster["drs"]:
        check.error("placement.host_id", "Ten klaster nie ma DRS – wybierz host.")

    if not port_group or port_group["datacenter_id"] != place.datacenter_id:
        check.error("network_id", "Wybierz grupę portów.")
    elif cluster:
        usable = [h for h in usable if h["id"] in port_group["host_ids"]]
        if not usable:
            check.error("network_id", "Grupa portów nie jest dostępna na wybranym hoście/klastrze.")

    iso = select_iso(db, request.iso_id, request.iso_rule)
    if iso is None:
        check.error("iso_id", "Wybierz obraz ISO (w bibliotece nie ma zgodnego obrazu).")
    iso_size = iso.size if iso else 0

    needed: dict[str, int] = {}
    thin: dict[str, int] = {}
    for index, disk in enumerate(hardware.disks):
        field = f"hardware.disks.{index}"
        store = by_id["datastores"].get(disk.datastore_id)
        if not store or store["datacenter_id"] != place.datacenter_id:
            check.error(f"{field}.datastore_id", "Wybierz datastore.")
            continue
        if not store["accessible"]:
            check.error(f"{field}.datastore_id", f"Datastore {store['name']} jest niedostępny.")
        if disk.provisioning not in store["provisioning"]:
            check.error(f"{field}.provisioning",
                        f"Datastore {store['name']} ({store['type']}) obsługuje tu tylko: "
                        f"{', '.join(store['provisioning'])}.")
        usable = [h for h in usable if h["id"] in store["host_ids"]]
        if disk.provisioning == "thin":
            thin[store["id"]] = thin.get(store["id"], 0) + disk.size_gib * GIB
        else:
            needed[store["id"]] = needed.get(store["id"], 0) + disk.size_gib * GIB
        if index == 0:  # temporary installation media + swap file live next to the system disk
            needed[store["id"]] = needed.get(store["id"], 0) + iso_size + hardware.memory_mib * 1024**2
    for store_id in set(needed) | set(thin):
        store = by_id["datastores"][store_id]
        if needed.get(store_id, 0) > store["free"]:
            check.error("hardware.disks", f"Za mało miejsca na datastore {store['name']}.")
        elif needed.get(store_id, 0) + thin.get(store_id, 0) > store["free"]:
            check.warnings.append(f"Dyski Thin na {store['name']} mogą przekroczyć wolne miejsce (nadsubskrypcja).")
    if cluster and by_id["datastores"] and not usable and not check.errors:
        check.error("placement.host_id", "Żaden host nie ma jednocześnie dostępu do sieci, dysków i ISO.")

    if hardware.cpus % hardware.cores_per_socket:
        check.error("hardware.cores_per_socket", "Liczba vCPU musi być podzielna przez liczbę rdzeni na gniazdo.")
    if cluster and request.guest_id not in cluster["guest_ids"]:
        check.error("guest_id", "Ten typ systemu gościa nie jest obsługiwany przez wybrany klaster.")

    services = request.services
    modes = None
    install_source = None
    if iso:
        modes = install_modes(iso.distribution, iso.variant, iso.version, iso.install_sources,
                              iso.origin_status != "unconfirmed")
    mirror, proxy = request.mirror_url.strip(), request.proxy_url.strip()
    username = request.account.username.strip()
    if request.mode == "automatic":
        if modes and not modes["automatic"]:
            check.error("mode", modes["reason"])
        if iso and iso.distribution == "ubuntu":
            install_source = minimal_source(iso.install_sources)
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username) or username in RESERVED_USERS:
            check.error("account.username", "Login: małe litery, cyfry, _ lub -; nazwa nie może być systemowa.")
        if require_password and len(request.account.password) < 10:
            check.error("account.password", "Hasło musi mieć co najmniej 10 znaków.")
        if services.ssh and not services.ssh_password_auth and not request.account.ssh_keys:
            check.error("account.ssh_keys", "Logowanie wyłącznie kluczem wymaga publicznego klucza SSH.")
        for field, value, schemes in (("mirror_url", mirror, ("http", "https")), ("proxy_url", proxy, ("http",))):
            if value and (not re.fullmatch(r"[A-Za-z0-9:/._~-]+", value)
                          or urlsplit(value).scheme not in schemes or not urlsplit(value).hostname):
                check.error(field, f"Podaj adres {'/'.join(schemes)} bez loginu i hasła.")
        check.warnings.append("Instalacja wymaga dostępu VM do repozytorium pakietów (i DNS, jeśli użyto nazw)"
                              + (" przez wskazane repozytorium/proxy." if mirror or proxy else "."))
    else:
        check.warnings.append("Tryb ręczny: aplikacja uruchomi instalator; system, konto i usługi "
                              "skonfigurujesz w konsoli VM.")
        if iso and iso.variant == "mini":
            check.warnings.append("Ubuntu Mini ISO pobiera właściwy obraz z Internetu – VM wymaga DHCP "
                                  "i dostępu HTTP/HTTPS do serwerów Ubuntu.")

    params = {
        "name": name, "hostname": hostname, "domain": domain or "", "mode": request.mode,
        "guest_id": request.guest_id, "placement": place.model_dump(), "hardware": hardware.model_dump(),
        "network_id": request.network_id, "network": network, "mirror_url": mirror, "proxy_url": proxy,
        "username": username, "ssh_keys": request.account.ssh_keys, "services": services.model_dump(),
        "install_source": install_source,
        "iso": {"id": iso.id, "name": iso.name, "distribution": iso.distribution, "variant": iso.variant,
                "version": iso.version, "sha256": iso.sha256, "size": iso.size} if iso else {},
        "labels": {"datacenter": datacenter and datacenter["path"], "cluster": cluster and cluster["path"],
                   "folder": folder and folder["path"], "network": port_group and port_group["path"]},
    }
    if network and network["mode"] == "static":
        check.warnings.append("Konflikt adresu IP jest wykrywany tylko wśród wdrożeń tej aplikacji. "
                              "Sprawdź w IPAM, czy adres nie jest używany przez inne urządzenie.")
    if not check.errors:
        for field, key in reservation_keys(params).items():
            if db.get(Reservation, key):
                check.error(field, "Ta nazwa jest już zarezerwowana przez inne wdrożenie." if field == "name"
                            else "Ten adres IP jest już zarezerwowany przez inne wdrożenie.")
        if vcenter.vm_name_exists(place.folder_id, name):
            check.error("name", "W folderze docelowym istnieje już VM lub obiekt o tej nazwie.")
    return {"valid": not check.errors, "errors": check.errors, "warnings": check.warnings, "params": params}
