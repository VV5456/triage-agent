"""Build the eval set: closed pydantic issues whose true duplicate is known.

Ground truth comes from GitHub itself:
  1. issues closed with reason "duplicate" -> GraphQL `duplicateOf` gives the original issue;
  2. older issues labelled "duplicate" -> a maintainer comment like "Dupe of #1234" / ".../issues/1234".
Only pairs where the original was opened BEFORE the duplicate are kept, because the agent is
only allowed to see issues that existed when the new one was filed.

    uv run python -m eval.build_dataset --repo pydantic/pydantic --size 40
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
DUP_COMMENT = re.compile(
    r"(?:dup(?:e|licate)?(?:\s+of)?|same as|tracked in)\s*:?\s*(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/|#)(\d+)",
    re.I,
)


def client() -> httpx.Client:
    return httpx.Client(
        base_url="https://api.github.com",
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"},
        timeout=30,
    )


def search_all(c: httpx.Client, q: str, pages: int = 2) -> list[dict]:
    items = []
    for page in range(1, pages + 1):
        r = c.get("/search/issues", params={"q": q, "per_page": 100, "page": page, "sort": "created", "order": "desc"})
        r.raise_for_status()
        batch = r.json()["items"]
        items += batch
        if len(batch) < 100:
            break
    return items


def duplicate_of_graphql(c: httpx.Client, owner: str, name: str, numbers: list[int]) -> dict[int, int]:
    out = {}
    for i in range(0, len(numbers), 25):
        chunk = numbers[i : i + 25]
        fields = " ".join(f"i{n}: issue(number: {n}) {{ duplicateOf {{ number }} }}" for n in chunk)
        r = c.post("/graphql", json={"query": f'query {{ repository(owner: "{owner}", name: "{name}") {{ {fields} }} }}'})
        r.raise_for_status()
        repo = (r.json().get("data") or {}).get("repository") or {}
        for n in chunk:
            dup = (repo.get(f"i{n}") or {}).get("duplicateOf")
            if dup:
                out[n] = dup["number"]
    return out


def duplicate_of_comments(c: httpx.Client, repo: str, number: int) -> int | None:
    r = c.get(f"/repos/{repo}/issues/{number}/comments", params={"per_page": 30})
    if r.status_code != 200:
        return None
    for comment in r.json():
        for m in DUP_COMMENT.finditer(comment.get("body") or ""):
            if (m.group(1) or repo).lower() == repo.lower() and int(m.group(2)) != number:
                return int(m.group(2))
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", default="pydantic/pydantic")
    p.add_argument("--size", type=int, default=40)
    p.add_argument("--out", default=str(ROOT / "eval" / "dataset.jsonl"))
    args = p.parse_args()
    owner, name = args.repo.split("/")
    c = client()

    by_reason = search_all(c, f"repo:{args.repo} is:issue reason:duplicate")
    by_label = search_all(c, f"repo:{args.repo} is:issue is:closed label:duplicate")
    issues = {i["number"]: i for i in by_reason + by_label if "pull_request" not in i}
    print(f"found {len(issues)} closed-as-duplicate issues", file=sys.stderr)

    targets = duplicate_of_graphql(c, owner, name, sorted(issues))
    rows = []
    for number in sorted(issues, reverse=True):  # newest first
        if len(rows) >= args.size:
            break
        issue = issues[number]
        target = targets.get(number) or duplicate_of_comments(c, args.repo, number)
        if not target or target == number:
            continue
        t = c.get(f"/repos/{args.repo}/issues/{target}")
        if t.status_code != 200 or "pull_request" in t.json():
            continue
        if t.json()["created_at"] >= issue["created_at"]:
            continue  # the original must already exist when the duplicate is filed
        rows.append(
            {
                "repo": args.repo,
                "number": number,
                "title": issue["title"],
                "created_at": issue["created_at"],
                "duplicate_of": target,
                "duplicate_title": t.json()["title"],
                "labels": [l["name"] for l in issue["labels"]],
                "source": "duplicateOf" if number in targets else "comment",
            }
        )
        print(f"  #{number} -> #{target}", file=sys.stderr)

    Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()
