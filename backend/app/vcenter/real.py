"""Real vCenter adapter. Management is restricted to VMs carrying the application's deployment marker."""
import os
import time
from urllib.parse import quote, urlencode

from pyVmomi import vim, vmodl

from . import specs
from .base import REQUIRED_PRIVILEGES, Progress
from .connection import SoapConnection, translated
from .errors import VCenterError
from .inventory import read_inventory
from .rest import RestClient
from .tls import PinnedHTTPSConnection, TlsPolicy

CHUNK = 4 * 1024 * 1024


class RealVCenter:
    def __init__(self, host: str, port: int, username: str, password: str, policy: TlsPolicy):
        self.host, self.port, self.policy = host, port, policy
        self.soap = SoapConnection(host, port, username, password, policy)
        self.rest = RestClient(host, port, username, password, policy)

    @translated
    def test(self) -> dict:
        self.soap.connect()
        content = self.soap.content
        self.rest.session_info()
        self.rest.close()
        datacenters = [e for e in content.rootFolder.childEntity if isinstance(e, vim.Datacenter)]
        entities = datacenters or [content.rootFolder]
        session_id = content.sessionManager.currentSession.key
        checks = content.authorizationManager.HasPrivilegeOnEntities(entities, session_id, REQUIRED_PRIVILEGES)
        missing = sorted({p.privId for check in checks for p in check.privAvailability if not p.isGranted})
        return {"api_version": content.about.apiVersion, "product": content.about.fullName,
                "instance_uuid": content.about.instanceUuid, "missing_privileges": missing}

    @translated
    def inventory(self) -> dict:
        data = read_inventory(self.soap.content)
        data["instance_uuid"] = self.soap.content.about.instanceUuid
        return data

    def _vm(self, vm_id: str):
        return self.soap.managed(vim.VirtualMachine, vm_id)

    def _read(self, obj, kind, *paths: str) -> dict:
        """Read only the named properties instead of whole (large) data objects."""
        collector = vmodl.query.PropertyCollector
        spec = collector.FilterSpec(objectSet=[collector.ObjectSpec(obj=obj)],
                                    propSet=[collector.PropertySpec(type=kind, pathSet=list(paths))])
        result = self.soap.content.propertyCollector.RetrievePropertiesEx([spec], collector.RetrieveOptions())
        return {p.name: p.val for p in result.objects[0].propSet or []} if result else {}

    def _power_state(self, vm) -> str:
        return str(self._read(vm, vim.VirtualMachine, "runtime.powerState")["runtime.powerState"])

    def _managed_vm(self, vm_id: str):
        """Refuse to modify any VM that this application did not create."""
        vm = self._vm(vm_id)
        if not any(o.key == specs.DEPLOYMENT_KEY for o in vm.config.extraConfig):
            raise VCenterError("Ta maszyna nie została utworzona przez aplikację.")
        return vm

    @translated
    def find_vm_by_uuid(self, instance_uuid: str) -> str | None:
        vm = self.soap.content.searchIndex.FindByUuid(None, instance_uuid, True, True)
        return vm._moId if vm else None

    @translated
    def vm_name_exists(self, folder_id: str, name: str) -> bool:
        folder = self.soap.managed(vim.Folder, folder_id)
        return any(child.name.lower() == name.lower() for child in folder.childEntity)

    @translated
    def create_vm(self, spec: dict) -> str:
        data = self.inventory()
        network = next(n for n in data["networks"] if n["id"] == spec["network_id"])
        datastore = self.soap.managed(vim.Datastore, spec["disks"][0]["datastore_id"])
        config = specs.create_spec(spec, network, self.soap.managed(vim.Network, network["id"]),
                                   datastore, datastore.name)
        folder = self.soap.managed(vim.Folder, spec["folder_id"])
        pool = self.soap.managed(vim.ResourcePool, spec["resource_pool_id"])
        host = self.soap.managed(vim.HostSystem, spec["host_id"]) if spec.get("host_id") else None
        return folder.CreateVM_Task(config=config, pool=pool, host=host)._moId

    @translated
    def task_status(self, task_id: str) -> dict:
        try:
            info = self.soap.managed(vim.Task, task_id).info
        except Exception as error:  # vCenter forgets finished tasks after a while
            if "ManagedObjectNotFound" in type(error).__name__:
                return {"state": "gone", "progress": None, "error": "", "result": None}
            raise
        result = getattr(info.result, "_moId", None)
        return {"state": str(info.state), "progress": info.progress,
                "error": info.error.localizedMessage if info.error else "", "result": result}

    @translated
    def vm_info(self, vm_id: str) -> dict | None:
        vm = self._vm(vm_id)
        try:
            power, config, guest = self._power_state(vm), vm.config, vm.guest
        except Exception as error:
            if "ManagedObjectNotFound" in type(error).__name__:
                return None
            raise
        nics = [d for d in config.hardware.device if isinstance(d, vim.vm.device.VirtualEthernetCard)]
        return {
            "power": power,
            "mac": nics[0].macAddress if nics else None,
            "tools_running": str(guest.toolsRunningStatus) == "guestToolsRunning",
            "nics": [{"mac": n.macAddress, "ips": list(n.ipAddress or [])} for n in guest.net or []],
            "guestinfo": {o.key: o.value for o in config.extraConfig if o.key.startswith("guestinfo.vmcreator.")},
        }

    def _datacenter_path(self, datacenter_id: str) -> tuple[object, str]:
        datacenter = self.soap.managed(vim.Datacenter, datacenter_id)
        names, current = [], datacenter
        root = self.soap.content.rootFolder._moId
        while current is not None and current._moId != root:  # dcPath is relative to the root folder
            names.append(current.name)
            current = current.parent
        return datacenter, "/".join(reversed(names))

    @translated
    def upload_file(self, datacenter_id: str, datastore_id: str, path: str, local_path: str,
                    progress: Progress) -> None:
        """Upload through vCenter's /folder endpoint; the ESXi hosts are never contacted directly."""
        datacenter, dc_path = self._datacenter_path(datacenter_id)
        datastore_name = self.soap.managed(vim.Datastore, datastore_id).name
        folder = path.rsplit("/", 1)[0]
        try:
            self.soap.content.fileManager.MakeDirectory(f"[{datastore_name}] {folder}", datacenter, True)
        except vim.fault.FileAlreadyExists:
            pass
        url = f"/folder/{quote(path)}?{urlencode({'dcPath': dc_path, 'dsName': datastore_name})}"
        total = os.path.getsize(local_path)
        connection = PinnedHTTPSConnection(self.host, self.port, policy=self.policy, timeout=600)
        try:
            connection.putrequest("PUT", url)
            connection.putheader("Content-Type", "application/octet-stream")
            connection.putheader("Content-Length", str(total))
            connection.putheader("Cookie", self.soap.stub.cookie.split(";")[0])
            connection.endheaders()
            sent = 0
            with open(local_path, "rb") as source:
                while chunk := source.read(CHUNK):
                    connection.send(chunk)
                    sent += len(chunk)
                    progress(int(sent * 100 / total))
            response = connection.getresponse()
            response.read()
            if response.status not in (200, 201):
                raise VCenterError(f"Transfer ISO na datastore nie powiódł się (HTTP {response.status}).")
        finally:
            connection.close()

    @translated
    def delete_datastore_path(self, datacenter_id: str, datastore_id: str, path: str) -> None:
        if not path.startswith("vmcreator-iso/") or ".." in path:
            raise VCenterError("Odmowa usunięcia pliku spoza katalogu aplikacji.")
        datacenter, _ = self._datacenter_path(datacenter_id)
        name = self.soap.managed(vim.Datastore, datastore_id).name
        task = self.soap.content.fileManager.DeleteDatastoreFile_Task(f"[{name}] {path}", datacenter)
        self._wait(task, ignore=vim.fault.FileNotFound)

    def _wait(self, task, ignore=()) -> None:
        deadline = time.monotonic() + 120
        while (state := str(self._read(task, vim.Task, "info.state")["info.state"])) in ("queued", "running"):
            if time.monotonic() > deadline:
                raise VCenterError("Operacja vCenter trwa zbyt długo.")
            time.sleep(1)
        if state == "error":
            error = self._read(task, vim.Task, "info.error").get("info.error")
            if not isinstance(error, ignore):
                raise VCenterError(f"Błąd operacji vCenter: {getattr(error, 'msg', 'nieznany')}")

    def _cdrom(self, vm):
        return next(d for d in vm.config.hardware.device if isinstance(d, vim.vm.device.VirtualCdrom))

    def _reconfigure_cdrom(self, vm, backing, connected: bool) -> None:
        device = self._cdrom(vm)
        device.backing = backing
        device.connectable = vim.vm.device.VirtualDevice.ConnectInfo(
            startConnected=connected, connected=connected and self._power_state(vm) == "poweredOn",
            allowGuestControl=True)
        self._wait(vm.ReconfigVM_Task(vim.vm.ConfigSpec(
            deviceChange=[specs.device_change(device, "edit")])))

    @translated
    def attach_iso(self, vm_id: str, datastore_id: str, path: str) -> None:
        datastore = self.soap.managed(vim.Datastore, datastore_id)
        backing = vim.vm.device.VirtualCdrom.IsoBackingInfo(
            fileName=f"[{datastore.name}] {path}", datastore=datastore)
        self._reconfigure_cdrom(self._managed_vm(vm_id), backing, True)

    @translated
    def detach_iso(self, vm_id: str) -> None:
        backing = vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName="", exclusive=False)
        self._reconfigure_cdrom(self._managed_vm(vm_id), backing, False)

    @translated
    def set_boot_disk_first(self, vm_id: str) -> None:
        vm = self._managed_vm(vm_id)
        disks = [d for d in vm.config.hardware.device if isinstance(d, vim.vm.device.VirtualDisk)]
        system = min(disks, key=lambda d: (d.controllerKey, d.unitNumber))
        order = [vim.vm.BootOptions.BootableDiskDevice(deviceKey=system.key),
                 vim.vm.BootOptions.BootableCdromDevice()]
        self._wait(vm.ReconfigVM_Task(vim.vm.ConfigSpec(bootOptions=vim.vm.BootOptions(bootOrder=order))))

    @translated
    def add_disks(self, vm_id: str, disks: list[dict]) -> str | None:
        vm = self._managed_vm(vm_id)
        devices = vm.config.hardware.device
        existing = [d for d in devices if isinstance(d, vim.vm.device.VirtualDisk)]
        missing = disks[len(existing) - 1:]  # idempotent: skip disks already attached
        if not missing:
            return None
        controller = next(d for d in devices if isinstance(d, vim.vm.device.VirtualSCSIController))
        used = {d.unitNumber for d in existing} | {7}  # unit 7 is reserved for the controller
        units = (unit for unit in range(1, 16) if unit not in used)
        changes = []
        for index, disk in enumerate(missing):
            datastore = self.soap.managed(vim.Datastore, disk["datastore_id"])
            device = specs.disk_device(disk, datastore, datastore.name, controller.key,
                                       next(units), -10 - index)
            changes.append(specs.device_change(device, new_file=True))
        return vm.ReconfigVM_Task(vim.vm.ConfigSpec(deviceChange=changes))._moId

    @translated
    def power_on(self, vm_id: str) -> str:
        return self._managed_vm(vm_id).PowerOnVM_Task()._moId

    def vm_url(self, vm_id: str) -> str:
        uuid = self.soap.content.about.instanceUuid
        return (f"https://{self.host}:{self.port}/ui/app/vm;nav=v/"
                f"urn:vmomi:VirtualMachine:{vm_id}:{uuid}/summary")
