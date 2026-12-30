"""No key, and no part of one, in a line of the log or in an answer.

A provider that refuses a key may quote it back, in part: OpenAI's does. And somebody may type a key where a model's
name belongs. So what is written for others to read passes here first.
"""

import logging
import os
import re
from collections.abc import Mapping

HIDDEN = '[a key]'

_HOLDS_A_KEY = re.compile(r'^MARCEL_KEY_|_API_KEY$|_TOKEN|_SECRET')
"""The names of the server's own variables whose value is a key."""

_SHORTEST = 8
"""A value shorter than this is no key: taking it out of every line would only make the log unreadable."""

_LOOKS_LIKE_A_KEY = re.compile(
    r"""
    \b(?:sk|pk|rk|gsk|xai|key)[-_][A-Za-z0-9_\-*]{8,}   # sk-..., sk-ant-..., sk-proj-...***..., gsk_..., xai-...
    | \bAIza[A-Za-z0-9_\-]{10,}                          # Google's
    | \bAKIA[A-Z0-9]{12,}                                # Amazon's
    | \bBearer\s+[A-Za-z0-9_\-.=]{15,}[A-Za-z0-9_\-=]
    """,
    re.VERBOSE,
)


def hidden(text: str, secrets: Mapping[str, str] = os.environ) -> str:
    """`text` with every key of the server, and everything that looks like a key or a part of one, taken out.
    `secrets`: the server's own variables."""
    # What looks like one first: a key of the server inside it would else leave its two ends standing.
    text = _LOOKS_LIKE_A_KEY.sub(HIDDEN, text)
    for name, value in secrets.items():
        if len(value) >= _SHORTEST and _HOLDS_A_KEY.search(name):
            text = text.replace(value, HIDDEN)
    return text


class WithoutKeys(logging.Formatter):
    """Writes a line of the log, with its traceback, without a key in it."""

    def format(self, record: logging.LogRecord) -> str:
        return hidden(super().format(record))
