"""The settings a member keeps for themselves, the file `mine` (docs/contract.md, "Settings"): how the app looks,
the language the server writes in, the hours without sound, and their assistant's name, tone and model.

The same on every device. The name and the tone are the assistant's in the family file, so they have one value
whichever door changed it; the others are in a file of the member's own. Only what differs from normal is kept.
"""

import difflib
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, time, tzinfo
from pathlib import Path

from marcel_server import settings_text
from marcel_server.family import Assistant, FamilyFile, Member
from marcel_server.hide_keys import hidden
from marcel_server.projects import ProjectRefusedError, model_from
from marcel_server.settings_text import (
    LONGEST_QUOTE,
    LOOKED_AT,
    Mistake,
    MistakesError,
    SavedInBetweenError,
    shortly,
)
from marcel_server.words import DUTCH, ENGLISH, Language, Said

FILE = 'settings.json'
"""A member's own settings, in their folder."""

NAME = 'mine'
"""What the file is called in a request."""

_NO_CHOICE = Said('{value} is not a choice for "{key}".', '{value} is geen keuze voor "{key}".')
_DID_YOU_MEAN = Said(' Did you mean "{close}"?', ' Bedoelde je "{close}"?')
NO_SETTING = Said('"{key}" is not a setting of this file.', '"{key}" is geen instelling van dit bestand.')
_NO_TIMES = Said(
    '"{key}" is two different times of the day, such as "22:00-07:00", or "off".',
    '"{key}" is twee verschillende tijdstippen, zoals "22:00-07:00", of "off".',
)
_NO_NAME = Said(
    '"{key}" is 1 to 30 characters on one line, without < or >.',
    '"{key}" is 1 tot 30 tekens op één regel, zonder < of >.',
)
_NO_MODEL = Said(
    '"{key}" is auto, quick, normal, deep, or an exact model such as "anthropic:claude-opus-5-6".',
    '"{key}" is auto, quick, normal, deep, of een exact model zoals "anthropic:claude-opus-5-6".',
)
_NO_PRICE = Said(
    '"{key}": the price list does not know {value}, so your daily limit could not count it. Choose a model it '
    'knows, or a level.',
    '"{key}": de prijslijst kent {value} niet, dus je daglimiet kan het niet tellen. Kies een model dat ze kent, '
    'of een niveau.',
)
A_KEY_HERE = Said(
    '"{key}": this looks like a key, and a key is never a setting. Keys are kept on the server, in its secrets file.',
    '"{key}": dit lijkt op een sleutel, en een sleutel is nooit een instelling. Sleutels staan op de server, in het '
    'bestand met geheimen.',
)
_NEEDED = Said(
    '"{key}" is needed: a project and a sidekick need a name.',
    '"{key}" is nodig: een project en een sidekick hebben een naam nodig.',
)
FIXED = Said('"{key}" cannot be changed here.', '"{key}" kan hier niet gewijzigd worden.')
LEFT_OUT = Said(
    '"{key}" is missing. A setting that can cost money, share or send something is not put back by leaving it out.',
    '"{key}" ontbreekt. Een instelling die geld kan kosten of iets kan delen of versturen, zet je niet terug door ze '
    'weg te laten.',
)

_TIMES = re.compile(r'([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)')
OFF = 'off'
DEVICE = 'device'


class WrongError(Exception):
    """A value a setting does not take."""

    def __init__(self, says: Said, key: str | None = None) -> None:
        super().__init__(says.en)
        self.says = says
        # The setting it is about. None: no setting of the file.
        self.key = key


def one_of(choices: Sequence[str]) -> Callable[[str, object], object]:
    def chosen(key: str, value: object) -> object:
        if isinstance(value, str) and value in choices:
            return value
        raise WrongError(
            _not_this(_NO_CHOICE.format(value=shortly(json.dumps(value, ensure_ascii=False)), key=key), value, choices)
        )

    return chosen


