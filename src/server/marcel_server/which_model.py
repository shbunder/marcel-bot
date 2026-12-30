"""Which model answers a member, for each kind of work: by their account, the levels they may use, and what they chose
for Marcel or for a sidekick (ai_accounts.py decides, ai_file.py keeps). And the key each account answers with.

An account's key is in the server's own secrets as `MARCEL_KEY_<NAME>`, the account's name in capitals. For the
account `home` the provider's own variable counts too, as the model library reads it; `MARCEL_KEY_HOME` goes before
it. A key is read when a message begins and is handed to the provider's own library. It is never written, logged or
answered.
"""

import hashlib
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
from marcel_server.ai_accounts import AUTO, Account, Work, fallback_for, is_exact, model_for
from marcel_server.ai_file import HOME, FamilyAI
from marcel_server.prices import priced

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
    # The model that answers when the first cannot, the one `then` holds. None: there is none.
    second: Model | None = None


class WhichModel(Protocol):
    """Says which model a member's work runs with. Asked when the work begins: a change of the accounts holds from
    the next message, and what runs ends on the model it began with."""

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        """`chosen`: what the sidekick is set to whose talk it is. None: what the member chose for Marcel."""
        ...  # pragma: no cover

    def takes(self, member_id: str, exact: str) -> bool:
        """Whether this member may choose this exact model, for Marcel or for a sidekick: one the daily limit can
        count."""
        ...  # pragma: no cover


class AsGiven:
    """Every piece of work runs with the model that was handed in for it, as it is: nothing is chosen. For where no
    family's accounts are at hand, as in a test with a scripted model."""

    def __init__(self, given: Mapping[What, Model] | None = None) -> None:
        self._given = given or {}

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        return Answers(self._given.get(what))

    def takes(self, member_id: str, exact: str) -> bool:
        return True


def key_of(account: str) -> str:
    """The name of the variable that holds an account's key."""
    return f'MARCEL_KEY_{account.upper()}'


def has_key(account: Account, keys: Mapping[str, str] = os.environ) -> bool:
    """Whether the server has this account's key. Never the key, nor a part of it."""
    if keys.get(key_of(account.name), '').strip():
        return True
    # For `home` the provider's own variable counts too, as the model library reads it.
    return account.name == HOME and no_key.key_missing_for(account.model('normal')) == (None, None)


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
        wanted = self._chosen(member_id) if chosen is None else chosen
        if is_exact(wanted) and not _counted(account, wanted):
            # The daily limit would count its answers as nothing. Looked at here and not only at the save: the list
            # of prices and the account can change after it.
            wanted = AUTO
        first = model_for(account, levels, _KIND[what], wanted)
        second = fallback_for(account, levels, first)
        below = None if second is None else self._make(account, second)
        then = () if below is None else (when_it_cannot_answer(below),)
        return Answers(self._make(account, first), then, account.free, below)

    def takes(self, member_id: str, exact: str) -> bool:
        return _counted(self._ai.of(member_id)[0], exact)


def _counted(account: Account, exact: str) -> bool:
    """Whether the daily limit counts what this model answers on this account, or has nothing to count."""
    return account.free or priced(exact)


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
    server's own secrets.

    A model that was made serves again, with its connection, for as long as its key stays the same: making one for
    each message took a new connection each time."""
    kept: dict[tuple[str, str, bytes], Model] = {}

    def made(account: Account, model: str) -> Model:
        variable = key_of(account.name)
        key = keys.get(variable, '').strip()
        # Kept under what the key hashes to, and never under the key: nothing that shows what is kept shows one.
        # For `home` the provider's own variable is read by the model library; a change of it needs a restart.
        which = (account.name, model, hashlib.sha256(key.encode()).digest())
        if which not in kept:
            for other in [other for other in kept if other[:2] == which[:2]]:
                # The same model with the key the account had before.
                del kept[other]
            kept[which] = _made(account, model, variable, key)
        return kept[which]

    def _made(account: Account, model: str, variable: str, key: str) -> Model:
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
