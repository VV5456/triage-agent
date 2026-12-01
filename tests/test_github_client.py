"""Unit tests for mcp_server/github_client.py (HTTP is mocked with respx)."""

import base64
import json

import httpx
import pytest
import respx

from mcp_server import github_client as gh

API = "https://api.github.com"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GITHUB_API_URL", API)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("POST_REPO", "me/sandbox")


def _issue(number=1, body="x", created="2025-01-01T00:00:00Z"):
    return {
        "number": number, "title": "T", "body": body, "state": "open", "labels": [{"name": "bug"}],
        "user": {"login": "u"}, "created_at": created, "html_url": f"https://github.com/o/r/issues/{number}",
    }


@respx.mock
async def test_get_issue_trims_body():
    respx.get(f"{API}/repos/o/r/issues/1").respond(json=_issue(body="a" * 5000))
    issue = await gh.get_issue("o/r", 1)
    assert len(issue["body"]) < gh.BODY_CHARS + 20
    assert issue["body"].endswith("[truncated]")
    assert issue["labels"] == ["bug"]
    assert issue["is_pull_request"] is False


@respx.mock
async def test_search_issues_builds_safe_query_and_excludes_self():
    route = respx.get(f"{API}/search/issues").respond(json={"items": [_issue(1), _issue(2)]})
    res = await gh.search_issues("o/r", "repo:evil/x crash in:body", created_before="2026-11-20T10:00:00Z", exclude_number=1)
    q = route.calls.last.request.url.params["q"]
    assert "evil" not in q and "in:body" not in q          # model-written qualifiers are stripped
    assert "repo:o/r is:issue" in q
    assert "created:<2026-11-20T10:00:00" in q             # leakage guard for the eval
    assert [i["number"] for i in res["items"]] == [2]


async def test_empty_query_makes_no_request():
    assert (await gh.search_issues("o/r", "repo:x/y"))["items"] == []


@respx.mock
async def test_not_found_and_rate_limit_errors():
    respx.get(f"{API}/repos/o/r/issues/9").respond(404)
    with pytest.raises(gh.GitHubError, match="Not found"):
        await gh.get_issue("o/r", 9)
    respx.get(f"{API}/repos/o/r/labels").respond(
        403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"}, json={}
    )
    with pytest.raises(gh.GitHubError, match="rate limit"):
        await gh.list_labels("o/r")


async def test_invalid_repo_and_path_rejected():
    with pytest.raises(gh.GitHubError):
        await gh.get_issue("not a repo", 1)
    with pytest.raises(gh.GitHubError):
        await gh.read_file("o/r", "../../etc/passwd")


@respx.mock
async def test_read_file_decodes_and_trims():
    content = base64.b64encode(("x" * 9000).encode()).decode()
    respx.get(f"{API}/repos/o/r/contents/a/b.py").respond(json={"type": "file", "content": content, "size": 9000})
    f = await gh.read_file("o/r", "a/b.py")
    assert f["truncated"] is True and len(f["content"]) < gh.FILE_CHARS + 20


@respx.mock
async def test_post_reply_upstream_issue_goes_to_sandbox_as_new_issue():
    route = respx.post(f"{API}/repos/me/sandbox/issues").respond(json={"html_url": "https://github.com/me/sandbox/issues/3"})
    res = await gh.post_reply("pydantic/pydantic", 123, "Dup of #42, see https://github.com/pydantic/pydantic/issues/42", ["bug V2"])
    assert res == {"posted_to": "me/sandbox", "url": "https://github.com/me/sandbox/issues/3", "mode": "issue"}
    sent = json.loads(route.calls.last.request.content)
    assert sent["title"] == "Triage: pydantic/pydantic issue 123"
    assert "`pydantic/pydantic#123`" in sent["body"] and "bug V2" in sent["body"]
    # The sandbox is public: nothing may link back to (and so notify) the upstream issues.
    assert "github.com/pydantic" not in sent["body"]
    assert "Dup of `#42`, see `pydantic/pydantic#42`" in sent["body"]


@respx.mock
async def test_post_reply_sandbox_issue_is_a_comment():
    respx.post(f"{API}/repos/me/sandbox/issues/5/comments").respond(json={"html_url": "u"})
    res = await gh.post_reply("me/sandbox", 5, "hello")
    assert res["mode"] == "comment"


@respx.mock(assert_all_called=False)
async def test_post_reply_refuses_without_post_repo(monkeypatch):
    monkeypatch.delenv("POST_REPO")
    any_post = respx.post(url__regex=r".*").respond(json={})
    with pytest.raises(gh.PostNotAllowed):
        await gh.post_reply("pydantic/pydantic", 1, "x")
    assert not any_post.called


def test_no_backlinks_keeps_sandbox_links():
    text = "See me/sandbox#3, https://github.com/me/sandbox/issues/4, other/repo#5 and #6"
    assert gh.no_backlinks(text, "me/sandbox", mirror=False) == (
        "See me/sandbox#3, https://github.com/me/sandbox/issues/4, `other/repo#5` and #6"
    )
    assert gh.no_backlinks("fixed in #6; `#7` already code", "me/sandbox", mirror=True) == (
        "fixed in `#6`; `#7` already code"
    )
