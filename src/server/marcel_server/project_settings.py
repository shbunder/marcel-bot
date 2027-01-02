"""The settings of a project, the file `projects/{id}` (docs/contract.md, "Settings"): its name and goal, and its
sidekick's name, tone and model.

They are the project's own values, so they have one value whichever door changed them: this file or
`PATCH /projects/{id}`. The folders and the avatar are not in the file.
"""

from collections.abc import Callable, Mapping

from marcel_server import settings_text
from marcel_server.family import avatar_shown
from marcel_server.own_settings import (
    MODELS,
    TONES,
    Setting,
    WrongError,
    a_model,
    assistant_name,
    one_of,
    shown,
    wanted_with,
    with_a_model_that_counts,
)
from marcel_server.projects import LONGEST_GOAL, LONGEST_NAME, Project, ProjectRefusedError, Projects, text_of
from marcel_server.settings_text import SavedInBetweenError
from marcel_server.words import Language, Said

FILES = 'projects/'
"""What the file of a project is called in a request: this, and the project's id."""

_NO_NAME = Said('"{key}" is 1 to {longest} characters on one line.', '"{key}" is 1 tot {longest} tekens op één regel.')
_NO_GOAL = Said('"{key}" is at most {longest} characters.', '"{key}" is hoogstens {longest} tekens.')


class GoneError(LookupError):
    """The member has no such project, or no longer."""


def _project_name(key: str, value: object) -> object:
    try:
        return text_of({key: value}, key, longest=LONGEST_NAME, one_line=True)
    except ProjectRefusedError:
        raise WrongError(_NO_NAME.format(key=key, longest=LONGEST_NAME)) from None


def _goal(key: str, value: object) -> object:
    try:
        return text_of({key: value}, key, longest=LONGEST_GOAL, may_be_empty=True)
    except ProjectRefusedError:
        raise WrongError(_NO_GOAL.format(key=key, longest=LONGEST_GOAL)) from None


SETTINGS = (
    Setting(
        'name',
        Said('Name', 'Naam'),
        Said('What the project is called', 'Hoe het project heet'),
        None,
        'text',
        _project_name,
        needed=True,
    ),
    Setting(
        'goal',
        Said('What it is for', 'Waarvoor het dient'),
        Said('What the project is for', 'Waarvoor het project dient'),
        '',
        'text',
        _goal,
    ),
    Setting(
        'sidekick.name',
        Said("Sidekick's name", 'Naam van de sidekick'),
        Said('What the sidekick of this project is called', 'Hoe de sidekick van dit project heet'),
        None,
        'text',
        assistant_name,
        needed=True,
    ),
    Setting(
        'sidekick.tone',
        Said("Sidekick's tone", 'Toon van de sidekick'),
        Said(
            'How the sidekick talks to you: plain, warm or playful',
            'Hoe de sidekick met je praat: plain, warm of playful',
        ),
        'plain',
        'choice',
        one_of(TONES),
        TONES,
    ),
    Setting(
        'sidekick.model',
        Said('Which AI', 'Welke AI'),
        Said(
            'Which AI the sidekick uses: auto, quick, normal, deep, or an exact model',
            'Welke AI de sidekick gebruikt: auto, quick, normal, deep, of een exact model',
        ),
        'auto',
        'choice',
        a_model,
        MODELS,
        risks=('money',),
    ),
)
"""The settings of a project, in the order the file shows them."""

_GROUPS = ('sidekick',)

type _Given = Mapping[str, tuple[object, int]]


def _values(project: Project) -> dict[str, object]:
    sidekick = project.sidekick
    return {
        'name': project.name,
        'goal': project.goal,
        'sidekick.name': sidekick.name,
        'sidekick.tone': sidekick.tone,
        'sidekick.model': sidekick.model,
    }


class ProjectSettings:
    """The file of settings of each project of each member."""

    def __init__(self, projects: Projects, takes: Callable[[str, str], bool] = lambda member_id, exact: True) -> None:
        """`takes`: whether a member may choose an exact model for a sidekick."""
        self._projects = projects
        self._takes = takes

    def files(self, member_id: str) -> list[str]:
        """The names of the member's files, in the order of their projects."""
        return [f'{FILES}{project.id}' for project in self._projects.of(member_id)]

    def _found(self, member_id: str, project_id: str) -> Project:
        project = self._projects.find(member_id, project_id)
        if project is None:
            raise GoneError(project_id)
        return project

    def shown(self, member_id: str, project_id: str, language: Language) -> dict[str, object]:
        project = self._found(member_id, project_id)
        return shown(SETTINGS, _values(project), project.version, language)

    def change(self, member_id: str, project_id: str, version: int, changes: Mapping[str, object]) -> None:
        """Change the settings named and leave the others. None puts one back to normal."""
        given = {key: (value, 0) for key, value in changes.items()}
        self._save(member_id, project_id, version, lambda: given, whole=False)

    def typed(self, member_id: str, project_id: str, version: int, text: str) -> None:
        """Take the whole file as the member typed it."""
        # Read after the version is looked at: a text of an older version may be wrong only because it is old.
        self._save(member_id, project_id, version, lambda: settings_text.read(text, _GROUPS), whole=True)

    def _save(self, member_id: str, project_id: str, version: int, given: Callable[[], _Given], *, whole: bool) -> None:
        project = self._found(member_id, project_id)
        if version != project.version:
            raise SavedInBetweenError
        settings = with_a_model_that_counts(SETTINGS, 'sidekick.model', lambda exact: self._takes(member_id, exact))
        wanted = wanted_with(settings, _values(project), given(), whole=whole)
        sidekick = {
            'name': wanted['sidekick.name'],
            'tone': wanted['sidekick.tone'],
            'model': wanted['sidekick.model'],
            # The avatar has no place in the file, and stays.
            'avatar': avatar_shown(project.sidekick.avatar),
        }
        # The version is looked at once more where the project is written: a tool of the sidekick may change it
        # from another thread meanwhile.
        kept = {'name': wanted['name'], 'goal': wanted['goal'], 'sidekick': sidekick}
        if self._projects.change(member_id, project_id, kept, [], version=version) is None:
            raise GoneError(project_id)
