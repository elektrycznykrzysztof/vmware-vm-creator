import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { date, STAGES, STATUS } from "../format";
import type { Job } from "../types";

export function Field({ label, error, hint, children }: { label: string; error?: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className={`field${error ? " invalid" : ""}`}>
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
      {error && <small className="error" role="alert">{error}</small>}
    </label>
  );
}

export function Select({ value, onChange, options, placeholder = "— wybierz —", disabled }: {
  value: string; onChange: (value: string) => void; options: [string, string][]; placeholder?: string; disabled?: boolean;
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
      <option value="">{placeholder}</option>
      {value && !options.some(([id]) => id === value) && <option value={value}>⚠ zasób niedostępny — wybierz ponownie</option>}
      {options.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
    </select>
  );
}

export const Alert = ({ children, kind = "error" }: { children: ReactNode; kind?: "error" | "warn" | "info" }) =>
  children ? <div className={`alert ${kind}`} role={kind === "error" ? "alert" : "status"}>{children}</div> : null;

export const Status = ({ value }: { value: string }) => <span className={`status ${value}`}>{STATUS[value] ?? value}</span>;

export function JobTable({ jobs, empty }: { jobs: Job[]; empty: string }) {
  if (!jobs.length) return <p className="muted">{empty}</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr><th>Nazwa</th><th>Stan</th><th>Etap</th><th>Adres IP</th><th>Utworzono</th></tr></thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.id}>
              <td><Link to={`/zadania/${job.id}`}>{job.title}</Link></td>
              <td><Status value={job.status} /></td>
              <td>{STAGES[job.stage] ?? "—"}{job.progress != null && ` (${job.progress}%)`}</td>
              <td>{job.ip.join(", ") || "—"}</td>
              <td>{date(job.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
