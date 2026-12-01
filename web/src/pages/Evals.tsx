import { useEffect, useState } from "react";
import { api, type EvalItem, type EvalRun } from "../api";
import { pct } from "../components";

export default function Evals() {
  const [runs, setRuns] = useState<EvalRun[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [items, setItems] = useState<EvalItem[]>([]);

  useEffect(() => {
    api.evals().then(setRuns).catch(() => setRuns([]));
  }, []);

  async function toggle(file: string) {
    if (open === file) return setOpen(null);
    setOpen(file);
    setItems((await api.evalRun(file)).items);
  }

  return (
    <section className="card">
      <h1>Eval runs</h1>
      <p className="muted">
        Real closed pydantic issues whose duplicate is known (GitHub's <code>duplicateOf</code>). The agent only sees
        issues created before each one, with its labels hidden. Produce runs with{" "}
        <code>uv run python -m eval.run_eval --agent graph|baseline</code>.
      </p>
      {runs === null ? (
        <p className="muted">Loading…</p>
      ) : runs.length === 0 ? (
        <p className="muted">No eval results yet.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Run</th>
              <th>Agent</th>
              <th>N</th>
              <th title="true duplicate is the top prediction">Dup hit@1</th>
              <th title="true duplicate is in the top 3 predictions">Dup hit@3</th>
              <th title="search surfaced the true duplicate at all">Retrieval</th>
              <th>Label P</th>
              <th>Label R</th>
              <th>Tokens</th>
              <th>Errors</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.file} className="clickable" onClick={() => toggle(r.file)}>
                <td>
                  {r.label || r.file}
                  <div className="muted small">
                    {r.model} · {new Date(r.created_at).toLocaleString()}
                  </div>
                </td>
                <td>{r.agent}</td>
                <td>{r.summary.n}</td>
                <td>{pct(r.summary["hit@1"])}</td>
                <td>
                  <strong>{pct(r.summary["hit@3"])}</strong>
                </td>
                <td>{pct(r.summary.retrieval_recall)}</td>
                <td>{pct(r.summary.label_precision)}</td>
                <td>{pct(r.summary.label_recall)}</td>
                <td>{r.summary.avg_tokens?.toLocaleString() ?? "–"}</td>
                <td>{r.summary.errors}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {open && (
        <>
          <h2>Items in {open}</h2>
          <table className="table">
            <thead>
              <tr>
                <th>Issue</th>
                <th>True duplicate</th>
                <th>Predicted</th>
                <th>Gold labels</th>
                <th>Predicted labels</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => (
                <tr key={i.number} className={i["hit@3"] ? "hit" : "miss"}>
                  <td>#{i.number}</td>
                  <td>#{i.duplicate_of}</td>
                  <td>{i.error ? <span className="error">{i.error}</span> : i.predicted_duplicates.map((n) => `#${n}`).join(", ") || "–"}</td>
                  <td>{i.gold_labels.join(", ")}</td>
                  <td>{i.predicted_labels.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