def _not_this(says: Said, value: object, known: Sequence[str], alike: float = 0.6) -> Said:
    """The sentence, with the nearest of what is known when there is one."""
    short = isinstance(value, str) and len(value) <= LONGEST_QUOTE
    close = difflib.get_close_matches(value, known, n=1, cutoff=alike) if isinstance(value, str) and short else []
    if not close:
        return says
    meant = _DID_YOU_MEAN.format(close=close[0])
    return Said(says.en + meant.en, says.nl + meant.nl)


def _times(key: str, value: object) -> object:
    if value == OFF:
        return value
    found = _TIMES.fullmatch(value) if isinstance(value, str) else None
    if found is None or found.group(1, 2) == found.group(3, 4):
        raise WrongError(_NO_TIMES.format(key=key))
    return value


def assistant_name(key: str, value: object) -> object:
    try:
        if isinstance(value, str):
            return Assistant(name=value).name
    except ValueError:
        pass
    raise WrongError(_NO_NAME.format(key=key))


def a_model(key: str, value: object) -> object:
    if isinstance(value, str) and hidden(value[:LOOKED_AT]) != value[:LOOKED_AT]:
        raise WrongError(A_KEY_HERE.format(key=key))
    try:
        return model_from(value)
    except ProjectRefusedError:
        raise WrongError(_NO_MODEL.format(key=key)) from None


def with_a_model_that_counts(
    settings: Sequence['Setting'], key: str, takes: Callable[[str], bool]
) -> tuple['Setting', ...]:
    """The settings, with the one called `key` taking an exact model only when `takes` says so: one the member's
    daily limit can count."""

    def counted(key: str, value: object) -> object:
        model = a_model(key, value)
        if isinstance(model, str) and model not in MODELS and not takes(model):
            raise WrongError(_NO_PRICE.format(key=key, value=shortly(json.dumps(model, ensure_ascii=False))))
        return model

    return tuple(replace(each, check=counted) if each.key == key else each for each in settings)


@dataclass(frozen=True)
class Setting:
    """One setting of a file: its key, its one line of explanation, and what it takes."""

    key: str
    # What it is in a few words, for the row of a page; `says` is the whole sentence.
    name: Said
    says: Said
    normal: object
    kind: str
    check: Callable[[str, object], object]
    choices: tuple[str, ...] | None = None
    risks: tuple[str, ...] = ()
    fixed: bool = False
    # Without a normal value, such as a name: `normal` is not looked at, and the setting cannot be put back.
    needed: bool = False
    # The name to show of the member or the account it is of, in the family's file. None: it is the reader's own.
    about: str | None = None

    def shown(self, value: object, language: Language) -> dict[str, object]:
        normal = value if self.needed else self.normal
        return {
            'key': self.key,
            'name': self.name.in_(language),
            'says': self.says.in_(language),
            'value': value,
            'normal': normal,
            'changed': value != normal,
            'kind': self.kind,
            'choices': None if self.choices is None else list(self.choices),
            'risks': list(self.risks),
            'fixed': self.fixed,
            'about': self.about,
        }


LOOKS = (DEVICE, 'light', 'dark')
LANGUAGES = (DEVICE, ENGLISH, DUTCH)
TONES = ('plain', 'warm', 'playful')
MODELS = ('auto', 'quick', 'normal', 'deep')

SETTINGS = (
    Setting(
        'look',
        Said('Light or dark', 'Licht of donker'),
        Said('Light, dark, or the same as your device', 'Licht, donker, of zoals je toestel'),
        DEVICE,
        'choice',
        one_of(LOOKS),
        LOOKS,
    ),
    Setting(
        'language',
        Said('Language', 'Taal'),
        Said(
            'The language Marcel writes in: English (en), Dutch (nl), or the same as your device',
            'De taal waarin Marcel schrijft: Engels (en), Nederlands (nl), of zoals je toestel',
        ),
        DEVICE,
        'choice',
        one_of(LANGUAGES),
        LANGUAGES,
    ),
    Setting(
        'quiet_hours',
        Said('No sound between', 'Geen geluid tussen'),
        Said('No sound between these times, or off', 'Geen geluid tussen deze tijdstippen, of off'),
        '22:00-07:00',
        'time',
        _times,
    ),
    Setting(
        'marcel.name',
        Said("Assistant's name", 'Naam van je assistent'),
        Said('What your assistant is called', 'Hoe je assistent heet'),
        Assistant().name,
        'text',
        assistant_name,
    ),
    Setting(
        'marcel.tone',
        Said('Tone', 'Toon'),
        Said(
            'How your assistant talks to you: plain, warm or playful',
            'Hoe je assistent met je praat: plain, warm of playful',
        ),
        Assistant().tone,
        'choice',
        one_of(TONES),
        TONES,
    ),
    Setting(
        'marcel.model',
        Said('Which AI Marcel uses', 'Welke AI Marcel gebruikt'),
        Said(
            'Which AI Marcel uses: auto, quick, normal, deep, or an exact model',
            'Welke AI Marcel gebruikt: auto, quick, normal, deep, of een exact model',
        ),
        'auto',
        'choice',
        a_model,
        MODELS,
        risks=('money',),
    ),
)
"""The settings of `mine`, in the order the file shows them."""

