"""Which model answers a member, for each kind of work: by their account, the levels they may use, and what they chose
for Marcel or for a sidekick (ai_accounts.py decides, ai_file.py keeps). And the key each account answers with.

An account's key is in the server's own secrets as `MARCEL_KEY_<NAME>`, the account's name in capitals. For the
account `home` the provider's own variable counts too, as the model library reads it; `MARCEL_KEY_HOME` goes before
it. A key is read when a message begins and is handed to the provider's own library. It is never written, logged or
answered.
"""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic_ai.capabilities import AbstractCapability, ModelFallback
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelAuthenticationError,
    ModelEmptyResponseError,
    ModelNotFoundError,
    ModelQuotaExceededError,
    ModelRequestRejectedError,
    OutputTokenLimitExceeded,
)
from pydantic_ai.models import Model, infer_model
from pydantic_ai.providers import Provider, infer_provider_class

from marcel_server import claude_names, no_key
from marcel_server.ai_accounts import AUTO, Account, Work, fallback_for, model_for
from marcel_server.ai_file import HOME, FamilyAI

What = Literal['conversation', 'side chat', 'project', 'drawing', 'job', 'helper', 'web']
"""What a model is asked for: a member's own conversation, a side chat, the talk in a project with its work that
waited for a device, an avatar drawing, a job, a helper's task, a look on the web."""

_KIND: dict[What, Work] = {
    'conversation': 'talk',
    'side chat': 'talk',
    'project': 'talk',
    'drawing': 'talk',
    'job': 'task',
    'helper': 'task',
    'web': 'small',
}


@dataclass(frozen=True)
class Answers:
    """What one piece of work runs with."""

    # None: the model the agent was given itself, or for a helper and the web the one of the run that asks. Only
    # where models are handed in as they are, as in a test.
    model: Model | None
    # What a run takes beside it: the model that answers when the first cannot, if the account has one below it.
    then: tuple[AbstractCapability[Any], ...] = ()
    # The account costs nothing: what it answers counts in nobody's limit.
    free: bool = False


class WhichModel(Protocol):
    """Says which model a member's work runs with. Asked when the work begins: a change of the accounts holds from
    the next message, and what runs ends on the model it began with."""

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        """`chosen`: what the sidekick is set to whose talk it is. None: what the member chose for Marcel."""
        ...  # pragma: no cover


class AsGiven:
    """Every piece of work runs with the model that was handed in for it, as it is: nothing is chosen. For where no
    family's accounts are at hand, as in a test with a scripted model."""

    def __init__(self, given: Mapping[What, Model] | None = None) -> None:
        self._given = given or {}

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        return Answers(self._given.get(what))


def key_of(account: str) -> str:
    """The name of the variable that holds an account's key."""
    return f'MARCEL_KEY_{account.upper()}'


class Models:
    """The model for a member's work, by the family's accounts."""

    def __init__(
        self, ai: FamilyAI, make: Callable[[Account, str], Model], chosen: Callable[[str], str] = lambda _: AUTO
    ) -> None:
        """`make`: the model of this name with the account's key. `chosen`: what a member chose for Marcel."""
        self._ai = ai
        self._make = make
        self._chosen = chosen

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        account, levels = self._ai.of(member_id)
        first = model_for(account, levels, _KIND[what], self._chosen(member_id) if chosen is None else chosen)
        second = fallback_for(account, levels, first)
        then = () if second is None else (when_it_cannot_answer(self._make(account, second)),)
        return Answers(self._make(account, first), then, account.free)


def when_it_cannot_answer(model: Model) -> ModelFallback[Any]:
    """`model` answers when the model asked cannot, where that can help."""
    # The three named errors also stand for a reply, not streamed, that ended that way: the library's defaults.
    # Whether the next model may answer after a safety refusal (ContentFilterError) is ARCH-2's to decide.
    return ModelFallback(
        model, fallback_on=[can_help, ModelEmptyResponseError, ContentFilterError, OutputTokenLimitExceeded]
    )


def can_help(error: Exception) -> bool:
    """Whether another model of the same account can answer after this (AUDIT-4): when the model asked cannot answer
    now, or no longer exists. A request refused as wrong or too long would be refused again. A refused key or an
    empty account is the account's own, and no other account ever answers in its place: that is another key and
    another bill.

    Stored thinking needs nothing here: Anthropic leaves out what the Claude model it is sent to cannot read."""
    if isinstance(error, ModelAuthenticationError | ModelQuotaExceededError):
        return False
    if isinstance(error, ModelRequestRejectedError):
        return isinstance(error, ModelNotFoundError)
    return isinstance(error, ModelAPIError)


def with_keys(secrets_file: str, keys: Mapping[str, str] = os.environ) -> Callable[[Account, str], Model]:
    """Makes a model with its account's key. `secrets_file`: named to the member when a key is missing. `keys`: the
    server's own secrets."""

    def made(account: Account, model: str) -> Model:
        variable = key_of(account.name)
        key = keys.get(variable, '').strip()
        if key:
            return _with_key(model, key)
        if account.name == HOME:
            # The provider's own variable, as the model library reads it. Without it: one plain sentence.
            return no_key.made(model, secrets_file) or infer_model(model)
        return no_key.refusing(model, no_key.sentence(variable, secrets_file))

    return made


def _with_key(model: str, key: str) -> Model:
    def provider(name: str) -> Provider[Any]:
        # Each provider's own class takes its key by this name; the library types the class without it.
        of_this_name: Callable[..., Provider[Any]] = infer_provider_class(name)
        return of_this_name(api_key=key)

    if model.startswith('anthropic:'):
        # A Claude the library does not know by name yet is told what it is (claude_names.py).
        told = claude_names.made(model, provider('anthropic'))
        if told is not None:
            return told
    return infer_model(model, provider_factory=provider)
