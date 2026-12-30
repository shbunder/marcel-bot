"""Signing a member's next device in, and what is known of each device (docs/contract.md).

A new device asks for a code and shows it. A device of the member that is signed in already says yes or no to
that code. The new device asks again and again until it has its answer: OAuth's device flow (RFC 8628).

What waits here lasts ten minutes at most, so it is kept in memory: after a restart the new device asks again.
"""

import json
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from marcel_server.family import Kind, hash_token

LASTS = timedelta(minutes=10)
"""How long a code can be used."""

INTERVAL = 3
"""The seconds a new device leaves between two of its questions."""

# A device whose clock runs a little ahead of the server's is not told to slow down.
_TOO_SOON = timedelta(seconds=INTERVAL - 1)

# RFC 8628, 6.1: twenty letters without a vowel, so a code never spells a word. Eight of them: 25 600 000 000 codes.
_LETTERS = 'BCDFGHJKLMNPQRSTVWXZ'

MOST_WAITING = 100
"""How many codes can wait at one time. Anyone on the internet can ask for one."""

_WRONG_CODES = 10

type Refusal = str
"""Why a new device has no token yet, in OAuth's words: authorization_pending, slow_down, access_denied or
expired_token."""


class TooManyWaitError(Exception):
    """As many codes wait as may: no new one until one of them is used or too old."""


@dataclass(frozen=True)
class Waiting:
    """A device that asked to be signed in, as the member who is to say yes reads it."""

    name: str
    kind: Kind
    asked_at: datetime


@dataclass(frozen=True)
class Approved:
    """A member said yes: this device is theirs, as long as the device they said it on is still signed in."""

    member_id: str
    # The token hash of the device the yes was given on.
    let_in_by: str
    name: str
    kind: Kind


@dataclass
class _Asked:
    device_code_sha256: str
    waiting: Waiting
    expires: datetime
    # The member who said yes, and the token hash of the device they said it on. None until then.
    member_id: str | None = None
    let_in_by: str = ''
    refused: bool = False
    asked_again_at: datetime | None = None


def as_typed(user_code: str) -> str:
    """A code as the server gave it, from what a member typed or an app read: any case, with or without the dash."""
    letters = ''.join(letter for letter in user_code.upper() if letter in _LETTERS)
    return f'{letters[:4]}-{letters[4:]}'


class SignInRequests:
    """The devices that wait to be signed in, each by the code it shows."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._asked: dict[str, _Asked] = {}

    def ask(self, name: str, kind: Kind) -> tuple[str, str]:
        """A new device asks. Gives its secret device code, which only it knows, and the code it shows."""
        now = self._clock()
        self._asked = {code: asked for code, asked in self._asked.items() if now <= asked.expires}
        if len(self._asked) >= MOST_WAITING:
            raise TooManyWaitError
        device_code = secrets.token_urlsafe()
        user_code = as_typed(''.join(secrets.choice(_LETTERS) for _ in range(8)))
        while user_code in self._asked:  # pragma: no cover  (one chance in hundreds of millions)
            user_code = as_typed(''.join(secrets.choice(_LETTERS) for _ in range(8)))
        waiting = Waiting(name, kind, now.replace(microsecond=0))
        self._asked[user_code] = _Asked(hash_token(device_code), waiting, now + LASTS)
        return device_code, user_code

    def waiting(self, user_code: str) -> Waiting | None:
        """The device that shows this code and has no answer yet. None for a code that is unknown, answered or old."""
        asked = self._open(user_code)
        return None if asked is None else asked.waiting

    def answer(self, user_code: str, member_id: str, on: str, *, approve: bool) -> bool:
        """This member says yes or no to the device that shows this code, on their device with the token hash `on`.
        False when no device waits with it."""
        asked = self._open(user_code)
        if asked is None:
            return False
        if approve:
            asked.member_id, asked.let_in_by = member_id, on
        else:
            asked.refused = True
        return True

    def collect(self, device_code: str) -> Approved | Refusal:
        """The new device asks whether it is let in. A yes is given once: the code is gone after it."""
        digest, now = hash_token(device_code), self._clock()
        found = [(code, asked) for code, asked in self._asked.items() if asked.device_code_sha256 == digest]
        if not found:
            return 'expired_token'
        user_code, asked = found[0]
        if now > asked.expires:
            del self._asked[user_code]
            return 'expired_token'
        before, asked.asked_again_at = asked.asked_again_at, now
        if before is not None and now - before < _TOO_SOON:
            return 'slow_down'
        if asked.refused:
            del self._asked[user_code]
            return 'access_denied'
        if asked.member_id is None:
            return 'authorization_pending'
        del self._asked[user_code]
        return Approved(asked.member_id, asked.let_in_by, asked.waiting.name, asked.waiting.kind)

    def _open(self, user_code: str) -> _Asked | None:
        asked = self._asked.get(as_typed(user_code))
        if asked is None or asked.refused or asked.member_id is not None or self._clock() > asked.expires:
            return None
        return asked


class WrongCodes:
    """Ten wrong codes from one device in ten minutes close the door to it for ten minutes: a code is short enough
    to type, so it must not be guessed at."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._wrong: dict[str, list[datetime]] = {}
        self._closed_until: dict[str, datetime] = {}

    def closed_to(self, device: str) -> bool:
        until = self._closed_until.get(device)
        return until is not None and self._clock() < until

    def one_more(self, device: str) -> None:
        now = self._clock()
        recent = [at for at in self._wrong.get(device, []) if now - at < LASTS]
        recent.append(now)
        if len(recent) >= _WRONG_CODES:
            self._closed_until[device] = now + LASTS
            recent = []
        self._wrong[device] = recent


_KEEP_EVERY = timedelta(minutes=1)


class Seen:
    """When each device last asked the server something, by the hash of its app token.

    Kept in a file, so the list of devices says it after a restart too. A device asks often: the file is written
    at most once a minute for each. `file` None: not kept.
    """

    def __init__(self, file: Path | None, clock: Callable[[], datetime]) -> None:
        self._file = file
        self._clock = clock
        self._at: dict[str, datetime] = {}
        self._kept: dict[str, datetime] = {}
        if file is not None and file.exists():
            self._kept = {device: datetime.fromisoformat(at) for device, at in json.loads(file.read_text()).items()}
            self._at = dict(self._kept)

    def now(self, token_sha256: str) -> None:
        now = self._clock()
        self._at[token_sha256] = now = now.replace(microsecond=0)
        kept = self._kept.get(token_sha256)
        if kept is None or now - kept >= _KEEP_EVERY:
            self._kept[token_sha256] = now
            self._write()

    def at(self, token_sha256: str) -> datetime | None:
        return self._at.get(token_sha256)

    def forget(self, token_sha256: str) -> None:
        """The device was signed out."""
        self._at.pop(token_sha256, None)
        if self._kept.pop(token_sha256, None) is not None:
            self._write()

    def _write(self) -> None:
        if self._file is not None:
            keep_closed(self._file, {device: at.isoformat() for device, at in self._kept.items()})


def keep_closed(file: Path, kept: object) -> None:
    """Write this as JSON in a file only Marcel reads, whole or not at all."""
    fresh = file.with_name(f'{file.name}.new')
    fresh.unlink(missing_ok=True)
    # Closed to everyone but Marcel from the moment it exists, as the family file is.
    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as written:
        json.dump(kept, written)
    fresh.replace(file)
