"""Plain async functions that talk to the GitHub REST API.

This file knows nothing about AI or MCP. Every function returns a small, trimmed dict
because the results end up in an LLM prompt and free-tier providers limit tokens per minute.

Settings come from environment variables, read on every call so tests can swap them:
  GITHUB_TOKEN    - personal access token (read access is enough for triage)
  GITHUB_API_URL  - defaults to https://api.github.com (tests point it at a fake server)
  POST_REPO       - the ONLY repo the agent may write to (e.g. VV5456/triage-sandbox)
"""

import base64
import os
import re
from datetime import datetime, timezone

import httpx

BODY_CHARS = 1500      # how much of an issue body the agent sees
SNIPPET_CHARS = 300    # how much of each search hit's body the agent sees
FILE_CHARS = 2500      # how much of a source file the agent sees
MAX_RESULTS = 8


class GitHubError(Exception):
    """A GitHub API failure with a message that is safe to show to the model."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class PostNotAllowed(GitHubError):
    """Raised when something tries to write to a repo that is not POST_REPO."""


def _api_url() -> str:
    return os.getenv("GITHUB_API_URL", "https://api.github.com").rstrip("/")


def _client() -> httpx.AsyncClient:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(base_url=_api_url(), headers=headers, timeout=30)


def _check_repo(repo: str) -> str:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
        raise GitHubError(f"Invalid repo {repo!r}; expected 'owner/name'.")
    return repo


async def _request(method: str, path: str, **kwargs) -> httpx.Response:
    async with _client() as client:
        r = await client.request(method, path, **kwargs)
    if r.status_code == 404:
        raise GitHubError(f"Not found: {path}", 404)
    if r.status_code in (403, 429) and (
        r.headers.get("x-ratelimit-remaining") == "0" or "rate limit" in r.text.lower()
    ):
        reset = r.headers.get("x-ratelimit-reset")
        when = (
            datetime.fromtimestamp(int(reset), tz=timezone.utc).strftime("%H:%M:%S UTC")
            if reset and reset.isdigit()
            else "later"
        )
        raise GitHubError(f"GitHub rate limit hit; resets at {when}.", r.status_code)
    if r.status_code >= 400:
        raise GitHubError(f"GitHub API error {r.status_code} on {path}: {r.text[:200]}", r.status_code)
    return r


def _trim(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + " …[truncated]"


def _clean_query(query: str) -> str:
    # The model writes the query, so drop qualifiers that could widen the search
    # to other repos or users. We add our own repo: qualifier afterwards.
    query = re.sub(r"\b(repo|org|user|is|in|label|type):\S+", " ", query or "")
    return re.sub(r"\s+", " ", query).strip()[:200]


async def get_issue(repo: str, number: int) -> dict:
    r = await _request("GET", f"/repos/{_check_repo(repo)}/issues/{int(number)}")
    i = r.json()
    return {
        "repo": repo,
        "number": i["number"],
        "title": i["title"],
        "body": _trim(i.get("body"), BODY_CHARS),
        "state": i["state"],
        "state_reason": i.get("state_reason"),
        "labels": [l["name"] for l in i.get("labels", [])],
        "author": (i.get("user") or {}).get("login"),
        "created_at": i["created_at"],
        "comments": i.get("comments", 0),
        "url": i["html_url"],
        "is_pull_request": "pull_request" in i,
    }


async def search_issues(
    repo: str,
    query: str,
    created_before: str | None = None,
    exclude_number: int | None = None,
    limit: int = 5,
) -> dict:
    q = _clean_query(query)
    if not q:
        return {"query": query, "items": []}
    q = f"{q} repo:{_check_repo(repo)} is:issue"
    if created_before:
        q += f" created:<{created_before[:19]}"  # YYYY-MM-DDTHH:MM:SS
    limit = max(1, min(int(limit), MAX_RESULTS))
    r = await _request("GET", "/search/issues", params={"q": q, "per_page": limit + 1})
    items = []
    for i in r.json().get("items", []):
        if exclude_number is not None and i["number"] == int(exclude_number):
            continue
        items.append(
            {
                "number": i["number"],
                "title": i["title"],
                "state": i["state"],
                "labels": [l["name"] for l in i.get("labels", [])],
                "created_at": i["created_at"],
                "snippet": _trim(i.get("body"), SNIPPET_CHARS),
                "url": i["html_url"],
            }
        )
    return {"query": query, "items": items[:limit]}


async def search_code(repo: str, query: str, limit: int = 5) -> dict:
    q = _clean_query(query)
    if not q:
        return {"query": query, "items": []}
    limit = max(1, min(int(limit), MAX_RESULTS))
    r = await _request(
        "GET", "/search/code", params={"q": f"{q} repo:{_check_repo(repo)}", "per_page": limit}
    )
    items = [{"path": i["path"], "url": i["html_url"]} for i in r.json().get("items", [])]
    return {"query": query, "items": items[:limit]}


async def read_file(repo: str, path: str, ref: str | None = None) -> dict:
    path = (path or "").lstrip("/")
    if not path or ".." in path.split("/"):
        raise GitHubError(f"Invalid path {path!r}.")
    params = {"ref": ref} if ref else None
    r = await _request("GET", f"/repos/{_check_repo(repo)}/contents/{path}", params=params)
    data = r.json()
    if isinstance(data, list) or data.get("type") != "file":
        raise GitHubError(f"{path} is not a file.")
    content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
    return {
        "path": path,
        "size": data.get("size"),
        "content": _trim(content, FILE_CHARS),
        "truncated": len(content) > FILE_CHARS,
        "url": data.get("html_url"),
    }


async def list_labels(repo: str) -> dict:
    r = await _request("GET", f"/repos/{_check_repo(repo)}/labels", params={"per_page": 100})
    return {"labels": [l["name"] for l in r.json()]}


_GH_URL = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull|discussions)/(\d+)\S*")
_REPO_REF = re.compile(r"(?<![\w`/])([\w.-]+/[\w.-]+)#(\d+)\b")
_BARE_REF = re.compile(r"(?<![\w`/&])#(\d+)\b")


def no_backlinks(text: str, sandbox: str, mirror: bool) -> str:
    """Stop a post in the (public) sandbox from creating "mentioned this issue" events on other repos.

    GitHub turns issue URLs and owner/repo#N references into links, and every link shows up on
    the linked issue's timeline. Code spans are never linked, so references to repos other than
    the sandbox are wrapped in backticks. In mirror mode (the reply is about an upstream issue),
    bare #N refers to upstream numbers, so those are wrapped too.
    """

    def url(m):
        return m.group(0) if m.group(1).lower() == sandbox.lower() else f"`{m.group(1)}#{m.group(2)}`"

    def ref(m):
        return m.group(0) if m.group(1).lower() == sandbox.lower() else f"`{m.group(0)}`"

    text = _GH_URL.sub(url, text or "")
    text = _REPO_REF.sub(ref, text)
    if mirror:
        text = _BARE_REF.sub(lambda m: f"`#{m.group(1)}`", text)
    return text


def allowed_post_repo() -> str | None:
    return (os.getenv("POST_REPO") or "").strip() or None


async def post_reply(repo: str, issue_number: int, body: str, labels: list[str] | None = None) -> dict:
    """Write an approved reply. Only ever writes to POST_REPO.

    - If the triaged issue lives in POST_REPO, the reply is posted as a comment on it.
    - Otherwise (e.g. the issue is in pydantic/pydantic), a new issue is opened in POST_REPO
      that links to the original, so the real project is never touched.
    """
    sandbox = allowed_post_repo()
    if not sandbox:
        raise PostNotAllowed("POST_REPO is not set, so posting is disabled.")
    _check_repo(repo)
    labels = labels or []
    label_line = f"\n\n**Suggested labels:** {', '.join(labels)}" if labels else ""

    if repo.lower() == sandbox.lower():
        target, path = sandbox, f"/repos/{sandbox}/issues/{int(issue_number)}/comments"
        payload = {"body": no_backlinks(body, sandbox, mirror=False) + label_line}
    else:
        target, path = sandbox, f"/repos/{sandbox}/issues"
        payload = {
            "title": f"Triage: {repo} issue {int(issue_number)}",
            "body": f"Triage reply drafted for `{repo}#{int(issue_number)}` (not linked on purpose)."
            f"\n\n---\n\n{no_backlinks(body, sandbox, mirror=True)}{label_line}",
        }

    # Belt and braces: the path we are about to POST to must be inside the sandbox repo.
    if not path.lower().startswith(f"/repos/{sandbox.lower()}/"):
        raise PostNotAllowed(f"Refusing to write outside {sandbox}.")
    r = await _request("POST", path, json=payload)
    return {"posted_to": target, "url": r.json().get("html_url"), "mode": "comment" if "comments" in path else "issue"}
