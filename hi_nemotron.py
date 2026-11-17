#!/home/kibria/repo-tutor/.venv/bin/python
import os
import openai

os.environ['NVIDIA_API_KEY'] = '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'

client = openai.OpenAI(
    base_url='https://integrate.api.nvidia.com/v1',
    api_key=os.environ['NVIDIA_API_KEY']
)

response = client.chat.completions.create(
    model='nvidia/nemotron-3.5-lightning-30b-a3b',
    messages=[{'role': 'user', 'content': 'say hi'}]
)
print(response.choices[0].message.content)
