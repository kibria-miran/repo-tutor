#!/usr/bin/env python3
import os
import sys
import openai

api_key = os.environ.get("NVIDIA_API_KEY")
if not api_key:
    print("Error: NVIDIA_API_KEY environment variable is not set.", file=sys.stderr)
    sys.exit(1)

client = openai.OpenAI(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=api_key,
)

response = client.chat.completions.create(
    model="nvidia/nemotron-3.5-lightning-30b-a3b",
    messages=[{"role": "user", "content": "say hi"}],
)
print(response.choices[0].message.content)
