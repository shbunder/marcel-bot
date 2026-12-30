"""A member's projects: each with a goal, a sidekick, the folders a Mac lends it, and the work that waits for a
device (docs/contract.md, "Projects").

A project belongs to the member who made it. They are kept in one file in that member's own folder.
"""

import json
import re
import secrets
import threading
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from marcel_server.devices import keep_closed
from marcel_server.family import Assistant, Avatar, Member, Tone, avatar_from, avatar_shown
from marcel_server.files import folder_of
from marcel_server.hide_keys import hidden
from marcel_server.settings_text import SavedInBetweenError
from marcel_server.words import Said

_FILE = 'projects.json'

LONGEST_NAME = 60
LONGEST_GOAL = 2000
MOST_FOLDERS = 10
MOST_PROJECTS = 20
MOST_WAITING = 10
LONGEST_WHAT = 200
"""Characters of what waits: one sentence."""

WAITS_AT_MOST = timedelta(days=7)
"""How long something waits for a device before it is dropped."""

_LEVELS = ('auto', 'quick', 'normal', 'deep')


MOST_TRIES = 3
"""How often work that waited is tried before it is given up."""

_NO_MAC = Said('That folder is not on a Mac of yours.', 'Die map staat niet op een Mac van jou.')
_MOST_PROJECTS = Said(
    f'You have {MOST_PROJECTS} projects, and that is the most.',
    f'Je hebt {MOST_PROJECTS} projecten, en meer kan niet.',
)


class ProjectRefusedError(ValueError):
    """What was asked cannot be: one plain sentence says why. `said`: that sentence, in both languages when a
    member can meet it without a mistake of the app."""

    def __init__(self, said: str | Said) -> None:
        super().__init__(said if isinstance(said, str) else said.en)
        self.said = said


@dataclass(frozen=True)
class Sidekick:
    """Who the member talks to in a project. `model`: `auto`, a level, or an exact model as `provider:name`."""

    name: str
    tone: Tone
    avatar: Avatar
    model: str = 'auto'

    def assistant(self) -> Assistant:
        """The sidekick as the model is told of it: its name and how it speaks."""
        return Assistant(self.name, self.tone, self.avatar)


@dataclass(frozen=True)
class Folder:
    """A folder a Mac of the member lends to the project. `folder`: the id the Mac gave it; `name`: what the member
    reads."""

    device: str
    folder: str
    name: str


@dataclass(frozen=True)
class Waiting:
    """Work that needs a device that was off: `what` in one sentence, and since when it waits."""

    id: str
    device: str
    what: str
    since: datetime
    # How often it was tried and had to wait again. Kept, never shown.
    tries: int = 0


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    goal: str
    sidekick: Sidekick
    folders: tuple[Folder, ...] = ()
    waiting: tuple[Waiting, ...] = ()
    # How often its name, goal or sidekick was saved, counted from 1: the version of its file of settings.
    version: int = 1
    # What the app called its request to make it; empty when it gave none. Kept, never shown.
    request: str = ''


def text_of(
    given: Mapping[str, Any], key: str, *, longest: int, may_be_empty: bool = False, one_line: bool = False
) -> str:
    """`one_line`: no line break and no other control sign in it, as for a name, which is one line in every list and
    in what the sidekick is told."""
    value = given.get(key)
    if not isinstance(value, str):
        raise ProjectRefusedError(f'{key} is missing')
    value = value.strip()
    if not value and not may_be_empty:
        raise ProjectRefusedError(f'{key} is empty')
    if len(value) > longest:
        raise ProjectRefusedError(f'{key} is at most {longest} characters')
    if not _can_be_kept(value):
        raise ProjectRefusedError(f'{key} holds half a character')
    if one_line and not _is_one_line(value):
        raise ProjectRefusedError(f'{key} is 1 to {longest} characters on one line')
    return value


_BREAKS_THE_LINE = {'Cc', 'Zl', 'Zp'}
"""Unicode's kinds of sign that end a line or steer a screen: line breaks, tabs and the other control signs, and the
line and paragraph separators. Not the signs that join an emoji, which a name may hold."""


def _is_one_line(text: str) -> bool:
    return not any(unicodedata.category(sign) in _BREAKS_THE_LINE for sign in text)


def _can_be_kept(text: str) -> bool:
    """False for text with half a character in it (a lone surrogate), which no file and no answer can hold."""
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True


