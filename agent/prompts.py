"""Prompts. Kept short on purpose: free-tier providers count every token."""

import json

PLAN_SYSTEM = """You are a GitHub issue triager for the {repo} repository.
Read the new issue and write search queries.
- issue_queries: 3 SHORT keyword queries of 2-3 words each. GitHub search requires EVERY word
  to match, so fewer words find more. Use API/class names (e.g. model_validate, TypeAdapter,
  PrivateAttr), error names, and one core symptom word. Make one query just the main API name.
- code_queries: 1-2 identifiers from the issue that appear in the library's source code.
Do not include qualifiers like repo: or is:."""

ANALYZE_SYSTEM = """You are a GitHub issue triager for the {repo} repository.
You are given a new issue, existing issues found by search (candidates), source files found by
code search, and the repo's label list. Produce a triage:
- duplicates: only candidates that describe the SAME underlying problem, not just the same topic.
  Use their numbers exactly. It is fine to return none.
- labels: 1-3 labels, copied exactly from the label list. Never invent labels.
- files: up to 3 paths from the code results that are most likely involved.
- reply: 3-6 sentences to the author. Thank them, mention likely duplicates as #NUMBER if any,
  and say what information is still needed. Do not promise fixes or dates.
- needs_more_search: true only if no candidate is related and better queries could help;
  then give 1-2 follow_up_queries."""

BASELINE_SYSTEM = """You are a GitHub issue triager for the {repo} repository.
Use the tools to triage issue #{number}: read it with get_issue, search for duplicates with
search_issues (pass created_before = the issue's created_at and exclude_number = {number}),
find related code with search_code, and get valid labels with list_labels.
Make at most 6 tool calls. Then answer with ONLY a JSON object, no prose:
{{"summary": str, "duplicates": [{{"number": int, "reason": str, "confidence": float}}],
 "labels": [str], "files": [{{"path": str, "reason": str}}], "reply": str}}"""


def issue_text(issue: dict) -> str:
    return f"Issue #{issue['number']}: {issue['title']}\n\n{issue['body']}"


def analyze_user(issue: dict, candidates: list[dict], files: list[dict], labels: list[str]) -> str:
    cand = "\n".join(
        f"- #{c['number']} [{c['state']}] {c['title']} :: {c['snippet'][:200]}" for c in candidates
    ) or "(none found)"
    paths = "\n".join(f"- {f['path']}" for f in files) or "(none found)"
    return (
        f"NEW ISSUE\n{issue_text(issue)}\n\n"
        f"CANDIDATE EXISTING ISSUES\n{cand}\n\n"
        f"CODE SEARCH RESULTS\n{paths}\n\n"
        f"LABEL LIST\n{json.dumps(labels)}"
    )
