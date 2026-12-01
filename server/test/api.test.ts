import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import request from "supertest";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentClient, AgentSnapshot, Decision } from "../src/agentClient.js";
import { AgentError } from "../src/agentClient.js";
import { createApp } from "../src/app.js";
import { connectDb } from "../src/db.js";
import { Triage } from "../src/models/Triage.js";

function fakeAgent(): AgentClient & { decisions: Decision[]; triageImpl: AgentClient["triage"] } {
  const fa = {
    decisions: [] as Decision[],
    health: async () => ({ ok: true, target_repo: "pydantic/pydantic", post_repo: "me/sandbox" }),
    triageImpl: (async ({ thread_id, issue_number }) => ({
      thread_id,
      status: "awaiting_approval",
      issue: { number: issue_number, title: "Strict Optional bug" },
      candidates: [{ number: 42, title: "Older one" }],
      result: { summary: "s", duplicates: [{ number: 42, reason: "same", confidence: 0.9 }], labels: ["bug V2"], files: [], reply: "Thanks!" },
      trace: [{ node: "analyze", ms: 10 }],
    })) as AgentClient["triage"],
    triage: (input: Parameters<AgentClient["triage"]>[0]) => fa.triageImpl(input),
    decide: async (thread_id: string, d: Decision): Promise<AgentSnapshot> => {
      fa.decisions.push(d);
      return {
        thread_id,
        status: d.action === "approve" ? "posted" : "rejected",
        decision: d as unknown as Record<string, unknown>,
        post: d.action === "approve" ? { posted_to: "me/sandbox", url: "https://github.com/me/sandbox/issues/1" } : null,
        trace: [{ node: "analyze" }, { node: "review" }, { node: "save" }],
      };
    },
  };
  return fa;
}

let stop: () => Promise<void>;
let agent: ReturnType<typeof fakeAgent>;
let app: ReturnType<typeof createApp>;
let evalDir: string;

async function waitForStatus(id: string, status: string) {
  for (let i = 0; i < 50; i++) {
    const doc = await Triage.findById(id).lean<{ status: string }>();
    if (doc?.status === status) return;
    await new Promise((r) => setTimeout(r, 20));
  }
  throw new Error(`status never became ${status}`);
}

beforeAll(async () => {
  stop = await connectDb(undefined);
  evalDir = await mkdtemp(path.join(tmpdir(), "evals-"));
  await writeFile(
    path.join(evalDir, "20261201T000000Z_graph.json"),
    JSON.stringify({ agent: "graph", label: "v1", model: "m", created_at: "2026-12-01", summary: { "hit@3": 0.5 }, items: [{ number: 1 }] }),
  );
}, 120_000);

afterAll(async () => stop?.());

beforeEach(async () => {
  await Triage.deleteMany({});
  agent = fakeAgent();
  app = createApp({ agent, defaultRepo: "pydantic/pydantic", evalResultsDir: evalDir });
});

describe("triage API", () => {
  it("health reports db and agent", async () => {
    const res = await request(app).get("/api/health");
    expect(res.body).toMatchObject({ ok: true, db: true, agent: true, postRepo: "me/sandbox" });
  });

  it("validates input", async () => {
    expect((await request(app).post("/api/triages").send({ issueNumber: -3 })).status).toBe(400);
    expect((await request(app).post("/api/triages").send({ issueNumber: 3, repo: "not a repo" })).status).toBe(400);
    expect((await request(app).get("/api/triages/123")).status).toBe(404);
  });

  it("starts a run, then stores the paused result", async () => {
    const res = await request(app).post("/api/triages").send({ issueNumber: 101 });
    expect(res.status).toBe(202);
    expect(res.body).toMatchObject({ repo: "pydantic/pydantic", issueNumber: 101, status: "running" });
    await waitForStatus(res.body._id, "awaiting_approval");
    const doc = (await request(app).get(`/api/triages/${res.body._id}`)).body;
    expect(doc.result.duplicates[0].number).toBe(42);
    const list = (await request(app).get("/api/triages")).body;
    expect(list).toHaveLength(1);
    expect(list[0].trace).toBeUndefined(); // list view stays small
  });

  it("approve posts once; a second decision is refused", async () => {
    const { body } = await request(app).post("/api/triages").send({ issueNumber: 101 });
    await waitForStatus(body._id, "awaiting_approval");
    const approved = await request(app)
      .post(`/api/triages/${body._id}/decision`)
      .send({ action: "approve", reply: "Edited", labels: ["bug V2"] });
    expect(approved.status).toBe(200);
    expect(approved.body.status).toBe("posted");
    expect(approved.body.post.posted_to).toBe("me/sandbox");
    expect(agent.decisions).toEqual([{ action: "approve", reply: "Edited", labels: ["bug V2"], reviewer: "dashboard" }]);

    const again = await request(app).post(`/api/triages/${body._id}/decision`).send({ action: "approve" });
    expect(again.status).toBe(409);
    expect(agent.decisions).toHaveLength(1);
  });

  it("concurrent approvals only resume the agent once", async () => {
    const { body } = await request(app).post("/api/triages").send({ issueNumber: 101 });
    await waitForStatus(body._id, "awaiting_approval");
    const [a, b] = await Promise.all([
      request(app).post(`/api/triages/${body._id}/decision`).send({ action: "approve" }),
      request(app).post(`/api/triages/${body._id}/decision`).send({ action: "approve" }),
    ]);
    expect([a.status, b.status].sort()).toEqual([200, 409]);
    expect(agent.decisions).toHaveLength(1);
  });

  it("reject never posts", async () => {
    const { body } = await request(app).post("/api/triages").send({ issueNumber: 101 });
    await waitForStatus(body._id, "awaiting_approval");
    const res = await request(app).post(`/api/triages/${body._id}/decision`).send({ action: "reject" });
    expect(res.body.status).toBe("rejected");
    expect(res.body.post).toBeUndefined();
  });

  it("agent failures are recorded, and a failed decision can be retried", async () => {
    agent.triageImpl = async () => {
      throw new Error("agent down");
    };
    const { body } = await request(app).post("/api/triages").send({ issueNumber: 5 });
    await waitForStatus(body._id, "failed");
    expect((await Triage.findById(body._id).lean<{ error: string }>())!.error).toContain("agent down");

    const doc = await Triage.create({ repo: "a/b", issueNumber: 1, status: "awaiting_approval" });
    const decide = vi.spyOn(agent, "decide").mockRejectedValueOnce(new AgentError("boom", 500));
    const res = await request(app).post(`/api/triages/${doc._id}/decision`).send({ action: "approve" });
    expect(res.status).toBe(502);
    expect((await Triage.findById(doc._id).lean<{ status: string }>())!.status).toBe("awaiting_approval");
    decide.mockRestore();
  });
});

describe("eval API", () => {
  it("lists runs and returns one, without path traversal", async () => {
    const runs = (await request(app).get("/api/evals")).body;
    expect(runs).toEqual([
      { file: "20261201T000000Z_graph.json", agent: "graph", label: "v1", model: "m", created_at: "2026-12-01", summary: { "hit@3": 0.5 } },
    ]);
    expect((await request(app).get("/api/evals/20261201T000000Z_graph.json")).body.items).toHaveLength(1);
    expect((await request(app).get("/api/evals/..%2F..%2Fpackage.json")).status).toBe(404);
  });
});
