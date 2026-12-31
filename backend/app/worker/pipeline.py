"""Deployment stages. Each one is idempotent: it inspects the real vCenter state before acting.

A stage returns None when complete, or `Wait` to be called again later (no thread is blocked while
the installer runs, and a restarted worker simply continues from the stored state).
"""
import base64
import json
import shutil
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path

from ..config import get_settings
from ..errors import AppError
from ..images.store import iso_path
from ..installers import media
from ..installers.common import service_list
from ..models import Job, now
from ..security import decrypt
from ..validation import validate
from ..schemas import DeploymentRequest

AUTOMATIC_STAGES = ["validate", "create_vm", "prepare_media", "upload_media", "attach_media",
                    "power_on_installer", "wait_install", "detach_media", "add_disks", "boot_system", "verify"]
MANUAL_STAGES = ["validate", "create_vm", "prepare_media", "upload_media", "attach_media", "power_on_installer"]
CONFIRM_BEFORE_RETRY = {"create_vm", "power_on_installer"}


@dataclass
class Wait:
    seconds: int
    message: str = ""


class NeedsAttention(AppError):
    def __init__(self, message: str, hint: str):
        super().__init__(message, 409, "needs_attention", extra={"hint": hint})


def stages_for(params: dict) -> list[str]:
    return AUTOMATIC_STAGES if params["mode"] == "automatic" else MANUAL_STAGES


class Context:
    def __init__(self, db, job: Job, vcenter, started_at, progress):
        self.db, self.job, self.vc, self.progress = db, job, vcenter, progress
        self.params = job.params
        self.started_at = started_at

    @property
    def state(self) -> dict:
        return self.job.state

    def save(self, **values) -> None:
        """Commit immediately so that a crash never loses an identifier or an intent flag."""
        self.job.state = {**self.job.state, **values}
        self.db.commit()

    def elapsed_minutes(self) -> float:
        started = self.started_at
        if started.tzinfo is None:  # SQLite drops the timezone
            started = started.replace(tzinfo=timezone.utc)
        return (now() - started).total_seconds() / 60

    def vm(self) -> dict:
        info = self.vc.vm_info(self.state["vm_id"])
        if info is None:
            raise NeedsAttention("Maszyna wirtualna nie istnieje już w vCenter.",
                                 "Sprawdź historię zdarzeń w vCenter. Aplikacja nie utworzy jej ponownie sama.")
        return info

    def task(self, key: str) -> Wait | None:
        """Follow a stored vCenter task. A failed task is forgotten so the stage can be retried."""
        status = self.vc.task_status(self.state[key])
        if status["state"] in ("queued", "running"):
            self.job.progress = status["progress"]
            return Wait(3, "Trwa operacja w vCenter")
        if status["state"] == "error":
            message = status["error"]
            self.save(**{key: None, key.replace("_task", "_requested"): False})
            raise AppError(f"Operacja vCenter nie powiodła się: {message}")
        return None


def work_dir(job_id: str) -> Path:
    return get_settings().work_dir / job_id


def media_path(job_id: str) -> str:
    return f"vmcreator-iso/{job_id}/install.iso"


def stage_validate(ctx: Context):
    if ctx.state.get("create_requested"):
        return None  # the VM may already exist; do not reject our own name
    p = ctx.params
    request = DeploymentRequest(
        name=p["name"], hostname=p["hostname"], domain=p["domain"], iso_id=p["iso"]["id"], mode=p["mode"],
        guest_id=p["guest_id"], placement=p["placement"], hardware=p["hardware"], network_id=p["network_id"],
        network={k: v for k, v in p["network"].items() if k in ("mode", "address", "gateway", "dns")}
        | ({"mask": str(p["network"]["prefix"])} if p["network"]["mode"] == "static" else {}),
        mirror_url=p["mirror_url"], proxy_url=p["proxy_url"],
        account={"username": p["username"], "ssh_keys": p["ssh_keys"]}, services=p["services"])
    result = validate(ctx.db, ctx.vc, request, require_password=False)
    # Our own reservations are expected to exist at this point.
    errors = [e for e in result["errors"] if "zarezerwowan" not in e["message"]]
    if errors:
        raise AppError("; ".join(e["message"] for e in errors))


