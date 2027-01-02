"""The settings of the family, the file `family` (docs/contract.md, "Settings" and "Which AI"): its AI accounts with
the model behind each level, and for each member the account, the levels, the daily limit and the web.

For the owner and parents. Its keys come and go with the accounts and the members. The accounts and who uses which
are kept in `ai.json` (ai_file.py), a member's limit and web in the family file, so they have one value whichever door
changed them: this file or the owner's command. No key of an account is ever here: only whether the server has it.
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from marcel_server import settings_text
from marcel_server.ai_accounts import LEVELS, Account, Level
from marcel_server.ai_file import FamilyAI
from marcel_server.config import LEVEL_MODELS
from marcel_server.family import FamilyFile, Member
from marcel_server.hide_keys import hidden
from marcel_server.own_settings import FIXED, LEFT_OUT, NO_SETTING, Setting, WrongError, one_of
from marcel_server.prices import priced
from marcel_server.settings_text import LOOKED_AT, Mistake, MistakesError, SavedInBetweenError, shortly
from marcel_server.which_model import key_of
from marcel_server.words import Language, Said

NAME = 'family'
"""What the file is called in a request."""

PROVIDERS = ('anthropic', 'openai', 'google', 'groq', 'mistral', 'cohere', 'xai', 'bedrock')
"""The AI companies an account can be with, as the model library names them."""

ACCOUNT_NAME = re.compile(r'[a-z][a-z0-9]{0,19}')
_A_MODEL = re.compile(r'[!-~]{1,100}')

_OF_AN_ACCOUNT = ('provider', *LEVELS, 'free')
_HAS_KEY = 'has_key'
_OF_A_MEMBER = ('account', 'levels', 'dollars_a_day', 'web')
MONEY, SHARE = ('money',), ('share',)

_NAMES = {
    'provider': Said('AI company', 'AI-bedrijf'),
    'quick': Said('Model for quick work', 'Model voor snel werk'),
    'normal': Said('Model for normal work', 'Model voor gewoon werk'),
    'deep': Said('Model for deep work', 'Model voor diep werk'),
    'free': Said('Costs nothing', 'Kost niets'),
    _HAS_KEY: Said('Key on the server', 'Sleutel op de server'),
    'account': Said('AI account', 'AI-account'),
    'levels': Said('Levels they may use', 'Toegestane niveaus'),
    'dollars_a_day': Said('Dollars a day', 'Dollar per dag'),
    'web': Said('May use the web', 'Mag het web gebruiken'),
}
"""What each setting is in a few words. Without the account or the member: `about` names that above it."""

_SAYS_OF_AN_ACCOUNT = {
    'provider': Said('Which AI company the account "{name}" is with', 'Bij welk AI-bedrijf het account "{name}" is'),
    'quick': Said(
        'The model of "{name}" for quick work: small things in the background, and talks set to quick',
        'Het model van "{name}" voor snel werk: kleine dingen op de achtergrond, en gesprekken die op snel staan',
    ),
    'normal': Said(
        'The model of "{name}" for normal work: Marcel, the sidekicks and jobs',
        'Het model van "{name}" voor gewoon werk: Marcel, de sidekicks en taken',
    ),
    'deep': Said(
        'The model of "{name}" for deep work, for who may ask for the best',
        'Het model van "{name}" voor diep werk, voor wie het beste mag vragen',
    ),
    'free': Said(
        '"{name}" costs nothing, so what it answers counts in nobody\'s limit',
        '"{name}" kost niets, dus wat het antwoordt telt bij niemands limiet',
    ),
    _HAS_KEY: Said('Whether the server has the key of "{name}"', 'Of de server de sleutel van "{name}" heeft'),
}
_SAYS_OF_A_MEMBER = {
    'account': Said('Which AI account {name} uses', 'Welk AI-account {name} gebruikt'),
    'levels': Said(
        'Which levels {name} may use: quick, normal, deep', 'Welke niveaus {name} mag gebruiken: quick, normal, deep'
    ),
    'dollars_a_day': Said(
        'How many dollars {name} may spend in a day; empty is no limit',
        'Hoeveel dollar {name} per dag mag uitgeven; leeg is geen limiet',
    ),
    'web': Said(
        'Marcel may search the web and read pages for {name}',
        "Marcel mag voor {name} op het web zoeken en pagina's lezen",
    ),
}
_DOLLARS_IN_THE_TEXT = Said(
    'How many dollars {name} may spend in a day; null is no limit',
    'Hoeveel dollar {name} per dag mag uitgeven; null is geen limiet',
)
"""A page shows an empty field and says "empty". In the text somebody types the word, so its comment names it."""
_NO_KEY_OF = Said(
    'The server has no key for "{name}": put {variable} in the server\'s secrets file',
    'De server heeft geen sleutel voor "{name}": zet {variable} in het bestand met geheimen van de server',
)
"""What `has_key` says when the key is not there: what to do, with the name of the variable and never a place."""
_HAS_ITS_KEY = Said('has its key: yes', 'heeft zijn sleutel: ja')
_HAS_NO_KEY = Said(
    "has its key: no, put {variable} in the server's secrets file",
    'heeft zijn sleutel: nee, zet {variable} in het bestand met geheimen van de server',
)

_NO_ACCOUNT = Said(
    'There is no account "{name}". To make it, set "accounts.{name}.provider".',
    'Er is geen account "{name}". Stel "accounts.{name}.provider" in om het te maken.',
)
_NO_ACCOUNT_TO_REMOVE = Said(
    'There is no account "{name}" to take away.', 'Er is geen account "{name}" om weg te nemen.'
)
_NO_ACCOUNT_NAME = Said(
    'An account has a name of 1 to 20 small letters or digits that starts with a letter; {name} is none.',
    'Een account heeft een naam van 1 tot 20 kleine letters of cijfers die met een letter begint; {name} is er geen.',
)
_TAKEN_AWAY_AS_WELL = Said(
    '"{key}": the account "{name}" is taken away in the same change.',
    '"{key}": het account "{name}" wordt in dezelfde wijziging weggenomen.',
)
_ACCOUNT_LEFT_OUT = Said(
    '"{name}" is missing. To remove an account, write "{name}": null.',
    '"{name}" ontbreekt. Schrijf "{name}": null om een account weg te nemen.',
)
_STILL_USED = Said(
    'The account "{name}" is still used by {who}. Put them on another account first, or in the same change.',
    'Het account "{name}" wordt nog gebruikt door {who}. Zet hen eerst op een ander account, of in dezelfde wijziging.',
)
_THE_LAST_ONE = Said(
    'The account "{name}" cannot be taken away: the family needs at least one.',
    'Het account "{name}" kan niet weggenomen worden: de familie heeft er minstens één nodig.',
)
_PROVIDER_NEEDED = Said(
    '"{key}" is needed: an account is with one AI company.', '"{key}" is nodig: een account is bij één AI-bedrijf.'
)
_MODEL_NEEDED = Said(
    '"{key}" is needed: the server knows no usual model for this AI company.',
    '"{key}" is nodig: de server kent geen gebruikelijk model voor dit AI-bedrijf.',
)
_NO_MODEL = Said(
    '"{key}" is the name of a model, of at most 100 characters without a space, such as "claude-sonnet-5-6".',
    '"{key}" is de naam van een model, van hoogstens 100 tekens zonder spatie, zoals "claude-sonnet-5-6".',
)
_WITHOUT_PROVIDER = Said(
    '"{key}": a model is written without its AI company in front, as "claude-sonnet-5-6". The account says which '
    'company it is.',
    '"{key}": een model schrijf je zonder zijn AI-bedrijf ervoor, zoals "claude-sonnet-5-6". Het account zegt welk '
    'bedrijf het is.',
)
_NO_PRICE = Said(
    '"{key}": the price list does not know {value}, so no daily limit could count it. Choose a model it knows, or '
    'say that the account is free.',
    '"{key}": de prijslijst kent {value} niet, dus geen daglimiet kan het tellen. Kies een model dat ze kent, of zeg '
    'dat het account gratis is.',
)
_NO_YES_OR_NO = Said('"{key}" is true or false.', '"{key}" is true of false.')
_NO_MEMBER = Said(
    '"{key}": the family has no member with the id {id}.', '"{key}": de familie heeft geen lid met het id {id}.'
)
_NO_LEVELS = Said(
    '"{key}" is a list of at least one of "quick", "normal" and "deep", each once.',
    '"{key}" is een lijst van minstens één van "quick", "normal" en "deep", elk één keer.',
)
_NO_AMOUNT = Said(
    '"{key}" is a number above 0 and at most 1000000, with at most two decimals, or null for no limit.',
    '"{key}" is een getal boven 0 en hoogstens 1000000, met hoogstens twee decimalen, of null voor geen limiet.',
)
HIGHEST_LIMIT = 1_000_000
"""The most dollars a day a limit can be."""
_A_KEY = Said(
    '"{key}": this looks like a key, and a key is never a setting. Put it in the server\'s secrets file as '
    '{variable}, and write the name of a model here.',
    '"{key}": dit lijkt op een sleutel, en een sleutel is nooit een instelling. Zet hem in het bestand met geheimen '
    'van de server als {variable}, en schrijf hier de naam van een model.',
)


def may_change(member: Member) -> bool:
    """Whether the file is this member's to read and change: the owner's and a parent's."""
    return member.role in ('owner', 'parent')


