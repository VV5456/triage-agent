"""Fake GitHub API + fake OpenAI-compatible LLM in one small FastAPI app.

Used by the pytest suite and by the Playwright E2E test so the whole system can run offline,
deterministically, and without spending API quota. Point the real code at it with:
  GITHUB_API_URL=http://127.0.0.1:<port>
  LLM_BASE_URL=http://127.0.0.1:<port>/v1

Run standalone:  uv run python -m tests.fakes.fake_services --port 9100
Inspect writes:  GET /__posts      Reset:  POST /__reset
"""

import argparse
import base64
import json
import re
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

UPSTREAM = "pydantic/pydantic"
SANDBOX = "VV5456/triage-sandbox"


def _issue(repo, number, title, body, created_at, state="open", labels=()):
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": state,
        "state_reason": None,
        "labels": [{"name": l} for l in labels],
        "user": {"login": "someone"},
        "created_at": created_at,
        "comments": 0,
        "html_url": f"https://github.com/{repo}/issues/{number}",
        "_repo": repo,
    }


ISSUES = {
    (UPSTREAM, 101): _issue(
        UPSTREAM, 101,
        "model_validate rejects Optional field default None in strict mode",
        "With strict=True, model_validate raises ValidationError for an Optional[int] field "
        "whose default is None when the key is missing.",
        "2026-11-20T10:00:00Z",
    ),
    (UPSTREAM, 102): _issue(
        UPSTREAM, 102,
        "NEEDS_MORE weird crash on startup",
        "Something crashes, no idea what. NEEDS_MORE",
        "2026-11-21T10:00:00Z",
    ),
    # The fake LLM refuses to call the SearchPlan tool for this one (like Groq sometimes does).
    (UPSTREAM, 103): _issue(
        UPSTREAM, 103,
        "PROSE_PLAN strict Optional default None broken",
        "PROSE_PLAN model_validate fails in strict mode.",
        "2026-11-22T10:00:00Z",
    ),
    (UPSTREAM, 42): _issue(
        UPSTREAM, 42,
        "Optional field with default None fails strict validation",
        "Strict mode model_validate errors on Optional default None.",
        "2025-05-01T10:00:00Z", state="closed", labels=["bug V2"],
    ),
    (UPSTREAM, 77): _issue(
        UPSTREAM, 77, "Docs typo in JSON schema page", "Small typo in docs.", "2025-06-01T10:00:00Z",
        labels=["documentation"],
    ),
    # Created AFTER #101: must never be offered as a duplicate of it (leakage guard).
    (UPSTREAM, 150): _issue(
        UPSTREAM, 150, "Optional default None strict model_validate again", "Same thing.",
        "2026-11-28T10:00:00Z",
    ),
    (SANDBOX, 5): _issue(
        SANDBOX, 5, "Sandbox: strict Optional default None", "Testing the triage agent.",
        "2026-11-25T10:00:00Z",
    ),
}

LABELS = ["bug V2", "documentation", "feature request", "pending", "question",
          "topic-validation", "relnotes-fix", "duplicate"]

FILES = {
    "pydantic/main.py": "class BaseModel:\n    def model_validate(cls, obj, *, strict=None): ...\n",
    "pydantic/_internal/_validators.py": "def optional_validator(value, strict): ...\n",
}

STATE = {"posts": [], "llm_calls": 0}

app = FastAPI(title="fake-github-and-llm")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z_]{3,}", text.lower())}


# ---------------- fake GitHub ----------------

@app.get("/repos/{owner}/{name}/issues/{number}")
def get_issue(owner: str, name: str, number: int):
    issue = ISSUES.get((f"{owner}/{name}", number))
    if not issue:
        raise HTTPException(404, "Not Found")
    return {k: v for k, v in issue.items() if not k.startswith("_")}


@app.get("/repos/{owner}/{name}/labels")
def labels(owner: str, name: str):
    return [{"name": l} for l in LABELS]


@app.get("/search/issues")
def search_issues(q: str, per_page: int = 5):
    repo = re.search(r"repo:(\S+)", q).group(1)
    before = re.search(r"created:<(\S+)", q)
    words = _words(re.sub(r"\S+:\S+", " ", q))
    scored = []
    for (r, _), issue in ISSUES.items():
        if r != repo:
            continue
        if before and issue["created_at"][:19] >= before.group(1):
            continue
        score = len(words & _words(issue["title"] + " " + issue["body"]))
        if score:
            scored.append((score, issue))
    scored.sort(key=lambda x: -x[0])
    items = [{k: v for k, v in i.items() if not k.startswith("_")} for _, i in scored[:per_page]]
    return {"total_count": len(items), "items": items}


@app.get("/search/code")
def search_code(q: str, per_page: int = 5):
    return {"items": [{"path": p, "html_url": f"https://github.com/{UPSTREAM}/blob/main/{p}"} for p in FILES][:per_page]}


