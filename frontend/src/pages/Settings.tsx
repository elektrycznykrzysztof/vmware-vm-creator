import { useEffect, useState } from "react";
import { api } from "../api";
import { Alert, Field } from "../components/ui";
import { date } from "../format";
import { useAction, useLoad } from "../hooks";
import type { User } from "../types";

function Connection() {
  const current = useLoad<any>("/vcenter");
  const [form, setForm] = useState({ host: "", port: 443, username: "", password: "", ca_pem: "" });
  const [cert, setCert] = useState<any>(null);
  const [result, setResult] = useState<any>(null);
  const action = useAction();
  useEffect(() => {
    const c = current.data;
    if (c?.configured) setForm((f) => ({ ...f, host: c.host, port: c.port, username: c.username }));
  }, [current.data]);
  const change = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = () => action.run(async () => {
    await api("/vcenter", "PUT", form);
    change({ password: "", ca_pem: "" });
    setCert(null);
    setResult(null);
    await current.reload();
  });
  const test = () => action.run(async () => {
    setResult(null);
    try { setResult(await api("/vcenter/test", "POST")); }
    catch (error: any) {
      if (["tls_untrusted", "tls_fingerprint_changed"].includes(error.code)) setCert(await api("/vcenter/certificate"));
      throw error;
    } finally { await current.reload(); }
  });
  const trust = () => action.run(async () => { await api("/vcenter/trust", "POST", { sha256: cert.sha256 }); setCert(null); await current.reload(); });
  const c = current.data;
  return (
    <section className="card">
      <h2>Połączenie z vCenter</h2>
      <form onSubmit={(e) => { e.preventDefault(); save(); }}>
        <div className="grid">
          <Field label="Adres IP lub nazwa DNS"><input value={form.host} onChange={(e) => change({ host: e.target.value })} required /></Field>
          <Field label="Login"><input value={form.username} onChange={(e) => change({ username: e.target.value })} autoComplete="off" required /></Field>
          <Field label="Hasło" hint={c?.configured ? "Puste = bez zmian (wymagane po zmianie adresu lub loginu)" : undefined}>
            <input type="password" value={form.password} onChange={(e) => change({ password: e.target.value })} autoComplete="new-password" />
          </Field>
        </div>
        <details>
          <summary>Zaawansowane</summary>
          <Field label="Port HTTPS"><input type="number" value={form.port} onChange={(e) => change({ port: Number(e.target.value) })} /></Field>
          <Field label="Własne CA (PEM, opcjonalnie)" hint={c?.has_ca ? "CA jest zapisane. Wklej nowe, aby podmienić." : undefined}>
            <textarea rows={4} value={form.ca_pem} onChange={(e) => change({ ca_pem: e.target.value })} />
          </Field>
          {c?.has_ca && <button type="button" onClick={() => action.run(async () => { await api("/vcenter/ca", "DELETE"); await current.reload(); })}>Usuń CA</button>}
        </details>
        <div className="actions">
          <button className="primary" disabled={action.busy}>Zapisz</button>
          <button type="button" disabled={action.busy || !c?.configured} onClick={test}>Testuj połączenie</button>
          <button type="button" disabled={!c?.configured} onClick={() => action.run(async () => setCert(await api("/vcenter/certificate")))}>Sprawdź certyfikat</button>
        </div>
      </form>
      <Alert>{action.error}</Alert>
      {c?.trusted_sha256 && <p className="break">Przypięty odcisk (zatwierdził(a) {c.trusted_by}): <code>{c.trusted_sha256}</code>{" "}
        <button onClick={() => window.confirm("Usunąć przypięcie certyfikatu?") && action.run(async () => { await api("/vcenter/trust", "DELETE"); await current.reload(); })}>Usuń przypięcie</button></p>}
      {cert && (
        <div className="certificate">
          <h3>Certyfikat serwera (pobrany bez danych logowania)</h3>
          {cert.changed && <Alert>Certyfikat ZMIENIŁ SIĘ względem przypiętego ({cert.pinned_sha256_display}). Ustal przyczynę przed zatwierdzeniem.</Alert>}
          <dl>
            <dt>Adres</dt><dd>{cert.host}:{cert.port}</dd>
            <dt>Podmiot</dt><dd>{cert.subject}</dd>
            <dt>Wystawca</dt><dd>{cert.issuer}</dd>
            <dt>Ważny</dt><dd>{date(cert.not_before)} – {date(cert.not_after)}</dd>
            <dt>SHA-256</dt><dd><code>{cert.sha256_display}</code></dd>
          </dl>
          {cert.publicly_trusted && !cert.changed && !cert.pinned_sha256_display
            ? <Alert kind="info">Certyfikat jest zaufany i pasuje do adresu — przypinanie nie jest potrzebne.</Alert>
            : (<>
              <p>Porównaj odcisk z wartością uzyskaną niezależnie z vCenter (np. z konsoli serwera:
                <code> /usr/lib/vmware-vmafd/bin/vecs-cli entry getcert --store MACHINE_SSL_CERT --alias __MACHINE_CERT | openssl x509 -noout -fingerprint -sha256</code>).</p>
              <button className="primary" onClick={trust}>Zaufaj temu certyfikatowi</button>
            </>)}
        </div>
      )}
      {result && (
        <Alert kind={result.missing_privileges.length ? "warn" : "info"}>
          Połączono: {result.product} (API {result.api_version}).
          {result.missing_privileges.length > 0 && <> Brakujące uprawnienia: {result.missing_privileges.join(", ")}</>}
        </Alert>
      )}
    </section>
  );
}

