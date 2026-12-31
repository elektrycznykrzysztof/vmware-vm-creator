import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { Alert, Field } from "../components/ui";
import { useLoad } from "../hooks";
import type { Draft, Errors, Inventory, Iso, Profile } from "../types";
import { applyProfile, emptyDraft, toProfileData, toRequest } from "./draft";
import { AccountStep } from "./StepAccount";
import { HardwareStep } from "./StepHardware";
import { NetworkStep } from "./StepNetwork";
import { SystemFields } from "./StepSource";
import { Summary } from "./Summary";

export type StepProps = { draft: Draft; set: (patch: Partial<Draft>) => void; errors: Errors };
const STEPS = ["System", "Lokalizacja i sprzęt", "Sieć", "Konto i usługi", "Podsumowanie"];
const STORAGE = "vmc-draft";

const stepOf = (field: string) =>
  /^(name|hostname|domain|iso_id|mode|guest_id)/.test(field) ? 0 : /^(placement|hardware)/.test(field) ? 1
    : /^(network|mirror|proxy)/.test(field) ? 2 : /^(account|services)/.test(field) ? 3 : 4;

/** Survives a reload; the password is never stored. */
function restore(): Draft {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE) ?? "null");
    return saved ? { ...emptyDraft(), ...saved } : emptyDraft();
  } catch {
    return emptyDraft();
  }
}

export function Wizard() {
  const [draft, setDraft] = useState<Draft>(restore);
  const [step, setStep] = useState(0);
  const [errors, setErrors] = useState<Errors>({});
  const [check, setCheck] = useState<{ valid: boolean; warnings: string[] } | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const inventory = useLoad<Inventory>("/inventory");
  const isos = useLoad<Iso[]>("/isos");
  const profiles = useLoad<Profile[]>("/profiles");
  const navigate = useNavigate();

  useEffect(() => {
    sessionStorage.setItem(STORAGE, JSON.stringify({ ...draft, account: { ...draft.account, password: "" } }));
  }, [draft]);

  // every change gets a new request id; repeated clicks on the same summary reuse it
  const set = (patch: Partial<Draft>) => { setDraft((d) => ({ ...d, ...patch, client_request_id: "" })); setCheck(null); };
  const props = { draft, set, errors };

  const fail = (error: unknown) => {
    const api = error as ApiError;
    setMessage(api.message);
    setErrors(api.fields ?? {});
    const first = Object.keys(api.fields ?? {})[0];
    if (first) setStep(stepOf(first));
  };

  const validate = async () => {
    setBusy(true);
    setMessage("");
    try {
      const result = await api("/deployments/validate", "POST", toRequest(draft));
      const found: Errors = Object.fromEntries(result.errors.map((e: any) => [e.field, e.message]));
      setErrors(found);
      setCheck(result);
      setMessage(result.valid ? "" : "Popraw wskazane pola.");
    } catch (error) { fail(error); }
    setBusy(false);
  };

  const submit = async () => {
    setBusy(true);
    setMessage("");
    const id = draft.client_request_id || crypto.randomUUID();
    setDraft((d) => ({ ...d, client_request_id: id }));
    try {
      const { job_id } = await api("/deployments", "POST", toRequest({ ...draft, client_request_id: id }));
      sessionStorage.removeItem(STORAGE);
      navigate(`/zadania/${job_id}`);
    } catch (error) { fail(error); setBusy(false); }
  };

  const saveProfile = async () => {
    const name = window.prompt("Nazwa profilu:");
    if (!name) return;
    try {
      await api("/profiles", "POST", { name, description: "", data: toProfileData(draft) });
      setMessage("Zapisano profil (bez nazwy VM, adresu IP, hasła i kluczy).");
      profiles.reload();
    } catch (error) { setMessage((error as Error).message); }
  };

  return (
    <section className="card">
      <h2>Nowa maszyna</h2>
      <ol className="wizard-steps">
        {STEPS.map((label, i) => <li key={label}><button className={i === step ? "active" : ""} onClick={() => setStep(i)}>{i + 1}. {label}</button></li>)}
      </ol>
      <Alert>{inventory.error || isos.error}</Alert>
      {step === 0 && (
        <>
          <Field label="Punkt wyjścia">
            <select defaultValue="" onChange={(e) => {
              const profile = profiles.data?.find((p) => p.id === e.target.value);
              set(profile ? applyProfile(draft, profile) : { ...emptyDraft(), name: draft.name, hostname: draft.hostname, account: draft.account });
            }}>
              <option value="">Od zera / bieżące ustawienia</option>
              {profiles.data?.map((p) => <option key={p.id} value={p.id}>Profil: {p.name}</option>)}
            </select>
          </Field>
          <div className="grid">
            <Field label="Nazwa VM w vCenter" error={errors.name}><input value={draft.name} onChange={(e) => set({ name: e.target.value })} /></Field>
            <Field label="Hostname systemu" error={errors.hostname} hint="Puste = na podstawie nazwy VM">
              <input value={draft.hostname} placeholder={draft.name.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "")} onChange={(e) => set({ hostname: e.target.value })} />
            </Field>
            <Field label="Domena (opcjonalnie)" error={errors.domain}><input value={draft.domain} onChange={(e) => set({ domain: e.target.value })} /></Field>
          </div>
          <div className="grid"><SystemFields draft={draft} set={set} errors={errors} isos={isos.data ?? []} /></div>
        </>
      )}
      {step === 1 && (inventory.data ? <><button type="button" onClick={inventory.reload}>Odśwież inwentarz</button><HardwareStep {...props} inventory={inventory.data} /></> : <p>Pobieranie inwentarza… <button onClick={inventory.reload}>Odśwież</button></p>)}
      {step === 2 && inventory.data && <NetworkStep {...props} inventory={inventory.data} />}
      {step === 3 && <AccountStep {...props} />}
      {step === 4 && <Summary draft={draft} inventory={inventory.data} isos={isos.data ?? []} warnings={check?.warnings ?? []} />}
      <Alert kind={check?.valid === false || Object.keys(errors).length ? "error" : "info"}>{message}</Alert>
      {Object.keys(errors).length > 0 && step === 4 && <Alert><ul>{Object.entries(errors).map(([f, m]) => <li key={f}><button className="link" onClick={() => setStep(stepOf(f))}>{m}</button></li>)}</ul></Alert>}
      {check?.valid && step === 4 && <Alert kind="info">Konfiguracja jest poprawna. Nic nie zmieniono w vCenter.</Alert>}
      <div className="actions">
        <button disabled={step === 0} onClick={() => setStep(step - 1)}>Wstecz</button>
        {step < 4 ? <button className="primary" onClick={() => setStep(step + 1)}>Dalej</button> : (
          <>
            <button onClick={saveProfile}>Zapisz jako profil</button>
            <button disabled={busy} onClick={validate}>Sprawdź konfigurację</button>
            <button className="primary" disabled={busy} onClick={submit}>{draft.mode === "automatic" ? "Utwórz i zainstaluj" : "Utwórz i uruchom instalator"}</button>
          </>
        )}
      </div>
    </section>
  );
}
