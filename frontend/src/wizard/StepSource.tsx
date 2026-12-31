import { Field, Select } from "../components/ui";
import { bytes } from "../format";
import type { Errors, Iso } from "../types";
import type { StepProps } from "./Wizard";

const GUESTS: [string, string][] = [["ubuntu64Guest", "Ubuntu Linux 64-bit"], ["debian13_64Guest", "Debian 13 64-bit (nowsze vSphere)"], ["debian12_64Guest", "Debian 12 64-bit"],
  ["debian11_64Guest", "Debian 11 64-bit"], ["otherLinux64Guest", "Inny Linux 64-bit"], ["windows2019srv_64Guest", "Windows Server 2019"], ["otherGuest64", "Inny system 64-bit"]];

export function SystemFields({ draft, set, errors, isos }: { draft: StepProps["draft"]; set: StepProps["set"]; errors: Errors; isos: Iso[] }) {
  const selected = draft.iso_id ? isos.find((i) => i.id === draft.iso_id) : undefined;
  const choose = (value: string) => {
    if (value.startsWith("rule:")) {
      const rule = value.slice(5) as "ubuntu-server" | "debian-netinst";
      return set({ iso_id: "", iso_rule: rule, mode: "automatic", guest_id: rule === "ubuntu-server" ? "ubuntu64Guest" : "debian12_64Guest" });
    }
    const iso = isos.find((i) => i.id === value);
    set({ iso_id: value, iso_rule: "", mode: iso?.modes.automatic ? draft.mode : "manual",
      ...(iso?.distribution === "ubuntu" ? { guest_id: "ubuntu64Guest" } : iso?.distribution === "debian" ? { guest_id: "debian12_64Guest" } : {}) });
  };
  return (
    <>
      <Field label="Obraz ISO" error={errors.iso_id}
        hint={selected && `${selected.distribution} ${selected.version} · nośnik ${bytes(selected.size)}${selected.variant === "server-live" ? " · wariant: ubuntu-server-minimal (odczytany z ISO)" : ""}`}>
        <select value={draft.iso_rule ? `rule:${draft.iso_rule}` : draft.iso_id} onChange={(e) => choose(e.target.value)}>
          <option value="">— wybierz —</option>
          <option value="rule:ubuntu-server">Najnowszy zgodny Ubuntu Server</option>
          <option value="rule:debian-netinst">Najnowszy zgodny Debian netinst</option>
          {isos.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
        </select>
      </Field>
      <Field label="Tryb instalacji" error={errors.mode} hint={selected && !selected.modes.automatic ? selected.modes.reason : undefined}>
        <select value={draft.mode} onChange={(e) => set({ mode: e.target.value as "automatic" | "manual" })}>
          <option value="automatic" disabled={selected && !selected.modes.automatic}>Automatyczna</option>
          <option value="manual">Ręczna (w konsoli VM)</option>
        </select>
      </Field>
      <Field label="Typ systemu gościa" error={errors.guest_id}>
        <Select value={draft.guest_id} onChange={(v) => set({ guest_id: v })} options={GUESTS} />
      </Field>
    </>
  );
}
