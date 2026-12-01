import { useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api, type Health } from "./api";
import Evals from "./pages/Evals";
import TriageDetail from "./pages/TriageDetail";
import TriageList from "./pages/TriageList";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <div className="shell">
      <header className="topbar">
        <NavLink to="/" className="brand">
          Triage Agent
        </NavLink>
        <nav>
          <NavLink to="/" end>
            Triages
          </NavLink>
          <NavLink to="/evals">Evals</NavLink>
        </nav>
        <div className="health" aria-label="service status">
          <Dot ok={health?.db} label="MongoDB" />
          <Dot ok={health?.agent} label="Agent" />
          {health?.postRepo && <span className="muted">posts to {health.postRepo}</span>}
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<TriageList health={health} />} />
          <Route path="/triages/:id" element={<TriageDetail health={health} />} />
          <Route path="/evals" element={<Evals />} />
        </Routes>
      </main>
    </div>
  );
}

function Dot({ ok, label }: { ok?: boolean; label: string }) {
  return (
    <span className="dot-label">
      <span className={`dot ${ok ? "ok" : "bad"}`} /> {label}
    </span>
  );
}