@dataclass(frozen=True)
class _Person:
    """What the file holds of one member."""

    name: str
    account: str
    levels: tuple[Level, ...]
    dollars_a_day: Decimal | None
    web: bool


@dataclass(frozen=True)
class _Family:
    """The family as the file shows it: the accounts in their order, and the members by their id."""

    accounts: tuple[Account, ...]
    people: Mapping[str, _Person]


def _usual(provider: str, level: Level) -> str | None:
    """The usual model of a provider for a level, without the provider. None: the server knows none."""
    return LEVEL_MODELS[provider][level].partition(':')[2] if provider in LEVEL_MODELS else None


def _number(amount: Decimal | None) -> int | float | None:
    if amount is None:
        return None
    return int(amount) if amount == amount.to_integral_value() else float(amount)


def _nothing(key: str, value: object) -> object:  # pragma: no cover
    """A setting of this file is checked with the others of its account or member, not alone."""
    return value


def _settings_of_an_account(account: Account, has_key: bool) -> list[tuple[Setting, object]]:
    key, says, name = f'accounts.{account.name}.', _SAYS_OF_AN_ACCOUNT, account.name
    found: list[tuple[Setting, object]] = [
        (
            Setting(
                f'{key}provider',
                _NAMES['provider'],
                says['provider'].format(name=name),
                None,
                'choice',
                _nothing,
                PROVIDERS,
                risks=MONEY,
                needed=True,
                about=name,
            ),
            account.provider,
        )
    ]
    for level in LEVELS:
        usual = _usual(account.provider, level)
        text = says[level].format(name=name)
        setting = Setting(
            f'{key}{level}', _NAMES[level], text, usual, 'text', _nothing, risks=MONEY, needed=usual is None, about=name
        )
        found.append((setting, getattr(account, level)))
    free = Setting(
        f'{key}free', _NAMES['free'], says['free'].format(name=name), False, 'yes_no', _nothing, risks=MONEY, about=name
    )
    # Without its key the line says what to do: an app shows the sentence, not the comment in the text.
    of_its_key = says[_HAS_KEY].format(name=name) if has_key else _NO_KEY_OF.format(name=name, variable=key_of(name))
    theirs = Setting(f'{key}{_HAS_KEY}', _NAMES[_HAS_KEY], of_its_key, True, 'yes_no', _nothing, fixed=True, about=name)
    return [*found, (free, account.free), (theirs, has_key)]


