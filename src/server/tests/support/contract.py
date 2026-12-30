"""The example messages of `src/contract/`: what the server and the apps agreed to say to each other."""

import json
from pathlib import Path
from typing import Any

_EXAMPLES = Path(__file__).resolve().parents[4] / 'src' / 'contract'


def example(name: str) -> Any:
    return json.loads((_EXAMPLES / f'{name}.json').read_text())


def form(message: object) -> object:
    """The form of a message: its fields and what kind of value each holds, whatever the values are. A list is
    taken to hold one kind of thing: its first."""
    if isinstance(message, dict):
        return {name: form(value) for name, value in sorted(message.items())}
    if isinstance(message, list):
        return [form(message[0])] if message else []
    return type(message).__name__
