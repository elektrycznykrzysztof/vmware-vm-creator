import { useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { Alert, Field } from "./components/ui";
import { useAction } from "./hooks";
import { Dashboard } from "./pages/Dashboard";
import { Isos } from "./pages/Isos";
import { JobPage, Jobs } from "./pages/Jobs";
import { ProfileEditor, Profiles } from "./pages/Profiles";
import { Settings } from "./pages/Settings";
import type { User } from "./types";
import { Wizard } from "./wizard/Wizard";

function Login({ onLogin }: { onLogin: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { run, error, busy } = useAction();
  return (
    <main className="login">
      <h1>Kreator maszyn VMware</h1>
      <form onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/auth/login", "POST", { username, password }); onLogin(); }); }}>
        <Field label="Login"><input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required /></Field>
        <Field label="Hasło"><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required /></Field>
        <Alert>{error}</Alert>
        <button className="primary" disabled={busy}>Zaloguj</button>
      </form>
    </main>
  );
}

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const load = () => api<User>("/auth/me").then(setUser).catch(() => setUser(null));
  useEffect(() => {
    load();
    const logout = () => setUser(null);
    window.addEventListener("unauthenticated", logout);
    return () => window.removeEventListener("unauthenticated", logout);
  }, []);
  if (user === undefined) return <p className="login">Ładowanie…</p>;
  if (user === null) return <Login onLogin={load} />;
  const links = [["/", "Start"], ["/obrazy", "Obrazy ISO"], ["/profile", "Profile"], ["/zadania", "Zadania"], ["/ustawienia", "Ustawienia"]];
  return (
    <>
      {user.simulation && <div className="simulation">TRYB SYMULACJI — żadne operacje nie trafiają do vCenter</div>}
      <header>
        <strong>Kreator VM</strong>
        <nav>{links.map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}</nav>
        <button onClick={() => api("/auth/logout", "POST").then(() => setUser(null))}>Wyloguj ({user.username})</button>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/nowa" element={<Wizard />} />
          <Route path="/obrazy" element={<Isos user={user} />} />
          <Route path="/profile" element={<Profiles />} />
          <Route path="/profile/:id" element={<ProfileEditor />} />
          <Route path="/zadania" element={<Jobs />} />
          <Route path="/zadania/:id" element={<JobPage />} />
          <Route path="/ustawienia" element={<Settings user={user} />} />
          <Route path="*" element={<p>Nie ma takiej strony.</p>} />
        </Routes>
      </main>
    </>
  );
}