_PROVIDER = re.compile(r'[a-z][a-z0-9_-]*')


def model_from(value: object) -> str:
    """`auto`, a level, or an exact model: a provider and a name with a colon between."""
    if isinstance(value, str) and len(value) <= 100:
        provider, _, name = value.partition(':')
        exact = _PROVIDER.fullmatch(provider) and name and name.isprintable() and ' ' not in name
        # Nothing that is or looks like a key is kept as a model: it would be shown again with every read.
        if value in _LEVELS or (exact and _can_be_kept(value) and hidden(value) == value):
            return value
    raise ProjectRefusedError('model is auto, quick, normal, deep, or an exact model such as anthropic:claude-opus-5-6')


_REQUEST = re.compile(r'[a-z0-9]{1,40}')


def request_from(given: object) -> str:
    """What the app calls its request to make a project, made up by the app."""
    if not isinstance(given, str) or not _REQUEST.fullmatch(given):
        raise ProjectRefusedError('request is 1 to 40 small letters or digits')
    return given


def sidekick_from(given: object) -> Sidekick:
    """A sidekick as an app gives it, checked."""
    if not isinstance(given, Mapping):
        raise ProjectRefusedError('sidekick is missing')
    try:
        sidekick = Sidekick(
            text_of(given, 'name', longest=30), given.get('tone', 'plain'), avatar_from(given.get('avatar'))
        )
        # The same rules as for a member's own assistant: its name goes into what the model is told.
        sidekick.assistant()
    except ProjectRefusedError:
        raise
    except ValueError as wrong:
        raise ProjectRefusedError(str(wrong)) from None
    return replace(sidekick, model=model_from(given.get('model', 'auto')))


def _settings_of(project: Project) -> tuple[str, ...]:
    """What the project's file of settings holds: a change of it is a new version of that file."""
    sidekick = project.sidekick
    return project.name, project.goal, sidekick.name, sidekick.tone, sidekick.model


def macs_of(member: Member) -> list[str]:
    """The ids of the member's own Macs: only they lend a folder."""
    return [phone.device for phone in member.phones if phone.kind == 'mac']


def folders_from(given: object, macs: Sequence[str], gone: Sequence[str] = ()) -> tuple[Folder, ...]:
    """The folders as an app gives them, checked. `macs`: the ids of the member's own Macs. `gone`: devices the
    project named before that are signed out since; an app may still send their folders, and they are left out."""
    if not isinstance(given, list) or len(given) > MOST_FOLDERS:
        raise ProjectRefusedError(f'folders is a list of at most {MOST_FOLDERS}')
    folders: list[Folder] = []
    for one in given:
        if not isinstance(one, Mapping):
            raise ProjectRefusedError('a folder names its device, its folder and its name')
        folder = Folder(
            text_of(one, 'device', longest=40), text_of(one, 'folder', longest=100), text_of(one, 'name', longest=100)
        )
        if folder.device in gone:
            continue
        if folder.device not in macs:
            raise ProjectRefusedError(_NO_MAC)
        if folder not in folders:
            folders.append(folder)
    return tuple(folders)


def _with_what_is_given(project: Project, given: Mapping[str, Any], macs: Sequence[str]) -> Project:
    """The project with each of its fields that is given; the rest stays."""
    if 'name' in given:
        project = replace(project, name=text_of(given, 'name', longest=LONGEST_NAME, one_line=True))
    if 'goal' in given:
        project = replace(project, goal=text_of(given, 'goal', longest=LONGEST_GOAL, may_be_empty=True))
    if 'sidekick' in given:
        project = replace(project, sidekick=sidekick_from(given['sidekick']))
    if 'folders' in given:
        project = _with_folders(project, given['folders'], macs)
    return project


def _with_folders(project: Project, given: object, macs: Sequence[str]) -> Project:
    """The project with the folders given. A folder of a device that is no Mac of the member any more is left out."""
    gone = [folder.device for folder in project.folders if folder.device not in macs]
    folders = folders_from(given, macs, gone)
    devices = {folder.device for folder in folders}
    # What waited for a device that lends nothing any more is dropped.
    waiting = tuple(one for one in project.waiting if one.device in devices)
    return replace(project, folders=folders, waiting=waiting)


