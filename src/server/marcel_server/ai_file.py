"""Where the family's AI accounts are kept, and which account and levels each member has: the file `ai.json` in the
data folder. It holds no key: a key is in the server's own secrets, under the account's name (which_model.py).

Before the first save there is no file, and the family has one account, `home`, made from the server's own settings.
Reading never writes. The first save keeps everything, and from then on the file alone says which AI is used.
"""

import fcntl
import json
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from marcel_server.ai_accounts import LEVELS, Account, Level, parted
from marcel_server.config import LEVEL_MODELS, Settings
from marcel_server.files import write_whole

FILE = 'ai.json'
HOME = 'home'


def home(settings: Settings) -> Account:
    """The one account a family has before its first save. MARCEL_MODEL is its normal and its deep model. Its quick
    one is MARCEL_JOB_MODEL when somebody set that to a model of the same provider, else that provider's usual quick
    model, else the normal one. With no MARCEL_MODEL it has the usual three of Anthropic."""
    if 'model' not in settings.model_fields_set:
        return usual(HOME, 'anthropic')
    provider, name = parted(settings.model)
    quick = job_model_of_home(settings)
    if quick is None:
        quick = parted(LEVEL_MODELS[provider]['quick'])[1] if provider in LEVEL_MODELS else name
    return Account(HOME, provider, quick=quick, normal=name, deep=name)


def usual(name: str, provider: str) -> Account:
    """An account with the usual three models of a provider the server knows them of."""
    quick, normal, deep = (LEVEL_MODELS[provider][level].partition(':')[2] for level in LEVELS)
    return Account(name, provider, quick=quick, normal=normal, deep=deep)


def job_model_of_home(settings: Settings) -> str | None:
    """MARCEL_JOB_MODEL without its provider, when it can be a level of `home`: set, and of MARCEL_MODEL's provider."""
    provider, name = parted(settings.job_model)
    return name if name and provider == parted(settings.model)[0] else None


@dataclass(frozen=True)
class _Kept:
    saves: int = 0
    accounts: tuple[Account, ...] = ()
    people: Mapping[str, tuple[str, tuple[Level, ...]]] = field(default_factory=dict)


class FamilyAI:
    """The family's accounts in their order, and each member's account and levels."""

    def __init__(self, path: Path, home: Account) -> None:
        self.path = path
        self._home = home

    @classmethod
    def with_settings(cls, settings: Settings) -> 'FamilyAI':
        """The family's own, in the data folder beside the family file."""
        return cls(settings.data_dir / FILE, home(settings))

    def saves(self) -> int:
        """How often it was saved. 0: the family still has the one account from the server's settings."""
        return self._kept().saves

    def accounts(self) -> tuple[Account, ...]:
        """Never empty. The first one is the normal one: what a member has who was given none."""
        return self._kept().accounts or (self._home,)

    def of(self, member_id: str) -> tuple[Account, tuple[Level, ...]]:
        """The account this member uses and the levels they may use. A member nothing is kept for has the first
        account and all three levels, and so has one whose account is not there."""
        accounts = self.accounts()
        name, levels = self._kept().people.get(member_id, ('', LEVELS))
        account = next((account for account in accounts if account.name == name), accounts[0])
        return account, levels or LEVELS

    def people(self) -> Mapping[str, tuple[str, tuple[Level, ...]]]:
        """What is kept per member, by their id. A member who has the normal values need not be in it."""
        return self._kept().people

    def keep(self, accounts: Sequence[Account], people: Mapping[str, tuple[str, Sequence[Level]]]) -> None:
        """One save: all accounts in their order, and per member the account and the levels. Whoever calls has checked
        them: at least one account, and every member on one that is there with at least one level."""
        with self.saving() as keep:
            keep(accounts, people)

    @contextmanager
    def saving(self) -> Generator[Callable[[Sequence[Account], Mapping[str, tuple[str, Sequence[Level]]]], None]]:
        """Holds the file, and gives what keeps one save, as `keep` takes it. For who reads, checks and then saves:
        nobody saves in between."""
        with self._changing():
            yield lambda accounts, people: self._write(self.saves() + 1, accounts, people)

    def forget(self, member_id: str) -> None:
        """A member left the family: what is kept for them goes. Not a save: who is in the family is the family
        file's to count."""
        with self._changing():
            kept = self._kept()
            if member_id in kept.people:
                people = {other: theirs for other, theirs in kept.people.items() if other != member_id}
                self._write(kept.saves, kept.accounts, people)

    @contextmanager
    def _changing(self) -> Generator[None]:
        """One change at a time, also between the server and the owner's command, which is another program."""
        with open(self.path.with_name(f'{self.path.name}.lock'), 'w') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            yield

    def _write(
        self, saves: int, accounts: Sequence[Account], people: Mapping[str, tuple[str, Sequence[Level]]]
    ) -> None:
        kept = {
            'saves': saves,
            'accounts': {account.name: _without_name(account) for account in accounts},
            'people': {
                member_id: {'account': account, 'levels': _in_order(levels)}
                for member_id, (account, levels) in people.items()
            },
        }
        # The whole file or the old one: never half of it, also when the computer stops (files.py).
        write_whole(self.path, json.dumps(kept, indent=1).encode())

    def _kept(self) -> _Kept:
        """What the file holds. One that cannot be read is said in one sentence that names it and the place. Never
        `home` in its stead: that would be another key and another bill."""
        name = self.path.name
        try:
            text = self.path.read_text(encoding='utf-8')
        except FileNotFoundError:
            return _Kept()
        except UnicodeDecodeError:
            raise UnreadableError(f'{name} is not text: it holds bytes that are no UTF-8') from None
        try:
            kept: object = json.loads(text)
        except json.JSONDecodeError as error:
            raise UnreadableError(
                f'{name} is not JSON: {error.msg}, line {error.lineno}, column {error.colno}'
            ) from None
        try:
            return _read(kept)
        except ValueError as error:
            raise UnreadableError(f'{name}: {error}') from None


