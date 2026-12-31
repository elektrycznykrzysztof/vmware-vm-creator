import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../api";
import { Alert, Field } from "../components/ui";
import { useAction, useLoad } from "../hooks";
import type { Draft, Errors, Inventory, Iso, Profile } from "../types";
import { applyProfile, emptyDraft, toProfileData } from "../wizard/draft";
import { AccountStep } from "../wizard/StepAccount";
import { HardwareStep } from "../wizard/StepHardware";
import { NetworkStep } from "../wizard/StepNetwork";
import { SystemFields } from "../wizard/StepSource";

export function Profiles() {
  const { data, error, reload } = useLoad<Profile[]>("/profiles");
  const action = useAction();
  const navigate = useNavigate();
  const use = (p: Profile) => {
    sessionStorage.setItem("vmc-draft", JSON.stringify(applyProfile(emptyDraft(), p)));
    navigate("/nowa");
  };
  return (
    <section className="card">
      <div className="row"><h2>Profile</h2><Link className="button primary" to="/profile/nowy">Nowy profil</Link></div>
      <Alert>{error || action.error}</Alert>
      <div className="grid">
        {data?.map((p) => (
          <div className="tile" key={p.id}>
            <h3>{p.name}</h3>
            <p className="muted">{p.description}</p>
            {!p.data.placement.datacenter_id && <p><span className="status needs_attention">lokalizacja do uzupełnienia</span></p>}
            <div className="actions">
              <button className="primary" onClick={() => use(p)}>Użyj</button>
              <Link className="button" to={`/profile/${p.id}`}>Edytuj</Link>
              <button onClick={() => action.run(async () => { await api(`/profiles/${p.id}/copy`, "POST"); await reload(); })}>Kopiuj</button>
              <button onClick={() => window.confirm(`Usunąć profil ${p.name}?`) && action.run(async () => { await api(`/profiles/${p.id}`, "DELETE"); await reload(); })}>Usuń</button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

export function ProfileEditor() {
  const { id } = useParams();
  const isNew = id === "nowy";
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const action = useAction();
  const navigate = useNavigate();
  const profiles = useLoad<Profile[]>("/profiles");
  const inventory = useLoad<Inventory>("/inventory");
  const isos = useLoad<Iso[]>("/isos");
  useEffect(() => {
    const found = profiles.data?.find((p) => p.id === id);
    if (found) { setDraft(applyProfile(emptyDraft(), found)); setName(found.name); setDescription(found.description); }
  }, [profiles.data, id]);
  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const props = { draft, set, errors };
  const save = () => action.run(async () => {
    setErrors({});
    try {
      await api(isNew ? "/profiles" : `/profiles/${id}`, isNew ? "POST" : "PUT", { name, description, data: toProfileData(draft) });
    } catch (e) { setErrors((e as ApiError).fields); throw e; }
    navigate("/profile");
  });
  return (
    <section className="card">
      <h2>{isNew ? "Nowy profil" : "Edycja profilu"}</h2>
      <Field label="Nazwa profilu" error={errors.name}><input value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Opis"><textarea value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <h3>System</h3>
      <div className="grid"><SystemFields {...props} isos={isos.data ?? []} /></div>
      <Alert kind="warn">{inventory.error}</Alert>
      {inventory.data && <><HardwareStep {...props} inventory={inventory.data} /><h3>Sieć</h3><NetworkStep {...props} inventory={inventory.data} profile /></>}
      <AccountStep {...props} profile />
      <Alert>{action.error}</Alert>
      <div className="actions">
        <Link className="button" to="/profile">Anuluj</Link>
        <button className="primary" disabled={action.busy || !name} onClick={save}>Zapisz</button>
      </div>
    </section>
  );
}
