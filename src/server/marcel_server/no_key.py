"""A model whose provider's key is missing: Marcel starts all the same, and a message is answered with one plain
sentence that says which key is missing and where to put it.

The model library reads each provider's key itself (SETTINGS-1) and knows which one each provider needs (MODEL-1).
Where it cannot make a model for lack of that key, this stand-in takes the model's place. It asks nobody anything.
"""

import re
from collections.abc import AsyncIterator
from typing import Any

from pydantic_ai.capabilities import ResolveModelId
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.function import AgentInfo, FunctionModel

from marcel_server import claude_names
from marcel_server.words import Said

# The libraries name the missing setting between backticks: "Set the `OPENAI_API_KEY` environment variable".
_KEY_NAMED = re.compile(r'`([A-Z][A-Z0-9_]*)`')


class KeyMissingError(Exception):
    """A message could not be answered because the provider's key is missing. `said` is written for the member, in
    both languages; the error's own text is the English."""

    def __init__(self, said: Said) -> None:
        super().__init__(said.en)
        self.said = said


def key_missing_for(model: str) -> tuple[str | None, str | None]:
    """Why the model library cannot make this model. (None, None): it can. (key, None): for lack of this key.
    (None, error): for another reason, in the library's words. `test` is the library's stand-in."""
    if model in ('', 'test'):
        return None, None
    try:
        infer_model(model)
    # A provider's own library may refuse in its own words and type: OpenAI's refuses an empty key.
    except Exception as error:
        key = _KEY_NAMED.search(str(error))
        return (key[1], None) if key is not None else (None, str(error))
    return None, None


def sentence(key: str, secrets_file: str) -> Said:
    """What the member reads. `secrets_file`: where this server keeps its keys; empty when it was not told."""
    where = f'the file {secrets_file}' if secrets_file else 'its settings'
    waar = f'het bestand {secrets_file}' if secrets_file else 'de instellingen'
    return Said(
        f'Marcel has no key for its AI yet, so it cannot answer. On the server, put {key} in {where} '
        'and start Marcel again.',
        f'Marcel heeft nog geen sleutel voor zijn AI en kan dus niet antwoorden. Zet op de server {key} in {waar} '
        'en start Marcel opnieuw.',
    )


def say_which_key_is_missing(secrets_file: str) -> ResolveModelId[Any]:
    """For an agent: a model whose provider's key is missing is, when a run comes to it, a stand-in that answers
    every request with the sentence. Every other model is left to the model library, as it was named, but for a
    Claude it does not know by name yet (claude_names.py)."""

    def resolve(ctx: object, model: str) -> Model | None:
        return made(model, secrets_file)

    return ResolveModelId(resolve)


def made(model: str, secrets_file: str) -> Model | None:
    """The model of this name, where the model library is not left to make it: None is the library's."""
    key, _ = key_missing_for(model)
    if key is None:
        # With its key: a Claude the library does not know by name yet is told what it is (claude_names.py).
        return claude_names.made(model)
    return refusing(model, sentence(key, secrets_file))


def refusing(model: str, said: Said) -> Model:
    """A stand-in for the model of this name that answers every request with `said`, and asks nobody anything."""

    def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise KeyMissingError(said)

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
        raise KeyMissingError(said)
        yield ''  # pragma: no cover  (never reached: this line only makes it a stream)

    return FunctionModel(answer, stream_function=stream, model_name=model.partition(':')[2] or model)
