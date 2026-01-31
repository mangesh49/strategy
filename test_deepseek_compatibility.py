import dontshareconfig as d
from openai import OpenAI
import sys

try:
    # Initialize client with DeepSeek config
    client = OpenAI(api_key=d.key, base_url=d.base_url)
    
    # Test Standard Chat Completion (which usually works)
    print("Testing Chat Completion...")
    response = client.chat.completions.create(
        model=d.model,
        messages=[
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Say hello!"}
        ]
    )
    print("Chat Completion Success:")
    print(response.choices[0].message.content)

except Exception as e:
    print(f"\nError: {e}")
