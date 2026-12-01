import { Router, type Request, type Response } from "express";
import mongoose from "mongoose";
import { z } from "zod";
import { AgentError, type AgentClient, type AgentSnapshot } from "../agentClient.js";
import { Triage } from "../models/Triage.js";

const repoPattern = /^[\w.-]+\/[\w.-]+$/;

const createBody = z.object({
  issueNumber: z.coerce.number().int().positive(),
  repo: z.string().regex(repoPattern, "repo must look like owner/name").optional(),
});

const decisionBody = z.object({
  action: z.enum(["approve", "reject"]),
  reply: z.string().trim().min(1).max(10000).optional(),
  labels: z.array(z.string().max(100)).max(10).optional(),
});

// Copy the agent's snapshot onto the Mongo document.
function applySnapshot(snap: AgentSnapshot) {
  const status = snap.status === "not_found" || snap.status === "running" ? "failed" : snap.status;
  return {
    status,
    issue: snap.issue,
    candidates: snap.candidates ?? [],
    files: snap.files ?? [],
    result: snap.result ?? undefined,
    decision: snap.decision ?? undefined,
    post: snap.post ?? undefined,
    trace: snap.trace ?? [],
    outputPath: snap.output_path ?? undefined,
    error: snap.error ?? (snap.status === "not_found" ? "Agent lost this run." : undefined),
  };
}

function badRequest(res: Response, error: z.ZodError) {
  return res.status(400).json({ error: "Invalid request", issues: error.issues.map((i) => i.message) });
}

async function findOr404(req: Request, res: Response) {
  const id = String(req.params.id);
  if (!mongoose.isValidObjectId(id)) {
    res.status(404).json({ error: "Not found" });
    return null;
  }
  const doc = await Triage.findById(id);
  if (!doc) res.status(404).json({ error: "Not found" });
  return doc;
}

export function triageRouter(agent: AgentClient, defaultRepo: () => string) {
  const r = Router();

  r.get("/", async (req, res) => {
    const filter: Record<string, unknown> = {};
    if (typeof req.query.status === "string") filter.status = req.query.status;
    const docs = await Triage.find(filter)
      .sort({ createdAt: -1 })
      .limit(100)
      .select("repo issueNumber status issue.title result.duplicates result.labels error createdAt updatedAt")
      .lean();
    res.json(docs);
  });

  r.get("/:id", async (req, res) => {
    const doc = await findOr404(req, res);
    if (doc) res.json(doc);
  });

  // Start a triage. Responds immediately (202); the agent runs in the background and the
  // dashboard polls GET /:id until the status leaves "running".
  r.post("/", async (req, res) => {
    const parsed = createBody.safeParse(req.body);
    if (!parsed.success) return badRequest(res, parsed.error);
    const repo = parsed.data.repo ?? defaultRepo();
    const doc = await Triage.create({ repo, issueNumber: parsed.data.issueNumber, status: "running" });
    res.status(202).json(doc);

    const id = String(doc._id);
    agent
      .triage({ issue_number: parsed.data.issueNumber, repo, thread_id: id })
      .then((snap) => Triage.findByIdAndUpdate(id, applySnapshot(snap)))
      .catch((err: Error) => Triage.findByIdAndUpdate(id, { status: "failed", error: err.message }));
  });

  // The human decision. Only allowed while the run is paused for approval.
  r.post("/:id/decision", async (req, res) => {
    const parsed = decisionBody.safeParse(req.body);
    if (!parsed.success) return badRequest(res, parsed.error);
    const id = String(req.params.id);
    if (!mongoose.isValidObjectId(id)) return res.status(404).json({ error: "Not found" });

    // Atomic claim: two clicks (or two reviewers) cannot both resume the same run.
    const claimed = await Triage.findOneAndUpdate(
      { _id: id, status: "awaiting_approval" },
      { status: parsed.data.action === "approve" ? "posting" : "rejected" },
      { returnDocument: "after" },
    );
    if (!claimed) {
      const exists = await Triage.exists({ _id: id });
      return res.status(exists ? 409 : 404).json({ error: exists ? "This triage is not awaiting approval." : "Not found" });
    }
    try {
      const snap = await agent.decide(id, { ...parsed.data, reviewer: "dashboard" });
      const updated = await Triage.findByIdAndUpdate(id, applySnapshot(snap), { returnDocument: "after" });
      res.json(updated);
    } catch (err) {
      const status = err instanceof AgentError && err.status === 409 ? 409 : 502;
      // Put it back so the reviewer can retry.
      await Triage.findByIdAndUpdate(id, { status: "awaiting_approval", error: (err as Error).message });
      res.status(status).json({ error: (err as Error).message });
    }
  });

  return r;
}
