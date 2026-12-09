"""
Shared wrapper around the Anthropic client.

Why this exists: Claude Sonnet 5.5 has adaptive thinking that is always on
(high effort by default). This breaks the old call pattern in two ways:

1. ``response.content[0]`` may be a ``thinking`` block instead of a text
   block, so ``.text`` raises AttributeError.
2. Thinking tokens are drawn from ``max_tokens``, so at high effort the JSON
   output gets truncated mid-stream (stop_reason == "max_tokens") and fails
   to parse.

This module provides:

- ``MODEL``: the single model id used everywhere.
- ``EFFORT``: a low effort level for classification/extraction tasks, passed
  via ``output_config.effort`` to keep latency and cost down.
- ``json_call()``: a ``messages.create`` wrapper that caps effort, picks the
  first *text* block (skipping thinking blocks), and raises a clear error if
  the response was truncated.
"""
import logging

import anthropic

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-5-5"

# Low effort = minimal adaptive thinking. The pipeline tasks (scoring, source
# evaluation, writing) don't benefit from deep reasoning; per Anthropic docs,
# effort is the right lever for steering thinking on Sonnet 5.5.
EFFORT = "low"


class TruncatedResponseError(Exception):
    """Raised when the model hit max_tokens before finishing its response."""


def _extract_text(response: anthropic.types.Message) -> str:
    """Return the concatenated text of all text blocks, skipping thinking blocks.

    On Sonnet 5.5 a response may begin with one or more thinking blocks, so
    content[0] cannot be assumed to be the text block.
    """
    texts = [
        block.text.strip()
        for block in response.content
        if getattr(block, "type", None) == "text"
    ]
    if not texts:
        raise TruncatedResponseError(
            f"No text block in response (stop_reason={response.stop_reason!r})"
        )
    return "\n".join(texts)


def json_call(
    client: anthropic.Anthropic,
    *,
    system: str,
    user_message: str,
    max_tokens: int = 8192,
    follow_up: str | None = None,
    extra_messages: list | None = None,
) -> str:
    """Call Claude and return the raw text response.

    Handles the Sonnet 5.5 quirks: caps thinking effort and skips thinking
    blocks when extracting the response text.
    """
    messages: list = list(extra_messages or [])
    messages.append({"role": "user", "content": user_message})
    if follow_up:
        messages.append({"role": "user", "content": follow_up})

    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
        output_config={"effort": EFFORT},
    )

    if response.stop_reason == "max_tokens":
        raise TruncatedResponseError(
            f"Response truncated at max_tokens={max_tokens}; "
            "increase max_tokens or lower effort."
        )

    return _extract_text(response)