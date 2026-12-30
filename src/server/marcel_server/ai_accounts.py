"""Which AI answers: the family's AI accounts, the three levels, and which model a piece of work gets.

An account is one key at one provider, with the model behind each level: quick, normal and deep. A member uses one
account and may use some of its levels. Marcel and a sidekick are set to `auto`, to a level, or to an exact model.
What is here only decides; it reads and keeps nothing.
"""

from dataclasses import dataclass
from typing import Literal

Level = Literal['quick', 'normal', 'deep']
LEVELS: tuple[Level, ...] = ('quick', 'normal', 'deep')
"""From the cheapest to the dearest."""

AUTO = 'auto'

Work = Literal['talk', 'task', 'small']
"""The kind of work a model is asked for. `talk`: a conversation, a side chat, the talk in a project and its work that
waited for a device, drawing an avatar. `task`: a job and a helper's task, which the member reads or trusts but did not
sit by. `small`: what nobody reads as it is, such as a look on the web or a title."""

_WITH_AUTO: dict[Work, Level] = {'talk': 'normal', 'task': 'normal', 'small': 'quick'}


@dataclass(frozen=True)
class Account:
    """One AI account of the family. Its models are written without the provider."""

    name: str
    provider: str
    quick: str
    normal: str
    deep: str
    # It costs nothing: what it answers counts in nobody's limit, and its models need no price.
    free: bool = False

    def model(self, level: Level) -> str:
        """The model behind a level, as the model library names it: with its provider."""
        return named(self.provider, getattr(self, level))

    def level_of(self, exact: str) -> Level | None:
        """The level an exact model stands behind: the dearest one, when it stands behind several. None: behind
        none, or a model of another provider."""
        provider, name = parted(exact)
        if provider != self.provider:
            return None
        return next((level for level in reversed(LEVELS) if getattr(self, level) == name), None)


def named(provider: str, model: str) -> str:
    """A model as the model library names it. Its stand-in, `test`, has no provider."""
    return f'{provider}:{model}' if provider else model


def parted(model: str) -> tuple[str, str]:
    """The provider and the name of a model as the model library names it. A name may hold a colon of its own."""
    provider, colon, name = model.partition(':')
    return (provider, name) if colon else ('', model)


def is_exact(chosen: str) -> bool:
    """Whether what Marcel or a sidekick is set to is an exact model: neither `auto` nor a level."""
    return chosen != AUTO and chosen not in LEVELS


def allowed(wanted: Level, levels: tuple[Level, ...]) -> Level:
    """The level a member gets who may use `levels`, never empty: the one wanted, else the nearest below, and only
    when there is none below the nearest above."""
    at = LEVELS.index(wanted)
    below = [level for level in LEVELS[: at + 1] if level in levels]
    above = [level for level in LEVELS[at + 1 :] if level in levels]
    return below[-1] if below else above[0]


def model_for(account: Account, levels: tuple[Level, ...], work: Work, chosen: str = AUTO) -> str:
    """The model for this work, for a member with this account who may use `levels`. `chosen`: what Marcel, or the
    sidekick whose talk it is, is set to: `auto`, a level, or an exact model with its provider."""
    if chosen in LEVELS:
        return account.model(allowed(_level_for(work, chosen), levels))
    if work == 'talk' and chosen != AUTO and (exact := _exact(account, levels, chosen)) is not None:
        return exact
    # `auto`, an exact model for work in the background, which it changes nothing for, and an exact model that is
    # not the account's provider's any more.
    return account.model(allowed(_WITH_AUTO[work], levels))


def _level_for(work: Work, chosen: Level) -> Level:
    """The level of this work when the member chose a level for Marcel."""
    if work == 'talk':
        return chosen
    if work == 'small':
        return 'quick'
    # Never above what was chosen for Marcel, and never above normal.
    return min(chosen, 'normal', key=LEVELS.index)


def _exact(account: Account, levels: tuple[Level, ...], chosen: str) -> str | None:
    """What a talk gets that is set to an exact model. None: a model of another provider, which counts as `auto`."""
    provider, name = parted(chosen)
    if provider != account.provider or not name:
        return None
    # A model behind no level is only for a member who may use deep.
    counts_as = account.level_of(chosen) or 'deep'
    return chosen if counts_as in levels else account.model(allowed(counts_as, levels))


def fallback_for(account: Account, levels: tuple[Level, ...], model: str) -> str | None:
    """The model that answers when `model` cannot answer now: the next level down of the same account that the member
    may use. None: there is none below. Never another account: that is another key and another bill."""
    at = LEVELS.index(account.level_of(model) or 'deep')
    below = [level for level in LEVELS[:at] if level in levels and account.model(level) != model]
    return account.model(below[-1]) if below else None