@app.get("/repos/{owner}/{name}/contents/{path:path}")
def contents(owner: str, name: str, path: str):
    if path not in FILES:
        raise HTTPException(404, "Not Found")
    return {
        "type": "file", "path": path, "size": len(FILES[path]),
        "content": base64.b64encode(FILES[path].encode()).decode(),
        "html_url": f"https://github.com/{owner}/{name}/blob/main/{path}",
    }


@app.post("/repos/{owner}/{name}/issues/{number}/comments")
async def post_comment(owner: str, name: str, number: int, request: Request):
    body = await request.json()
    STATE["posts"].append({"repo": f"{owner}/{name}", "kind": "comment", "issue": number, **body})
    return {"html_url": f"https://github.com/{owner}/{name}/issues/{number}#issuecomment-1"}


@app.post("/repos/{owner}/{name}/issues")
async def create_issue(owner: str, name: str, request: Request):
    body = await request.json()
    STATE["posts"].append({"repo": f"{owner}/{name}", "kind": "issue", **body})
    return {"html_url": f"https://github.com/{owner}/{name}/issues/{len(STATE['posts']) + 100}"}


@app.get("/__posts")
def posts():
    return STATE["posts"]


@app.post("/__reset")
def reset():
    STATE["posts"].clear()
    STATE["llm_calls"] = 0
    return {"ok": True}


# ---------------- fake LLM (OpenAI chat completions) ----------------

def _tool_call_response(name: str, args: dict, model: str):
    return _completion(
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_{STATE['llm_calls']}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}
        ]},
        "tool_calls", model,
    )


def _completion(message: dict, finish: str, model: str):
    return {
        "id": f"fake-{STATE['llm_calls']}", "object": "chat.completion", "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    }


def _plan(text: str) -> dict:
    if "NEEDS_MORE" in text:
        return {"issue_queries": ["weird crash startup"], "code_queries": ["startup"]}
    return {"issue_queries": ["Optional default None strict", "model_validate strict"],
            "code_queries": ["model_validate"]}


def _triage(text: str) -> dict:
    found = "#42" in text or '"number": 42' in text
    paths = re.findall(r"^- (pydantic/\S+)", text, re.M)
    return {
        "summary": "Strict validation fails for Optional fields defaulting to None.",
        "duplicates": [{"number": 42, "reason": "Same strict Optional failure.", "confidence": 0.9}] if found else [],
        # "made-up-label" checks that the agent drops labels the repo does not have.
        "labels": ["bug V2", "topic-validation", "made-up-label"],
        "files": [{"path": p, "reason": "Validation entry point."} for p in paths[:2]],
        "reply": "Thanks for the report! This looks like a duplicate of #42." if found
                 else "Thanks for the report! Could you share a minimal example?",
        "needs_more_search": not found,
        "follow_up_queries": ["Optional default None strict"] if not found else [],
    }


@app.post("/v1/chat/completions")
async def chat(request: Request):
    req = await request.json()
    STATE["llm_calls"] += 1
    model = req.get("model", "fake")
    messages = req.get("messages", [])
    text = "\n".join(m.get("content") or "" for m in messages if isinstance(m.get("content"), str))
    tool_names = [t["function"]["name"] for t in req.get("tools", [])]

    if "SearchPlan" in tool_names and "PROSE_PLAN" in text:
        return JSONResponse(
            {"error": {"message": "Tool choice is required, but model did not call a tool",
                       "type": "invalid_request_error", "code": "tool_use_failed"}},
            status_code=400,
        )
    if "SearchPlan" in tool_names:
        return _tool_call_response("SearchPlan", _plan(text), model)
    # JSON mode (structured_call's fallback): the schema is spelled out in the prompt.
    if (req.get("response_format") or {}).get("type") == "json_object":
        if '"title": "SearchPlan"' in text:
            return _completion({"role": "assistant", "content": json.dumps(_plan(text))}, "stop", model)
        if '"title": "TriageResult"' in text:
            return _completion({"role": "assistant", "content": json.dumps(_triage(text))}, "stop", model)
    if "TriageResult" in tool_names:
        return _tool_call_response("TriageResult", _triage(text), model)

    if "get_issue" in tool_names:  # the hand-written baseline loop
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        number = int(re.search(r"issue #(\d+)", text).group(1))
        if not tool_msgs:
            return _tool_call_response("get_issue", {"repo": UPSTREAM, "number": number}, model)
        if len(tool_msgs) == 1:
            return _tool_call_response(
                "search_issues",
                {"repo": UPSTREAM, "query": "Optional default None strict", "exclude_number": number,
                 "created_before": "2026-11-20T10:00:00Z"}, model)
        final = _triage(text)
        final.pop("needs_more_search"), final.pop("follow_up_queries")
        return _completion({"role": "assistant", "content": json.dumps(final)}, "stop", model)

    return _completion({"role": "assistant", "content": "hello from the fake LLM"}, "stop", model)


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=9100)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
