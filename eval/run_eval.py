"""Run an agent over the eval set and score it.

    uv run python -m eval.run_eval --agent graph               # LangGraph workflow
    uv run python -m eval.run_eval --agent baseline            # hand-written loop
    uv run python -m eval.run_eval --agent graph --limit 5     # quick check

Each item's raw output is cached in eval/cache/<agent>/, so a run interrupted by rate limits
can be resumed by running the same command again (use --fresh to ignore the cache).
Results go to eval/results/<timestamp>_<agent>.json; the dashboard's Evals page reads them.
Nothing is ever posted: the graph is stopped at the human-approval step.
"""

import argparse
import asyncio
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from agent.config import env
from agent.graph import build_graph, start_triage
from agent.llm import make_llm
from agent.loop import run_agent
from agent.mcp_client import open_toolbox
from eval.metrics import score_item, summarize

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"


def load_dataset(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


async def run_one(agent: str, toolbox, graph, gold: dict) -> dict:
    start = time.perf_counter()
    if agent == "graph":
        snap = await start_triage(graph, gold["repo"], gold["number"], f"eval-{gold['number']}-{int(time.time())}")
        tokens = sum((e.get("usage") or {}).get("total_tokens", 0) for e in snap.get("trace", []))
        return {
            "result": snap.get("result"),
            "candidates": [c["number"] for c in snap.get("candidates", [])],
            "tokens": tokens,
            "error": snap.get("error"),
            "seconds": round(time.perf_counter() - start, 1),
        }
    out = await run_agent(toolbox, gold["repo"], gold["number"])
    return {
        "result": out["result"],
        "candidates": None,
        "tokens": out["tokens"],
        "error": out.get("error"),
        "steps": out["steps"],
        "seconds": round(time.perf_counter() - start, 1),
    }


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or None
    except OSError:
        return None


def print_table(summary: dict, agent: str):
    print(f"\n== {agent} ==")
    for k, v in summary.items():
        print(f"  {k:<18} {v}")


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--agent", choices=["graph", "baseline"], default="graph")
    p.add_argument("--dataset", default=str(EVAL_DIR / "dataset.jsonl"))
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--fresh", action="store_true", help="ignore cached item outputs")
    p.add_argument("--label", default="", help="free-text note saved with the results, e.g. 'v2 prompts'")
    args = p.parse_args()

    dataset = load_dataset(Path(args.dataset))[: args.limit]
    cache = EVAL_DIR / "cache" / args.agent
    cache.mkdir(parents=True, exist_ok=True)
    items = []

    async with open_toolbox() as tb:
        graph = build_graph(tb, make_llm(), checkpointer=InMemorySaver())
        for i, gold in enumerate(dataset, 1):
            cached = cache / f"{gold['number']}.json"
            if cached.exists() and not args.fresh:
                raw = json.loads(cached.read_text(encoding="utf-8"))
            else:
                try:
                    raw = await run_one(args.agent, tb, graph, gold)
                except Exception as e:  # keep going; the error is recorded and counted
                    raw = {"result": None, "candidates": None, "tokens": 0, "seconds": 0,
                           "error": f"{type(e).__name__}: {str(e)[:300]}"}
                if not raw.get("error"):
                    cached.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            item = {**score_item(gold, raw.get("result"), raw.get("candidates")),
                    "tokens": raw.get("tokens"), "seconds": raw.get("seconds"), "error": raw.get("error")}
            items.append(item)
            mark = "HIT" if item["hit@3"] else ("ERR" if item["error"] else "miss")
            print(f"[{i}/{len(dataset)}] #{gold['number']} -> #{gold['duplicate_of']}: {mark} "
                  f"pred={item['predicted_duplicates'][:3]} labels={item['predicted_labels']}", flush=True)

    summary = summarize(items)
    print_table(summary, args.agent)
    out_dir = EVAL_DIR / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "agent": args.agent,
        "label": args.label,
        "model": env("LLM_MODEL"),
        "git_commit": _git_commit(),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": Path(args.dataset).name,
        "summary": summary,
        "items": items,
    }
    path = out_dir / f"{stamp}_{args.agent}.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nsaved {path}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
