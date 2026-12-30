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
    # sk-..., sk-ant-..., sk-proj-...***..., gsk_..., xai-...; also around a key of the server already taken out.
    (?P<by_its_start>\b(?:sk|pk|rk|gsk|xai|key)[-_](?:[A-Za-z0-9_\-*]|\[a\ key\]){8,})
    | \bAIza[A-Za-z0-9_\-]{10,}                          # Google's
    | \bAKIA[A-Z0-9]{12,}                                # Amazon's
    | \bBearer\s+[A-Za-z0-9_\-.=]{15,}[A-Za-z0-9_\-=]
    """,
    re.VERBOSE,
)

_NOT_ONLY_WORDS = re.compile(r'[\d*\[]')
"""What a key holds and an ordinary name such as `sk-learn-something` does not: a digit, or the stars a provider puts
over the middle of one, or a key of the server that was taken out of it."""


def hidden(text: str, secrets: Mapping[str, str] = os.environ) -> str:
    """`text` with every key of the server, and everything that looks like a key or a part of one, taken out.
    `secrets`: the server's own variables."""
    # The server's own first, whole, whatever characters they hold; the longest first, for one that holds another.
    keys = [value for name, value in secrets.items() if len(value) >= _SHORTEST and _HOLDS_A_KEY.search(name)]
    for key in sorted(keys, key=len, reverse=True):
        text = text.replace(key, HIDDEN)
    # Then what looks like one, with a key of the server inside it: its two ends would else stay standing.
    return _LOOKS_LIKE_A_KEY.sub(_taken_out, text)


def _taken_out(found: re.Match[str]) -> str:
    only_words = found['by_its_start'] is not None and not _NOT_ONLY_WORDS.search(found.group())
    return found.group() if only_words else HIDDEN


class WithoutKeys(logging.Formatter):
    """Writes a line of the log, with its traceback, without a key in it."""

    def format(self, record: logging.LogRecord) -> str:
        return hidden(super().format(record))
