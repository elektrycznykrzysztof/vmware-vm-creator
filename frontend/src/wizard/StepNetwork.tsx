import { Field, Select } from "../components/ui";
import type { Inventory } from "../types";
import type { StepProps } from "./Wizard";

export function NetworkStep({ draft, set, errors, inventory, profile }: StepProps & { inventory: Inventory; profile?: boolean }) {
  const n = draft.network;
  const net = (patch: Partial<typeof n>) => set({ network: { ...n, ...patch } });
  const p = draft.placement;
  const hosts = inventory.hosts.filter((h) => h.cluster_id === p.cluster_id && (!p.host_id || h.id === p.host_id));
  const groups = inventory.networks.filter((g) => g.datacenter_id === p.datacenter_id && (!p.cluster_id || hosts.some((h) => g.host_ids.includes(h.id))));
  const text = (key: "address" | "mask" | "gateway" | "dns", label: string, placeholder: string) => (
    <Field label={label} error={errors[`network.${key}`]}><input value={n[key]} placeholder={placeholder} onChange={(e) => net({ [key]: e.target.value })} /></Field>
  );
  return (
    <>
      <Field label="Grupa portów VMware" error={errors.network_id}>
        <Select value={draft.network_id} onChange={(v) => set({ network_id: v })}
          options={groups.map((g) => [g.id, `${g.path} (${g.type === "dvs" ? "rozproszona" : "standardowa"})`])} />
      </Field>
      {draft.mode === "manual" ? <p className="muted">W trybie ręcznym adresację ustawisz w instalatorze.</p> : (
        <>
          <fieldset className="switch">
            <legend>Konfiguracja IPv4 w systemie</legend>
            {(["dhcp", "static"] as const).map((mode) => (
              <label key={mode}><input type="radio" checked={n.mode === mode} onChange={() => net({ mode })} /> {mode === "dhcp" ? "DHCP" : "Statyczny"}</label>
            ))}
          </fieldset>
          {n.mode === "static" && (
            <div className="grid">
              {!profile && text("address", "Adres IPv4 (lub CIDR)", "192.168.10.25/24")}
              {text("mask", "Maska lub prefiks", "255.255.255.0 lub /24")}
              {text("gateway", "Brama domyślna", "192.168.10.1")}
              {text("dns", "Serwery DNS (po przecinku)", "192.168.10.2")}
            </div>
          )}
          <p className="muted">Podczas instalacji VM musi mieć dostęp do repozytorium pakietów oraz DNS (jeśli używasz nazw). Konflikty IP są wykrywane tylko między wdrożeniami tej aplikacji.</p>
          <div className="grid">
            <Field label="Lokalne repozytorium (opcjonalnie)" error={errors.mirror_url}><input value={draft.mirror_url} placeholder="http://mirror.lan/debian" onChange={(e) => set({ mirror_url: e.target.value })} /></Field>
            <Field label="Proxy HTTP (opcjonalnie)" error={errors.proxy_url}><input value={draft.proxy_url} placeholder="http://proxy.lan:3128" onChange={(e) => set({ proxy_url: e.target.value })} /></Field>
          </div>
        </>
      )}
    </>
  );
}
