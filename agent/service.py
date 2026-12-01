"""HTTP service around the LangGraph agent, called by the Express API.

    uv run uvicorn agent.service:app --port 8001

POST /triage                      start a run; returns when it pauses for approval (or fails)
GET  /triage/{thread_id}          current state of a run
POST /triage/{thread_id}/decision approve / edit / reject; resumes the paused graph
GET  /health                      liveness + which repos are configured

Paused runs live in a SQLite checkpointer (CHECKPOINT_DB), so they survive a restart.
"""

import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field

from agent.config import ROOT, env, target_repo
from agent.graph import build_graph, resume_triage, snapshot, start_triage
from agent.llm import make_llm
from agent.mcp_client import open_toolbox


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = env("CHECKPOINT_DB", str(ROOT / "data" / "checkpoints.sqlite"))
    if db != ":memory:":
        (ROOT / "data").mkdir(exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(db) as saver, open_toolbox() as toolbox:
        app.state.graph = build_graph(toolbox, make_llm(), checkpointer=saver)
        yield


app = FastAPI(title="triage-agent", lifespan=lifespan)


class TriageRequest(BaseModel):
    issue_number: int = Field(gt=0)
    repo: str | None = Field(default=None, pattern=r"^[\w.-]+/[\w.-]+$")
    thread_id: str | None = Field(default=None, pattern=r"^[\w.-]{1,64}$")


class Decision(BaseModel):
    action: Literal["approve", "reject"]
    reply: str | None = Field(default=None, max_length=10000)
    labels: list[str] | None = None
    reviewer: str | None = Field(default=None, max_length=100)


@app.get("/health")
async def health():
    return {"ok": True, "target_repo": target_repo(), "post_repo": env("POST_REPO")}


@app.post("/triage")
async def triage(req: TriageRequest):
    thread_id = req.thread_id or uuid.uuid4().hex
    existing = await snapshot(app.state.graph, thread_id)
    if existing["status"] != "not_found":
        raise HTTPException(409, f"Thread {thread_id} already exists.")
    return await start_triage(app.state.graph, req.repo or target_repo(), req.issue_number, thread_id)


@app.get("/triage/{thread_id}")
async def get_triage(thread_id: str):
    snap = await snapshot(app.state.graph, thread_id)
    if snap["status"] == "not_found":
        raise HTTPException(404, "Unknown thread.")
    return snap


@app.post("/triage/{thread_id}/decision")
async def decide(thread_id: str, decision: Decision):
    try:
        return await resume_triage(app.state.graph, thread_id, decision.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(409, str(e))
