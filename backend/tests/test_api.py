import base64
import json

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import Job, Reservation, now
from app.seed import seed
from app.vcenter import simulator
from app.vcenter.simulator import SimulatedVCenter
from app.worker import main as worker
from app.worker.pipeline import evaluate

from .conftest import DEBIAN_INFO, PASSWORD, UBUNTU_INFO, UBUNTU_SOURCES, login, make_iso, upload

SECRET = "Haslo-konsoli-9876"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOm0 op@pc"


@pytest.fixture(autouse=True)
def instant(monkeypatch):
    monkeypatch.setattr(simulator, "INSTALL_SECONDS", 0)
    monkeypatch.setattr(simulator, "BOOT_SECONDS", 0)


def ubuntu(admin, tmp_path):
    iso = upload(admin, make_iso(tmp_path / "u.iso", UBUNTU_INFO, UBUNTU_SOURCES), "ubuntu.iso")
    assert not iso["modes"]["automatic"]  # origin unknown
    return admin.post(f"/api/isos/{iso['id']}/trust").json()


def request(iso_id, name="web-01", address="192.168.10.25/24", **changes):
    body = {
        "client_request_id": f"req-{name}", "name": name, "iso_id": iso_id, "guest_id": "ubuntu64Guest",
        "placement": {"datacenter_id": "datacenter-1", "cluster_id": "domain-c1",
                      "resource_pool_id": "resgroup-1", "folder_id": "group-v1"},
        "hardware": {"cpus": 2, "memory_mib": 4096, "disks": [{"size_gib": 40, "datastore_id": "datastore-1"}]},
        "network_id": "network-1",
        "network": {"mode": "static", "address": address, "gateway": "192.168.10.1", "dns": ["192.168.10.2"]},
        "account": {"username": "serwis", "password": SECRET, "ssh_keys": [KEY]},
        "services": {"ssh": True, "web": "nginx"}}
    body.update(changes)
    return body


def drain(limit=60):
    """Run the worker until nothing is left to do, ignoring the polling delays."""
    for _ in range(limit):
        with session_scope() as db:
            for job in db.scalars(select(Job).where(Job.status.in_(("queued", "running")))):
                job.run_after = now()
        job_id = worker.claim()
        if not job_id:
            return
        worker.execute(job_id)
    raise AssertionError("queue did not drain")


def test_full_deployment(admin, tmp_path):
    iso = ubuntu(admin, tmp_path)
    created = admin.post("/api/deployments", json=request(iso["id"]))
    assert created.status_code == 201, created.text
    drain()
    job = admin.get(f"/api/jobs/{created.json()['job_id']}").json()
    assert job["status"] == "ready", (job["stage"], job["error"], job["hint"])
    assert job["result"]["ipv4"] == ["192.168.10.25"]
    assert job["result"]["services"] == {"ssh": "ok", "nginx": "ok"}
    assert all(step["status"] == "done" for step in job["steps"]) and not job["has_media"]


def test_double_click_and_restart_do_not_duplicate(admin, tmp_path):
    iso = ubuntu(admin, tmp_path)
    first = admin.post("/api/deployments", json=request(iso["id"])).json()["job_id"]
    assert admin.post("/api/deployments", json=request(iso["id"])).json()["job_id"] == first
    # crash right after CreateVM: the identifier was never stored
    worker.execute(worker.claim())
    with session_scope() as db:
        job = db.get(Job, first)
        job.state = {k: v for k, v in job.state.items() if k not in ("vm_id", "create_task")}
        job.steps[1].status, job.locked_until, job.status = "running", None, "running"
    drain()
    assert admin.get(f"/api/jobs/{first}").json()["status"] == "ready"
    second = admin.post("/api/deployments",
                        json=request(iso["id"], "web-02", "192.168.10.26/24")).json()["job_id"]
    drain()
    assert admin.get(f"/api/jobs/{second}").json()["status"] == "ready"
    assert SimulatedVCenter()._update(lambda s: len(s["vms"])) == 2


def test_uncertain_power_on_stops_instead_of_reinstalling(admin, tmp_path):
    iso = ubuntu(admin, tmp_path)
    job_id = admin.post("/api/deployments", json=request(iso["id"])).json()["job_id"]
    with session_scope() as db:
        job = db.get(Job, job_id)
        job.state = {**job.state, "power_requested": True}
    drain()
    job = admin.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "needs_attention" and job["stage"] == "power_on_installer"
    assert admin.post(f"/api/jobs/{job_id}/retry", json={}).status_code == 409
    assert admin.post(f"/api/jobs/{job_id}/retry", json={"confirmed": True}).status_code == 200
    drain()
    assert admin.get(f"/api/jobs/{job_id}").json()["status"] == "ready"


def test_missing_guest_confirmation_is_not_success(admin, tmp_path, monkeypatch):
    iso = ubuntu(admin, tmp_path)
    original = SimulatedVCenter.vm_info

    def silent(self, vm_id):
        return {**original(self, vm_id), "guestinfo": {}}

    monkeypatch.setattr(SimulatedVCenter, "vm_info", silent)
    monkeypatch.setattr("app.worker.pipeline.Context.elapsed_minutes", lambda self: 1000 if
                        self.job.stage == "verify" else 0)
    job_id = admin.post("/api/deployments", json=request(iso["id"])).json()["job_id"]
    drain()
    job = admin.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "needs_attention" and "Nie potwierdzono" in job["error"]