def stage_create_vm(ctx: Context):
    if ctx.state.get("vm_id"):
        return None
    vm_id = ctx.vc.find_vm_by_uuid(ctx.job.id)
    if ctx.state.get("create_task") and not vm_id:
        status = ctx.vc.task_status(ctx.state["create_task"])
        if status["state"] != "gone":
            waiting = ctx.task("create_task")
            if waiting:
                return waiting
            vm_id = status["result"]
    if not vm_id:
        if ctx.state.get("create_requested"):
            raise NeedsAttention("Nie wiadomo, czy vCenter utworzył maszynę.",
                                 "Sprawdź zadania w vCenter. Ponów dopiero, gdy żadne nie jest w toku.")
        if ctx.vc.vm_name_exists(ctx.params["placement"]["folder_id"], ctx.params["name"]):
            raise AppError("W folderze istnieje już obiekt o tej nazwie.")
        ctx.save(create_requested=True)
        hardware = ctx.params["hardware"]
        spec = {**ctx.params["placement"], **{k: v for k, v in hardware.items()},
                "name": ctx.params["name"], "uuid": ctx.job.id, "guest_id": ctx.params["guest_id"],
                "network_id": ctx.params["network_id"], "automatic": ctx.params["mode"] == "automatic",
                "annotation": f"Utworzona przez VM Creator. Wdrożenie: {ctx.job.id}",
                "guest": {"hostname": ctx.params["hostname"], "network": ctx.params["network"],
                          "services": service_list(ctx.params["services"]), "nonce": ctx.state["nonce"]}}
        ctx.save(create_task=ctx.vc.create_vm(spec))
        return Wait(1, "Tworzenie maszyny")
    info = ctx.vc.vm_info(vm_id)
    ctx.save(vm_id=vm_id, mac=info["mac"], vm_url=ctx.vc.vm_url(vm_id))
    ctx.vc.set_boot_disk_first(vm_id)  # an empty disk falls through to CD; an installed one never reinstalls
    return None


def stage_prepare_media(ctx: Context):
    original = iso_path(ctx.state["iso_key"])
    if not original.exists():
        raise AppError("Plik ISO zniknął z biblioteki.")
    if ctx.params["mode"] == "manual":
        return None
    secret = json.loads(decrypt(ctx.job.secret_enc))
    directory = work_dir(ctx.job.id)
    if get_settings().simulation:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "install.iso").write_bytes(b"simulation")
        return None
    media.build(original, directory, {**ctx.params, "nonce": ctx.state["nonce"]},
                secret["password_hash"], ctx.state["mac"])


def stage_upload_media(ctx: Context):
    local = (iso_path(ctx.state["iso_key"]) if ctx.params["mode"] == "manual"
             else work_dir(ctx.job.id) / "install.iso")
    if not local.exists():
        stage_prepare_media(ctx)
    place = ctx.params["placement"]
    datastore = ctx.params["hardware"]["disks"][0]["datastore_id"]
    ctx.save(media_datastore=datastore, media_path=media_path(ctx.job.id))
    ctx.vc.upload_file(place["datacenter_id"], datastore, media_path(ctx.job.id), str(local), ctx.progress)
    ctx.job.secret_enc = None  # the password hash is no longer needed by the application
    shutil.rmtree(work_dir(ctx.job.id), ignore_errors=True)


def stage_attach_media(ctx: Context):
    ctx.vc.attach_iso(ctx.state["vm_id"], ctx.state["media_datastore"], ctx.state["media_path"])


def stage_power_on_installer(ctx: Context):
    info = ctx.vm()
    if info["power"] != "poweredOn":
        status = ctx.state.get("power_task") and ctx.vc.task_status(ctx.state["power_task"])["state"]
        if status != "success":  # a successful task proves the start even if the installer already finished
            if ctx.state.get("power_task"):
                waiting = ctx.task("power_task")
                if waiting:
                    return waiting
            if ctx.state.get("power_requested"):
                raise NeedsAttention("Nie wiadomo, czy instalator został już uruchomiony.",
                                     "Sprawdź w vCenter zdarzenia i konsolę VM przed ponowieniem.")
            ctx.save(power_requested=True)
            ctx.save(power_task=ctx.vc.power_on(ctx.state["vm_id"]))
            return Wait(2, "Uruchamianie instalatora")
    ctx.save(installer_started=True)


