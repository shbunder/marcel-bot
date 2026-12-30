"""The example messages of `src/contract/`: what the server and the apps agreed to say to each other."""

import json
from pathlib import Path
from typing import Any


def repository() -> Path:
    """The folder of the whole repository. Looked for, not counted up to: the check that plants bugs runs the tests
    from a copy that lies one folder deeper (`mutants/`)."""
    return next(folder for folder in Path(__file__).resolve().parents if (folder / 'src' / 'contract').is_dir())


_EXAMPLES = repository() / 'src' / 'contract'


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