class Projects:
    """Every member's projects. `members_dir`: the folder that holds each member's own folder. `now`: the clock."""

    def __init__(self, members_dir: Path, now: Callable[[], datetime]) -> None:
        self._members_dir = members_dir
        self._now = now
        # One change at a time: a tool of the sidekick changes the file on a worker thread.
        self._changing = threading.RLock()
        # Each member's projects as last read or written: only this server writes the file.
        self._known: dict[str, list[Project]] = {}

    def of(self, member_id: str) -> list[Project]:
        """The member's projects, oldest first."""
        with self._changing:
            if member_id not in self._known:
                file = self._file(member_id)
                records = json.loads(file.read_text()) if file.exists() else []
                self._known[member_id] = [_project_from(record) for record in records]
            return list(self._known[member_id])

    def find(self, member_id: str, project_id: str) -> Project | None:
        return next((project for project in self.of(member_id) if project.id == project_id), None)

    def add(self, member_id: str, given: Mapping[str, Any], macs: Sequence[str]) -> tuple[Project, bool]:
        """Make a project. Gives it, and whether it was made now: False when the member's app made it before with
        the same `request`, as when the answer to that got lost and the app sends it again. Then the project is
        given as it is now, and nothing else that is given is looked at. Under one lock, so two at the same moment
        make one project. Of a deleted project nothing is kept, so its `request` makes a new one."""
        request = request_from(given['request']) if 'request' in given else ''
        with self._changing:
            projects = self.of(member_id)
            before = next((project for project in projects if request and project.request == request), None)
            if before is not None:
                return before, False
            if len(projects) >= MOST_PROJECTS:
                raise ProjectRefusedError(_MOST_PROJECTS)
            project = Project(
                f'prj_{secrets.token_hex(4)}',
                text_of(given, 'name', longest=LONGEST_NAME, one_line=True),
                text_of(given, 'goal', longest=LONGEST_GOAL, may_be_empty=True),
                sidekick_from(given.get('sidekick')),
                folders_from(given.get('folders', []), macs),
                request=request,
            )
            self._keep(member_id, [*projects, project])
        return project, True

    def change(
        self,
        member_id: str,
        project_id: str,
        given: Mapping[str, Any],
        macs: Sequence[str],
        version: int | None = None,
    ) -> Project | None:
        """Change what is given; the rest stays. None when the member has no such project. `version`: the one the
        change was made from; when the project has another by now, SavedInBetweenError and nothing is changed."""
        with self._changing:
            project = before = self.find(member_id, project_id)
            if project is None or before is None:
                return None
            if version is not None and version != project.version:
                raise SavedInBetweenError
            project = _with_what_is_given(project, given, macs)
            # A save of the project's file of settings is a new version of it, and so is a change of what it holds.
            if version is not None or _settings_of(project) != _settings_of(before):
                project = replace(project, version=project.version + 1)
            self._replace(member_id, project)
        return project

    def remove(self, member_id: str, project_id: str) -> bool:
        with self._changing:
            projects = self.of(member_id)
            left = [project for project in projects if project.id != project_id]
            self._keep(member_id, left)
        return len(left) < len(projects)

    def wait(self, member_id: str, project_id: str, device: str, what: str) -> bool:
        """Keep that this waits for the device. False when the project is gone, as much waits as may, or nothing
        is said."""
        what = ' '.join(what.split())[:LONGEST_WHAT]
        if not what or not _can_be_kept(what):
            return False
        waits = Waiting(f'wait_{secrets.token_hex(4)}', device, what, self._now().replace(microsecond=0))
        return self.wait_again(member_id, project_id, waits)

    def wait_again(self, member_id: str, project_id: str, waits: Waiting) -> bool:
        """Add to what waits, with the id and the tries given."""
        with self._changing:
            project = self.find(member_id, project_id)
            if project is None or len(project.waiting) >= MOST_WAITING:
                return False
            self._replace(member_id, replace(project, waiting=(*project.waiting, waits)))
        return True

    def still_waits(self, member_id: str, project_id: str, waiting_id: str) -> Waiting | None:
        """One thing that waits, as it is kept now. None when the member took it away, or the project."""
        project = self.find(member_id, project_id)
        return next((one for one in project.waiting if one.id == waiting_id), None) if project else None

    def waits_as(self, member_id: str, project_id: str, waits: Waiting) -> bool:
        """Keep what waits as given: for another device, or with another number of tries. It stays where it is.
        False when it waits no longer, and then nothing is kept."""
        with self._changing:
            project = self.find(member_id, project_id)
            if project is None or all(one.id != waits.id for one in project.waiting):
                return False
            waiting = tuple(waits if one.id == waits.id else one for one in project.waiting)
            self._replace(member_id, replace(project, waiting=waiting))
        return True

    def tried(self, member_id: str, project_id: str, waiting_id: str) -> Waiting | None:
        """Count one more try of what waits, before it is tried: work that takes the server down with it is not
        tried for ever. It keeps waiting. None when it waits no longer."""
        with self._changing:
            waits = self.still_waits(member_id, project_id, waiting_id)
            if waits is None:
                return None
            waits = replace(waits, tries=waits.tries + 1)
            self.waits_as(member_id, project_id, waits)
        return waits

    def without_devices(self, member_id: str, project_id: str, macs: Sequence[str]) -> list[Waiting]:
        """Take out of a project the folders of devices that are no Mac of the member any more, and what waited
        for them. Gives what waited."""
        with self._changing:
            project = self.find(member_id, project_id)
            if project is None:
                return []
            dropped = [one for one in project.waiting if one.device not in macs]
            folders = tuple(folder for folder in project.folders if folder.device in macs)
            waiting = tuple(one for one in project.waiting if one.device in macs)
            self._replace(member_id, replace(project, folders=folders, waiting=waiting))
        return dropped

    def no_longer_waits(self, member_id: str, project_id: str, waiting_id: str) -> Waiting | None:
        """Take away one thing that waits, and give it. None when it is not there: taken before."""
        with self._changing:
            project = self.find(member_id, project_id)
            gone = [one for one in project.waiting if one.id == waiting_id] if project else []
            if project is None or not gone:
                return None
            self._replace(member_id, replace(project, waiting=tuple(one for one in project.waiting if one not in gone)))
        return gone[0]

    def old(self, member_id: str) -> list[tuple[Project, Waiting]]:
        """What has waited for longer than seven days, with its project."""
        now = self._now()
        return [
            (project, one)
            for project in self.of(member_id)
            for one in project.waiting
            if now - one.since > WAITS_AT_MOST
        ]

    def _replace(self, member_id: str, project: Project) -> None:
        self._keep(member_id, [project if one.id == project.id else one for one in self.of(member_id)])

    def _file(self, member_id: str) -> Path:
        return folder_of(self._members_dir, member_id) / _FILE

    def _keep(self, member_id: str, projects: Sequence[Project]) -> None:
        file = self._file(member_id)
        file.parent.mkdir(parents=True, exist_ok=True)
        keep_closed(file, [_kept(project) for project in projects])
        self._known[member_id] = list(projects)


