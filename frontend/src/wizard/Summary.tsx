import { Alert } from "../components/ui";
import { bytes } from "../format";
import type { Draft, Inventory, Iso } from "../types";

export function Summary({ draft, inventory, isos, warnings }: { draft: Draft; inventory: Inventory | null; isos: Iso[]; warnings: string[] }) {
  const path = (list: keyof Inventory, id: string | null) => inventory?.[list].find((i) => i.id === id)?.path ?? "—";
  const iso = isos.find((i) => i.id === draft.iso_id);
  const p = draft.placement, h = draft.hardware, n = draft.network, s = draft.services;
  const services = [s.ssh && `SSH (${s.ssh_password_auth ? "klucz i hasło" : "tylko klucz"})`, s.web !== "none" && s.web, s.postgresql && "PostgreSQL"].filter(Boolean);
  return (
    <>
      <dl>
        <dt>VM / hostname</dt><dd>{draft.name || "—"} / {draft.hostname || "z nazwy VM"}{draft.domain && `.${draft.domain}`}</dd>
        <dt>Obraz</dt><dd>{iso ? `${iso.name} (${iso.version || "?"}, ${bytes(iso.size)})` : draft.iso_rule ? `Najnowszy zgodny: ${draft.iso_rule} — wersja zostanie zapisana w zadaniu` : "—"}</dd>
        <dt>Automatyzacja</dt><dd>{draft.mode === "automatic" ? "Pełna: system, sieć, konto, usługi i weryfikacja" : "Tylko utworzenie VM i start instalatora"}</dd>
        <dt>Lokalizacja</dt><dd>{path("clusters", p.cluster_id)}<br />pula {path("resource_pools", p.resource_pool_id)}<br />folder {path("folders", p.folder_id)}<br />host: {p.host_id ? path("hosts", p.host_id) : "DRS"}</dd>
        <dt>Zasoby</dt><dd>{h.cpus} vCPU ({h.cores_per_socket} rdz./gniazdo) · {h.memory_mib} MiB · {h.firmware.toUpperCase()} · {h.controller} · {h.nic_type}</dd>
        <dt>Dyski</dt><dd>{h.disks.map((d, i) => <div key={i}>{d.size_gib} GiB {d.provisioning} — {path("datastores", d.datastore_id)}{i > 0 && " (pusty)"}</div>)}
          Razem {h.disks.reduce((sum, d) => sum + d.size_gib, 0)} GiB</dd>
        <dt>Sieć</dt><dd>{path("networks", draft.network_id)}<br />{draft.mode === "manual" ? "konfiguracja w instalatorze" : n.mode === "dhcp" ? "DHCP" : `${n.address} ${n.mask} · brama ${n.gateway} · DNS ${n.dns}`}</dd>
        {draft.mode === "automatic" && <><dt>Konto</dt><dd>{draft.account.username || "—"} (sudo)</dd><dt>Usługi</dt><dd>{services.join(", ") || "tylko system"}</dd></>}
      </dl>
      {warnings.map((w) => <Alert key={w} kind="warn">{w}</Alert>)}
    </>
  );
}
