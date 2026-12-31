import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, uploadIso } from "../api";
import { Alert, Field } from "../components/ui";
import { bytes, date } from "../format";
import { useAction, useLoad } from "../hooks";
import type { Iso, User } from "../types";

const PRODUCTS: Record<string, [string, string]> = {
  "debian-netinst": ["Debian Stable netinst", "Domyślna ścieżka automatycznej instalacji minimalnego Debiana bez pulpitu."],
  "ubuntu-mini": ["Ubuntu Mini ISO", "Instalacja interaktywna. VM wymaga DHCP i dostępu HTTP/HTTPS do serwerów Ubuntu."],
  "ubuntu-server": ["Ubuntu Server Live", "Automatyczna instalacja (Subiquity) wariantu minimalnego odczytanego z ISO."],
};

function Upload({ done }: { done: () => void }) {
  const [percent, setPercent] = useState<number | null>(null);
  const [error, setError] = useState("");
  const abort = useRef<() => void>(() => {});
  const start = async (file: File) => {
    setError("");
    setPercent(0);
    const upload = uploadIso(file, setPercent);
    abort.current = upload.abort;
    try { await upload.promise; done(); } catch (e) { setError((e as Error).message); }
    setPercent(null);
  };
  return (
    <div>
      <Field label="Prześlij własny plik ISO">
        <input type="file" accept=".iso" disabled={percent !== null}
          onChange={(e) => { const file = e.target.files?.[0]; if (file) start(file); e.target.value = ""; }} />
      </Field>
      {percent !== null && <p><progress max={100} value={percent} /> {percent}% {percent === 100 && "— weryfikacja…"} <button onClick={() => abort.current()}>Anuluj</button></p>}
      <Alert>{error}</Alert>
    </div>
  );
}

export function Isos({ user }: { user: User }) {
  const { data, error, reload } = useLoad<Iso[]>("/isos", 10000);
  const action = useAction();
  const [channel, setChannel] = useState("lts");
  const [updates, setUpdates] = useState<any[] | null>(null);
  const [queued, setQueued] = useState("");
  const admin = user.role === "admin";
  const act = (path: string, method = "POST") => action.run(async () => { await api(path, method); await reload(); });
  return (
    <>
      <section className="card">
        <h2>Pobieranie z oficjalnych źródeł (amd64)</h2>
        <Field label="Kanał Ubuntu">
          <select value={channel} onChange={(e) => { setChannel(e.target.value); setUpdates(null); }}>
            <option value="lts">Najnowsze LTS</option><option value="stable">Najnowsze stabilne</option>
          </select>
        </Field>
        <button disabled={action.busy} onClick={() => action.run(async () => setUpdates(await api(`/updates?channel=${channel}`)))}>Sprawdź aktualizacje</button>
        <div className="grid">
          {Object.entries(PRODUCTS).map(([id, [name, description]]) => {
            const info = updates?.find((u) => u.product === id);
            return (
              <div className="tile" key={id}>
                <h3>{name}</h3>
                <p className="muted">{description}</p>
                {info && (info.error ? <Alert kind="warn">{info.error}</Alert> : <p>{info.filename} {info.present ? "— już w bibliotece" : "— dostępne"}</p>)}
                <button onClick={() => action.run(async () => setQueued((await api("/downloads", "POST", { product: id, channel })).job_id))}>Pobierz najnowszy</button>
              </div>
            );
          })}
        </div>
        {queued && <Alert kind="info">Pobieranie dodano do kolejki. <Link to={`/zadania/${queued}`}>Pokaż postęp</Link></Alert>}
      </section>
      <section className="card">
        <h2>Biblioteka</h2>
        <Upload done={reload} />
        <Alert>{error || action.error}</Alert>
        {data?.length === 0 && <p className="muted">Biblioteka jest pusta.</p>}
        {data?.map((iso) => (
          <article className="iso" key={iso.id}>
            <h3>{iso.name} {iso.pinned && <span className="status ready">przypięta wersja</span>}</h3>
            <p>{iso.distribution} {iso.version} · {iso.variant} · {iso.architecture || "?"} · {bytes(iso.size)} · {date(iso.created_at)}</p>
            <p className="muted break">Źródło: {iso.source}<br />SHA-256: <code>{iso.sha256}</code></p>
            <p>
              Suma: <b>{iso.checksum_status === "ok" ? "zgodna z manifestem" : "niesprawdzona"}</b> · Pochodzenie: <b>
              {{ signed: "potwierdzone podpisem dystrybucji", admin: "zaufane decyzją administratora", unconfirmed: "niepotwierdzone" }[iso.origin_status]}</b>
              <br />Tryby: ręczny{iso.modes.automatic ? ", automatyczny" : ""}
              {iso.install_sources.length > 0 && ` · warianty: ${iso.install_sources.map((s) => s.id).join(", ")}`}
              {!iso.modes.automatic && <><br /><span className="muted">{iso.modes.reason}</span></>}
            </p>
            <div className="actions">
              {iso.origin_status !== "signed" && <button onClick={() => act(`/isos/${iso.id}/verify`)}>Zweryfikuj z manifestem</button>}
              {admin && iso.origin_status !== "signed" && <button onClick={() => (iso.origin_status === "admin" || window.confirm("Potwierdzasz, że pochodzenie pliku zostało niezależnie sprawdzone?")) && act(`/isos/${iso.id}/trust`)}>{iso.origin_status === "admin" ? "Cofnij zaufanie" : "Oznacz jako zaufany"}</button>}
              {admin && <button onClick={() => act(`/isos/${iso.id}/pin`)}>{iso.pinned ? "Odepnij" : "Przypnij wersję"}</button>}
              {admin && <button disabled={iso.in_use} title={iso.in_use ? "Obraz jest w użyciu" : ""} onClick={() => window.confirm(`Usunąć ${iso.name}?`) && act(`/isos/${iso.id}`, "DELETE")}>Usuń</button>}
            </div>
          </article>
        ))}
      </section>
    </>
  );
}
