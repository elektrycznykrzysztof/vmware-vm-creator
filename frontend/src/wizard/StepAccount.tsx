import { Field } from "../components/ui";
import type { StepProps } from "./Wizard";

export function AccountStep({ draft, set, errors, profile }: StepProps & { profile?: boolean }) {
  if (draft.mode === "manual") return <p className="muted">W trybie ręcznym konto i usługi skonfigurujesz w instalatorze.</p>;
  const a = draft.account, s = draft.services;
  const account = (patch: Partial<typeof a>) => set({ account: { ...a, ...patch } });
  const services = (patch: Partial<typeof s>) => set({ services: { ...s, ...patch } });
  const check = (label: string, checked: boolean, change: (v: boolean) => void) => (
    <label className="check"><input type="checkbox" checked={checked} onChange={(e) => change(e.target.checked)} /> {label}</label>
  );
  return (
    <>
      {!profile && (
        <>
          <h3>Konto administratora (sudo) — działa także w konsoli bez SSH</h3>
          <div className="grid">
            <Field label="Login" error={errors["account.username"]}><input value={a.username} autoComplete="off" onChange={(e) => account({ username: e.target.value })} /></Field>
            <Field label="Hasło do konsoli (min. 10 znaków)" error={errors["account.password"]}><input type="password" autoComplete="new-password" value={a.password} onChange={(e) => account({ password: e.target.value })} /></Field>
          </div>
        </>
      )}
      <h3>Usługi</h3>
      {check("Serwer SSH (OpenSSH), bez zdalnego logowania roota", s.ssh, (v) => services({ ssh: v }))}
      {s.ssh && (
        <div className="indent">
          {check("Zezwól na logowanie hasłem (domyślnie tylko kluczem)", s.ssh_password_auth, (v) => services({ ssh_password_auth: v }))}
          {!profile && (
            <Field label="Publiczne klucze SSH (jeden w wierszu)" error={errors["account.ssh_keys"]}>
              <textarea rows={3} value={a.ssh_keys} placeholder="ssh-ed25519 AAAA… opis" onChange={(e) => account({ ssh_keys: e.target.value })} />
            </Field>
          )}
        </div>
      )}
      {check("Serwer WWW", s.web !== "none", (v) => services({ web: v ? "nginx" : "none" }))}
      {s.web !== "none" && (
        <div className="indent">
          <select aria-label="Serwer WWW" value={s.web} onChange={(e) => services({ web: e.target.value as "nginx" | "apache" })}>
            <option value="nginx">Nginx</option><option value="apache">Apache</option>
          </select>
        </div>
      )}
      {check("PostgreSQL (dostęp tylko lokalny)", s.postgresql, (v) => services({ postgresql: v }))}
      {s.postgresql && draft.hardware.disks.length > 1 && <p className="muted">Baza pozostaje na dysku systemowym do czasu osobnej konfiguracji wolumenu danych.</p>}
      <p className="muted">open-vm-tools jest instalowany zawsze.</p>
    </>
  );
}