def stage_wait_install(ctx: Context):
    if ctx.vm()["power"] == "poweredOff":
        return None
    if ctx.elapsed_minutes() > get_settings().install_timeout_minutes:
        raise NeedsAttention("Nie potwierdzono zakończenia instalacji (instalator nie wyłączył maszyny).",
                             "Sprawdź konsolę VM: najczęściej brak dostępu do repozytorium, DNS lub bramy.")
    return Wait(10, "Trwa instalacja systemu")


def stage_detach_media(ctx: Context):
    ctx.vc.detach_iso(ctx.state["vm_id"])
    remove_media(ctx)


def remove_media(ctx: Context) -> None:
    """Delete only this job's temporary files."""
    shutil.rmtree(work_dir(ctx.job.id), ignore_errors=True)
    if ctx.state.get("media_path"):
        ctx.vc.delete_datastore_path(ctx.params["placement"]["datacenter_id"], ctx.state["media_datastore"],
                                     f"vmcreator-iso/{ctx.job.id}")
        ctx.save(media_path=None)


def stage_add_disks(ctx: Context):
    disks = ctx.params["hardware"]["disks"]
    if len(disks) == 1:
        return None
    if ctx.state.get("disks_task"):
        waiting = ctx.task("disks_task")
        if waiting:
            return waiting
        ctx.save(disks_task=None)
        return None
    task = ctx.vc.add_disks(ctx.state["vm_id"], disks)  # skips disks that already exist
    if task:
        ctx.save(disks_task=task)
        return Wait(2, "Dołączanie dodatkowych dysków")


def stage_boot_system(ctx: Context):
    if ctx.vm()["power"] == "poweredOn":
        return None
    ctx.vc.power_on(ctx.state["vm_id"])
    return Wait(5, "Uruchamianie zainstalowanego systemu")


def parse_report(info: dict, nonce: str) -> dict | None:
    raw = info["guestinfo"].get("guestinfo.vmcreator.result")
    if not raw:
        return None
    try:
        report = json.loads(base64.b64decode(raw, validate=True))
        return report if report.get("nonce") == nonce else None
    except (ValueError, AttributeError):
        return None


def evaluate(params: dict, report: dict) -> list[str]:
    problems = []
    if report.get("hostname") != params["hostname"]:
        problems.append(f"hostname to „{report.get('hostname')}” zamiast „{params['hostname']}”")
    network = params["network"]
    if not report.get("ipv4"):
        problems.append("karta sieciowa nie ma adresu IPv4")
    elif network["mode"] == "static":
        if network["address"] not in report["ipv4"]:
            problems.append("adres IP różni się od zadanego")
        if report.get("gateway") != network["gateway"]:
            problems.append("brama domyślna różni się od zadanej")
        if not set(network["dns"]) <= set(report.get("dns", [])):
            problems.append("serwery DNS różnią się od zadanych")
    for name in service_list(params["services"]):
        if report.get("services", {}).get(name) != "ok":
            problems.append(f"usługa {name} nie działa")
    return problems


def stage_verify(ctx: Context):
    info = ctx.vm()
    report = parse_report(info, ctx.state["nonce"])
    if report is None:
        if ctx.elapsed_minutes() > get_settings().verify_timeout_minutes:
            raise NeedsAttention("Nie potwierdzono: zainstalowany system nie przesłał wyniku weryfikacji.",
                                 "Sprawdź w konsoli: systemctl status vmc-verify open-vm-tools.")
        return Wait(5, "Oczekiwanie na potwierdzenie z systemu gościa")
    ctx.job.result = {**report, "nonce": None, "tools_nics": info["nics"]}
    problems = evaluate(ctx.params, report)
    if problems:
        raise AppError("Weryfikacja wykryła problemy: " + ", ".join(problems) + ".",
                       extra={"hint": "Maszyna pozostaje włączona do diagnostyki (journalctl -u <usługa>)."})


STAGES = {name.removeprefix("stage_"): function for name, function in list(globals().items())
          if name.startswith("stage_")}