_GROUPS = ('marcel',)
_OF_THE_ASSISTANT = ('marcel.name', 'marcel.tone')


def wanted_with(
    settings: Sequence[Setting], now: Mapping[str, object], given: Mapping[str, tuple[object, int]], *, whole: bool
) -> dict[str, object]:
    """The values as they would be with what was given: each a value and the line it stood on, 0 without a text.
    None puts a setting back to normal. `whole`: what was given is the whole file, so a setting left out goes back
    to normal, except one with risks. Raises MistakesError with everything that is wrong."""
    by_key = {setting.key: setting for setting in settings}
    wanted, mistakes = dict(now), list[Mistake]()
    for key, (value, line) in given.items():
        try:
            wanted[key] = _taken(by_key, key, value)
        except WrongError as wrong:
            mistakes.append(Mistake(line, wrong.says, wrong.key))
    for setting in settings if whole else ():
        if setting.key in given or setting.fixed:
            continue
        if (missed := _may_not_be_left_out(setting)) is not None:
            mistakes.append(Mistake(0, missed.format(key=setting.key), setting.key))
        else:
            wanted[setting.key] = setting.normal
    if mistakes:
        raise MistakesError(sorted(mistakes, key=lambda mistake: mistake.line))
    return wanted


def _may_not_be_left_out(setting: Setting) -> Said | None:
    """Why a whole file must hold this setting: the sentence, with `{key}` for its key. None: it may be left out, and
    is then its normal value."""
    if setting.needed:
        return _NEEDED
    return LEFT_OUT if setting.risks else None


def _taken(by_key: Mapping[str, Setting], key: str, value: object) -> object:
    """The value as this setting keeps it. None: its normal one."""
    setting = by_key.get(key)
    if setting is None:
        raise WrongError(_not_this(NO_SETTING.format(key=shortly(key)), key, list(by_key), alike=0.8))
    if setting.fixed:
        raise WrongError(FIXED.format(key=key), key)
    if value is None and setting.needed:
        raise WrongError(_NEEDED.format(key=key), key)
    try:
        return setting.normal if value is None else setting.check(key, value)
    except WrongError as wrong:
        raise WrongError(wrong.says, key) from None


def shown(
    settings: Sequence[Setting], values: Mapping[str, object], version: int, language: Language
) -> dict[str, object]:
    """A file as a request gets it: its version, its text, and every setting."""
    text = settings_text.written([(each.key, each.says.in_(language), values[each.key]) for each in settings])
    return {
        'version': version,
        'text': text,
        'settings': [each.shown(values[each.key], language) for each in settings],
    }


