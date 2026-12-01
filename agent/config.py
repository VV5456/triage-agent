"""Settings from .env. Values are read when needed and never printed."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def target_repo() -> str:
    return env("TARGET_REPO", "pydantic/pydantic")


def outputs_dir() -> Path:
    return Path(env("OUTPUTS_DIR", str(ROOT / "outputs")))


def traces_dir() -> Path:
    return Path(env("TRACES_DIR", str(ROOT / "traces")))


MAX_SEARCH_ROUNDS = int(env("MAX_SEARCH_ROUNDS", "2"))
