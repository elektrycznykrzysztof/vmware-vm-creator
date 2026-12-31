import { Link } from "react-router-dom";
import { Alert, JobTable } from "../components/ui";
import { date } from "../format";
import { useLoad } from "../hooks";
import type { Job } from "../types";

export function Dashboard() {
  const vcenter = useLoad<any>("/vcenter", 15000);
  const jobs = useLoad<Job[]>("/jobs", 4000);
  const active = jobs.data?.filter((j) => ["queued", "running"].includes(j.status)) ?? [];
  const recent = jobs.data?.filter((j) => j.kind === "deploy" && !["queued", "running"].includes(j.status)).slice(0, 8) ?? [];
  const v = vcenter.data;
  return (
    <>
      <section className="card row">
        <div>
          <h2>Połączenie z vCenter</h2>
          {v && (
            <p>
              <span className={`dot ${v.status === "ok" ? "ok" : "bad"}`} />
              {v.configured ? `${v.host} — ${v.status === "ok" ? "połączono" : v.status_message || "nie przetestowano"}` : "Nie skonfigurowano"}
              {v.api_version && ` · API ${v.api_version}`}
              {v.checked_at && <span className="muted"> · sprawdzono {date(v.checked_at)}</span>}
            </p>
          )}
          <Alert>{vcenter.error}</Alert>
        </div>
        <Link className="button primary" to="/nowa">Utwórz VM</Link>
      </section>
      <section className="card">
        <h2>Aktywne zadania</h2>
        <Alert>{jobs.error}</Alert>
        <JobTable jobs={active} empty="Brak aktywnych zadań." />
      </section>
      <section className="card">
        <h2>Ostatnie wdrożenia</h2>
        <JobTable jobs={recent} empty="Nie ma jeszcze wdrożeń." />
      </section>
    </>
  );
}
