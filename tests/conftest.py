import socket
import threading
import time

import httpx
import pytest
import uvicorn

from tests.fakes.fake_services import SANDBOX, app as fake_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def fake_url():
    """Run the fake GitHub + LLM server in a background thread for the whole test session."""
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(fake_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(f"{url}/__posts", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield url
    server.should_exit = True


@pytest.fixture
def fake_env(fake_url, monkeypatch, tmp_path):
    """Point every external call at the fake server and every file write at tmp_path."""
    httpx.post(f"{fake_url}/__reset")
    monkeypatch.setenv("GITHUB_API_URL", fake_url)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    monkeypatch.setenv("LLM_BASE_URL", f"{fake_url}/v1")
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    monkeypatch.setenv("LLM_RPS", "100")
    monkeypatch.setenv("POST_REPO", SANDBOX)
    monkeypatch.setenv("OUTPUTS_DIR", str(tmp_path / "outputs"))
    monkeypatch.setenv("TRACES_DIR", str(tmp_path / "traces"))
    monkeypatch.setenv("CHECKPOINT_DB", ":memory:")
    return fake_url


def posts(fake_url) -> list[dict]:
    return httpx.get(f"{fake_url}/__posts").json()
