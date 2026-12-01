"""LangGraph agent tests: real graph + real MCP subprocess, fake GitHub and fake LLM."""

import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from agent.graph import build_graph, resume_triage, snapshot, start_triage
from agent.llm import make_llm
from agent.mcp_client import open_toolbox
from tests.conftest import posts


@asynccontextmanager
async def triage_graph():
    # A context manager used inside each test (not a yield-fixture): the MCP client's
    # anyio cancel scope must be opened and closed in the same asyncio task.
    async with open_toolbox() as tb:
        yield build_graph(tb, make_llm(), checkpointer=InMemorySaver())


def tid() -> str:
    return f"t-{uuid.uuid4().hex[:8]}"


async def test_pauses_for_approval_with_valid_triage(fake_env):
    async with triage_graph() as graph:
        t = tid()
        snap = await start_triage(graph, "pydantic/pydantic", 101, t)
        assert snap["status"] == "awaiting_approval"
        r = snap["result"]
        assert [d["number"] for d in r["duplicates"]] == [42]
        # Labels are filtered to the repo's catalog: the fake LLM's "made-up-label" is dropped.
        assert r["labels"] == ["bug V2", "topic-validation"]
        assert r["files"] and r["files"][0]["path"].startswith("pydantic/")
        # Leakage guard: issues created after #101 are never candidates.
        assert 150 not in [c["number"] for c in snap["candidates"]]
        assert [e["node"] for e in snap["trace"]] == ["fetch_issue", "plan_search", "search", "analyze"]
        assert posts(fake_env) == []  # nothing is posted before a human approves


async def test_approve_with_edit_posts_to_sandbox_and_saves(fake_env, tmp_path):
    async with triage_graph() as graph:
        t = tid()
        await start_triage(graph, "pydantic/pydantic", 101, t)
        snap = await resume_triage(graph, t, {"action": "approve", "reply": "Edited reply, dup of #42."})
        assert snap["status"] == "posted"
        assert snap["decision"]["edited"] is True
        sent = posts(fake_env)
        assert len(sent) == 1 and sent[0]["repo"] == "VV5456/triage-sandbox"
        assert "Edited reply" in sent[0]["body"]
        saved = json.loads(Path(snap["output_path"]).read_text(encoding="utf-8"))
        assert saved["status"] == "posted" and saved["decision"]["action"] == "approve"
        trace_file = tmp_path / "traces" / f"{t}.jsonl"
        nodes = [json.loads(l)["node"] for l in trace_file.read_text(encoding="utf-8").splitlines()]
        assert nodes[-3:] == ["review", "post", "save"]


async def test_reject_saves_without_posting(fake_env):
    async with triage_graph() as graph:
        t = tid()
        await start_triage(graph, "pydantic/pydantic", 101, t)
        snap = await resume_triage(graph, t, {"action": "reject"})
        assert snap["status"] == "rejected"
        assert posts(fake_env) == []
        assert Path(snap["output_path"]).exists()


async def test_cannot_resume_twice(fake_env):
    async with triage_graph() as graph:
        t = tid()
        await start_triage(graph, "pydantic/pydantic", 101, t)
        await resume_triage(graph, t, {"action": "reject"})
        with pytest.raises(ValueError, match="not awaiting approval"):
            await resume_triage(graph, t, {"action": "approve"})


async def test_agent_searches_again_when_first_round_finds_nothing(fake_env):
    async with triage_graph() as graph:
        snap = await start_triage(graph, "pydantic/pydantic", 102, tid())
        nodes = [e["node"] for e in snap["trace"]]
        assert nodes.count("search") == 2 and nodes.count("analyze") == 2
        assert [d["number"] for d in snap["result"]["duplicates"]] == [42]


async def test_missing_issue_fails_cleanly(fake_env):
    async with triage_graph() as graph:
        snap = await start_triage(graph, "pydantic/pydantic", 999, tid())
        assert snap["status"] == "failed" and "Not found" in snap["error"]


async def test_unknown_thread_snapshot(fake_env):
    async with triage_graph() as graph:
        assert (await snapshot(graph, "nope"))["status"] == "not_found"


async def test_structured_output_falls_back_to_json_mode(fake_env):
    # The fake LLM answers the SearchPlan tool call with Groq's 400 "did not call a tool";
    # the planner must recover through JSON mode instead of giving up.
    async with triage_graph() as graph:
        snap = await start_triage(graph, "pydantic/pydantic", 103, tid())
        plan = next(e for e in snap["trace"] if e["node"] == "plan_search")
        assert plan["usage"].get("fallback") == "json_mode"
        assert "Optional default None strict" in plan["queries"]
        assert [d["number"] for d in snap["result"]["duplicates"]] == [42]