class UnreadableError(ValueError):
    """The file of the family's AI accounts cannot be read. Its text is one sentence for the owner."""


_OF_AN_ACCOUNT = {'provider': str, 'quick': str, 'normal': str, 'deep': str, 'free': bool}
_OF_A_MEMBER = {'account': str, 'levels': list}


def _read(kept: object) -> _Kept:
    whole = _fields(kept, {'saves': int, 'accounts': dict, 'people': dict}, 'the file')
    accounts = [
        Account(name, **_fields(account, _OF_AN_ACCOUNT, f'account {name!r}', may_miss=('free',)))
        for name, account in whole['accounts'].items()
    ]
    people = {}
    for member_id, theirs in whole['people'].items():
        of_member = _fields(theirs, _OF_A_MEMBER, f'member {member_id!r}')
        people[member_id] = (of_member['account'], _in_order(of_member['levels']))
    if whole['saves'] > 0 and not accounts:
        # Saved, and so the file alone says which AI is used: with no account in it, nobody says.
        raise ValueError('the file was saved and holds no account')
    return _Kept(saves=whole['saves'], accounts=tuple(accounts), people=people)


def _fields(given: object, known: Mapping[str, type], where: str, may_miss: Sequence[str] = ()) -> dict[str, Any]:
    """`given` as a record with exactly these fields, each of its kind."""
    if not isinstance(given, dict):
        raise ValueError(f'{where} is not a record with {", ".join(known)}')
    for field_name in given:
        if field_name not in known:
            raise ValueError(f'{where} has an unknown field {str(field_name)[:40]!r}')
    for field_name, kind in known.items():
        if field_name not in given:
            if field_name in may_miss:
                continue
            raise ValueError(f'{where} misses {field_name!r}')
        # True is no count.
        if not isinstance(given[field_name], kind) or (kind is int and isinstance(given[field_name], bool)):
            raise ValueError(f'{field_name!r} of {where} is not {_A_KIND[kind]}')
    return given


_A_KIND: dict[type, str] = {str: 'a text', bool: 'true or false', int: 'a count', dict: 'a record', list: 'a list'}


def _in_order(levels: Sequence[str]) -> tuple[Level, ...]:
    return tuple(level for level in LEVELS if level in levels)


def _without_name(account: Account) -> dict[str, str | bool]:
    kept = asdict(account)
    del kept['name']
    return kept