def _in_the_text(setting: Setting) -> Said:
    """The comment above a setting's line in the text: what the setting says, but for the daily limit."""
    if setting.key.startswith('people.') and setting.key.endswith('.dollars_a_day'):
        return _DOLLARS_IN_THE_TEXT.format(name=setting.about)
    return setting.says


def _settings_of_a_member(member_id: str, person: _Person, accounts: Sequence[Account]) -> list[tuple[Setting, object]]:
    key, says, name = (
        f'people.{member_id}.',
        {field: said.format(name=person.name) for field, said in _SAYS_OF_A_MEMBER.items()},
        person.name,
    )
    names = tuple(account.name for account in accounts)
    return [
        (
            Setting(
                f'{key}account',
                _NAMES['account'],
                says['account'],
                names[0],
                'choice',
                _nothing,
                names,
                risks=MONEY,
                about=name,
            ),
            person.account,
        ),
        (
            Setting(
                f'{key}levels',
                _NAMES['levels'],
                says['levels'],
                list(LEVELS),
                'choices',
                _nothing,
                LEVELS,
                risks=MONEY,
                about=name,
            ),
            list(person.levels),
        ),
        (
            Setting(
                f'{key}dollars_a_day',
                _NAMES['dollars_a_day'],
                says['dollars_a_day'],
                None,
                'number',
                _nothing,
                risks=MONEY,
                about=name,
            ),
            _number(person.dollars_a_day),
        ),
        (
            Setting(f'{key}web', _NAMES['web'], says['web'], True, 'yes_no', _nothing, risks=SHARE, about=name),
            person.web,
        ),
    ]


