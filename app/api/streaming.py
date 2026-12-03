"""Convert a screened completion into buffered OpenAI-compatible SSE."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from app.schemas.openai import ChatCompletionResponse


async def completion_events(
    completion: ChatCompletionResponse, *, include_usage: bool
) -> AsyncIterator[str]:
    base: dict[str, Any] = {
        "id": completion.id,
        "object": "chat.completion.chunk",
        "created": completion.created,
        "model": completion.model,
    }
    if completion.system_fingerprint is not None:
        base["system_fingerprint"] = completion.system_fingerprint
    content_choices = []
    final_choices = []
    for choice in completion.choices:
        delta = choice.message.model_dump(mode="json", exclude_unset=True)
        delta["role"] = "assistant"
        content_choices.append(
            {
                "index": choice.index,
                "delta": delta,
                "finish_reason": None,
                "logprobs": choice.logprobs,
            }
        )
        final_choices.append(
            {"index": choice.index, "delta": {}, "finish_reason": choice.finish_reason}
        )
    yield f"data: {json.dumps({**base, 'choices': content_choices})}\n\n"
    yield f"data: {json.dumps({**base, 'choices': final_choices})}\n\n"
    if include_usage and completion.usage is not None:
        usage_chunk = {**base, "choices": [], "usage": completion.usage.model_dump()}
        yield f"data: {json.dumps(usage_chunk)}\n\n"
    yield "data: [DONE]\n\n"
