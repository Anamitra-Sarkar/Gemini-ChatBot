import os
import asyncio
import time
import uuid
from typing import AsyncGenerator

import openai

# Configure Blackbox API only if key is available
blackbox_api_key = os.getenv("BLACKBOX_API_KEY")
if blackbox_api_key:
    openai.api_key = blackbox_api_key
    openai.api_base = "https://api.blackbox.ai/v1"  # Assuming Blackbox uses OpenAI-compatible API
else:
    print("Warning: BLACKBOX_API_KEY not set. Blackbox functionality will be disabled.")


async def _blackbox_token_stream(prompt: str, model: str, system_context: str | None = None) -> AsyncGenerator[str, None]:
    # Use Blackbox API streaming; if it's not configured this will raise.
    if not os.getenv("BLACKBOX_API_KEY"):
        raise RuntimeError("BLACKBOX_API_KEY not configured")

    try:
        messages = []
        if system_context:
            messages.append({"role": "system", "content": system_context})
        messages.append({"role": "user", "content": prompt})

        client = openai.AsyncOpenAI(api_key=blackbox_api_key, base_url="https://api.blackbox.ai/v1")
        response = await client.chat.completions.create(
            model=model,
            messages=messages,
            stream=True
        )

        async for chunk in response:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
    except Exception as e:
        raise


async def stream_chat_tokens(request, prompt: str, model: str, system_context: str | None = None) -> AsyncGenerator[str, None]:
    # meta event: send chat_id and message_id on first yield
    # Consumers build SSE lines from yielded strings (SSE payloads)
    # Generate a unique chat/message id for new chats
    # First yield meta event as JSON string
    chat_id = str(uuid.uuid4())
    message_id = str(uuid.uuid4())
    meta = f"event: meta\ndata: {{\"chat_id\": \"{chat_id}\", \"message_id\": \"{message_id}\"}}\n\n"
    yield meta

    try:
        async for token in _blackbox_token_stream(prompt, model, system_context=system_context):
            # check disconnect
            try:
                if await request.is_disconnected():
                    break
            except Exception:
                pass
            # send token event
            # escape newlines
            token_payload = token.replace("\n", "\\n")
            yield f"event: token\ndata: {{\"text\": \"{token_payload}\"}}\n\n"
        # done
        yield "event: done\ndata: {}\n\n"
    except asyncio.CancelledError:
        # client disconnected / aborted
        try:
            yield "event: error\ndata: {\"message\": \"generation aborted\"}\n\n"
        except Exception:
            pass
    except Exception as e:
        yield f"event: error\ndata: {{\"message\": \"{str(e)}\"}}\n\n"
