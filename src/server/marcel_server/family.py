"""Who may talk to this backend.

One backend is one family. Every member has their own Marcel: own conversation, own memory,
own connections. The owner installed the backend; parents help manage the family.
"""

import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import unicodedata
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

Role = Literal['owner', 'parent', 'member']

# How the member's assistant speaks to them. The member picks it, with its name.
Tone = Literal['plain', 'warm', 'playful']

_LONGEST_ASSISTANT_NAME = 30
# The app's code for an avatar: the animal's name. Which animals there are is the app's to know, so a new
# one needs no new server. The groups after it are of codes from before the ready-made animals: a family
# file can still hold one, and the app shows its stand-in for it.
_AVATAR = re.compile(r'[a-z]{1,20}(-[0-9a-z]{4}-[0-9a-z]{4})?')
# Control characters, and the two Unicode characters that end a line or a paragraph.
_NOT_IN_A_NAME = frozenset({'Cc', 'Cs', 'Zl', 'Zp'})

# The name of an avatar of the member's own: never taken for a ready-made one.
_OWN_AVATAR = re.compile(r'own-[0-9a-z]{1,40}')

DEEPEST_RECIPE = 32
"""How deep a recipe's lists and objects may be nested."""

LARGEST_RECIPE = 20_000
"""The most bytes the recipe of an avatar may be, as JSON."""


@dataclass(frozen=True)
class Recipe:
    """An avatar of the member's own: its recipe in AvatarKit's format, as JSON text. The app checks and draws it;
    the server only checks that it is well formed and not too large (docs/contract.md, "Avatars")."""

    json: str


type Avatar = str | Recipe | None
"""A ready-made avatar by its name, one of the member's own by its recipe, or None until one was picked."""


