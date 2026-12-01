r"""The triage agent as a LangGraph state machine.

    fetch_issue -> plan_search -> search -> analyze --(needs more search?)--> search (max N rounds)
                                                    \--> review (human approval, interrupt)
    review --approve--> post -> save
           --reject---> save

- The LLM only does the thinking steps (plan_search, analyze). Tool calls go through MCP.
- `review` pauses the graph with interrupt(); a human resumes it with approve/edit/reject.
  A checkpointer stores the paused state, so the API can resume it in a later request.
- Every node writes a JSONL trace line (see agent/tracing.py).
"""

import json
import operator
import re
from datetime import datetime, timezone
from typing import Annotated, Any, TypedDict

import openai
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agent import prompts
from agent.config import MAX_SEARCH_ROUNDS, env, outputs_dir
from agent.keywords import fallback_queries, shorter, significant_words
from agent.mcp_client import Toolbox, ToolError
from agent.schemas import SearchPlan, TriageResult
from agent.tracing import Timer, record, usage_of

MAX_CANDIDATES = 10
MAX_ISSUE_SEARCHES = 6  # per round; GitHub search allows 30/min
MAX_FILES = 6

# Labels that describe release/CI process rather than the issue itself.
DEFAULT_LABEL_EXCLUDE = (
    r"^(relnotes-|backport-)|^(dependencies|github_actions|python:uv|full build|coderabbit|"
    r"skip-assignment-check|ready for review|third-party-tests|needs-blogpost-entry|duplicate)$"
)


class TriageState(TypedDict, total=False):
    repo: str
    issue_number: int
    thread_id: str
    issue: dict
    label_catalog: list[str]
    queries: list[str]
    code_queries: list[str]
    tried_queries: list[str]
    candidates: list[dict]
    files: list[dict]
    rounds: int
    result: dict
    decision: dict
    post: dict
    status: str
    error: str
    output_path: str
    trace: Annotated[list[dict], operator.add]


async def structured_call(llm, schema, messages) -> tuple[Any, dict]:
    """Ask the model for `schema`. Function calling first; if the model answers in prose instead
    (Groq: "Tool choice is required, but model did not call a tool"), retry in JSON mode with the
    schema spelled out in the prompt. Retrying the identical request would just fail the same way."""
    json_hint = SystemMessage(
        "Respond with ONLY a JSON object (no prose, no code fences) that matches this JSON schema:\n"
        + json.dumps(schema.model_json_schema())
    )
    attempts = [
        ("function_calling", messages),
        ("json_mode", [*messages, json_hint]),
    ]
    errors: list[str] = []
    for method, msgs in attempts:
        runnable = llm.with_structured_output(schema, method=method, include_raw=True)
        try:
            out = await runnable.ainvoke(msgs)
        except openai.BadRequestError as e:
            errors.append(f"{method}: {str(e)[:150]}")
            continue
        if out.get("parsed") is not None:
            usage = usage_of(out.get("raw"))
            if method != "function_calling":
                usage["fallback"] = method
            return out["parsed"], usage
        errors.append(f"{method}: {str(out.get('parsing_error'))[:150]}")
    raise RuntimeError(f"Model did not return a valid {schema.__name__}: {' | '.join(errors)}")


def _llm_view(issue: dict) -> dict:
    # The agent sees only what a brand-new issue would show. Labels/state are hidden so an
    # already-closed issue (as used in the eval) cannot leak its answer.
    return {k: issue[k] for k in ("number", "title", "body", "created_at")}


