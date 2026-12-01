import { config } from "dotenv";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { httpAgentClient } from "./agentClient.js";
import { createApp } from "./app.js";
import { connectDb } from "./db.js";
import { Triage } from "./models/Triage.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
config({ path: path.join(root, ".env"), quiet: true });

const port = Number(process.env.PORT ?? 4000);
const agentUrl = process.env.AGENT_URL ?? "http://127.0.0.1:8001";

// MONGODB_MEMORY=1 forces the in-memory database (used by the E2E tests).
await connectDb(process.env.MONGODB_MEMORY === "1" ? undefined : process.env.MONGODB_URI);

// Runs are executed in-process; anything still "running" was cut off by a restart.
await Triage.updateMany(
  { status: { $in: ["running", "posting"] } },
  { status: "failed", error: "Interrupted by a server restart." },
);

const app = createApp({
  agent: httpAgentClient(agentUrl),
  defaultRepo: process.env.TARGET_REPO ?? "pydantic/pydantic",
  evalResultsDir: process.env.EVAL_RESULTS_DIR ?? path.join(root, "eval", "results"),
});

app.listen(port, "127.0.0.1", () => {
  console.log(`API on http://127.0.0.1:${port} (agent at ${agentUrl})`);
});