# MARK: What a change makes of it


type _Fields = dict[str, tuple[object, int]]


@dataclass
class _Given:
    """What a request names, sorted: accounts to take away, and what is given of each account and each member, each
    value with the line it stood on."""

    removed: dict[str, int] = field(default_factory=dict[str, int])
    of_accounts: dict[str, dict[str, tuple[object, int]]] = field(
        default_factory=dict[str, dict[str, tuple[object, int]]]
    )
    of_people: dict[str, dict[str, tuple[object, int]]] = field(
        default_factory=dict[str, dict[str, tuple[object, int]]]
    )
    mistakes: list[Mistake] = field(default_factory=list[Mistake])

    def wrong(self, line: int, says: Said, key: str | None = None) -> None:
        self.mistakes.append(Mistake(line, says, key))


def _sorted(given: Mapping[str, tuple[object, int]]) -> _Given:
    found = _Given()
    for key, (value, line) in given.items():
        group, _, rest = key.partition('.')
        name, _, what = rest.partition('.')
        if group == 'accounts' and name and not what and value is None:
            found.removed[name] = line
        elif group == 'accounts' and what in (*_OF_AN_ACCOUNT, _HAS_KEY):
            found.of_accounts.setdefault(name, {})[what] = (value, line)
        elif group == 'people' and what in _OF_A_MEMBER:
            found.of_people.setdefault(name, {})[what] = (value, line)
        else:
            found.wrong(line, NO_SETTING.format(key=shortly(key)))
    return found


def _yes_or_no(key: str, value: object, normal: bool) -> bool:
    if value is None:
        return normal
    if not isinstance(value, bool):
        raise WrongError(_NO_YES_OR_NO.format(key=key))
    return value


def _a_model(key: str, value: object, provider: str, level: Level) -> str:
    """The model behind a level as it is kept: without its provider. None is the provider's usual one."""
    if value is None:
        usual = _usual(provider, level)
        if usual is None:
            raise WrongError(_MODEL_NEEDED.format(key=key))
        return usual
    if isinstance(value, str) and hidden(value[:LOOKED_AT]) != value[:LOOKED_AT]:
        # On a free account no price would stop it, and it would be kept and shown with every read.
        account = key.split('.')[1]
        raise WrongError(_A_KEY.format(key=key, variable=key_of(account)))
    if not isinstance(value, str) or not _A_MODEL.fullmatch(value):
        raise WrongError(_NO_MODEL.format(key=key))
    if ':' in value and value.partition(':')[0] in PROVIDERS:
        raise WrongError(_WITHOUT_PROVIDER.format(key=key))
    return value


def _levels(key: str, value: object) -> tuple[Level, ...]:
    if value is None:
        return LEVELS
    given: list[object] = list(value) if isinstance(value, list) else []
    if not given or len(set(map(repr, given))) != len(given) or any(level not in LEVELS for level in given):
        raise WrongError(_NO_LEVELS.format(key=key))
    return tuple(level for level in LEVELS if level in given)