def build_graph(toolbox: Toolbox, llm, checkpointer=None):
    label_exclude = re.compile(env("LABEL_EXCLUDE", DEFAULT_LABEL_EXCLUDE), re.I)

    async def fetch_issue(state: TriageState):
        t = Timer()
        repo, number = state["repo"], state["issue_number"]
        issue = await toolbox.call("get_issue", repo=repo, number=number)
        catalog = (await toolbox.call("list_labels", repo=repo))["labels"]
        catalog = [l for l in catalog if not label_exclude.search(l)]
        return {
            "issue": issue,
            "label_catalog": catalog,
            "rounds": 0,
            "tried_queries": [],
            "candidates": [],
            "files": [],
            "status": "running",
            "trace": record(state["thread_id"], "fetch_issue", t, title=issue["title"], labels=len(catalog)),
        }

    async def plan_search(state: TriageState):
        t = Timer()
        issue = _llm_view(state["issue"])
        try:
            plan, usage = await structured_call(
                llm,
                SearchPlan,
                [
                    SystemMessage(prompts.PLAN_SYSTEM.format(repo=state["repo"])),
                    HumanMessage(prompts.issue_text(issue)),
                ],
            )
            queries, code_queries = plan.issue_queries[:3], plan.code_queries[:2]
        except RuntimeError as e:
            # The run continues with keyword queries built without the LLM.
            queries, code_queries = fallback_queries(issue["title"], issue["body"])
            usage = {"error": str(e)[:300], "fallback": "keywords"}
        # Always add a cheap title-keyword query: titles of duplicates often share key terms.
        title_query = " ".join(significant_words(issue["title"])[:3])
        if title_query and title_query.lower() not in (q.lower() for q in queries):
            queries.append(title_query)
        return {
            "queries": queries,
            "code_queries": code_queries,
            "trace": record(state["thread_id"], "plan_search", t, queries=queries, code_queries=code_queries, usage=usage),
        }

    async def search(state: TriageState):
        t = Timer()
        issue = state["issue"]
        tried = list(state.get("tried_queries", []))
        candidates = {c["number"]: c for c in state.get("candidates", [])}
        errors = []
        pending = list(state.get("queries", []))
        calls = 0
        while pending and calls < MAX_ISSUE_SEARCHES:
            q = pending.pop(0)
            if q.lower() in (x.lower() for x in tried):
                continue
            tried.append(q)
            calls += 1
            try:
                res = await toolbox.call(
                    "search_issues",
                    repo=state["repo"],
                    query=q,
                    created_before=issue["created_at"],
                    exclude_number=issue["number"],
                    limit=5,
                )
            except ToolError as e:
                errors.append(str(e)[:200])
                continue
            for item in res["items"]:
                candidates.setdefault(item["number"], item)
            # GitHub ANDs every term: a query that finds (almost) nothing is retried broader.
            if len(res["items"]) < 2 and (broader := shorter(q)):
                pending.insert(0, broader)

        files = {f["path"]: f for f in state.get("files", [])}
        if state.get("rounds", 0) == 0:  # code search only once: GitHub allows ~10/minute
            for q in state.get("code_queries", []):
                try:
                    res = await toolbox.call("search_code", repo=state["repo"], query=q, limit=4)
                except ToolError as e:
                    errors.append(str(e)[:200])
                    continue
                for item in res["items"]:
                    files.setdefault(item["path"], item)

        cands = list(candidates.values())[:MAX_CANDIDATES]
        file_list = list(files.values())[:MAX_FILES]
        return {
            "tried_queries": tried,
            "candidates": cands,
            "files": file_list,
            "trace": record(
                state["thread_id"], "search", t,
                candidates=[c["number"] for c in cands], files=[f["path"] for f in file_list], errors=errors,
            ),
        }

    async def analyze(state: TriageState):
        t = Timer()
        issue = _llm_view(state["issue"])
        result, usage = await structured_call(
            llm,
            TriageResult,
            [
                SystemMessage(prompts.ANALYZE_SYSTEM.format(repo=state["repo"])),
                HumanMessage(prompts.analyze_user(issue, state["candidates"], state["files"], state["label_catalog"])),
            ],
        )
        # Never trust the model's IDs/labels blindly: keep only ones we actually showed it.
        known = {c["number"] for c in state["candidates"]}
        catalog = {l.lower(): l for l in state["label_catalog"]}
        result.duplicates = sorted(
            [d for d in result.duplicates if d.number in known], key=lambda d: -d.confidence
        )
        result.labels = list(dict.fromkeys(catalog[l.lower()] for l in result.labels if l.lower() in catalog))[:3]
        result.files = result.files[:3]
        rounds = state.get("rounds", 0) + 1
        data = result.model_dump()
        return {
            "result": data,
            "rounds": rounds,
            "queries": result.follow_up_queries[:2],
            "trace": record(
                state["thread_id"], "analyze", t, round=rounds, usage=usage,
                duplicates=[d.number for d in result.duplicates], labels=result.labels,
                needs_more_search=result.needs_more_search,
            ),
        }

    def after_analyze(state: TriageState) -> str:
        r = state["result"]
        new_queries = [q for q in state.get("queries", []) if q not in state.get("tried_queries", [])]
        if r.get("needs_more_search") and new_queries and state["rounds"] < MAX_SEARCH_ROUNDS:
            return "search"
        return "review"

    async def review(state: TriageState):
        # Everything before interrupt() re-runs on resume, so keep this node side-effect free.
        decision = interrupt(
            {
                "repo": state["repo"],
                "issue_number": state["issue_number"],
                "result": state["result"],
                "question": "Approve, edit, or reject this triage reply?",
            }
        )
        action = str(decision.get("action", "reject")).lower()
        if action not in ("approve", "reject"):
            action = "reject"
        final = {
            "action": action,
            "reply": decision.get("reply") or state["result"]["reply"],
            "labels": decision.get("labels") if decision.get("labels") is not None else state["result"]["labels"],
            "reviewer": decision.get("reviewer", "human"),
            "edited": bool(decision.get("reply") and decision.get("reply") != state["result"]["reply"]),
        }
        t = Timer()
        return {"decision": final, "trace": record(state["thread_id"], "review", t, action=action, edited=final["edited"])}

    def after_review(state: TriageState) -> str:
        return "post" if state["decision"]["action"] == "approve" else "save"

    async def post(state: TriageState):
        t = Timer()
        d = state["decision"]
        try:
            res = await toolbox.call(
                "post_reply", repo=state["repo"], issue_number=state["issue_number"], body=d["reply"], labels=d["labels"]
            )
            status = "posted"
        except ToolError as e:
            res, status = {"error": str(e)[:300]}, "post_failed"
        return {"post": res, "status": status, "trace": record(state["thread_id"], "post", t, status=status, **res)}

    async def save(state: TriageState):
        t = Timer()
        status = state.get("status") if state.get("status") in ("posted", "post_failed") else "rejected"
        folder = outputs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^\w.-]", "_", f"{state['repo']}_{state['issue_number']}_{state['thread_id']}")
        path = folder / f"{slug}.json"
        payload = {
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": status,
            "repo": state["repo"],
            "issue": state["issue"],
            "result": state["result"],
            "decision": state["decision"],
            "post": state.get("post"),
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"status": status, "output_path": str(path), "trace": record(state["thread_id"], "save", t, path=str(path))}

    g = StateGraph(TriageState)
    for name, fn in [
        ("fetch_issue", fetch_issue), ("plan_search", plan_search), ("search", search),
        ("analyze", analyze), ("review", review), ("post", post), ("save", save),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "fetch_issue")
    g.add_edge("fetch_issue", "plan_search")
    g.add_edge("plan_search", "search")
    g.add_edge("search", "analyze")
    g.add_conditional_edges("analyze", after_analyze, {"search": "search", "review": "review"})
    g.add_conditional_edges("review", after_review, {"post": "post", "save": "save"})
    g.add_edge("post", "save")
    g.add_edge("save", END)
    return g.compile(checkpointer=checkpointer)


