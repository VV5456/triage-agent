"""Connects the agent to our MCP server and hands out its tools.

The agent never imports mcp_server directly: it starts the server as a subprocess and talks
MCP over stdio. That keeps the "hands" (GitHub) and the "middleman" (LLM loop) separate.

Two ways to use the tools:
  - toolbox.langchain_tools: LangChain tools the LLM can call by itself (ReAct style)
  - await toolbox.call(name, **args): our own code calls a tool directly and gets a dict back
"""

import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

ROOT = Path(__file__).resolve().parent.parent
SERVER_NAME = "github"


class ToolError(Exception):
    """An MCP tool reported an error (bad input, GitHub 404, rate limit, ...)."""


def server_connection() -> dict:
    # Pass the current environment explicitly so tests can point the server at fake services.
    return {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "mcp_server.server"],
        "cwd": str(ROOT),
        "env": dict(os.environ),
    }


def _result_to_data(result) -> dict:
    text = "".join(getattr(c, "text", "") for c in result.content)
    if result.isError:
        raise ToolError(text or "tool failed")
    if result.structuredContent is not None:
        data = result.structuredContent
        # FastMCP wraps non-dict return values as {"result": value}.
        return data["result"] if set(data) == {"result"} else data
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}


class Toolbox:
    def __init__(self, session, tools: list[BaseTool]):
        self.session = session
        self.langchain_tools = tools
        self.names = [t.name for t in tools]

    def tools_without(self, *names: str) -> list[BaseTool]:
        return [t for t in self.langchain_tools if t.name not in names]

    async def call(self, name: str, **args) -> dict:
        if name not in self.names:
            raise ToolError(f"Unknown tool {name}")
        result = await self.session.call_tool(name, args)
        return _result_to_data(result)


@asynccontextmanager
async def open_toolbox():
    """Start the MCP server subprocess and yield a Toolbox; the server stops on exit."""
    client = MultiServerMCPClient({SERVER_NAME: server_connection()})
    async with client.session(SERVER_NAME) as session:
        tools = await load_mcp_tools(session)
        yield Toolbox(session, tools)