def _dollars(key: str, value: object) -> Decimal | None:
    if value is None:
        return None
    # Not a number, also not one that is none (NaN), is in no range.
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= HIGHEST_LIMIT:
        raise WrongError(_NO_AMOUNT.format(key=key))
    # As it was written: 2.5 is two and a half, and not the nearest number a computer can hold.
    amount = Decimal(str(value))
    exponent = amount.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise WrongError(_NO_AMOUNT.format(key=key))
    return amount


@dataclass
class _Change:
    """One request, worked out against the family as it is now. Every mistake is collected: they come together."""

    now: _Family
    given: _Given
    whole: bool

    def taken[T](self, key: str, line: int, check: Callable[[], T], otherwise: T) -> T:
        try:
            return check()
        except WrongError as wrong:
            self.given.wrong(line, wrong.says, key)
            return otherwise

    def of[T](
        self, key: str, fields: Mapping[str, tuple[object, int]], check: Callable[[str, object], T], otherwise: T
    ) -> T:
        """What is given for the setting `key`, checked; `otherwise` when nothing is given, or something wrong."""
        what = key.rpartition('.')[2]
        if what not in fields:
            return otherwise
        value, line = fields[what]
        return self.taken(key, line, lambda: check(key, value), otherwise)

    def left_out(self, key: str) -> None:
        self.given.wrong(0, LEFT_OUT.format(key=key), key)

    # Accounts

    def accounts(self) -> tuple[Account, ...]:
        before = {account.name: account for account in self.now.accounts}
        self._look_at_what_is_taken_away(before)
        kept = [self._changed(account) for account in self.now.accounts if account.name not in self.given.removed]
        new = [
            made
            for name, fields in self.given.of_accounts.items()
            if name not in before and name not in self.given.removed and (made := self._new(name, fields)) is not None
        ]
        return (*kept, *new)

    def _look_at_what_is_taken_away(self, before: Mapping[str, Account]) -> None:
        for name, line in self.given.removed.items():
            if name not in before:
                self.given.wrong(line, _NO_ACCOUNT_TO_REMOVE.format(name=shortly(name)))
            for what, (_, at) in self.given.of_accounts.get(name, {}).items():
                key = f'accounts.{name}.{what}'
                self.given.wrong(at, _TAKEN_AWAY_AS_WELL.format(key=shortly(key), name=shortly(name)))
        if before and all(name in self.given.removed for name in before) and not self._names_of_new_ones(before):
            for name in before:
                self.given.wrong(self.given.removed[name], _THE_LAST_ONE.format(name=name), f'accounts.{name}.provider')

    def _names_of_new_ones(self, before: Mapping[str, Account]) -> list[str]:
        return [
            name
            for name, fields in self.given.of_accounts.items()
            if name not in before and name not in self.given.removed and 'provider' in fields
        ]

    def _changed(self, account: Account) -> Account:
        fields = self.given.of_accounts.get(account.name, {})
        key = f'accounts.{account.name}.'
        if self.whole and not fields:
            # Nothing that costs or decides something goes away by being left out.
            self.given.wrong(0, _ACCOUNT_LEFT_OUT.format(name=account.name), f'{key}provider')
            return account
        for what in _OF_AN_ACCOUNT if self.whole else ():
            if what not in fields:
                self.left_out(f'{key}{what}')
        return self._with(account, fields, new=False)

    def _new(self, name: str, fields: Mapping[str, tuple[object, int]]) -> Account | None:
        first_key, (_, first_line) = next(iter(fields.items()))
        if not ACCOUNT_NAME.fullmatch(name):
            said = _NO_ACCOUNT_NAME.format(name=shortly(json.dumps(name, ensure_ascii=False)))
            self.given.wrong(first_line, said, None)
            return None
        if 'provider' not in fields:
            self.given.wrong(first_line, _NO_ACCOUNT.format(name=name), f'accounts.{name}.{first_key}')
            return None
        # Its levels are the provider's usual ones unless they come in the same request.
        line = fields['provider'][1]
        with_levels = {**{level: (None, line) for level in LEVELS}, **fields}
        return self._with(Account(name, '', '', '', ''), with_levels, new=True)

    def _with(self, account: Account, fields: Mapping[str, tuple[object, int]], *, new: bool) -> Account:
        """The account with what is given of it. A value that stays as it was is not looked at again: it was when it
        was saved, or it is the server's own."""
        key = f'accounts.{account.name}.'
        if _HAS_KEY in fields:
            self.given.wrong(fields[_HAS_KEY][1], FIXED.format(key=f'{key}{_HAS_KEY}'), f'{key}{_HAS_KEY}')
        before = None if new else account.provider
        provider = self.of(f'{key}provider', fields, lambda key, value: _provider(key, value, before), None)
        if 'provider' in fields and provider is None:
            # Its models cannot be looked at without it.
            return account
        free = self.of(f'{key}free', fields, lambda key, value: _yes_or_no(key, value, False), account.free)
        changed = replace(account, provider=account.provider if provider is None else provider, free=free)
        for level in LEVELS:
            changed = self._with_level(account, changed, level, fields.get(level), new)
        return changed

    def _with_level(
        self, before: Account, account: Account, level: Level, given: tuple[object, int] | None, new: bool
    ) -> Account:
        key = f'accounts.{account.name}.{level}'
        was = getattr(before, level)
        model, line = was, 0 if given is None else given[1]
        if given is not None and (new or given[0] != was):
            value = given[0]
            taken = self.taken(key, line, lambda: _a_model(key, value, account.provider, level), None)
            if taken is None:
                return account
            model = taken
        as_before = (model, account.provider, account.free) == (was, before.provider, before.free)
        if not as_before and not account.free and not priced(f'{account.provider}:{model}'):
            # No daily limit could count what it answers.
            quoted = shortly(json.dumps(model, ensure_ascii=False))
            self.given.wrong(line, _NO_PRICE.format(key=key, value=quoted), key)
        return replace(account, **{level: model})

    # Members

    def people(self, accounts: Sequence[Account]) -> dict[str, _Person]:
        for member_id, fields in self.given.of_people.items():
            for what, (_, line) in fields.items() if member_id not in self.now.people else ():
                key = shortly(f'people.{member_id}.{what}')
                quoted = shortly(json.dumps(member_id, ensure_ascii=False))
                self.given.wrong(line, _NO_MEMBER.format(key=key, id=quoted))
        names = [account.name for account in accounts]
        people = {member_id: self._person(member_id, person, names) for member_id, person in self.now.people.items()}
        self._look_at_who_is_left_behind(people, names)
        return people

    def _person(self, member_id: str, person: _Person, accounts: Sequence[str]) -> _Person:
        fields = self.given.of_people.get(member_id, {})
        key = f'people.{member_id}.'
        for what in _OF_A_MEMBER if self.whole else ():
            if what not in fields:
                self.left_out(f'{key}{what}')

        def account(key: str, value: object) -> str:
            return accounts[0] if value is None else str(one_of(accounts)(key, value))

        def limit(key: str, value: object) -> Decimal | None:
            # One that stays as it was is not looked at again: the owner's command takes what this file does not.
            same = value is not None and not isinstance(value, bool) and value == _number(person.dollars_a_day)
            return person.dollars_a_day if same else _dollars(key, value)

        return replace(
            person,
            # With no account left there is nothing to choose from, and that is said of the accounts.
            account=self.of(f'{key}account', fields, account, person.account) if accounts else person.account,
            levels=self.of(f'{key}levels', fields, _levels, person.levels),
            dollars_a_day=self.of(f'{key}dollars_a_day', fields, limit, person.dollars_a_day),
            web=self.of(f'{key}web', fields, lambda key, value: _yes_or_no(key, value, True), person.web),
        )

    def _look_at_who_is_left_behind(self, people: Mapping[str, _Person], accounts: Sequence[str]) -> None:
        """An account that is taken away while a member still uses it, also as the normal one, is a mistake that
        names them. Not when the same request puts them on another one."""
        for name, line in self.given.removed.items():
            who = [person.name for person in people.values() if person.account == name]
            if who and accounts:
                said = _STILL_USED.format(name=name, who=', '.join(who))
                self.given.wrong(line, said, f'accounts.{name}.provider')


