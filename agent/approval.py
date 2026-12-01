"""Terminal approval gate: show the draft triage, then ask a human to approve, edit or reject.

The web dashboard is the main approval UI; this is the same gate for command-line use.
"""


def render(result: dict, candidates: list[dict]) -> str:
    titles = {c["number"]: c["title"] for c in candidates}
    lines = [f"SUMMARY: {result['summary']}", "", "LIKELY DUPLICATES:"]
    lines += [
        f"  #{d['number']} ({d['confidence']:.0%}) {titles.get(d['number'], '')} — {d['reason']}"
        for d in result["duplicates"]
    ] or ["  (none)"]
    lines += ["", f"LABELS: {', '.join(result['labels']) or '(none)'}", "", "FILES:"]
    lines += [f"  {f['path']} — {f['reason']}" for f in result["files"]] or ["  (none)"]
    lines += ["", "DRAFT REPLY:", result["reply"]]
    return "\n".join(lines)


def ask(result: dict, candidates: list[dict], input_fn=input) -> dict:
    print("\n" + "=" * 70 + "\n" + render(result, candidates) + "\n" + "=" * 70)
    while True:
        choice = input_fn("[a]pprove and post to sandbox / [e]dit reply / [r]eject: ").strip().lower()
        if choice in ("a", "approve"):
            return {"action": "approve", "reviewer": "cli"}
        if choice in ("r", "reject"):
            return {"action": "reject", "reviewer": "cli"}
        if choice in ("e", "edit"):
            print("Type the new reply. Finish with a line containing only a dot (.)")
            lines = []
            while (line := input_fn()) != ".":
                lines.append(line)
            return {"action": "approve", "reply": "\n".join(lines), "reviewer": "cli"}
