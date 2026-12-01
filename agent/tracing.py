"""JSONL traces: one file per triage run in traces/, one line per step.

Each event is also returned into the graph state so the API and dashboard can show it.
"""

import json
import re
import time
from datetime import datetime, timezone

from agent.config import traces_dir


class Timer:
    def __init__(self):
        self.start = time.perf_counter()

    def ms(self) -> int:
        return int((time.perf_counter() - self.start) * 1000)


def usage_of(message) -> dict:
    u = getattr(message, "usage_metadata", None) or {}
    return {k: u.get(k, 0) for k in ("input_tokens", "output_tokens", "total_tokens")}


def record(thread_id: str, node: str, timer: Timer, **data) -> list[dict]:
    """Write one trace line and return it wrapped in a list (for the state's add-reducer)."""
    event = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "thread_id": thread_id,
        "node": node,
        "ms": timer.ms(),
        **data,
    }
    folder = traces_dir()
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]", "_", thread_id)
    with open(folder / f"{safe}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
    return [event]
