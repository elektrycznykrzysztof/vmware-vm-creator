"""Build pyVmomi configuration objects from the plain deployment spec."""
from pyVmomi import vim

DEPLOYMENT_KEY = "vmcreator.deployment_id"
GIB = 1024**3
CONTROLLERS = {"pvscsi": vim.vm.device.ParaVirtualSCSIController,
               "lsilogic_sas": vim.vm.device.VirtualLsiLogicSASController}
NICS = {"vmxnet3": vim.vm.device.VirtualVmxnet3, "e1000e": vim.vm.device.VirtualE1000e}


def device_change(device, operation="add", new_file=False):
    change = vim.vm.device.VirtualDeviceSpec(operation=operation, device=device)
    if new_file:
        change.fileOperation = "create"
    return change


def disk_device(disk: dict, datastore, datastore_name: str, controller_key: int, unit: int, key: int):
    backing = vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
        diskMode="persistent", datastore=datastore, fileName=f"[{datastore_name}]",
        thinProvisioned=disk["provisioning"] == "thin",
        eagerlyScrub=disk["provisioning"] == "thick_eager")
    return vim.vm.device.VirtualDisk(key=key, controllerKey=controller_key, unitNumber=unit,
                                     capacityInKB=disk["size_gib"] * 1024 * 1024, backing=backing)


def nic_device(nic_type: str, network: dict, network_object):
    if network["type"] == "dvs":
        backing = vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo(
            port=vim.dvs.PortConnection(switchUuid=network["dvs_uuid"], portgroupKey=network["portgroup_key"]))
    elif network["type"] == "opaque":
        backing = vim.vm.device.VirtualEthernetCard.OpaqueNetworkBackingInfo(
            opaqueNetworkId=network["opaque_id"], opaqueNetworkType=network["opaque_type"])
    else:
        backing = vim.vm.device.VirtualEthernetCard.NetworkBackingInfo(
            deviceName=network["name"], network=network_object)
    return NICS[nic_type](
        key=-4, backing=backing, addressType="assigned",
        connectable=vim.vm.device.VirtualDevice.ConnectInfo(startConnected=True, allowGuestControl=True))


def create_spec(spec: dict, network: dict, network_object, datastore, datastore_name: str):
    controller = CONTROLLERS[spec["controller"]](key=-1, busNumber=0, sharedBus="noSharing")
    system_disk = disk_device(spec["disks"][0], datastore, datastore_name, -1, 0, -2)
    cdrom = vim.vm.device.VirtualCdrom(
        key=-3, controllerKey=200, unitNumber=0,
        backing=vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName="", exclusive=False),
        connectable=vim.vm.device.VirtualDevice.ConnectInfo(startConnected=False, allowGuestControl=True))
    return vim.vm.ConfigSpec(
        name=spec["name"], guestId=spec["guest_id"], numCPUs=spec["cpus"],
        numCoresPerSocket=spec["cores_per_socket"], memoryMB=spec["memory_mib"],
        instanceUuid=spec["uuid"], firmware=spec["firmware"], annotation=spec["annotation"],
        files=vim.vm.FileInfo(vmPathName=f"[{datastore_name}]"),
        extraConfig=[vim.option.OptionValue(key=DEPLOYMENT_KEY, value=spec["uuid"])],
        deviceChange=[device_change(controller), device_change(system_disk, new_file=True),
                      device_change(cdrom),
                      device_change(nic_device(spec["nic_type"], network, network_object))])
