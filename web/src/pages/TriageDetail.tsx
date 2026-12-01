import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type Health, type Triage } from "../api";
import { pct, StatusBadge } from "../components";

const ACTIVE = new Set(["running", "posting"]);

export default function TriageDetail({ health }: { health: Health | null }) {
  const { id = "" } = useParams();
  const [t, setT] = useState<Triage | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reply, setReply] = useState("");
  const [labels, setLabels] = useState<string[]>([]);
  const [newLabel, setNewLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Poll while the agent is working.
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const doc = await api.get(id);
        if (!alive) return;
        setT(doc);
        if (ACTIVE.has(doc.status)) timer = setTimeout(load, 1500);
      } catch (e) {
        if (alive) setLoadError((e as Error).message);
      }
    };
    load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [id]);

  // Seed the editable reply/labels once the draft arrives.
  useEffect(() => {
    if (t?.result && t.status === "awaiting_approval") {
      setReply((r) => r || t.result!.reply);
      setLabels((l) => (l.length ? l : t.result!.labels));
    }
  }, [t?.status, t?.result]);

  async function decide(action: "approve" | "reject") {
    if (!t) return;
    setBusy(true);
    setActionError(null);
    try {
      setT(await api.decide(t._id, action === "approve" ? { action, reply, labels } : { action }));
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (loadError) return <p className="error">{loadError}</p>;
  if (!t) return <p className="muted">Loading…</p>;

  const r = t.result;
  const titles = new Map(t.candidates.map((c) => [c.number, c.title]));
  const editable = t.status === "awaiting_approval";
  const tokens = t.trace.reduce((sum, e) => sum + (e.usage?.total_tokens ?? 0), 0);

  return (
    <>
      <p>
        <Link to="/">← All triages</Link>
      </p>
      <section className="card">
        <div className="row-between">
          <div>
            <h1>
              {t.repo}#{t.issueNumber}
            </h1>
            {t.issue && (
              <a href={t.issue.url} target="_blank" rel="noreferrer">
                {t.issue.title}
              </a>
            )}
          </div>
          <StatusBadge status={t.status} />
        </div>
        {t.status === "running" && (
          <p className="muted">
            The agent is reading the issue, searching for duplicates and related code, and drafting a reply…
          </p>
        )}
        {t.error && t.status === "failed" && <p className="error">{t.error}</p>}
        {t.issue?.body && (
          <details>
            <summary>Issue text</summary>
            <pre className="issue-body">{t.issue.body}</pre>
          </details>
        )}
      </section>

      {r && (
        <div className="grid">
          <section className="card">
            <h2>Summary</h2>
            <p>{r.summary}</p>

            <h2>Likely duplicates</h2>
            {r.duplicates.length === 0 ? (
              <p className="muted">None found.</p>
            ) : (
              <ul className="dupes">
                {r.duplicates.map((d) => (
                  <li key={d.number} data-testid="duplicate">
                    <div className="row-between">
                      <a href={`https://github.com/${t.repo}/issues/${d.number}`} target="_blank" rel="noreferrer">
                        #{d.number} {titles.get(d.number) ?? ""}
                      </a>
                      <span className="conf">{pct(d.confidence)}</span>
                    </div>
                    <div className="bar">
                      <span style={{ width: pct(d.confidence) }} />
                    </div>
                    <p className="muted small">{d.reason}</p>
                  </li>
                ))}
              </ul>
            )}

            <h2>Files probably involved</h2>
            {r.files.length === 0 ? (
              <p className="muted">None found.</p>
            ) : (
              <ul className="files">
                {r.files.map((f) => (
                  <li key={f.path}>
                    <a href={`https://github.com/${t.repo}/blob/HEAD/${f.path}`} target="_blank" rel="noreferrer">
                      <code>{f.path}</code>
                    </a>
                    <div className="muted small">{f.reason}</div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card">
            <h2>Labels</h2>
            <div className="chips">
              {(editable ? labels : t.decision?.labels ?? r.labels).map((l) => (
                <span className="chip" key={l}>
                  {l}
                  {editable && (
                    <button aria-label={`remove ${l}`} onClick={() => setLabels(labels.filter((x) => x !== l))}>
                      ×
                    </button>
                  )}
                </span>
              ))}
              {editable && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const v = newLabel.trim();
                    if (v && !labels.includes(v)) setLabels([...labels, v]);
                    setNewLabel("");
                  }}
                >
                  <input
                    className="chip-input"
                    value={newLabel}
                    onChange={(e) => setNewLabel(e.target.value)}
                    placeholder="+ label"
                    aria-label="Add label"
                  />
                </form>
              )}
            </div>

            <h2>Reply</h2>
            {editable ? (
              <textarea
                aria-label="Reply"
                value={reply}
                onChange={(e) => setReply(e.target.value)}
                rows={9}
              />
            ) : (
              <pre className="reply">{t.decision?.reply ?? r.reply}</pre>
            )}

            {editable && (
              <div className="actions">
                <button disabled={busy || !reply.trim()} onClick={() => decide("approve")}>
                  {busy ? "Working…" : `Approve & post${health?.postRepo ? ` to ${health.postRepo}` : ""}`}
                </button>
                <button className="secondary" disabled={busy} onClick={() => decide("reject")}>
                  Reject
                </button>
              </div>
            )}
            {actionError && <p className="error">{actionError}</p>}

            {t.status === "posted" && t.post?.url && (
              <p className="success">
                Posted to {t.post.posted_to}:{" "}
                <a href={t.post.url} target="_blank" rel="noreferrer">
                  {t.post.url}
                </a>
              </p>
            )}
            {t.status === "post_failed" && <p className="error">Posting failed: {t.post?.error}</p>}
            {t.status === "rejected" && <p className="muted">Rejected. Nothing was posted.</p>}
          </section>
        </div>
      )}

      {t.candidates.length > 0 && (
        <section className="card">
          <details>
            <summary>
              {t.candidates.length} {t.candidates.length === 1 ? "issue" : "issues"} the agent considered
            </summary>
            <ul className="compact">
              {t.candidates.map((c) => (
                <li key={c.number}>
                  <a href={c.url} target="_blank" rel="noreferrer">
                    #{c.number}
                  </a>{" "}
                  {c.title} <span className="muted small">({c.state})</span>
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}

      {t.trace.length > 0 && (
        <section className="card">
          <h2>Agent trace</h2>
          <p className="muted small">
            {t.trace.length} steps · {tokens.toLocaleString()} tokens ·{" "}
            {(t.trace.reduce((s, e) => s + e.ms, 0) / 1000).toFixed(1)}s in nodes
          </p>
          <table className="table trace">
            <thead>
              <tr>
                <th>Step</th>
                <th>ms</th>
                <th>Tokens</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {t.trace.map((e, i) => {
                const { ts, node, ms, usage, thread_id, ...rest } = e;
                void ts;
                void thread_id;
                return (
                  <tr key={i}>
                    <td>
                      <code>{node}</code>
                    </td>
                    <td>{ms}</td>
                    <td>{usage?.total_tokens ?? ""}</td>
                    <td className="small">
                      <code>{JSON.stringify(rest)}</code>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
