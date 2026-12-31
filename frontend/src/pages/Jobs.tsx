import { useParams } from "react-router-dom";
import { api } from "../api";
import { Alert, JobTable, Status } from "../components/ui";
import { date, STAGES } from "../format";
import { useAction, useLoad } from "../hooks";
import type { Job, JobDetail } from "../types";

export function Jobs() {
  const { data, error } = useLoad<Job[]>("/jobs", 4000);
  return (
    <section className="card">
      <h2>Zadania</h2>
      <Alert>{error}</Alert>
      <JobTable jobs={data ?? []} empty="Brak zadań." />
    </section>
  );
}

const seconds = (from: string | null, to: string | null) =>
  from ? `${Math.max(0, Math.round((Date.parse(to ?? new Date().toISOString()) - Date.parse(from)) / 1000))} s` : "";

export function JobPage() {
  const { id } = useParams();
  const { data: job, error, reload } = useLoad<JobDetail>(`/jobs/${id}`, 3000);
  const action = useAction();
  if (!job) return <Alert>{error || "Ładowanie…"}</Alert>;
  const act = (path: string, body: unknown = {}) => action.run(async () => { await api(`/jobs/${job.id}/${path}`, "POST", body); await reload(); });
  const retry = () => {
    const uncertain = job.status === "needs_attention" && ["create_vm", "power_on_installer"].includes(job.stage);
    if (uncertain && !window.confirm("Czy sprawdziłeś w vCenter stan maszyny i zadań? Ponowienie może uruchomić etap drugi raz.")) return;
    act("retry", { confirmed: uncertain });
  };
  const stopped = !["queued", "running"].includes(job.status);
  return (
    <>
      <section className="card">
        <h2>{job.title}</h2>
        <p><Status value={job.status} /> · utworzył(a) {job.created_by} · {date(job.created_at)}</p>
        <Alert>{job.error}</Alert>
        {job.hint && job.error && <Alert kind="info">Wskazówka: {job.hint}</Alert>}
        <Alert>{action.error}</Alert>
        <div className="actions">
          {!stopped && <button onClick={() => act("cancel")}>Anuluj</button>}
          {["failed", "needs_attention", "cancelled"].includes(job.status) && <button className="primary" onClick={retry}>Ponów etap</button>}
          {job.kind === "deploy" && stopped && job.has_media && <button onClick={() => act("cleanup")}>Odłącz ISO i usuń pliki tymczasowe</button>}
          {job.kind === "deploy" && stopped && job.status !== "ready" && <button onClick={() => act("release")}>Zwolnij nazwę i IP (po usunięciu VM)</button>}
          {job.vm_url && <a className="button" href={job.vm_url} target="_blank" rel="noreferrer">Otwórz w vCenter</a>}
        </div>
      </section>

      {job.result && (
        <section className="card">
          <h2>Wynik</h2>
          {job.result.message ? <p>{job.result.message}</p> : (
            <dl>
              <dt>Hostname</dt><dd>{job.result.hostname}</dd>
              <dt>Adres IP</dt><dd>{job.result.ipv4?.join(", ") || "brak"}</dd>
              <dt>Brama</dt><dd>{job.result.gateway || "—"}</dd>
              <dt>DNS</dt><dd>{job.result.dns?.join(", ") || "—"}</dd>
              {Object.entries(job.result.services ?? {}).map(([name, state]) => (
                <div key={name} className="contents"><dt>Usługa {name}</dt>
                  <dd><span className={`dot ${state === "ok" ? "ok" : "bad"}`} />{state === "ok" ? "działa (potwierdzone)" : "błąd"}</dd></div>
              ))}
            </dl>
          )}
        </section>
      )}

      <section className="card">
        <h2>Etapy</h2>
        <ol className="steps">
          {job.steps.map((step) => (
            <li key={step.name} className={step.status}>
              <strong>{STAGES[step.name] ?? step.name}</strong>
              <span className="muted">
                {{ pending: "oczekuje", running: "w toku", done: "gotowe", failed: "błąd" }[step.status]} {seconds(step.started_at, step.finished_at)}
              </span>
              {step.message && step.status === "running" && <small>{step.message}</small>}
              {step.status === "running" && job.progress != null && <progress max={100} value={job.progress} />}
            </li>
          ))}
        </ol>
      </section>

      {job.kind === "deploy" && (
        <section className="card">
          <h2>Parametry (bez sekretów)</h2>
          <dl>
            <dt>Identyfikator wdrożenia</dt><dd><code>{job.id}</code></dd>
            <dt>Identyfikator VM</dt><dd><code>{job.vm_id ?? "—"}</code> {job.mac && `· MAC ${job.mac}`}</dd>
            <dt>Obraz</dt><dd>{job.params.iso?.name} (wersja {job.params.iso?.version || "?"})<br /><code>{job.params.iso?.sha256}</code></dd>
            <dt>Sprzęt</dt><dd>{job.params.hardware.cpus} vCPU · {job.params.hardware.memory_mib / 1024} GiB · {job.params.hardware.disks.map((d: any) => `${d.size_gib} GiB ${d.provisioning}`).join(", ")}</dd>
            <dt>Lokalizacja</dt><dd>{job.params.labels?.cluster} · {job.params.labels?.folder} · {job.params.labels?.network}</dd>
          </dl>
        </section>
      )}
    </>
  );
}
