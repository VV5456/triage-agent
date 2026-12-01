"""FastAPI service tests: real app + lifespan (MCP subprocess, SQLite checkpointer), fake externals."""

from fastapi.testclient import TestClient

from tests.conftest import posts


def test_triage_approve_flow_over_http(fake_env):
    from agent.service import app

    with TestClient(app) as client:
        assert client.get("/health").json()["post_repo"] == "VV5456/triage-sandbox"

        r = client.post("/triage", json={"issue_number": 101, "repo": "pydantic/pydantic", "thread_id": "svc-1"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "awaiting_approval"

        assert client.post("/triage", json={"issue_number": 101, "thread_id": "svc-1"}).status_code == 409
        assert client.get("/triage/svc-1").json()["result"]["duplicates"][0]["number"] == 42
        assert client.get("/triage/missing").status_code == 404

        r = client.post("/triage/svc-1/decision", json={"action": "approve", "labels": ["bug V2"]})
        assert r.json()["status"] == "posted"
        assert len(posts(fake_env)) == 1
        # A second decision on the same run is refused.
        assert client.post("/triage/svc-1/decision", json={"action": "approve"}).status_code == 409


def test_validation_errors(fake_env):
    from agent.service import app

    with TestClient(app) as client:
        assert client.post("/triage", json={"issue_number": -1}).status_code == 422
        assert client.post("/triage", json={"issue_number": 1, "repo": "bad repo"}).status_code == 422
        assert client.post("/triage/x/decision", json={"action": "delete"}).status_code == 422
