"""The hand-written baseline loop, against the real MCP server and the fake LLM."""

from agent.loop import _parse_json, run_agent
from agent.mcp_client import open_toolbox
from tests.conftest import posts


async def test_baseline_loop_calls_tools_and_returns_json(fake_env):
    async with open_toolbox() as tb:
        out = await run_agent(tb, "pydantic/pydantic", 101)
    assert out["ok"] and out["steps"] == 3
    assert out["result"]["duplicates"][0]["number"] == 42
    assert posts(fake_env) == []  # baseline never gets the post tool


def test_parse_json_tolerates_prose():
    assert _parse_json('Here you go:\n{"a": 1}\nthanks') == {"a": 1}
    assert _parse_json("no json") is None
