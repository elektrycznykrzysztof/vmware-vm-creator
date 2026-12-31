"""Explicit simulation mode (APP_MODE=simulation). Never used as a fallback for a failed connection.

State lives in the application database so the API and worker processes see the same fake cluster.
"""
import base64
import json
import random
import time

from ..db import session_scope
from ..models import KeyValue
from .base import Progress

KEY = "simulator"
INSTALL_SECONDS = 8
BOOT_SECONDS = 4
GIB = 1024**3


def sample_inventory() -> dict:
    def item(ident, name, path, dc="datacenter-1", **extra):
        return {"id": ident, "name": name, "path": path, "datacenter_id": dc, **extra}

    hosts = ["host-1", "host-2"]
    return {
        "instance_uuid": "simulated-vcenter",
        "datacenters": [item("datacenter-1", "DC-Symulacja", "/DC-Symulacja")],
        "clusters": [item("domain-c1", "Klaster-A", "/DC-Symulacja/host/Klaster-A", drs=True, host_ids=hosts,
                          guest_ids=["ubuntu64Guest", "debian12_64Guest", "otherLinux64Guest", "otherGuest64"])],
        "hosts": [item(h, f"esxi0{i + 1}.lab", f"/DC-Symulacja/host/Klaster-A/esxi0{i + 1}.lab",
                       cluster_id="domain-c1", connected=True, maintenance=False, cpu_threads=32,
                       memory_bytes=256 * GIB, datastore_ids=["datastore-1", "datastore-2"],
                       network_ids=["network-1", "dvportgroup-2"]) for i, h in enumerate(hosts)],
        "resource_pools": [item("resgroup-1", "Resources", "/DC-Symulacja/host/Klaster-A/Resources",
                                cluster_id="domain-c1")],
        "folders": [item("group-v1", "vm", "/DC-Symulacja/vm"),
                    item("group-v2", "Serwery", "/DC-Symulacja/vm/Serwery")],
        "datastores": [
            item("datastore-1", "vmfs-ssd", "/DC-Symulacja/datastore/vmfs-ssd", type="VMFS", free=900 * GIB,
                 capacity=2000 * GIB, accessible=True, host_ids=hosts,
                 provisioning=["thin", "thick_lazy", "thick_eager"]),
            item("datastore-2", "nfs-archiwum", "/DC-Symulacja/datastore/nfs-archiwum", type="NFS",
                 free=120 * GIB, capacity=500 * GIB, accessible=True, host_ids=hosts, provisioning=["thin"])],
        "networks": [
            item("network-1", "VM Network", "/DC-Symulacja/network/VM Network", type="standard", host_ids=hosts),
            item("dvportgroup-2", "VLAN25-serwery", "/DC-Symulacja/network/VLAN25-serwery", type="dvs",
                 host_ids=hosts, dvs_uuid="sim", portgroup_key="dvportgroup-2")],
    }


class SimulatedVCenter:
    def _load(self, db) -> KeyValue:
        row = db.get(KeyValue, KEY, with_for_update=True)
        if row is None:
            row = KeyValue(key=KEY, value={"vms": {}, "files": []})
            db.add(row)
            db.flush()
        return row

    def _update(self, change):
        with session_scope() as db:
            row = self._load(db)
            state = json.loads(json.dumps(row.value))
            result = change(state)
            row.value = state
            return result

    def test(self) -> dict:
        return {"api_version": "8.0 (symulacja)", "product": "Symulator vCenter",
                "instance_uuid": "simulated-vcenter", "missing_privileges": []}

    def inventory(self) -> dict:
        return sample_inventory()

    def find_vm_by_uuid(self, instance_uuid: str) -> str | None:
        return self._update(lambda s: next((k for k, v in s["vms"].items() if v["uuid"] == instance_uuid), None))

    def vm_name_exists(self, folder_id: str, name: str) -> bool:
        return self._update(lambda s: any(
            v["spec"]["folder_id"] == folder_id and v["spec"]["name"].lower() == name.lower()
            for v in s["vms"].values()))

    def create_vm(self, spec: dict) -> str:
        def change(state):
            vm_id = f"vm-{1000 + len(state['vms'])}"
            mac = "00:50:56:%02x:%02x:%02x" % tuple(random.randrange(256) for _ in range(3))
            state["vms"][vm_id] = {"uuid": spec["uuid"], "spec": spec, "mac": mac, "power": "poweredOff",
                                   "iso": None, "disks": 1, "powered_at": 0, "installed": False}
            return f"task-create:{vm_id}"
        return self._update(change)

    def task_status(self, task_id: str) -> dict:
        return {"state": "success", "progress": 100, "error": "", "result": task_id.partition(":")[2] or None}

    def vm_info(self, vm_id: str) -> dict | None:
        def change(state):
            vm = state["vms"].get(vm_id)
            if vm is None:
                return None
            elapsed = time.time() - vm["powered_at"]
            if vm["power"] == "poweredOn" and vm["iso"] and not vm["installed"] and elapsed > INSTALL_SECONDS \
                    and vm["spec"].get("automatic"):
                vm["installed"], vm["power"] = True, "poweredOff"
            info = {"power": vm["power"], "mac": vm["mac"], "tools_running": False, "nics": [], "guestinfo": {}}
            if vm["power"] == "poweredOn" and vm["installed"] and elapsed > BOOT_SECONDS:
                report = self._report(vm)
                info["tools_running"] = True
                info["nics"] = [{"mac": vm["mac"], "ips": report["ipv4"]}]
                info["guestinfo"] = {"guestinfo.vmcreator.result":
                                     base64.b64encode(json.dumps(report).encode()).decode()}
            return info
        return self._update(change)

    @staticmethod
    def _report(vm: dict) -> dict:
        guest = vm["spec"]["guest"]
        static = guest["network"]["mode"] == "static"
        return {"nonce": guest["nonce"], "hostname": guest["hostname"], "mac": vm["mac"],
                "ipv4": [guest["network"]["address"] if static else "10.99.0.50"],
                "gateway": guest["network"].get("gateway") or "10.99.0.1",
                "dns": guest["network"].get("dns") or ["10.99.0.2"],
                "services": {name: "ok" for name in guest["services"]}}

    def upload_file(self, datacenter_id, datastore_id, path, local_path, progress: Progress) -> None:
        progress(100)
        self._update(lambda s: s["files"].append(path))

    def delete_datastore_path(self, datacenter_id, datastore_id, path) -> None:
        self._update(lambda s: s.__setitem__("files", [f for f in s["files"] if not f.startswith(path)]))

    def _set(self, vm_id: str, **values) -> None:
        self._update(lambda s: s["vms"][vm_id].update(values))

    def attach_iso(self, vm_id, datastore_id, path) -> None:
        self._set(vm_id, iso=path)

    def detach_iso(self, vm_id) -> None:
        self._set(vm_id, iso=None)

    def set_boot_disk_first(self, vm_id) -> None:
        pass

    def add_disks(self, vm_id, disks) -> str | None:
        self._set(vm_id, disks=1 + len(disks))
        return None

    def power_on(self, vm_id) -> str:
        self._set(vm_id, power="poweredOn", powered_at=time.time())
        return f"task-power:{vm_id}"

    def vm_url(self, vm_id: str) -> str:
        return f"https://vcenter.symulacja.invalid/ui/#{vm_id}"
