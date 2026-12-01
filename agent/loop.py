"""Baseline agent: the hand-written tool-calling loop from Step 2, now using the real MCP tools.

No LangChain/LangGraph here on purpose. The model decides which tools to call and when to stop.
The eval compares this baseline with the LangGraph workflow in agent/graph.py.

    uv run python -m agent.loop 14328
"""

import asyncio
import json
import re
import sys

from langchain_core.utils.function_calling import convert_to_openai_tool
from openai import AsyncOpenAI

from agent import prompts
from agent.config import env, target_repo
from agent.llm import rate_limiter
from agent.mcp_client import Toolbox, ToolError, open_toolbox

# The baseline may read but never write: post_reply is not offered to the model at all.
READ_ONLY_TOOLS = ("get_issue", "search_issues", "search_code", "read_file", "list_labels")


def _client() -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=env("LLM_BASE_URL"), api_key=env("LLM_API_KEY"), timeout=60,
        max_retries=int(env("LLM_MAX_RETRIES", "6")),  # retries 429s with backoff
    )


def _parse_json(text: str | None) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


async def run_agent(toolbox: Toolbox, repo: str, number: int, max_steps: int = 8, verbose: bool = False) -> dict:
    client = _client()
    tools = [convert_to_openai_tool(t) for t in toolbox.langchain_tools if t.name in READ_ONLY_TOOLS]
    # The model sends a tool's name as text; only names in this allowlist can run.
    allowed = {t["function"]["name"] for t in tools}
    messages = [
        {"role": "system", "content": prompts.BASELINE_SYSTEM.format(repo=repo, number=number)},
        {"role": "user", "content": f"Triage issue #{number} in {repo}."},
    ]
    tokens = 0

    # max_steps caps the model calls, so a confused model cannot loop forever and burn our quota.
    for step in range(1, max_steps + 1):
        await rate_limiter().aacquire()
        r = await client.chat.completions.create(model=env("LLM_MODEL"), messages=messages, tools=tools, temperature=0)
        tokens += r.usage.total_tokens if r.usage else 0
        msg = r.choices[0].message
        # Save the model's message first: each tool result must come after the request it answers.
        messages.append(msg.model_dump(exclude_none=True))

        # No tool requests means the model is finished, so this is the final answer.
        if not msg.tool_calls:
            result = _parse_json(msg.content) or {}
            return {"result": result, "steps": step, "tokens": tokens, "ok": bool(result)}

        for call in msg.tool_calls:
            name, args = call.function.name, {}
            try:
                args = json.loads(call.function.arguments or "{}")
                if name not in allowed:
                    raise ToolError(f"Tool {name} is not available.")
                output = await toolbox.call(name, **args)
            except (ToolError, json.JSONDecodeError, TypeError) as e:
                output = {"error": str(e)[:300]}  # let the model see the error and recover
            if verbose:
                print(f"  [step {step}] {name}({args}) -> {str(output)[:120]}")
            # The id links this result to its request. content must be text, hence json.dumps.
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(output)[:4000]})

    # We only get here if the model was still asking for tools on the last step.
    return {"result": {}, "steps": max_steps, "tokens": tokens, "ok": False, "error": "no final answer"}


async def _main():
    number = int(sys.argv[1])
    async with open_toolbox() as tb:
        out = await run_agent(tb, target_repo(), number, verbose=True)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(_main())