function Schedule() {
  const current = useLoad<any>("/schedule");
  const [value, setValue] = useState<any>(null);
  const action = useAction();
  useEffect(() => { if (current.data) setValue(current.data); }, [current.data]);
  if (!value) return null;
  return (
    <section className="card">
      <h2>Harmonogram pobierania ISO</h2>
      <label className="check"><input type="checkbox" checked={value.enabled} onChange={(e) => setValue({ ...value, enabled: e.target.checked })} /> Włączony</label>
      {["debian-netinst", "ubuntu-mini", "ubuntu-server"].map((p) => (
        <label className="check indent" key={p}><input type="checkbox" checked={value.products.includes(p)}
          onChange={(e) => setValue({ ...value, products: e.target.checked ? [...value.products, p] : value.products.filter((x: string) => x !== p) })} /> {p}</label>
      ))}
      <Field label="Co ile godzin"><input type="number" min={1} max={720} value={value.interval_hours} onChange={(e) => setValue({ ...value, interval_hours: Number(e.target.value) })} /></Field>
      <Field label="Kanał Ubuntu"><select value={value.channel} onChange={(e) => setValue({ ...value, channel: e.target.value })}><option value="lts">Najnowsze LTS</option><option value="stable">Najnowsze stabilne</option></select></Field>
      <button onClick={() => action.run(() => api("/schedule", "PUT", value))}>Zapisz harmonogram</button>
      <Alert>{action.error}</Alert>
    </section>
  );
}

function Users() {
  const users = useLoad<User[]>("/users");
  const [form, setForm] = useState({ username: "", password: "", role: "operator" });
  const action = useAction();
  const audit = useLoad<any[]>("/audit");
  return (
    <>
      <section className="card">
        <h2>Użytkownicy aplikacji</h2>
        <div className="scroll"><table><tbody>
          {users.data?.map((u) => <tr key={u.id}><td>{u.username}</td><td>{u.role === "admin" ? "administrator" : "operator"}</td><td>{u.active ? "aktywny" : "wyłączony"}</td>
            <td><button onClick={() => action.run(async () => { await api(`/users/${u.id}/toggle`, "POST"); await users.reload(); })}>{u.active ? "Wyłącz" : "Włącz"}</button></td></tr>)}
        </tbody></table></div>
        <form className="grid" onSubmit={(e) => { e.preventDefault(); action.run(async () => { await api("/users", "POST", form); setForm({ ...form, username: "", password: "" }); await users.reload(); }); }}>
          <Field label="Login"><input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} autoComplete="off" /></Field>
          <Field label="Hasło (min. 12)"><input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" /></Field>
          <Field label="Rola"><select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}><option value="operator">Operator</option><option value="admin">Administrator</option></select></Field>
          <button>Dodaj użytkownika</button>
        </form>
        <Alert>{action.error}</Alert>
      </section>
      <section className="card">
        <details><summary>Dziennik działań (ostatnie 200)</summary>
          <div className="scroll"><table><tbody>
            {audit.data?.map((row, i) => <tr key={i}><td>{date(row.at)}</td><td>{row.actor}</td><td>{row.action}</td><td className="break">{JSON.stringify(row.details)}</td></tr>)}
          </tbody></table></div>
        </details>
      </section>
    </>
  );
}

export function Settings({ user }: { user: User }) {
  if (user.role !== "admin") return <Alert kind="info">Ustawienia są dostępne tylko dla administratora.</Alert>;
  return <><Connection /><Schedule /><Users /></>;
}
