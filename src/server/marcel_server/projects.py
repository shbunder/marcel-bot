"""A member's projects: each with a goal, a sidekick, the folders a Mac lends it, and the work that waits for a
device (docs/contract.md, "Projects").

A project belongs to the member who made it. They are kept in one file in that member's own folder.
"""

import json
import secrets
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from marcel_server.devices import keep_closed
from marcel_server.family import Assistant, Avatar, Tone, avatar_from, avatar_shown
from marcel_server.files import folder_of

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


class ProjectRefusedError(ValueError):
    """What was asked cannot be: one plain sentence says why."""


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


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    goal: str
    sidekick: Sidekick
    folders: tuple[Folder, ...] = ()
    waiting: tuple[Waiting, ...] = ()


def _text(given: Mapping[str, Any], key: str, *, longest: int, may_be_empty: bool = False) -> str:
    value = given.get(key)
    if not isinstance(value, str):
        raise ProjectRefusedError(f'{key} is missing')
    value = value.strip()
    if not value and not may_be_empty:
        raise ProjectRefusedError(f'{key} is empty')
    if len(value) > longest:
        raise ProjectRefusedError(f'{key} is at most {longest} characters')
    return value


def _model(value: object) -> str:
    """`auto`, a level, or an exact model: a provider and a name with a colon between."""
    if isinstance(value, str) and len(value) <= 100:
        provider, colon, name = value.partition(':')
        if value in _LEVELS or (colon and provider.isidentifier() and name and name.isprintable() and ' ' not in name):
            return value
    raise ProjectRefusedError('model is auto, quick, normal, deep, or an exact model such as anthropic:claude-opus-5-6')


def sidekick_from(given: object) -> Sidekick:
    """A sidekick as an app gives it, checked."""
    if not isinstance(given, Mapping):
        raise ProjectRefusedError('sidekick is missing')
    try:
        sidekick = Sidekick(
            _text(given, 'name', longest=30), given.get('tone', 'plain'), avatar_from(given.get('avatar'))
        )
        # The same rules as for a member's own assistant: its name goes into what the model is told.
        sidekick.assistant()
    except ProjectRefusedError:
        raise
    except ValueError as wrong:
        raise ProjectRefusedError(str(wrong)) from None
    return replace(sidekick, model=_model(given.get('model', 'auto')))


def folders_from(given: object, macs: Sequence[str]) -> tuple[Folder, ...]:
    """The folders as an app gives them, checked. `macs`: the ids of the member's own Macs."""
    if not isinstance(given, list) or len(given) > MOST_FOLDERS:
        raise ProjectRefusedError(f'folders is a list of at most {MOST_FOLDERS}')
    folders: list[Folder] = []
    for one in given:
        if not isinstance(one, Mapping):
            raise ProjectRefusedError('a folder names its device, its folder and its name')
        folder = Folder(
            _text(one, 'device', longest=40), _text(one, 'folder', longest=100), _text(one, 'name', longest=100)
        )
        if folder.device not in macs:
            raise ProjectRefusedError(f'{folder.device} is not a Mac of yours')
        if folder not in folders:
            folders.append(folder)
    return tuple(folders)


class Projects:
    """Every member's projects. `members_dir`: the folder that holds each member's own folder. `now`: the clock."""

    def __init__(self, members_dir: Path, now: Callable[[], datetime]) -> None:
        self._members_dir = members_dir
        self._now = now
        # One change at a time: a tool of the sidekick changes the file on a worker thread.
        self._changing = threading.RLock()

    def of(self, member_id: str) -> list[Project]:
        """The member's projects, oldest first."""
        file = self._file(member_id)
        if not file.exists():
            return []
        return [_project_from(record) for record in json.loads(file.read_text())]

    def find(self, member_id: str, project_id: str) -> Project | None:
        return next((project for project in self.of(member_id) if project.id == project_id), None)

    def add(self, member_id: str, given: Mapping[str, Any], macs: Sequence[str]) -> Project:
        with self._changing:
            projects = self.of(member_id)
            if len(projects) >= MOST_PROJECTS:
                raise ProjectRefusedError(f'you have {MOST_PROJECTS} projects, and that is the most')
            project = Project(
                f'prj_{secrets.token_hex(4)}',
                _text(given, 'name', longest=LONGEST_NAME),
                _text(given, 'goal', longest=LONGEST_GOAL, may_be_empty=True),
                sidekick_from(given.get('sidekick')),
                folders_from(given.get('folders', []), macs),
            )
            self._keep(member_id, [*projects, project])
        return project

    def change(self, member_id: str, project_id: str, given: Mapping[str, Any], macs: Sequence[str]) -> Project | None:
        """Change what is given; the rest stays. None when the member has no such project."""
        with self._changing:
            project = self.find(member_id, project_id)
            if project is None:
                return None
            if 'name' in given:
                project = replace(project, name=_text(given, 'name', longest=LONGEST_NAME))
            if 'goal' in given:
                project = replace(project, goal=_text(given, 'goal', longest=LONGEST_GOAL, may_be_empty=True))
            if 'sidekick' in given:
                project = replace(project, sidekick=sidekick_from(given['sidekick']))
            if 'folders' in given:
                folders = folders_from(given['folders'], macs)
                devices = {folder.device for folder in folders}
                # What waited for a device that lends nothing any more is dropped.
                waiting = tuple(one for one in project.waiting if one.device in devices)
                project = replace(project, folders=folders, waiting=waiting)
            self._replace(member_id, project)
        return project

    def remove(self, member_id: str, project_id: str) -> bool:
        with self._changing:
            projects = self.of(member_id)
            left = [project for project in projects if project.id != project_id]
            self._keep(member_id, left)
        return len(left) < len(projects)

    def wait(self, member_id: str, project_id: str, device: str, what: str, since: datetime | None = None) -> bool:
        """Keep that this waits for the device. `since`: when it first waited, for work that waits again. False when
        the project is gone or as much waits as may."""
        what = ' '.join(what.split())[:LONGEST_WHAT]
        with self._changing:
            project = self.find(member_id, project_id)
            if project is None or len(project.waiting) >= MOST_WAITING or not what:
                return False
            waits = Waiting(f'wait_{secrets.token_hex(4)}', device, what, (since or self._now()).replace(microsecond=0))
            self._replace(member_id, replace(project, waiting=(*project.waiting, waits)))
        return True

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
        keep_closed(file, [shown(project) for project in projects])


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


def _project_from(record: Mapping[str, Any]) -> Project:
    kept = record['sidekick']
    return Project(
        record['id'],
        record['name'],
        record['goal'],
        Sidekick(kept['name'], kept['tone'], avatar_from(kept['avatar']), kept['model']),
        tuple(Folder(folder['device'], folder['folder'], folder['name']) for folder in record['folders']),
        tuple(
            Waiting(one['id'], one['device'], one['what'], datetime.fromisoformat(one['since']))
            for one in record['waiting']
        ),
    )
