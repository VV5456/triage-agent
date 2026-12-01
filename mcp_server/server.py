"""MCP server: exposes the GitHub functions as tools an agent can call.

Run it over stdio (this is what the agent does):   uv run python -m mcp_server.server
Inspect it interactively:                          uv run mcp dev mcp_server/server.py

The docstrings below are what the model reads to decide which tool to use, so they say
what each tool is for, not how it works.
"""

import logging
import os
import sys

# httpx logs every request at INFO; keep the server's stderr quiet.
logging.getLogger("httpx").setLevel(logging.WARNING)

# Allow `mcp dev mcp_server/server.py`, which runs this file as a script, to import the package.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

from mcp_server import github_client as gh  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

mcp = FastMCP(
    "github-triage",
    instructions="Read-only GitHub tools for triaging issues, plus one sandboxed post tool.",
    log_level="WARNING",
)


@mcp.tool()
async def get_issue(repo: str, number: int) -> dict:
    """Get one GitHub issue: title, body (trimmed), state, labels, author, created_at.

    repo is 'owner/name', e.g. 'pydantic/pydantic'.
    """
    return await gh.get_issue(repo, number)


@mcp.tool()
async def search_issues(
    repo: str,
    query: str,
    created_before: str | None = None,
    exclude_number: int | None = None,
    limit: int = 5,
) -> dict:
    """Search existing issues in a repo by keywords, to find possible duplicates.

    Use short keyword queries (3-6 words: error names, function names, symptoms).
    created_before (ISO date) limits results to issues opened before that time.
    exclude_number drops the issue being triaged from the results.
    """
    return await gh.search_issues(repo, query, created_before, exclude_number, limit)


@mcp.tool()
async def search_code(repo: str, query: str, limit: int = 5) -> dict:
    """Search the repo's source code and return matching file paths.

    Use one or two identifiers, e.g. 'model_validate' or 'TypeAdapter json_schema'.
    """
    return await gh.search_code(repo, query, limit)


@mcp.tool()
async def read_file(repo: str, path: str) -> dict:
    """Read a source file from the repo's default branch (content is trimmed)."""
    return await gh.read_file(repo, path)


@mcp.tool()
async def list_labels(repo: str) -> dict:
    """List the label names that exist in the repo. Only suggest labels from this list."""
    return await gh.list_labels(repo)


@mcp.tool()
async def post_reply(repo: str, issue_number: int, body: str, labels: list[str] | None = None) -> dict:
    """Post a human-approved triage reply. Writes ONLY to the configured sandbox repo (POST_REPO).

    Never call this unless a human has approved the reply.
    """
    return await gh.post_reply(repo, issue_number, body, labels)


if __name__ == "__main__":
    mcp.run()
