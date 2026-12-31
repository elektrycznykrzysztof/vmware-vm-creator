"""Live inventory read through the PropertyCollector (few round trips)."""
from pyVmomi import vim, vmodl

GUEST_IDS = ["ubuntu64Guest", "debian13_64Guest", "debian12_64Guest", "debian11_64Guest", "debian10_64Guest",
             "otherLinux64Guest", "other5xLinux64Guest", "windows2019srv_64Guest", "otherGuest64"]


def collect(content, kind, properties: list[str]) -> dict:
    """Return {managed_object: {property: value}} for every object of `kind`."""
    view = content.viewManager.CreateContainerView(content.rootFolder, [kind], True)
    try:
        collector = vmodl.query.PropertyCollector
        traversal = collector.TraversalSpec(name="view", path="view", skip=False, type=vim.view.ContainerView)
        spec = collector.FilterSpec(
            objectSet=[collector.ObjectSpec(obj=view, skip=True, selectSet=[traversal])],
            propSet=[collector.PropertySpec(type=kind, pathSet=properties)])
        result = content.propertyCollector.RetrievePropertiesEx([spec], collector.RetrieveOptions())
        objects = {}
        while result:
            for item in result.objects:
                objects[item.obj] = {prop.name: prop.val for prop in item.propSet or []}
            if not result.token:
                break
            result = content.propertyCollector.ContinueRetrievePropertiesEx(result.token)
        return objects
    finally:
        view.Destroy()


def read_inventory(content) -> dict:
    entities = collect(content, vim.ManagedEntity, ["name", "parent"])
    by_id = {obj._moId: (obj, props) for obj, props in entities.items()}

    def path(obj) -> str:
        names = []
        while obj is not None and obj._moId in by_id:
            props = by_id[obj._moId][1]
            if props.get("parent") is not None:  # skip the root folder
                names.append(props["name"])
            obj = props.get("parent")
        return "/" + "/".join(reversed(names))

    def datacenter_of(obj) -> str | None:
        while obj is not None:
            if isinstance(obj, vim.Datacenter):
                return obj._moId
            obj = by_id.get(obj._moId, (None, {}))[1].get("parent")
        return None

    def cluster_of(obj) -> str | None:
        while obj is not None:
            if isinstance(obj, vim.ComputeResource):
                return obj._moId
            obj = by_id.get(obj._moId, (None, {}))[1].get("parent")
        return None

    def base(obj, props) -> dict:
        return {"id": obj._moId, "name": props.get("name", obj._moId), "path": path(obj),
                "datacenter_id": datacenter_of(obj)}

    data: dict = {key: [] for key in ("datacenters", "clusters", "hosts", "resource_pools",
                                      "folders", "datastores", "networks")}
    for obj, props in entities.items():
        if isinstance(obj, vim.Datacenter):
            data["datacenters"].append(base(obj, props))

    vm_folders = {props["vmFolder"]._moId for props in collect(content, vim.Datacenter, ["vmFolder"]).values()}
    for obj, props in collect(content, vim.Folder, ["name", "childType"]).items():
        current, inside = obj, False
        while current is not None and not inside:
            inside = current._moId in vm_folders
            current = by_id.get(current._moId, (None, {}))[1].get("parent")
        if inside or obj._moId in vm_folders:
            data["folders"].append(base(obj, by_id.get(obj._moId, (obj, props))[1] or props))

    compute = collect(content, vim.ComputeResource, ["host", "resourcePool", "environmentBrowser"])
    for obj, props in compute.items():
        drs = False
        if isinstance(obj, vim.ClusterComputeResource):
            drs = bool(obj.configurationEx.drsConfig.enabled)
        guest_ids = GUEST_IDS
        try:
            option = props["environmentBrowser"].QueryConfigOption(None, None)
            guest_ids = [item.id for item in option.guestOSDescriptor]
        except Exception:  # optional detail: keep the built-in list if the answer cannot be read
            pass
        data["clusters"].append({**base(obj, by_id[obj._moId][1]), "drs": drs, "guest_ids": guest_ids,
                                 "host_ids": [host._moId for host in props.get("host", [])]})

    for obj, props in collect(content, vim.ResourcePool, ["name"]).items():
        if isinstance(obj, vim.VirtualApp):
            continue
        data["resource_pools"].append({**base(obj, by_id[obj._moId][1]), "cluster_id": cluster_of(obj)})

    hosts = collect(content, vim.HostSystem, ["datastore", "network", "runtime.connectionState",
                                              "runtime.inMaintenanceMode", "summary.hardware.numCpuThreads",
                                              "summary.hardware.memorySize"])
    for obj, props in hosts.items():
        data["hosts"].append({
            **base(obj, by_id[obj._moId][1]), "cluster_id": cluster_of(obj),
            "connected": str(props.get("runtime.connectionState")) == "connected",
            "maintenance": bool(props.get("runtime.inMaintenanceMode")),
            "cpu_threads": props.get("summary.hardware.numCpuThreads", 0),
            "memory_bytes": props.get("summary.hardware.memorySize", 0),
            "datastore_ids": [item._moId for item in props.get("datastore", [])],
            "network_ids": [item._moId for item in props.get("network", [])]})

    stores = collect(content, vim.Datastore, ["summary.freeSpace", "summary.capacity", "summary.type",
                                              "summary.accessible", "summary.maintenanceMode", "host"])
    for obj, props in stores.items():
        kind = str(props.get("summary.type", ""))
        data["datastores"].append({
            **base(obj, by_id[obj._moId][1]), "type": kind,
            "free": props.get("summary.freeSpace", 0), "capacity": props.get("summary.capacity", 0),
            "accessible": bool(props.get("summary.accessible"))
            and props.get("summary.maintenanceMode", "normal") == "normal",
            "host_ids": [mount.key._moId for mount in props.get("host", [])
                         if mount.mountInfo.accessible is not False and mount.mountInfo.accessMode != "readOnly"],
            "provisioning": ["thin", "thick_lazy", "thick_eager"] if kind == "VMFS" else ["thin"]})

    for obj, props in collect(content, vim.Network, ["name", "host"]).items():
        item = {**base(obj, by_id[obj._moId][1]), "type": "standard",
                "host_ids": [host._moId for host in props.get("host", [])]}
        if isinstance(obj, vim.dvs.DistributedVirtualPortgroup):
            if obj.config.uplink:
                continue
            item.update(type="dvs", portgroup_key=obj.key, dvs_uuid=obj.config.distributedVirtualSwitch.uuid)
        elif isinstance(obj, vim.OpaqueNetwork):
            item.update(type="opaque", opaque_id=obj.summary.opaqueNetworkId,
                        opaque_type=obj.summary.opaqueNetworkType)
        data["networks"].append(item)

    for items in data.values():
        items.sort(key=lambda item: item["path"])
    return data