def _provider(key: str, value: object, before: str | None) -> str:
    """`before`: the provider the account has, which stays whatever it is. None for a new account."""
    if value is None:
        raise WrongError(_PROVIDER_NEEDED.format(key=key))
    if before is not None and value == before:
        return before
    return str(one_of(PROVIDERS)(key, value))


def _is_a_group(key: str) -> bool:
    """Whether an object under this dotted name holds settings: the accounts, the people, and each one of them."""
    parts = key.split('.')
    return parts[0] in ('accounts', 'people') and len(parts) <= 2


class FamilySettings:
    """The family's file `family`. `has_key`: whether the server has an account's key."""

    def __init__(self, family: FamilyFile, ai: FamilyAI, has_key: Callable[[Account], bool]) -> None:
        self._family = family
        self._ai = ai
        self._has_key = has_key

    def version(self) -> int:
        """1 at first, and higher with every save of the accounts and with every change of a member's limit or web,
        or of who is in the family, by whichever door."""
        return 1 + self._ai.saves() + self._family.changes()

    def _now(self, members: Sequence[Member]) -> _Family:
        people: dict[str, _Person] = {}
        for member in members:
            account, levels = self._ai.of(member.id)
            people[member.id] = _Person(member.name, account.name, levels, member.daily_budget_usd, member.web)
        return _Family(self._ai.accounts(), people)

    def shown(self, language: Language) -> dict[str, object]:
        # Both files are held while they are read, in the order of a save: the values and the version are of one
        # moment. Else a change by the owner's command between the two could be read with the old values and the
        # new version, and a save of that text would undo it without a word.
        with self._ai.saving(), self._family.setting_limits() as limits:
            now = self._now(limits.members)
            version = 1 + self._ai.saves() + limits.changes
        keys = {account.name: self._has_key(account) for account in now.accounts}
        settings = [
            *(each for account in now.accounts for each in _settings_of_an_account(account, keys[account.name])),
            *(each for who, person in now.people.items() for each in _settings_of_a_member(who, person, now.accounts)),
        ]
        notes = {f'accounts.{name}': self._of_its_key(name, has).in_(language) for name, has in keys.items()}
        # Whether it has its key is no line of the text: a comment inside the account says it.
        in_the_text = [
            (each.key, _in_the_text(each).in_(language), value) for each, value in settings if not each.fixed
        ]
        return {
            'version': version,
            'text': settings_text.written(in_the_text, notes),
            'settings': [setting.shown(value, language) for setting, value in settings],
        }

    def _of_its_key(self, account: str, has_key: bool) -> Said:
        """The comment that says whether an account has its key, and where a missing one goes: the name of the
        variable, never the place of the file."""
        return _HAS_ITS_KEY if has_key else _HAS_NO_KEY.format(variable=key_of(account))

    def change(self, version: int, changes: Mapping[str, object]) -> None:
        """Change the settings named and leave the others. None puts one back to normal, and takes an account away."""
        self._save(version, lambda: {key: (value, 0) for key, value in changes.items()}, whole=False)

    def typed(self, version: int, text: str) -> None:
        """Take the whole file as it was typed."""
        # Read after the version is looked at: a text of an older version may be wrong only because it is old.
        self._save(version, lambda: settings_text.read(text, _is_a_group), whole=True)

    def _save(self, version: int, given: Callable[[], Mapping[str, tuple[object, int]]], *, whole: bool) -> None:
        # Both files are held from the look at the version to the last write: the owner's command, another program,
        # waits meanwhile, and so does another save. Always the accounts first, then the family.
        with self._ai.saving() as keep, self._family.setting_limits() as limits:
            if version != 1 + self._ai.saves() + limits.changes:
                raise SavedInBetweenError
            change = _Change(self._now(limits.members), _sorted(given()), whole)
            accounts = change.accounts()
            people = change.people(accounts)
            if change.given.mistakes:
                raise MistakesError(sorted(change.given.mistakes, key=lambda mistake: mistake.line))
            # Everything is checked by now. The limits and the web first, then the accounts. A computer that stops
            # between the two has the new limits and the accounts of before, and a version that moved: an app that
            # shows the file reads it again and sees that, and the member saves the rest once more. Neither file is
            # ever half written (files.py, family.py).
            limits.keep({member_id: (person.dollars_a_day, person.web) for member_id, person in people.items()})
            keep(accounts, {member_id: (person.account, person.levels) for member_id, person in people.items()})
