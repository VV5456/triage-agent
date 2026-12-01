"""Triage one issue from the terminal.

    uv run python -m agent.cli 14328                     # issue in TARGET_REPO
    uv run python -m agent.cli 5 --repo VV5456/triage-sandbox
    uv run python -m agent.cli 14328 --no-review         # stop at the approval step
"""

import argparse
import asyncio
import json
import sys
import uuid

from langgraph.checkpoint.memory import InMemorySaver

from agent import approval
from agent.config import target_repo
from agent.graph import build_graph, resume_triage, start_triage
from agent.llm import make_llm
from agent.mcp_client import open_toolbox


async def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("issue", type=int)
    p.add_argument("--repo", default=None)
    p.add_argument("--no-review", action="store_true", help="print the draft and stop (nothing is posted)")
    args = p.parse_args()
    repo = args.repo or target_repo()
    thread_id = f"cli-{uuid.uuid4().hex[:8]}"

    async with open_toolbox() as tb:
        graph = build_graph(tb, make_llm(), checkpointer=InMemorySaver())
        print(f"Triaging {repo}#{args.issue} (run {thread_id}) ...")
        snap = await start_triage(graph, repo, args.issue, thread_id)
        if snap["status"] != "awaiting_approval":
            print("Failed:", snap.get("error") or snap["status"])
            return 1
        if args.no_review:
            print(approval.render(snap["result"], snap["candidates"]))
            return 0
        decision = approval.ask(snap["result"], snap["candidates"])
        final = await resume_triage(graph, thread_id, decision)
        print(f"\nStatus: {final['status']}")
        if final.get("post"):
            print("Post:", json.dumps(final["post"]))
        print("Saved:", final["output_path"])
        print(f"Trace: traces/{thread_id}.jsonl")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
