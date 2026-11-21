import os
from openai import OpenAI
from dotenv import load_dotenv
import openai

print("1. loading env")
load_dotenv()

print("2. creating client")
client=OpenAI(base_url=os.getenv("LLM_BASE_URL"), api_key=os.getenv("LLM_API_KEY"), timeout=30, max_retries=0)


print("3. send req to model")
try:
    r= client.chat.completions.create(
        model=os.getenv("LLM_MODEL"),
        messages=[{"role": "user", "content": "say hi in 3 indian languages"}],
    )
    print("4. got reply")
    print(r.choices[0].message.content)
except openai.APIStatusError as e:
    print("Status code:", e.status_code)
    print("Google says:", e.response.text)
