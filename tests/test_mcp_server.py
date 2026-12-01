"""Contract tests: start the real MCP server as a subprocess and talk MCP to it."""

import pytest

from agent.mcp_client import ToolError, open_toolbox
from tests.conftest import posts

EXPECTED_TOOLS = {"get_issue", "search_issues", "search_code", "read_file", "list_labels", "post_reply"}


async def test_server_exposes_tools_with_descriptions(fake_env):
    async with open_toolbox() as tb:
        assert set(tb.names) == EXPECTED_TOOLS
        for tool in tb.langchain_tools:
            assert tool.description and len(tool.description) > 20
            assert "repo" in tool.args


async def test_tools_return_trimmed_dicts(fake_env):
    async with open_toolbox() as tb:
        issue = await tb.call("get_issue", repo="pydantic/pydantic", number=101)
        assert issue["number"] == 101 and "strict" in issue["body"]
        found = await tb.call(
            "search_issues", repo="pydantic/pydantic", query="Optional default None strict",
            created_before=issue["created_at"], exclude_number=101,
        )
        numbers = [i["number"] for i in found["items"]]
        assert 42 in numbers and 101 not in numbers and 150 not in numbers
        code = await tb.call("search_code", repo="pydantic/pydantic", query="model_validate")
        assert code["items"][0]["path"].endswith(".py")
        f = await tb.call("read_file", repo="pydantic/pydantic", path=code["items"][0]["path"])
        assert "model_validate" in f["content"]


async def test_errors_come_back_as_tool_errors(fake_env):
    async with open_toolbox() as tb:
        with pytest.raises(ToolError, match="Not found"):
            await tb.call("get_issue", repo="pydantic/pydantic", number=999)


async def test_post_tool_only_writes_to_sandbox(fake_env):
    async with open_toolbox() as tb:
        res = await tb.call("post_reply", repo="pydantic/pydantic", issue_number=101, body="hi")
    assert res["posted_to"] == "VV5456/triage-sandbox"
    assert [p["repo"] for p in posts(fake_env)] == ["VV5456/triage-sandbox"]


async def test_post_tool_disabled_without_post_repo(fake_env, monkeypatch):
    monkeypatch.setenv("POST_REPO", "")
    async with open_toolbox() as tb:
        with pytest.raises(ToolError, match="POST_REPO"):
            await tb.call("post_reply", repo="pydantic/pydantic", issue_number=101, body="hi")
    assert posts(fake_env) == []
