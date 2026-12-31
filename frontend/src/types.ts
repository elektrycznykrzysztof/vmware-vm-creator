export type Disk = { size_gib: number; datastore_id: string; provisioning: "thin" | "thick_lazy" | "thick_eager" };
export type Draft = {
  client_request_id: string; name: string; hostname: string; domain: string; iso_id: string;
  iso_rule: "" | "ubuntu-server" | "debian-netinst"; mode: "automatic" | "manual"; guest_id: string;
  placement: { datacenter_id: string; cluster_id: string; resource_pool_id: string; folder_id: string; host_id: string | null };
  hardware: { cpus: number; cores_per_socket: number; memory_mib: number; firmware: "efi" | "bios";
    controller: "pvscsi" | "lsilogic_sas"; nic_type: "vmxnet3" | "e1000e"; disks: Disk[] };
  network_id: string;
  network: { mode: "dhcp" | "static"; address: string; mask: string; gateway: string; dns: string };
  mirror_url: string; proxy_url: string;
  account: { username: string; password: string; ssh_keys: string };
  services: { ssh: boolean; ssh_password_auth: boolean; web: "none" | "nginx" | "apache"; postgresql: boolean };
};

type Item = { id: string; name: string; path: string; datacenter_id: string };
export type Inventory = {
  datacenters: Item[];
  clusters: (Item & { drs: boolean; guest_ids: string[] })[];
  hosts: (Item & { cluster_id: string; connected: boolean; maintenance: boolean; network_ids: string[]; datastore_ids: string[] })[];
  resource_pools: (Item & { cluster_id: string })[];
  folders: Item[];
  datastores: (Item & { type: string; free: number; capacity: number; accessible: boolean; host_ids: string[]; provisioning: Disk["provisioning"][] })[];
  networks: (Item & { type: string; host_ids: string[] })[];
};

export type Iso = {
  id: string; name: string; distribution: string; variant: string; version: string; architecture: string;
  size: number; sha256: string; source: string; checksum_status: string; origin_status: string; pinned: boolean;
  created_at: string; in_use: boolean; install_sources: { id: string }[];
  modes: { automatic: boolean; reason: string };
};

export type Job = {
  id: string; kind: "deploy" | "download"; title: string; status: string; stage: string; progress: number | null;
  created_at: string; finished_at: string | null; created_by: string; error: string; vm_id?: string; ip: string[];
};
export type JobDetail = Job & {
  hint: string; vm_url?: string; mac?: string; has_media: boolean;
  params: Record<string, any>;
  result: null | { hostname?: string; ipv4?: string[]; gateway?: string; dns?: string[]; services?: Record<string, string>; message?: string };
  steps: { name: string; status: string; message: string; started_at: string | null; finished_at: string | null }[];
};
export type Profile = { id: string; name: string; description: string; data: Record<string, any> };
export type User = { id: string; username: string; role: "admin" | "operator"; active: boolean; simulation?: boolean };
export type Errors = Record<string, string>;
