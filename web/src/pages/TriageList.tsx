import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Health, type Triage } from "../api";
import { StatusBadge, timeAgo } from "../components";

export default function TriageList({ health }: { health: Health | null }) {
  const [items, setItems] = useState<Triage[]>([]);
  const [issue, setIssue] = useState("");
  const [repo, setRepo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    let alive = true;
    const load = () => api.list().then((x) => alive && setItems(x)).catch(() => {});
    load();
    const t = setInterval(load, 4000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const created = await api.create(Number(issue), repo.trim() || undefined);
      navigate(`/triages/${created._id}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const waiting = items.filter((i) => i.status === "awaiting_approval").length;

  return (
    <>
      <section className="card">
        <h1>Triage an issue</h1>
        <p className="muted">
          The agent reads the issue, searches past issues and the code through its MCP server, and drafts a
          triage. Nothing is posted until you approve it.
        </p>
        <form className="new-triage" onSubmit={submit}>
          <label>
            Repository
            <input
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder={health?.targetRepo ?? "pydantic/pydantic"}
              aria-label="Repository"
            />
          </label>
          <label>
            Issue number
            <input
              required
              inputMode="numeric"
              pattern="[0-9]+"
              value={issue}
              onChange={(e) => setIssue(e.target.value)}
              placeholder="14328"
              aria-label="Issue number"
            />
          </label>
          <button type="submit" disabled={busy || !issue}>
            {busy ? "Starting…" : "Run triage"}
          </button>
        </form>
        {error && <p className="error">{error}</p>}
      </section>

      <section className="card">
        <div className="row-between">
          <h2>Recent triages</h2>
          {waiting > 0 && <span className="pill">{waiting} awaiting approval</span>}
        </div>
        {items.length === 0 ? (
          <p className="muted">No triages yet.</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Issue</th>
                <th>Status</th>
                <th>Duplicates</th>
                <th>Labels</th>
                <th>Started</th>
              </tr>
            </thead>
            <tbody>
              {items.map((t) => (
                <tr key={t._id}>
                  <td>
                    <Link to={`/triages/${t._id}`}>
                      {t.repo}#{t.issueNumber}
                    </Link>
                    <div className="muted small">{t.issue?.title ?? t.error ?? ""}</div>
                  </td>
                  <td>
                    <StatusBadge status={t.status} />
                  </td>
                  <td>{t.result?.duplicates?.map((d) => `#${d.number}`).join(", ") || "–"}</td>
                  <td>{t.result?.labels?.join(", ") || "–"}</td>
                  <td className="muted">{timeAgo(t.createdAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