def shown(project: Project, on: Callable[[str], bool] = lambda device: False) -> dict[str, Any]:
    """A project as an app gets it, and as it is kept. `on`: whether a device's link is open."""
    sidekick = project.sidekick
    return {
        'id': project.id,
        'name': project.name,
        'goal': project.goal,
        'sidekick': {
            'name': sidekick.name,
            'avatar': avatar_shown(sidekick.avatar),
            'tone': sidekick.tone,
            'model': sidekick.model,
        },
        'folders': [
            {'device': folder.device, 'folder': folder.folder, 'name': folder.name, 'on': on(folder.device)}
            for folder in project.folders
        ],
        'waiting': [
            {'id': one.id, 'device': one.device, 'what': one.what, 'since': one.since.isoformat()}
            for one in project.waiting
        ],
    }


def _kept(project: Project) -> dict[str, Any]:
    """A project as its file holds it: as an app gets it, and how often each thing that waits was tried."""
    kept = shown(project)
    for one, waits in zip(kept['waiting'], project.waiting, strict=True):
        one['tries'] = waits.tries
    kept['version'] = project.version
    if project.request:
        kept['request'] = project.request
    return kept


def _project_from(record: Mapping[str, Any]) -> Project:
    kept = record['sidekick']
    return Project(
        record['id'],
        record['name'],
        record['goal'],
        Sidekick(kept['name'], kept['tone'], avatar_from(kept['avatar']), kept['model']),
        tuple(Folder(folder['device'], folder['folder'], folder['name']) for folder in record['folders']),
        tuple(
            Waiting(one['id'], one['device'], one['what'], datetime.fromisoformat(one['since']), one['tries'])
            for one in record['waiting']
        ),
        # A project kept before its settings had a version has the first.
        record.get('version', 1),
        record.get('request', ''),
    )