# ---- helpers used by the API, CLI and eval ----

def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 25}


async def snapshot(graph, thread_id: str) -> dict:
    snap = await graph.aget_state(_config(thread_id))
    values = dict(snap.values or {})
    if not values:
        return {"thread_id": thread_id, "status": "not_found"}
    status = values.get("status", "running")
    if snap.next and "review" in snap.next:
        status = "awaiting_approval"
    return {
        "thread_id": thread_id,
        "status": status,
        "repo": values.get("repo"),
        "issue_number": values.get("issue_number"),
        "issue": values.get("issue"),
        "candidates": values.get("candidates", []),
        "files": values.get("files", []),
        "result": values.get("result"),
        "decision": values.get("decision"),
        "post": values.get("post"),
        "output_path": values.get("output_path"),
        "trace": values.get("trace", []),
    }


async def start_triage(graph, repo: str, issue_number: int, thread_id: str) -> dict:
    """Run until the human-approval pause (or until the end, if something fails)."""
    try:
        await graph.ainvoke(
            {"repo": repo, "issue_number": int(issue_number), "thread_id": thread_id, "trace": []},
            _config(thread_id),
        )
    except Exception as e:  # GitHub/LLM failure: report it instead of crashing the service
        return {"thread_id": thread_id, "status": "failed", "error": f"{type(e).__name__}: {str(e)[:500]}"}
    return await snapshot(graph, thread_id)


async def resume_triage(graph, thread_id: str, decision: dict) -> dict:
    snap = await snapshot(graph, thread_id)
    if snap["status"] != "awaiting_approval":
        raise ValueError(f"Thread {thread_id} is not awaiting approval (status: {snap['status']}).")
    await graph.ainvoke(Command(resume=decision), _config(thread_id))
    return await snapshot(graph, thread_id)
