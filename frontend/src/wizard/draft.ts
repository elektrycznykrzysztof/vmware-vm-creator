import type { Draft, Profile } from "../types";

export const emptyDraft = (): Draft => ({
  client_request_id: "", name: "", hostname: "", domain: "", iso_id: "", iso_rule: "", mode: "automatic",
  guest_id: "ubuntu64Guest",
  placement: { datacenter_id: "", cluster_id: "", resource_pool_id: "", folder_id: "", host_id: null },
  hardware: { cpus: 2, cores_per_socket: 1, memory_mib: 4096, firmware: "efi", controller: "pvscsi", nic_type: "vmxnet3",
    disks: [{ size_gib: 30, datastore_id: "", provisioning: "thin" }] },
  network_id: "", network: { mode: "dhcp", address: "", mask: "", gateway: "", dns: "" },
  mirror_url: "", proxy_url: "",
  account: { username: "", password: "", ssh_keys: "" },
  services: { ssh: true, ssh_password_auth: false, web: "none", postgresql: false },
});

/** Unique values (name, hostname, address, account) are deliberately left as they are in the draft. */
export function applyProfile(draft: Draft, profile: Profile): Draft {
  const { network_mode, mask, gateway, dns, ...rest } = structuredClone(profile.data) as any;
  return { ...draft, ...rest, network: { mode: network_mode, mask, gateway, dns: dns.join(", "), address: "" } };
}

export function toProfileData(d: Draft) {
  const staticMode = d.network.mode === "static";
  return {
    iso_id: d.iso_id, iso_rule: d.iso_rule, mode: d.mode, guest_id: d.guest_id, domain: d.domain,
    placement: d.placement, hardware: d.hardware, network_id: d.network_id, network_mode: d.network.mode,
    mask: staticMode ? d.network.mask || d.network.address.split("/")[1] || "" : "",
    gateway: staticMode ? d.network.gateway : "",
    dns: staticMode ? d.network.dns.split(/[\s,;]+/).filter(Boolean) : [],
    mirror_url: d.mirror_url, proxy_url: d.proxy_url, services: d.services,
  };
}

export function toRequest(d: Draft) {
  const keys = d.account.ssh_keys.split("\n").map((k) => k.trim()).filter(Boolean);
  return {
    ...d,
    network: d.network.mode === "dhcp" ? { mode: "dhcp" } : d.network,
    account: d.mode === "manual" ? {} : { username: d.account.username, password: d.account.password, ssh_keys: d.services.ssh ? keys : [] },
  };
}
