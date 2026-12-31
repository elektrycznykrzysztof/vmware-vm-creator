import { Field, Select } from "../components/ui";
import { bytes } from "../format";
import type { Disk, Inventory } from "../types";
import type { StepProps } from "./Wizard";

const PROVISIONING: Record<Disk["provisioning"], string> = { thin: "Thin", thick_lazy: "Thick Lazy Zeroed", thick_eager: "Thick Eager Zeroed" };

export function HardwareStep({ draft, set, errors, inventory }: StepProps & { inventory: Inventory }) {
  const p = draft.placement, h = draft.hardware;
  const place = (patch: Partial<typeof p>) => set({ placement: { ...p, ...patch } });
  const hw = (patch: Partial<typeof h>) => set({ hardware: { ...h, ...patch } });
  const disk = (index: number, patch: Partial<Disk>) => hw({ disks: h.disks.map((d, i) => (i === index ? { ...d, ...patch } : d)) });
  const inDc = <T extends { datacenter_id: string }>(items: T[]) => items.filter((i) => i.datacenter_id === p.datacenter_id);
  const cluster = inventory.clusters.find((c) => c.id === p.cluster_id);
  const hosts = inventory.hosts.filter((x) => x.cluster_id === p.cluster_id);
  const usable = hosts.filter((x) => x.connected && !x.maintenance && (!p.host_id || x.id === p.host_id));
  const stores = inDc(inventory.datastores).filter((s) => !cluster || usable.some((x) => s.host_ids.includes(x.id)));
  const option = (i: { id: string; path: string }): [string, string] => [i.id, i.path];
  const number = (value: string) => Math.max(0, Math.floor(Number(value) || 0));
  return (
    <>
      <h3>Lokalizacja</h3>
      <div className="grid">
        <Field label="Centrum danych" error={errors["placement.datacenter_id"]}>
          <Select value={p.datacenter_id} options={inventory.datacenters.map(option)}
            onChange={(v) => place({ datacenter_id: v, cluster_id: "", resource_pool_id: "", folder_id: "", host_id: null })} />
        </Field>
        <Field label="Klaster" error={errors["placement.cluster_id"]}>
          <Select value={p.cluster_id} options={inDc(inventory.clusters).map(option)}
            onChange={(v) => place({ cluster_id: v, host_id: null, resource_pool_id: inventory.resource_pools.find((r) => r.cluster_id === v)?.id ?? "" })} />
        </Field>
        <Field label="Pula zasobów" error={errors["placement.resource_pool_id"]}>
          <Select value={p.resource_pool_id} options={inventory.resource_pools.filter((r) => r.cluster_id === p.cluster_id).map(option)} onChange={(v) => place({ resource_pool_id: v })} />
        </Field>
        <Field label="Folder VM" error={errors["placement.folder_id"]}>
          <Select value={p.folder_id} options={inDc(inventory.folders).map(option)} onChange={(v) => place({ folder_id: v })} />
        </Field>
        <Field label="Host ESXi" error={errors["placement.host_id"]} hint={cluster && !cluster.drs ? "Klaster bez DRS — wybór hosta jest wymagany." : undefined}>
          <Select value={p.host_id ?? ""} placeholder={cluster?.drs ? "Automatycznie (DRS)" : "— wybierz —"}
            options={hosts.filter((x) => x.connected && !x.maintenance).map(option)} onChange={(v) => place({ host_id: v || null })} />
        </Field>
      </div>

      <h3>Procesor i pamięć</h3>
      <div className="grid">
        <Field label="Liczba vCPU" error={errors["hardware.cpus"]}><input type="number" min={1} value={h.cpus} onChange={(e) => hw({ cpus: number(e.target.value) })} /></Field>
        <Field label="Rdzenie na gniazdo" error={errors["hardware.cores_per_socket"]}
          hint={h.cores_per_socket && h.cpus % h.cores_per_socket === 0 ? `Gniazda: ${h.cpus / h.cores_per_socket}` : "vCPU nie dzieli się przez liczbę rdzeni"}>
          <input type="number" min={1} value={h.cores_per_socket} onChange={(e) => hw({ cores_per_socket: number(e.target.value) })} />
        </Field>
        <Field label="RAM (MiB)" error={errors["hardware.memory_mib"]} hint={`= ${(h.memory_mib / 1024).toLocaleString("pl-PL")} GiB (1 GiB = 1024 MiB)`}>
          <input type="number" min={512} step={512} value={h.memory_mib} onChange={(e) => hw({ memory_mib: number(e.target.value) })} />
        </Field>
      </div>

      <h3>Dyski</h3>
      {h.disks.map((d, index) => {
        const store = inventory.datastores.find((s) => s.id === d.datastore_id);
        return (
          <fieldset key={index}>
            <legend>{index === 0 ? "Dysk systemowy" : `Dysk dodatkowy ${index} (pusty, niesformatowany)`}</legend>
            <div className="grid">
              <Field label="Pojemność (GiB)" error={errors[`hardware.disks.${index}.size_gib`]}>
                <input type="number" min={1} value={d.size_gib} onChange={(e) => disk(index, { size_gib: number(e.target.value) })} />
              </Field>
              <Field label="Datastore" error={errors[`hardware.disks.${index}.datastore_id`]}>
                <Select value={d.datastore_id} onChange={(v) => disk(index, { datastore_id: v })}
                  options={stores.map((s) => [s.id, `${s.name} — wolne ${bytes(s.free)} z ${bytes(s.capacity)}`])} />
              </Field>
              <Field label="Alokacja" error={errors[`hardware.disks.${index}.provisioning`]}
                hint={store && store.provisioning.length === 1 ? `Magazyn ${store.type} udostępnia tu tylko Thin (Thick zależy od wtyczki lub polityki przechowywania).` : undefined}>
                <select value={d.provisioning} onChange={(e) => disk(index, { provisioning: e.target.value as Disk["provisioning"] })}>
                  {Object.entries(PROVISIONING).map(([id, label]) => (
                    <option key={id} value={id} disabled={store && !store.provisioning.includes(id as Disk["provisioning"])}>{label}</option>
                  ))}
                </select>
              </Field>
            </div>
            {index > 0 && <button type="button" onClick={() => hw({ disks: h.disks.filter((_, i) => i !== index) })}>Usuń dysk</button>}
          </fieldset>
        );
      })}
      {errors["hardware.disks"] && <p className="error">{errors["hardware.disks"]}</p>}
      <button type="button" disabled={h.disks.length >= 8} onClick={() => hw({ disks: [...h.disks, { size_gib: 20, datastore_id: h.disks[0].datastore_id, provisioning: "thin" }] })}>Dodaj dysk</button>

      <h3>Urządzenia</h3>
      <div className="grid">
        <Field label="Kontroler dysków"><select value={h.controller} onChange={(e) => hw({ controller: e.target.value as typeof h.controller })}><option value="pvscsi">VMware Paravirtual</option><option value="lsilogic_sas">LSI Logic SAS</option></select></Field>
        <Field label="Firmware"><select value={h.firmware} onChange={(e) => hw({ firmware: e.target.value as typeof h.firmware })}><option value="efi">UEFI</option><option value="bios">BIOS</option></select></Field>
        <Field label="Karta sieciowa"><select value={h.nic_type} onChange={(e) => hw({ nic_type: e.target.value as typeof h.nic_type })}><option value="vmxnet3">VMXNET3</option><option value="e1000e">E1000E</option></select></Field>
      </div>
    </>
  );
}
