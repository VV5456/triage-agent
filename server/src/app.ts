import cors from "cors";
import express, { type NextFunction, type Request, type Response } from "express";
import mongoose from "mongoose";
import type { AgentClient } from "./agentClient.js";
import { evalRouter } from "./routes/evals.js";
import { triageRouter } from "./routes/triages.js";

export interface AppOptions {
  agent: AgentClient;
  defaultRepo: string;
  evalResultsDir: string;
}

export function createApp({ agent, defaultRepo, evalResultsDir }: AppOptions) {
  const app = express();
  app.use(cors());
  app.use(express.json({ limit: "100kb" }));

  app.get("/api/health", async (_req, res) => {
    const agentHealth = await agent.health().catch(() => null);
    res.json({
      ok: true,
      db: mongoose.connection.readyState === 1,
      agent: Boolean(agentHealth?.ok),
      targetRepo: agentHealth?.target_repo ?? defaultRepo,
      postRepo: agentHealth?.post_repo ?? null,
    });
  });

  app.use("/api/triages", triageRouter(agent, () => defaultRepo));
  app.use("/api/evals", evalRouter(evalResultsDir));

  app.use((_req, res) => res.status(404).json({ error: "Not found" }));
  app.use((err: Error, _req: Request, res: Response, _next: NextFunction) => {
    console.error(err);
    res.status(500).json({ error: "Internal error" });
  });
  return app;
}
