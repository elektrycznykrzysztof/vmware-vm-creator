"""The real pyVmomi/REST adapter against vcsim, with certificate pinning (compose.test.yaml)."""
import os
import time
from uuid import uuid4

import pytest

from app.vcenter import tls
from app.vcenter.errors import BadCredentials
from app.vcenter.real import RealVCenter

HOST = os.environ.get("VCSIM_HOST")
pytestmark = pytest.mark.skipif(not HOST, reason="requires vcsim (docker compose -f compose.test.yaml)")


def connect(password="pass") -> RealVCenter:
    for _ in range(30):
        try:
            fingerprint = tls.fetch_certificate(HOST, 8989)["sha256"]
            break
        except Exception:
            time.sleep(1)
    return RealVCenter(HOST, 8989, "user", password, tls.TlsPolicy(pinned_sha256=fingerprint))


def finish(vc, task):
    for _ in range(60):
        status = vc.task_status(task)
        if status["state"] not in ("queued", "running"):
            assert status["state"] == "success", status
            return status["result"]
        time.sleep(0.5)
    raise AssertionError("task timeout")


def test_wrong_password():
    with pytest.raises(BadCredentials):
        connect("").inventory()


def test_vm_lifecycle(tmp_path):
    vc = connect()
    data = vc.inventory()
    cluster = next(c for c in data["clusters"] if c["drs"] or c["host_ids"])
    datacenter = cluster["datacenter_id"]
    pool = next(p for p in data["resource_pools"] if p["cluster_id"] == cluster["id"])
    folder = next(f for f in data["folders"] if f["datacenter_id"] == datacenter and f["name"] == "vm")
    host = next(h for h in data["hosts"] if h["cluster_id"] == cluster["id"])
    store = next(s for s in data["datastores"] if s["id"] in host["datastore_ids"])
    network = next(n for n in data["networks"] if n["id"] in host["network_ids"])
    uuid = str(uuid4())
    name = f"adapter-{uuid[:8]}"
    spec = {"datacenter_id": datacenter, "cluster_id": cluster["id"], "resource_pool_id": pool["id"],
            "folder_id": folder["id"], "host_id": host["id"], "name": name, "uuid": uuid,
            "guest_id": "ubuntu64Guest", "network_id": network["id"], "cpus": 2, "cores_per_socket": 1,
            "memory_mib": 1024, "firmware": "efi", "controller": "pvscsi", "nic_type": "vmxnet3",
            "annotation": "test",
            "disks": [{"size_gib": 1, "datastore_id": store["id"], "provisioning": "thin"}]}
    vm_id = finish(vc, vc.create_vm(spec))
    assert vc.find_vm_by_uuid(uuid) == vm_id
    assert vc.vm_name_exists(folder["id"], name)
    vc.set_boot_disk_first(vm_id)

    image = tmp_path / "install.iso"
    image.write_bytes(b"x" * 100_000)
    seen = []
    vc.upload_file(datacenter, store["id"], "vmcreator-iso/test/install.iso", str(image), seen.append)
    assert seen[-1] == 100
    vc.attach_iso(vm_id, store["id"], "vmcreator-iso/test/install.iso")
    finish(vc, vc.power_on(vm_id))
    info = vc.vm_info(vm_id)
    assert info["power"] == "poweredOn" and info["mac"]
    vc.detach_iso(vm_id)
    disks = spec["disks"] + [{"size_gib": 1, "datastore_id": store["id"], "provisioning": "thin"}]
    task = vc.add_disks(vm_id, disks)
    finish(vc, task)
    assert vc.add_disks(vm_id, disks) is None  # repeating the step adds nothing
    vc.delete_datastore_path(datacenter, store["id"], "vmcreator-iso/test")
    assert vc.test()["api_version"]


def test_trust_flow_through_the_api(admin, monkeypatch):
    """Scenario F: no CA upload, one-time fingerprint approval, then a swapped certificate blocks everything."""
    from app.config import get_settings
    from app.db import session_scope
    from app.models import TrustedCertificate

    connect()  # wait until vcsim answers
    monkeypatch.setattr(get_settings(), "app_mode", "vcenter")
    body = {"host": HOST, "port": 8989, "username": "user", "password": "pass"}
    assert admin.put("/api/vcenter", json=body).status_code == 200
    assert admin.post("/api/vcenter/test").json()["code"] == "tls_untrusted"
    certificate = admin.get("/api/vcenter/certificate").json()
    assert not certificate["publicly_trusted"]
    assert admin.post("/api/vcenter/trust", json={"sha256": "00" * 32}).status_code == 502
    assert admin.post("/api/vcenter/trust", json={"sha256": certificate["sha256_display"]}).status_code == 200
    assert admin.post("/api/vcenter/test").status_code == 200
    assert admin.get("/api/inventory").json()["datacenters"]
    with session_scope() as db:
        db.query(TrustedCertificate).update({"sha256": "1" * 64})
    assert admin.post("/api/vcenter/test").json()["code"] == "tls_fingerprint_changed"
    assert admin.get("/api/inventory").json()["code"] == "tls_fingerprint_changed"
    assert admin.get("/api/vcenter").json()["status"] == "tls_fingerprint_changed"
