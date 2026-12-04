# GitHub Issue Triage Agent

[![CI](https://github.com/VV5456/triage-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/VV5456/triage-agent/actions/workflows/ci.yml)

An AI agent that triages GitHub issues for [pydantic/pydantic](https://github.com/pydantic/pydantic).
For each new issue it:

1. **finds likely duplicates** among earlier issues,
2. **suggests labels** (only ones that exist in the repo),
3. **points to the files** that are probably involved, and
4. **drafts a reply**.

**A human approves every reply before anything is posted.** The agent only *reads* pydantic/pydantic.
Approved replies go to a sandbox repo I own ([VV5456/triage-sandbox](https://github.com/VV5456/triage-sandbox)),
never upstream.

![Review screen](docs/images/review.png)

**Stack:** LangGraph + LangChain (agent) · MCP / FastMCP (tools) · FastAPI · MongoDB, Express, React, Node (dashboard) ·
pytest, Vitest, Playwright · any OpenAI-compatible LLM (currently Groq).

---

## Contents

- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Evaluation](#evaluation)
- [Testing](#testing)
- [Project layout](#project-layout)
- [Limitations and next steps](#limitations-and-next-steps)

---

## How it works

```mermaid
flowchart LR
    U[Maintainer] -->|review, edit, approve| W[React dashboard]
    W -->|/api| E[Express API]
    E <--> M[(MongoDB)]
    E -->|HTTP| A[Agent service<br/>FastAPI + LangGraph]
    A -->|ChatOpenAI| L[LLM<br/>OpenAI-compatible]
    A <-->|MCP over stdio| S[MCP server<br/>FastMCP]
    S -->|read only| G[GitHub: pydantic/pydantic]
    S -->|write, allowlisted| X[GitHub: sandbox repo]
```

The project is split so that each part knows as little as possible about the others:

| Part | Role | Knows about |
|---|---|---|
| `mcp_server/` | **the hands**: calls the GitHub API, exposed as MCP tools | GitHub, nothing about AI |
| `agent/` | **the brain**: LangGraph workflow, gets its tools from the MCP server at runtime | the LLM, nothing about GitHub |
| `server/` | Express API, stores triages in MongoDB, calls the agent service | HTTP + database |
| `web/` | React dashboard where a person reviews and approves | the API |

### The agent graph

```mermaid
stateDiagram-v2
    [*] --> fetch_issue
    fetch_issue --> plan_search: issue + label list
    plan_search --> search: LLM writes short queries
    search --> analyze: candidate issues + files
    analyze --> search: needs more search (max 2 rounds)
    analyze --> review: structured TriageResult
    review --> post: approve / edit (human)
    review --> save: reject
    post --> save: post_reply (sandbox only)
    save --> [*]
```

- **Structured output.** The LLM returns Pydantic models (`SearchPlan`, `TriageResult`) through function
  calling, with a JSON-mode fallback when a model answers in prose.
- **Human in the loop.** The `review` node calls LangGraph's `interrupt()`. The run is checkpointed to SQLite and
  resumed when someone clicks *Approve* or *Reject*, even after a restart.
- **Self-correction.** If no candidate fits, the model asks for new queries and the graph loops back to `search`.
- **Guardrails in code, not in the prompt.** Duplicate numbers must come from the search results, labels must
  exist in the repo, the issue's own labels are hidden from the model, and the post tool can only write to `POST_REPO`.
- **Tracing.** Each node writes a JSONL line (timings, queries, tokens) to `traces/`; the dashboard shows it.

`agent/loop.py` is a plain hand-written tool-calling loop with the same tools. It is kept as the baseline
to compare the graph against.

### MCP tools

| Tool | What it does |
|---|---|
| `get_issue` | title, trimmed body, author, created date |
| `search_issues` | keyword search; `created_before` and `exclude_number` keep evals honest |
| `search_code` | file paths that match identifiers |
| `read_file` | trimmed file contents |
| `list_labels` | the repo's real labels |
| `post_reply` | posts an approved reply, **only** to the sandbox repo |

How `post_reply` stays safe: an issue that lives in the sandbox gets a comment. An upstream issue gets a new
issue in the sandbox that names it as plain text, without a link, so GitHub never shows a backlink on the
real project.

Tool outputs are kept small (issue bodies cut to 1,500 characters, search snippets to 300) because free-tier
LLMs limit tokens per minute. All LLM calls share a rate limiter (`LLM_RPS`) and retry 429s with backoff.

---

## Quick start

**You need:** Python 3.11 with [uv](https://docs.astral.sh/uv/), Node 24, and Docker (optional, for MongoDB).

### 1. Configure

```bash
cp .env.example .env
```

Fill in `.env`:

| Variable | What to put |
|---|---|
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | any OpenAI-compatible provider (all three from the **same** provider) |
| `GITHUB_TOKEN` | fine-grained token; reading public repos needs no extra scopes. Give it *Issues: read/write* on `POST_REPO` only |
| `POST_REPO` | a repo **you own**. It is the only place the agent can write |
| `MONGODB_URI` | leave empty to use an in-memory MongoDB in development |

### 2. Install

```bash
uv sync
npm ci
```

### 3. Run the full app (three terminals)

```bash
docker compose up -d                              # MongoDB on 127.0.0.1:27018 (optional)
uv run uvicorn agent.service:app --port 8001      # agent service (starts the MCP server itself)
npm run dev:server                                # Express API on :4000
npm run dev:web                                   # dashboard on http://127.0.0.1:5173
```

Open the dashboard, enter an issue number (for example `14328`), review the draft, then approve, edit or reject it.

### Or use it from the terminal

```bash
uv run python -m agent.cli 14328                  # triage and approve/edit/reject in the terminal
uv run python -m agent.cli 14328 --no-review      # print the draft only, post nothing
uv run python -m agent.loop 14328                 # the hand-written baseline loop
uv run mcp dev mcp_server/server.py               # inspect the MCP tools in the MCP Inspector
```

---

## Evaluation

The eval set is **40 real, closed pydantic issues** whose duplicate is recorded by GitHub itself (GraphQL
`duplicateOf`). Only pairs where the original was filed before the duplicate are kept.

To keep the test fair, the agent only sees issues created **before** each test issue, and the test issue's
own labels are hidden. Nothing is posted during evals: each run stops at the approval step.

**v1 results** (LangGraph agent, `openai/gpt-oss-120b` on Groq, 40 issues):

| Metric | Score | Meaning |
|---|---|---|
| Duplicate hit@1 | **25%** | the top suggested duplicate is the right one |
| Duplicate hit@3 | **25%** | the right one is in the top 3 suggestions |
| Retrieval recall | **35%** | the right one appeared anywhere in the search results |
| Label precision | 42.5% | suggested labels that maintainers also applied |
| Label recall | 100% | maintainers' labels that were suggested |
| Valid output rate | 100% | runs that returned a well-formed `TriageResult` |
| Errors | 0 / 40 | |
| Cost and speed | ~2,940 tokens, ~24 s per issue (median) | |

The main weakness is retrieval: in 65% of cases keyword search never surfaces the true duplicate, so the model
never gets a chance to pick it. Full per-issue results are in `eval/results/` and on the dashboard's *Evals* page.
A baseline-loop run for comparison is still to come.

```bash
uv run python -m eval.build_dataset --size 40                     # rebuild the dataset
uv run python -m eval.run_eval --agent graph --label "v1"          # or --agent baseline
uv run python -m eval.run_eval --limit 5                          # quick smoke run
```

Item outputs are cached, so an interrupted run continues where it stopped. Use `--fresh` to ignore the cache.

---

## Testing

Every test runs offline. `tests/fakes/fake_services.py` is a small FastAPI app that imitates both the GitHub
REST API and an OpenAI-compatible LLM, so results are deterministic and nothing touches the real GitHub.

| Layer | What it checks | Tool |
|---|---|---|
| Unit | GitHub client: trimming, query cleaning, rate-limit and 404 errors, the post allowlist | pytest + respx |
| MCP contract | the real server process exposes 6 tools, errors come back as tool errors, posting only to the sandbox | pytest + MCP stdio |
| Agent | graph routing, re-search loop, JSON-mode fallback, approve/edit/reject, no double resume, traces | pytest + fakes |
| Service | FastAPI endpoints, validation, SQLite checkpointer | pytest + TestClient |
| API | Express routes, atomic approval (two clicks give one post), agent failures | Vitest + supertest + in-memory MongoDB |
| **End to end** | browser → React → Express → MongoDB → LangGraph → MCP → fakes: triage, edit, approve, exactly one post to the sandbox and none upstream | Playwright |

```bash
uv run pytest            # Python: unit, MCP contract, agent, service
npm run test:server      # Express API
npm run test:e2e         # full stack in a real browser
```

CI runs all three suites on every push to `main`.

---

## Project layout

```
mcp_server/   github_client.py (plain GitHub functions), server.py (FastMCP tools)
agent/        graph.py (LangGraph), loop.py (baseline), mcp_client.py, llm.py, prompts.py,
              schemas.py, keywords.py, tracing.py, approval.py, cli.py, service.py (FastAPI)
server/       Express + Mongoose API
web/          React + Vite dashboard
eval/         dataset.jsonl, build_dataset.py, run_eval.py, metrics.py, results/
tests/        pytest suites and fakes/
e2e/          Playwright tests
docs/images/  screenshots
```

---

## Limitations and next steps

- **Retrieval is keyword search** through the GitHub API, so duplicates written in different words are missed.
  Embedding search over an index of past issues is the obvious next improvement.
- **Free-tier rate limits** make a 40-issue eval take most of an hour.
- **Label scores are approximate**: they compare against labels maintainers added later, which are often incomplete.
- **Next:** measure the baseline loop on the same 40 issues, improve retrieval, and re-measure.
