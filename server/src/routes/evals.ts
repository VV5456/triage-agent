import { Router } from "express";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";

// Eval results are JSON files written by `python -m eval.run_eval` into eval/results/.
export function evalRouter(resultsDir: string) {
  const r = Router();

  async function load(file: string) {
    return JSON.parse(await readFile(path.join(resultsDir, file), "utf-8"));
  }

  r.get("/", async (_req, res) => {
    let files: string[] = [];
    try {
      files = (await readdir(resultsDir)).filter((f) => f.endsWith(".json")).sort().reverse();
    } catch {
      return res.json([]);
    }
    const runs = await Promise.all(
      files.map(async (file) => {
        const { agent, label, model, created_at, summary } = await load(file);
        return { file, agent, label, model, created_at, summary };
      }),
    );
    res.json(runs);
  });

  r.get("/:file", async (req, res) => {
    const file = path.basename(String(req.params.file)); // no path traversal
    if (!file.endsWith(".json")) return res.status(404).json({ error: "Not found" });
    try {
      res.json(await load(file));
    } catch {
      res.status(404).json({ error: "Not found" });
    }
  });

  return r;
}
