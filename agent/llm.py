"""The LangChain chat model, pointed at any OpenAI-compatible provider (Groq, Gemini, ...).

Free tiers limit requests and tokens per minute, so:
  - a client-side rate limiter spaces out requests (LLM_RPS, default 0.4 = 24/min), and
  - max_retries makes the OpenAI SDK retry 429s with exponential backoff (it honours retry-after).
"""

from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_openai import ChatOpenAI

from agent.config import env

_limiter: InMemoryRateLimiter | None = None


def rate_limiter() -> InMemoryRateLimiter:
    """One shared limiter for every LLM call in this process (graph and baseline loop)."""
    global _limiter
    if _limiter is None:
        _limiter = InMemoryRateLimiter(
            requests_per_second=float(env("LLM_RPS", "0.4")),
            check_every_n_seconds=0.1,
            max_bucket_size=1,
        )
    return _limiter


def make_llm(temperature: float = 0.0) -> ChatOpenAI:
    return ChatOpenAI(
        model=env("LLM_MODEL"),
        base_url=env("LLM_BASE_URL"),
        api_key=env("LLM_API_KEY"),
        temperature=temperature,
        timeout=60,
        max_retries=int(env("LLM_MAX_RETRIES", "6")),
        rate_limiter=rate_limiter(),
    )
