import { defineConfig, devices } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Full-stack E2E: every real component runs, only the outside world is faked.
//
//   browser -> React (Vite) -> Express API -> MongoDB (in-memory)
//                                  \-> Python agent service (LangGraph) -> MCP server (stdio)
//                                          \-> fake LLM + fake GitHub (tests/fakes/fake_services.py)

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const tmp = path.join(here, ".tmp");

export const FAKE = "http://127.0.0.1:9100";
const AGENT = "http://127.0.0.1:8101";
const API = "http://127.0.0.1:4101";
const WEB = "http://127.0.0.1:5174";

export default defineConfig({
  testDir: "./tests",
  timeout: 90_000,
  workers: 1, // the fake GitHub records posts globally
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: WEB, trace: "retain-on-failure", ...devices["Desktop Chrome"] },
  webServer: [
    {
      command: "uv run python -m tests.fakes.fake_services --port 9100",
      cwd: root,
      url: `${FAKE}/__posts`,
      reuseExistingServer: false,
    },
    {
      command: "uv run uvicorn agent.service:app --host 127.0.0.1 --port 8101",
      cwd: root,
      url: `${AGENT}/health`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        GITHUB_API_URL: FAKE,
        GITHUB_TOKEN: "fake-token",
        LLM_BASE_URL: `${FAKE}/v1`,
        LLM_API_KEY: "fake-key",
        LLM_MODEL: "fake-model",
        LLM_RPS: "100",
        TARGET_REPO: "pydantic/pydantic",
        POST_REPO: "VV5456/triage-sandbox",
        CHECKPOINT_DB: ":memory:",
        OUTPUTS_DIR: path.join(tmp, "outputs"),
        TRACES_DIR: path.join(tmp, "traces"),
      },
    },
    {
      command: "npx tsx server/src/index.ts",
      cwd: root,
      url: `${API}/api/health`,
      timeout: 180_000, // first run downloads a MongoDB binary
      reuseExistingServer: false,
      env: {
        PORT: "4101",
        AGENT_URL: AGENT,
        MONGODB_MEMORY: "1",
        TARGET_REPO: "pydantic/pydantic",
        EVAL_RESULTS_DIR: path.join(here, "fixtures", "evals"),
      },
    },
    {
      command: "npx vite --port 5174 --strictPort",
      cwd: path.join(root, "web"),
      url: WEB,
      reuseExistingServer: false,
      env: { API_PROXY: API },
    },
  ],
});