def avatar_from(value: object) -> Avatar:
    """An avatar as an app or a file gives it, checked: a name, a recipe as an object, or nothing."""
    if value is None:
        return None
    if isinstance(value, str) and _AVATAR.fullmatch(value):
        return value
    if not isinstance(value, dict):
        raise ValueError('an avatar is a code like giraffe')
    try:
        if _deeper_than(value, DEEPEST_RECIPE):
            raise ValueError
        # No number a file cannot hold (NaN, infinity) and no half character.
        text = json.dumps(value, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
        size = len(text.encode())
    except ValueError:
        raise ValueError(f'the recipe of an avatar is plain JSON, nested at most {DEEPEST_RECIPE} deep') from None
    if size > LARGEST_RECIPE:
        raise ValueError('the recipe of an avatar is at most 20 kB')
    name = value.get('name')
    if not isinstance(name, str) or not _OWN_AVATAR.fullmatch(name):
        raise ValueError('the name of an avatar of your own is own- and an id, such as own-4f2a')
    return Recipe(text)


def _deeper_than(value: object, most: int) -> bool:
    """Whether lists and objects are nested in this more than `most` deep. Counted without recursion: what is
    nested thousands deep would end the count itself."""
    level: list[object] = [value]
    for _ in range(most):
        level = [
            inner
            for outer in level
            if isinstance(outer, dict | list)
            for inner in (outer.values() if isinstance(outer, dict) else outer)
        ]
        if not level:
            return False
    return any(isinstance(inner, dict | list) for inner in level)


def avatar_shown(avatar: Avatar) -> str | dict[str, Any] | None:
    """An avatar as an app and the family file get it: the name, or the recipe as an object."""
    return json.loads(avatar.json) if isinstance(avatar, Recipe) else avatar


# How long after a member is added their phone can still pair.
_PAIRING_LASTS = timedelta(hours=24)


def hash_token(token: str) -> str:
    """The form in which an app token is stored. The token itself is never kept."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class Pairing:
    """A code that lets a member's phone collect its app token, once and for a limited time."""

    # SHA-256 of the code, like the app token: the code itself is never kept.
    code_sha256: str
    expires: datetime


def _assistant_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError('an assistant needs a name')
    if len(name) > _LONGEST_ASSISTANT_NAME:
        raise ValueError(f"an assistant's name is at most {_LONGEST_ASSISTANT_NAME} characters")
    if any(unicodedata.category(character) in _NOT_IN_A_NAME for character in name):
        raise ValueError("an assistant's name is one line of plain text")
    if '<' in name or '>' in name:
        raise ValueError("an assistant's name cannot hold < or >")
    return name


def _tone(value: str) -> Tone:
    if value == 'plain' or value == 'warm' or value == 'playful':
        return value
    raise ValueError(f'unknown tone {value!r}: use plain, warm or playful')


@dataclass(frozen=True)
class Assistant:
    """A member's own assistant: what they call it, how it speaks to them (ADR-018) and how it looks.

    The name goes into what the assistant is told on every turn, so it is checked here, wherever it
    comes from: trimmed, 1 to 30 characters, on one line, without `<` or `>`, so it cannot pass for a
    tag of the system's (NAME-3c). The avatar is for the app alone: the assistant is never told it.
    """

    name: str = 'Marcel'
    tone: Tone = 'plain'
    # None until the member has picked one.
    avatar: Avatar = None
    # How often the name or the tone was changed, by whichever door: a part of the version of the member's own
    # settings, which show both (docs/contract.md, "Settings"). No part of what the assistant is.
    changes: int = field(default=0, compare=False)

    def __post_init__(self) -> None:
        # Frozen, so the trimmed name is put in place the way the dataclass itself does it.
        object.__setattr__(self, 'name', _assistant_name(self.name))
        _tone(self.tone)
        if isinstance(self.avatar, str):
            avatar_from(self.avatar)

    def changed(self, *, name: str | None = None, tone: str | None = None, avatar: object = None) -> 'Assistant':
        """This assistant with what is given changed. What is not given stays as it was. `avatar`: a name, or a
        recipe as an object."""
        new = Assistant(
            self.name if name is None else name,
            self.tone if tone is None else _tone(tone),
            self.avatar if avatar is None else avatar_from(avatar),
        )
        same = (new.name, new.tone) == (self.name, self.tone)
        return replace(new, changes=self.changes if same else self.changes + 1)


type Kind = Literal['iphone', 'mac']
"""What kind of device signs in. Each kind is an app of its own."""

_LONGEST_DEVICE_NAME = 60


def device_named(name: object, kind: object) -> tuple[str, Kind]:
    """The name and kind a device gave for itself, checked: anyone on the internet can send them."""
    if kind != 'iphone' and kind != 'mac':
        raise ValueError('the kind of a device is iphone or mac')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('a device needs a name')
    name = name.strip()
    if len(name) > _LONGEST_DEVICE_NAME or any(unicodedata.category(letter) in _NOT_IN_A_NAME for letter in name):
        raise ValueError(f'the name of a device is one line of at most {_LONGEST_DEVICE_NAME} characters')
    return name, kind


@dataclass(frozen=True)
class Phone:
    """One of a member's signed-in devices, an iPhone, iPad or Mac, each with its own app token (MAR-306)."""

    # What the owner names it by in `members list` and `members relink <id> --phone <number>`: 1, 2, ...
    id: str
    # SHA-256 of the token this phone's app sends. It also tells this phone apart from the member's others.
    token_sha256: str
    # When it paired. None for a phone that paired before phones were kept one by one.
    paired: datetime | None = None
    # What the apps know this device by (docs/contract.md): `dev_` and eight letters or digits.
    device: str = ''
    # What the member reads in the list of their devices, as the device named itself: "Ann's iPhone".
    name: str = 'iPhone'
    kind: Kind = 'iphone'


@dataclass(frozen=True)
class Member:
    id: str
    name: str
    role: Role
    # Every phone of theirs that is paired, each with its own token. Empty until their first phone has paired.
    phones: tuple[Phone, ...] = ()
    # What this member may spend per day, in US dollars. None means no limit.
    daily_budget_usd: Decimal | None = None
    # Waiting for this member's phone. None once it has paired.
    pairing: Pairing | None = None
    # What this member calls their own assistant, and how it speaks to them (ADR-018).
    assistant: Assistant = Assistant()
    # Whether Marcel may search the web and read pages for them (WEB-1).
    web: bool = True


class Family:
    def __init__(self, members: Iterable[Member]) -> None:
        self.members = tuple(members)

    @classmethod
    def from_file(cls, path: Path) -> 'Family':
        """Load the family from a JSON list of members.

        What cannot be read is named for the owner: the file, the member's place in it and their id (BE-11b).
        """
        try:
            records = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            raise ValueError(
                f'{path.name} is not JSON: {error.msg}, line {error.lineno}, column {error.colno}'
            ) from None
        if not isinstance(records, list):
            raise ValueError(f'{path.name} is not a list of members')
        return cls(_member_in(path.name, place, record) for place, record in enumerate(records, start=1))

    def authenticate(self, token: str) -> Member | None:
        """The member this app token belongs to, or None."""
        found = self.phone(token)
        return None if found is None else found[0]

    def phone(self, token: str) -> tuple[Member, Phone] | None:
        """The member this app token belongs to and which of their phones sends it, or None."""
        digest = hash_token(token)
        for member in self.members:
            for phone in member.phones:
                if hmac.compare_digest(phone.token_sha256, digest):
                    return member, phone
        return None


class FamilyFile:
    """The family as kept in `family.json`. Nobody edits that file by hand: this class writes it.

    The file is read again for every question, so a member the owner adds with the command
    (another program) is known to the running backend at once.
    """

    def __init__(self, path: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._path = self.path = path
        self._clock = clock

    def now(self) -> datetime:
        """The time, as this family's clock has it."""
        return self._clock()

    def members(self) -> tuple[Member, ...]:
        # A backend that has just been installed has no family file yet, and so no members.
        return Family.from_file(self._path).members if self._path.exists() else ()

    def changes(self) -> int:
        """How often something changed that the family's file of settings shows: a member's daily limit, whether
        Marcel may use the web for them, or who is in the family. By whichever door: the owner's command counts
        too. It only goes up."""
        try:
            return int(self._changes.read_text())
        except (FileNotFoundError, ValueError):
            # None yet. A count that cannot be read starts over: the apps then read the file again.
            return 0

    @contextmanager
    def setting_limits(self) -> Generator['Limits']:
        """The members and the count of changes, read while no other program can change the file, and a way to
        keep some members' daily limit and web. For a save of the family's settings: what it checks still holds
        when it writes."""
        with self._changing() as members:
            yield Limits(members, self.changes(), self._write)

    def authenticate(self, token: str) -> Member | None:
        """The member this app token belongs to, or None."""
        return Family(self.members()).authenticate(token)

    def phones_of(self, member_id: str) -> frozenset[str]:
        """The token hashes of the member's paired phones now: none for a member who is gone."""
        return frozenset(
            phone.token_sha256 for member in self.members() if member.id == member_id for phone in member.phones
        )

    def add(
        self,
        *,
        name: str,
        role: Role | None = None,
        daily_budget_usd: Decimal | None = None,
        member_id: str | None = None,
        assistant: Assistant = Assistant(),
        same_person: bool = False,
    ) -> str:
        """Add a member and return the code that pairs their phone. The code is shown this once.

        The first member of a family is its owner; after that a new member is a plain member
        unless a role is given.

        Someone who was removed left their conversation, memory and jobs in the folder of their id. So an
        id with a folder is refused, unless `same_person` says that it is they who come back (MAR-202).
        """
        name = name.strip()
        if not name:
            raise ValueError('a member needs a name')
        new_id = member_id or _id_from(name)
        code = secrets.token_urlsafe()
        waiting = Pairing(hash_token(code), self._clock() + _PAIRING_LASTS)
        with self._changing() as members:
            if any(member.id == new_id for member in members):
                raise ValueError(f'there is already a member with the id {new_id!r}; choose another id')
            self._check_what_is_left(new_id, same_person)
            member = Member(
                id=new_id,
                name=name,
                role=role or ('member' if members else 'owner'),
                daily_budget_usd=daily_budget_usd,
                pairing=waiting,
                assistant=assistant,
            )
            self._write((*members, member))
        return code

    def pair(self, code: str, *, name: str = 'iPhone', kind: Kind = 'iphone') -> tuple[Member, str] | None:
        """Trade a pairing code for the member it was made for and a new app token, shown this once.

        The device is added to the member's others, which stay paired (MAR-306): it is the last of `phones`. None
        for a code that was never given out, was used before, or is too old. `name`, `kind`: what the device is.
        """
        digest, now = hash_token(code), self._clock()
        with self._changing() as members:
            for member in members:
                waiting = member.pairing
                if waiting and hmac.compare_digest(waiting.code_sha256, digest) and now <= waiting.expires:
                    paired, app_token = _with_one_more(member, name, kind, now)
                    paired = replace(paired, pairing=None)
                    self._write(tuple(paired if other is member else other for other in members))
                    return paired, app_token
        return None

    def phone(self, token: str) -> tuple[Member, Phone] | None:
        """The member this app token belongs to and which of their devices sends it, or None."""
        return Family(self.members()).phone(token)

    def sign_in(self, member_id: str, *, name: str, kind: Kind, let_in_by: str) -> tuple[Member, str] | None:
        """One more device of this member, let in by a device of theirs that is signed in: `let_in_by` is that
        device's token hash. Gives the member and the new device's app token, shown this once; the device is the
        last of `phones`. None when the device that said yes is signed in no longer, or the member is gone: a yes
        does not outlive the device that gave it."""
        with self._changing() as members:
            for member in members:
                if member.id == member_id and any(phone.token_sha256 == let_in_by for phone in member.phones):
                    signed_in, app_token = _with_one_more(member, name, kind, self._clock())
                    self._write(tuple(signed_in if other is member else other for other in members))
                    return signed_in, app_token
        return None

    def sign_out(self, member_id: str, device: str) -> Phone | None:
        """This device of this member is let in no longer. Their other devices stay. None when they have no such
        device."""
        with self._changing() as members:
            for member in members:
                gone = [phone for phone in member.phones if phone.device == device and member.id == member_id]
                if gone:
                    left = replace(member, phones=tuple(phone for phone in member.phones if phone not in gone))
                    self._write(tuple(left if other is member else other for other in members))
                    return gone[0]
        return None

    def relink(self, member_id: str, *, phone: str | None = None) -> str:
        """Cut this member's phones off and return a new code to pair their next one.

        Every phone of theirs, unless `phone` names one: then only that one, and the others stay paired.
        For a phone that was lost or replaced, and for a pairing link that ran out unused.
        """
        code = secrets.token_urlsafe()
        waiting = Pairing(hash_token(code), self._clock() + _PAIRING_LASTS)
        with self._changing() as members:
            member = _named(members, member_id)
            kept = () if phone is None else tuple(other for other in member.phones if other.id != phone)
            if phone is not None and len(kept) == len(member.phones):
                raise ValueError(f'{member.name} has no paired phone {phone!r}; members list shows their phones')
            unpaired = replace(member, phones=kept, pairing=waiting)
            self._write(tuple(unpaired if other is member else other for other in members))
        return code

    def another_phone(self, member_id: str) -> str:
        """Return a code that pairs one more phone of this member. Their phones that are paired stay so (MAR-306).

        A code given out before for this member and not used stops working.
        """
        code = secrets.token_urlsafe()
        waiting = Pairing(hash_token(code), self._clock() + _PAIRING_LASTS)
        with self._changing() as members:
            member = _named(members, member_id)
            self._write(tuple(replace(member, pairing=waiting) if other is member else other for other in members))
        return code

    def change(
        self,
        member_id: str,
        *,
        role: Role | None = None,
        daily_budget_usd: Decimal | None = None,
        no_daily_limit: bool = False,
        assistant_name: str | None = None,
        tone: Tone | None = None,
    ) -> Member:
        """Change a member's role, daily limit, or their assistant's name or tone. What is not given stays as it was.

        A new name reaches the assistant on the member's next turn, as a line added to the conversation.
        """
        with self._changing() as members:
            member = _named(members, member_id)
            changed = replace(
                member,
                role=role or member.role,
                daily_budget_usd=None if no_daily_limit else _given_or(daily_budget_usd, member.daily_budget_usd),
                assistant=member.assistant.changed(name=assistant_name, tone=tone),
            )
            _keep_an_owner(member, changed, members)
            self._write(tuple(changed if other is member else other for other in members))
        return changed

    def switch_web(self, member_id: str, *, on: bool) -> Member:
        """Whether Marcel may search the web and read pages for this member (WEB-1). Holds from their next message."""
        with self._changing() as members:
            member = _named(members, member_id)
            changed = replace(member, web=on)
            self._write(tuple(changed if other is member else other for other in members))
        return changed

    def change_assistant(
        self, member_id: str, *, name: str | None = None, tone: str | None = None, avatar: object = None
    ) -> Member:
        """What a member changes themselves, in the app: their assistant and nothing else (AVATAR-2)."""
        with self._changing() as members:
            member = _named(members, member_id)
            changed = replace(member, assistant=member.assistant.changed(name=name, tone=tone, avatar=avatar))
            self._write(tuple(changed if other is member else other for other in members))
        return changed

    def remove(self, member_id: str) -> Member:
        """Take this member out of the family. Their phone is let in no longer.

        Their conversation and memory are kept elsewhere and are not touched: `add` gives them back
        only to the same person.
        """
        with self._changing() as members:
            member = _named(members, member_id)
            _keep_an_owner(member, None, members)
            self._write(tuple(other for other in members if other is not member))
        return member

    def _check_what_is_left(self, new_id: str, same_person: bool) -> None:
        # The folder `files.MEMBERS` names; this module is in the same layer as that one and cannot import it. Found by
        # the names on the disk, so the capitals count on a Mac too.
        left = any(folder.name == 'members' and (folder / new_id).exists() for folder in self._path.parent.iterdir())
        if left and not same_person:
            raise ValueError(
                f'the conversation and files of an earlier member with the id {new_id!r} are still on the server; '
                'add --same-person if this is that person coming back, or choose another id with --id'
            )
        if same_person and not left:
            raise ValueError(
                f'nothing of an earlier member with the id {new_id!r} is on the server; '
                'give the id they had with --id, or leave out --same-person'
            )

    @contextmanager
    def _changing(self) -> Generator[tuple[Member, ...]]:
        """The members, read while no other program can change the file.

        The owner's command and a phone pairing can come at the same moment. Without this, one
        would write over what the other had just written: a new member gone, or a used code
        working again.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._path.with_name(f'{self._path.name}.lock'), 'w') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            yield self.members()

    @property
    def _changes(self) -> Path:
        return self._path.with_name(CHANGES)

    def _write(self, members: Iterable[Member]) -> None:
        members = tuple(members)
        if _as_the_settings_show(members) != _as_the_settings_show(self.members()):
            # The count first. A computer that stops between the two leaves a count that moved for nothing, and an
            # app reads the settings again; the other way round an app would save over a change it never saw.
            write_count(self._changes, self.changes() + 1)
        # Written beside the real file and then swapped in, so a crash never leaves half a family.
        fresh = self._path.with_name(f'{self._path.name}.new')
        fresh.unlink(missing_ok=True)
        # Closed to everyone but its owner from the moment it exists: it holds every member's app token hash.
        with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as file:
            json.dump([_record_from_member(member) for member in members], file)
            # On the disk before the swap, so a power cut cannot leave an empty file in its place.
            file.flush()
            os.fsync(file.fileno())
        fresh.replace(self._path)


CHANGES = 'family-changes'
"""Beside the family file: how often what the family's settings show of it changed, as one whole number."""


def write_count(path: Path, count: int) -> None:
    """The whole count or the old one, never half of it."""
    fresh = path.with_name(f'{path.name}.new')
    fresh.write_text(str(count))
    fresh.replace(path)


def _as_the_settings_show(members: Iterable[Member]) -> list[tuple[str, Decimal | None, bool]]:
    return [(member.id, member.daily_budget_usd, member.web) for member in members]


@dataclass(frozen=True)
class Limits:
    """The family while its file is held: see `FamilyFile.setting_limits`."""

    members: tuple[Member, ...]
    # How often what the settings show changed, before this.
    changes: int
    _write: Callable[[Iterable[Member]], None]

    def keep(self, wanted: Mapping[str, tuple[Decimal | None, bool]]) -> None:
        """Keep the daily limit and the web of the members named, by their id. Nothing is written, and nothing
        counted, when all of it is as it was."""
        changed = tuple(
            replace(member, daily_budget_usd=wanted[member.id][0], web=wanted[member.id][1])
            if member.id in wanted
            else member
            for member in self.members
        )
        if _as_the_settings_show(changed) != _as_the_settings_show(self.members):
            self._write(changed)


def _given_or(given: Decimal | None, before: Decimal | None) -> Decimal | None:
    # Not `given or before`: a limit of zero is a limit.
    return before if given is None else given


def _keep_an_owner(member: Member, becomes: Member | None, members: Iterable[Member]) -> None:
    """Refuse a change that would leave the family without an owner."""
    still_owner = becomes is not None and becomes.role == 'owner'
    others = [other for other in members if other is not member and other.role == 'owner']
    if member.role == 'owner' and not still_owner and not others:
        raise ValueError(f'{member.name} is the only owner, and a family needs one')


def _named(members: Iterable[Member], member_id: str) -> Member:
    for member in members:
        if member.id == member_id:
            return member
    raise ValueError(f'there is no member with the id {member_id!r}')


def _with_one_more(member: Member, name: str, kind: Kind, now: datetime) -> tuple[Member, str]:
    """The member with a new device, and that device's app token."""
    app_token = secrets.token_urlsafe()
    device = f'dev_{secrets.token_hex(4)}'
    phone = Phone(_next_phone_id(member.phones), hash_token(app_token), now, device=device, name=name, kind=kind)
    return replace(member, phones=(*member.phones, phone)), app_token


def _next_phone_id(phones: Iterable[Phone]) -> str:
    """One more than the highest number among the member's phones, so no two of theirs share one."""
    return str(max((int(phone.id) for phone in phones), default=0) + 1)


def _id_from(name: str) -> str:
    """A member id made from a name: lower case, with a dash for whatever is not a letter or digit."""
    made = '-'.join(re.findall(r'[^\W_]+', name.lower()))
    if not made:
        raise ValueError(f'cannot make an id from the name {name!r}; choose an id')
    return made


def _assistant_from(record: dict[str, Any]) -> Assistant:
    kept = record.get('assistant')
    if not isinstance(kept, dict):
        raise ValueError("'assistant' is missing")
    default = Assistant()
    avatar = avatar_from(kept.get('avatar'))
    changes = kept.get('changes', 0)
    if not isinstance(changes, int) or isinstance(changes, bool) or changes < 0:
        raise ValueError("'assistant.changes' is not a count")
    return Assistant(kept.get('name', default.name), _tone(kept.get('tone', default.tone)), avatar, changes)


def _member_in(file: str, place: int, record: object) -> Member:
    if not isinstance(record, dict):
        raise ValueError(f"{file}, member {place}: not a member's record")
    known = record.get('id')
    where = f'{file}, member {place} ({known!r})' if isinstance(known, str) and known else f'{file}, member {place}'
    try:
        return _member_from_record(record)
    except ValueError as error:
        raise ValueError(f'{where}: {error}') from None


def _amount(value: object) -> Decimal:
    try:
        return Decimal(value)  # type: ignore[arg-type]  # whatever the file holds, checked here
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f'the daily limit {value!r} is not an amount') from None


def _web(value: object) -> bool:
    # Checked, not guessed: the word "false" would otherwise switch the web on.
    if not isinstance(value, bool):
        raise ValueError(f'web is {value!r}, and must be true or false')
    return value


def _pairing(waiting: Any) -> Pairing:
    try:
        return Pairing(waiting['code_sha256'], datetime.fromisoformat(waiting['expires']))
    except (KeyError, TypeError, ValueError):
        raise ValueError('its pairing cannot be read') from None


def _phones(record: dict[str, Any]) -> tuple[Phone, ...]:
    try:
        return tuple(_phone_from(phone) for phone in record['phones'])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError('its phones cannot be read') from None


def _phone_from(phone: dict[str, Any]) -> Phone:
    name, kind = device_named(phone['name'], phone['kind'])
    return Phone(
        str(_phone_number(phone['id'])),
        str(phone['token_sha256']),
        None if phone.get('paired') is None else datetime.fromisoformat(phone['paired']),
        device=_device_id(phone['device']),
        name=name,
        kind=kind,
    )


def _device_id(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError
    return value


def _phone_number(value: object) -> int:
    # Digits only: the owner names a phone by its number in the command, and the next one counts on from it.
    if not isinstance(value, str) or not value.isdigit():
        raise ValueError
    return int(value)


def _record_from_phone(phone: Phone) -> dict[str, Any]:
    paired = None if phone.paired is None else phone.paired.isoformat()
    return {
        'id': phone.id,
        'token_sha256': phone.token_sha256,
        'paired': paired,
        'device': phone.device,
        'name': phone.name,
        'kind': phone.kind,
    }


def _member_from_record(record: dict[str, Any]) -> Member:
    budget = record.get('daily_budget_usd')
    waiting = record.get('pairing')
    return Member(
        id=_required(record, 'id'),
        name=_required(record, 'name'),
        role=_role(_required(record, 'role')),
        phones=_phones(record),
        daily_budget_usd=None if budget is None else _amount(budget),
        pairing=None if waiting is None else _pairing(waiting),
        assistant=_assistant_from(record),
        web=_web(record.get('web', True)),
    )


def _record_from_member(member: Member) -> dict[str, Any]:
    budget, waiting = member.daily_budget_usd, member.pairing
    return {
        'id': member.id,
        'name': member.name,
        'role': member.role,
        'phones': [_record_from_phone(phone) for phone in member.phones],
        'daily_budget_usd': None if budget is None else str(budget),
        'pairing': None
        if waiting is None
        else {'code_sha256': waiting.code_sha256, 'expires': waiting.expires.isoformat()},
        'assistant': {
            'name': member.assistant.name,
            'tone': member.assistant.tone,
            'avatar': avatar_shown(member.assistant.avatar),
            'changes': member.assistant.changes,
        },
        'web': member.web,
    }


def _required(record: dict[str, Any], key: str) -> str:
    value = record.get(key)
    if not value:
        raise ValueError(f'{key!r} is missing')
    return value


def _role(value: str) -> Role:
    if value == 'owner' or value == 'parent' or value == 'member':
        return value
    raise ValueError(f'unknown role {value!r}: use owner, parent or member')
