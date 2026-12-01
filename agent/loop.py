import os
import sys
from openai import OpenAI
from dotenv import load_dotenv
import json

# Models and GitHub issues use characters (emoji, special spaces) that Windows' default
# text encoding cannot print when output is captured or sent to a file. UTF-8 can.
sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

client=OpenAI(base_url=os.getenv("LLM_BASE_URL"), api_key=os.getenv("LLM_API_KEY"), timeout=30)
MODEL=os.getenv("LLM_MODEL")

TOOLS= [
    {
        "type": "function",
        "function":{
            "name": "get_weather",
            "description": "get the temperature of a city in celcius",
            "parameters":{
                "type": "object",
                "properties": {"city":{"type":"string", "description": "City eg. Mumbai"}},
                "required":["city"],
            },
        },
    }
]

# A fake tool: the answer is hardcoded so we can learn the loop without a real weather API.
def get_weather(city):
    return {"city": city, "temp_c": 31}

# The model sends a tool's name as text, so this maps that text to the real function.
# It is also a safety list: the model can only run functions we put here.
TOOL_FUNCTIONS={"get_weather": get_weather}

def run_agent(task, max_steps=8):
    # Created inside the function so every task starts with a fresh conversation.
    messages=[{"role": "user", "content": task}]

    # max_steps caps the model calls, so a confused model cannot loop forever and burn our quota.
    for step in range(1, max_steps+1):
        r=client.chat.completions.create(model=MODEL, messages=messages, tools=TOOLS)
        msg=r.choices[0].message
        print(f"[step {step}] finish_reason:", r.choices[0].finish_reason)
        # Save the model's message first: each tool result must come after the request it answers.
        messages.append(msg)

        # No tool requests means the model is finished, so this is the final answer.
        if not msg.tool_calls:
            return msg.content

        for call in msg.tool_calls:
            # Arguments arrive as text, so turn them into a dictionary before calling the function.
            args=json.loads(call.function.arguments)
            result=TOOL_FUNCTIONS[call.function.name](**args)
            print("  TOOL", call.function.name, args, "->", result)
            # The id links this result to its request. content must be text, hence json.dumps.
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})

    # We only get here if the model was still asking for tools on the last step.
    return f"Stopped: no final answer after {max_steps} steps."

# Only run the demo when this file is run directly, not when another file imports run_agent.
if __name__ == "__main__":
    print("FINAL ANSWER:", run_agent("whats the weather in mumbai"))