class OwnSettings:
    """Every member's file `mine`. `timezone`: that of the family, for the hours without sound."""

    def __init__(self, members_dir: Path, family: FamilyFile, timezone: tzinfo) -> None:
        self._members_dir = members_dir
        self._family = family
        self._timezone = timezone
        # Whether a member may choose an exact model: set by who knows the family's AI accounts.
        self.takes: Callable[[str, str], bool] = lambda member_id, exact: True

    def _kept(self, member_id: str) -> tuple[int, dict[str, object]]:
        """How often the member's file was saved, and what it holds."""
        path = self._members_dir / member_id / FILE
        if not path.exists():
            return 0, {}
        kept = json.loads(path.read_text())
        return kept['saves'], kept['values']

    def _now(self, member_id: str) -> tuple[Member, int, dict[str, object]]:
        """The member as the family file has them now, how often their file was saved, and every value."""
        member = next(member for member in self._family.members() if member.id == member_id)
        saves, kept = self._kept(member_id)
        values = {setting.key: kept.get(setting.key, setting.normal) for setting in SETTINGS}
        values |= {'marcel.name': member.assistant.name, 'marcel.tone': member.assistant.tone}
        return member, saves, values

    def version(self, member_id: str) -> int | None:
        """The version of the member's file: 1 at first, and higher with every save and with every change of the
        assistant's name or tone, by whichever door: those are values of this file too. None for a member who is
        gone."""
        if all(member.id != member_id for member in self._family.members()):
            return None
        member, saves, _ = self._now(member_id)
        return 1 + saves + member.assistant.changes

    def shown(self, member_id: str, language: Language) -> dict[str, object]:
        member, saves, values = self._now(member_id)
        return shown(SETTINGS, values, 1 + saves + member.assistant.changes, language)

    def change(self, member_id: str, version: int, changes: Mapping[str, object]) -> None:
        """Change the settings named and leave the others. None puts one back to normal."""
        self._save(member_id, version, {key: (value, 0) for key, value in changes.items()}, whole=False)

    def typed(self, member_id: str, version: int, text: str) -> None:
        """Take the whole file as the member typed it."""
        # Read after the version is looked at: a text of an older version may be wrong only because it is old.
        self._save(member_id, version, lambda: settings_text.read(text, _GROUPS), whole=True)

    def _save(
        self,
        member_id: str,
        version: int,
        given: Mapping[str, tuple[object, int]] | Callable[[], Mapping[str, tuple[object, int]]],
        *,
        whole: bool,
    ) -> None:
        # Nothing here waits, so two devices that save at one moment come one after the other.
        member, saves, now = self._now(member_id)
        if version != 1 + saves + member.assistant.changes:
            raise SavedInBetweenError
        settings = with_a_model_that_counts(SETTINGS, 'marcel.model', lambda exact: self.takes(member_id, exact))
        wanted = wanted_with(settings, now, given() if callable(given) else given, whole=whole)
        renamed = any(wanted[key] != now[key] for key in _OF_THE_ASSISTANT)
        if renamed:
            # Counted beside the assistant, as a change by any other door is.
            self._family.change_assistant(member_id, name=str(wanted['marcel.name']), tone=str(wanted['marcel.tone']))
        own = {
            each.key: wanted[each.key]
            for each in SETTINGS
            if each.key not in _OF_THE_ASSISTANT and wanted[each.key] != each.normal
        }
        # One higher after every save: the change of the assistant was that one already.
        self._write(member_id, {'saves': saves if renamed else saves + 1, 'values': own})

    def _write(self, member_id: str, kept: dict[str, object]) -> None:
        folder = self._members_dir / member_id
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        fresh = folder / f'{FILE}.new'
        fresh.unlink(missing_ok=True)
        with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as file:
            json.dump(kept, file)
        fresh.replace(folder / FILE)

    def language(self, member_id: str) -> Language | None:
        """The language this member chose for what the server writes for them. None: that of their device."""
        chosen = self._kept(member_id)[1].get('language')
        return DUTCH if chosen == DUTCH else ENGLISH if chosen == ENGLISH else None

    def model(self, member_id: str) -> str:
        """Which AI the member chose for their assistant: `auto`, a level, or an exact model."""
        return str(self._kept(member_id)[1].get('marcel.model', 'auto'))

    def quiet(self, member_id: str, at: datetime) -> bool:
        """Whether a notification for this member comes without sound at this moment."""
        hours = str(self._kept(member_id)[1].get('quiet_hours', '22:00-07:00'))
        if hours == OFF:
            return False
        first, last = (time.fromisoformat(part) for part in hours.split('-'))
        now = at.astimezone(self._timezone).time().replace(second=0, microsecond=0)
        return first <= now < last if first < last else now >= first or now < last