def test_report_problems_are_specific():
    params = {"hostname": "a", "network": {"mode": "dhcp"}, "services": {"ssh": True, "postgresql": True}}
    report = {"hostname": "a", "ipv4": ["10.0.0.5"], "services": {"ssh": "ok", "postgresql": "fail"}}
    assert evaluate(params, report) == ["usługa postgresql nie działa"]


def test_validation_errors(admin, tmp_path):
    iso = ubuntu(admin, tmp_path)
    assert admin.post("/api/deployments", json=request(iso["id"])).status_code == 201
    response = admin.post("/api/deployments", json=request(iso["id"], "web-02"))
    assert response.status_code == 422 and response.json()["errors"][0]["field"] == "network.address"
    bad = request(iso["id"], "web-03", "192.168.10.40/24",
                  hardware={"cpus": 3, "cores_per_socket": 2, "memory_mib": 4096, "disks": [
                      {"size_gib": 4000, "datastore_id": "datastore-2", "provisioning": "thick_eager"}]})
    result = admin.post("/api/deployments/validate", json=bad).json()
    fields = {e["field"] for e in result["errors"]}
    assert {"hardware.cores_per_socket", "hardware.disks.0.provisioning", "hardware.disks"} <= fields
    keyless = request(iso["id"], "web-04", "192.168.10.41/24", account={"username": "serwis", "password": SECRET})
    result = admin.post("/api/deployments/validate", json=keyless).json()
    assert [e["field"] for e in result["errors"]] == ["account.ssh_keys"]


def test_secrets_do_not_leak(admin, tmp_path, caplog):
    iso = ubuntu(admin, tmp_path)
    job_id = admin.post("/api/deployments", json=request(iso["id"])).json()["job_id"]
    drain()
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job.secret_enc is None
        assert SECRET not in json.dumps([job.params, job.state, job.result])
    everything = admin.get(f"/api/jobs/{job_id}").text + admin.get("/api/audit").text + caplog.text
    assert SECRET not in everything and "$6$" not in everything
    invalid = admin.post("/api/deployments", json={**request(iso["id"]), "unknown": SECRET, "hardware": {}})
    assert SECRET not in invalid.text


def test_manual_mode_waits_for_console(admin, tmp_path):
    iso = upload(admin, make_iso(tmp_path / "m.iso", "Other Linux 1.0"), "inny.iso")
    assert not iso["modes"]["automatic"] and iso["modes"]["reason"]
    body = request(iso["id"], "inny-01", mode="manual", guest_id="otherGuest64", network={"mode": "dhcp"})
    job_id = admin.post("/api/deployments", json=body).json()["job_id"]
    drain()
    job = admin.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "waiting_console" and job["has_media"]
    assert admin.delete(f"/api/isos/{iso['id']}").status_code == 409
    assert admin.post(f"/api/jobs/{job_id}/cleanup").json()["status"] == "completed"
    assert admin.delete(f"/api/isos/{iso['id']}").status_code == 200


def test_debian_with_profile_and_extra_disk(admin, tmp_path):
    seed()
    iso = upload(admin, make_iso(tmp_path / "d.iso", DEBIAN_INFO), "debian.iso")
    admin.post(f"/api/isos/{iso['id']}/trust")
    profile = next(p for p in admin.get("/api/profiles").json() if p["name"] == "PostgreSQL")
    assert not {"name", "hostname", "address", "password", "account"} & set(profile["data"])
    hardware = profile["data"]["hardware"]
    for disk in hardware["disks"]:
        disk["datastore_id"] = "datastore-1"
    body = request("", "db-01", "192.168.10.30/24", iso_rule="debian-netinst", guest_id="debian12_64Guest",
                   hardware=hardware, services=profile["data"]["services"])
    job_id = admin.post("/api/deployments", json=body).json()["job_id"]
    drain()
    job = admin.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "ready", (job["stage"], job["error"], job["hint"])
    assert job["params"]["iso"]["version"] == "12.8.0"


def test_duplicate_and_non_iso_uploads(admin, tmp_path):
    path = make_iso(tmp_path / "u.iso", UBUNTU_INFO)
    upload(admin, path, "a.iso")
    assert admin.post("/api/isos", content=path.read_bytes(), headers={"X-File-Name": "b.iso"}).status_code == 409
    assert admin.post("/api/isos", content=b"x" * 40000, headers={"X-File-Name": "c.iso"}).status_code == 400
    assert admin.post("/api/isos", content=b"x", headers={"X-File-Name": "..%2F..%2Fevil.sh"}).status_code == 400


def test_roles_and_authentication(operator):
    assert operator.get("/api/profiles").status_code == 200
    assert operator.put("/api/vcenter", json={"host": "vc", "username": "u", "password": "p"}).status_code == 403
    assert operator.get("/api/users").status_code == 403
    assert operator.get("/api/audit").status_code == 403
    operator.headers.pop("X-Requested-With")
    assert operator.post("/api/profiles", json={}).status_code == 403
    operator.cookies.clear()
    assert operator.get("/api/jobs").status_code == 401


def test_login_is_rate_limited(admin):
    client = login("operator")
    codes = [client.post("/api/auth/login", json={"username": "nobody", "password": PASSWORD}).status_code
             for _ in range(7)]
    assert codes[0] == 401 and codes[-1] == 429


def test_stored_password_is_not_reused_for_another_host(admin):
    body = {"host": "vc1.lab", "username": "svc", "password": "pw-123456"}
    assert admin.put("/api/vcenter", json=body).status_code == 200
    assert admin.put("/api/vcenter", json={**body, "host": "evil.lab", "password": ""}).status_code == 400
    assert "pw-123456" not in admin.get("/api/vcenter").text
