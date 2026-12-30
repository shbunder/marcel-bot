"""An avatar of the member's own, from their words: the AI writes the recipe (docs/contract.md, "Avatars").

The server asks the model for a recipe and checks only that it is well formed and not too large. The app checks the
rules of the picture and draws it; what it finds wrong it sends back, and the model draws the whole again, three
times at most. A drawing is kept for a day, so an app that was closed goes on without paying again. What a
drawing costs is the member's, in their daily limit.

Both requests are safe to send twice: one try can take a minute, and an app may be stopped or its connection cut
meanwhile. A drawing is made in a task of its own, which a connection that closes does not end; the same request
again waits for it or gets what came of it, and the model is not asked a second time.

The model is told the same every time: the brief, then the same five ready-made recipes, and last the member's
words. What is the same every time is read from the cache at a tenth of the price. It has no tools and is told
nothing of the member: not their name, their memory or their conversation.
"""

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import threading
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from pydantic_ai import Agent, BinaryContent, ModelRetry
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import UserContent
from pydantic_ai.models import Model, infer_model
from pydantic_ai_harness.spend_limits import BatchSpendStore, SpendLimitExceeded

from marcel_server.agent import LogUsage, MemberDeps, spend_limits, spent_its_own_limit
from marcel_server.config import Settings
from marcel_server.devices import keep_closed
from marcel_server.errors import DAILY_LIMIT
from marcel_server.family import Member, Recipe, avatar_from
from marcel_server.files import folder_of
from marcel_server.no_key import KeyMissingError, say_which_key_is_missing
from marcel_server.which_model import AsGiven, WhichModel
from marcel_server.words import ENGLISH, Language, Said

LONGEST_WORDS = 300
MOST_TRIES = 3
MOST_AT_ONE_TIME = 3
"""How many drawings of one member are being made at one time: the three the app offers."""
KEPT_FOR = timedelta(days=1)
MOST_KEPT = 12
"""How many drawings of one member are kept: the three to choose from, a few times over."""
MOST_FAULTS = 20
LONGEST_FAULT = 300
LARGEST_PICTURE = 1_000_000
"""The most bytes the picture of a drawing may be, as a PNG."""

EXAMPLES = ('giraffe', 'duck', 'narwhal', 'bat', 'frog')
"""The ready-made recipes the model is shown, always these and in this order. The frog is there for its paws: the
other four have none."""

_HERE = Path(__file__).parent / 'avatar_examples'
_PNG = b'\x89PNG\r\n\x1a\n'
_FILE = 'avatar-drawings.json'
_REQUEST = re.compile(r'[0-9a-z]{1,40}')

_AGAIN = (
    'The app refused this drawing. Make the whole drawing again, with every fault mended. Answer with the whole recipe.'
)
NOT_MADE = Said(
    'The drawing could not be made. Try again in a moment.',
    'De tekening kon niet gemaakt worden. Probeer het zo meteen opnieuw.',
)

TOO_MANY = Said(
    'Three drawings are being made already. Wait until one of them is there.',
    'Er worden al drie tekeningen gemaakt. Wacht tot er een klaar is.',
)

_log = logging.getLogger(__name__)

_NO_RECIPE = 'The app cannot read that: {why}. Answer with the whole recipe as one JSON object, and nothing else.'


class NotTakenError(ValueError):
    """What the app sent for a drawing cannot be used. The message says why."""


class NoRecipeError(Exception):
    """The model answered something that is no recipe the server can keep."""


class OtherRequestError(Exception):
    """The app's `request` was used before, for other words or another avatar to change."""


class TooManyError(Exception):
    """The member has as many drawings being made as may be at one time."""


class NoMoreTriesError(Exception):
    """The drawing was made three times already."""


@dataclass(frozen=True)
class Drawing:
    """One drawing as it stands: the member's words, how often it was made, and its recipe."""

    id: str
    words: str
    tries: int
    recipe: dict[str, Any]
    made_at: datetime
    request: str
    """What the app called its request for this drawing: the same again gets this drawing."""
    asked: str
    """A print of what was asked, so the same `request` for something else is told apart."""

    def shown(self) -> dict[str, object]:
        return {'id': self.id, 'words': self.words, 'try': self.tries, 'recipe': self.recipe}


def instructions() -> str:
    """What the model is told before the member's words: the brief, and the five examples as the apps hold them,
    without spaces or line breaks."""
    examples = [
        f'## {name}\n\n{json.dumps(json.loads((_HERE / f"{name}.json").read_text()), separators=(",", ":"))}'
        for name in EXAMPLES
    ]
    return '\n\n'.join([(_HERE / 'brief.md').read_text().strip(), *examples])


def request_from(given: object) -> str:
    """What the app calls this request, made up by the app."""
    if not isinstance(given, str) or not _REQUEST.fullmatch(given):
        raise NotTakenError('request is 1 to 40 small letters or digits')
    return given


def try_from(given: object) -> int:
    """The try the app's faults are about."""
    if not isinstance(given, int) or isinstance(given, bool) or given < 1:
        raise NotTakenError('try is a whole number from 1')
    return given


def words_from(given: object) -> str:
    """The member's words for a drawing, checked."""
    if not isinstance(given, str) or not given.strip():
        raise NotTakenError('words is missing')
    words = ' '.join(given.split())
    if len(words) > LONGEST_WORDS:
        raise NotTakenError(f'words is at most {LONGEST_WORDS} characters')
    try:
        words.encode()
    except UnicodeEncodeError:
        raise NotTakenError('words holds half a character') from None
    return words


def recipe_from(given: object) -> dict[str, Any] | None:
    """The avatar of the member's own that is to be changed, checked as any recipe is. None: a new one."""
    if given is None:
        return None
    try:
        avatar = avatar_from(given)
    except ValueError as wrong:
        raise NotTakenError(f'from: {wrong}') from None
    if not isinstance(avatar, Recipe):
        raise NotTakenError('from is the recipe of an avatar of your own')
    return json.loads(avatar.json)


def faults_from(given: object) -> list[str]:
    """What the app found wrong with a drawing, a sentence each."""
    if not isinstance(given, list) or len(given) > MOST_FAULTS:  # pyright: ignore[reportUnknownArgumentType]
        raise NotTakenError(f'faults is a list of at most {MOST_FAULTS}')
    faults: list[str] = []
    for fault in given:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(fault, str) or len(fault) > LONGEST_FAULT:
            raise NotTakenError(f'a fault is a text of at most {LONGEST_FAULT} characters')
        faults.append(' '.join(words_from(fault).split()) if fault.strip() else '')
    faults = [fault for fault in faults if fault]
    if not faults:
        raise NotTakenError('faults holds at least one fault: without one there is nothing to mend')
    return faults


def picture_from(given: object) -> bytes | None:
    """The picture the app drew from the recipe, as a PNG. None: it could draw none."""
    if given is None:
        return None
    try:
        if not isinstance(given, str):
            raise ValueError
        picture = base64.b64decode(given, validate=True)
    except ValueError:  # binascii's error is one
        raise NotTakenError('picture is a PNG as base64, or null') from None
    if not picture.startswith(_PNG):
        raise NotTakenError('picture is a PNG as base64, or null')
    if len(picture) > LARGEST_PICTURE:
        raise NotTakenError('picture is at most 1 MB')
    return picture


def recipe_in(answer: str, drawing_id: str) -> dict[str, Any]:
    """The recipe the model wrote, under the name the server gives it whatever the model wrote. Only its form and
    size are checked here: the app checks the picture."""
    # From the first { to the last }: words or a code fence around the recipe are left out, not paid for twice.
    first, last = answer.find('{'), answer.rfind('}')
    if '[' in answer[: max(first, 0)]:
        raise NoRecipeError('the answer is no object')
    try:
        recipe = json.loads(answer[first : last + 1]) if first >= 0 else None
    except ValueError:
        recipe = None
    if recipe is None:
        raise NoRecipeError('the answer is not JSON')
    named = {**recipe, 'name': f'own-{drawing_id}'}
    try:
        avatar_from(named)
    except ValueError as wrong:
        raise NoRecipeError(str(wrong)) from None
    return named


class Drawings:
    """Every member's drawings of the last day, in a file of their own in the member's folder."""

    def __init__(self, members_dir: Path, now: Callable[[], datetime]) -> None:
        self._members_dir = members_dir
        self._now = now
        self._changing = threading.RLock()

    def find(self, member_id: str, drawing_id: str) -> Drawing | None:
        """The member's drawing with this id. None when they have none, or it is older than a day."""
        return next((drawing for drawing in self._of(member_id) if drawing.id == drawing_id), None)

    def of_request(self, member_id: str, request: str) -> Drawing | None:
        """The drawing that came of this request of the member's app. None when none did, or it is older than a day."""
        return next((drawing for drawing in self._of(member_id) if drawing.request == request), None)

    def keep(self, member_id: str, drawing: Drawing) -> None:
        """Keep this drawing, in the place of the one with its id. The oldest go when there are too many."""
        with self._changing:
            others = [other for other in self._of(member_id) if other.id != drawing.id]
            kept = [*others, drawing][-MOST_KEPT:]
            folder = folder_of(self._members_dir, member_id)
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            keep_closed(folder / _FILE, [_kept(one) for one in kept])

    def _of(self, member_id: str) -> list[Drawing]:
        with self._changing:
            file = folder_of(self._members_dir, member_id) / _FILE
            records = json.loads(file.read_text()) if file.exists() else []
        since = self._now() - KEPT_FOR
        return [drawing for drawing in map(_drawing_from, records) if drawing.made_at > since]


def _kept(drawing: Drawing) -> dict[str, object]:
    kept = {'made_at': drawing.made_at.isoformat(), 'request': drawing.request, 'asked': drawing.asked}
    return {**drawing.shown(), **kept}


def _drawing_from(record: dict[str, Any]) -> Drawing:
    made_at = datetime.fromisoformat(record['made_at'])
    return Drawing(
        record['id'], record['words'], record['try'], record['recipe'], made_at, record['request'], record['asked']
    )


type Artist = Agent[MemberDeps, str]


def build_artist(settings: Settings, spending: BatchSpendStore | None) -> Artist:
    """The agent that writes a recipe. It has no tools. `spending`: where the members' spending is counted, the
    same place as for their assistant, so a drawing counts in their daily limit.

    The model it is made with is only what a run falls back on that is handed none: each run is handed the model
    of the member's own AI account (which_model.py; docs/contract.md, "Which AI")."""
    # One try, both questions of it together, has a limit of its own: far under that of a whole message.
    limits = spend_limits(settings, spending, one_run=settings.max_usd_per_drawing)
    capabilities: list[AbstractCapability[MemberDeps]] = [limits, LogUsage()]
    # Last, as for the assistant. Without its key a model answers nothing (no_key.py).
    capabilities.append(say_which_key_is_missing(settings.secrets_file))
    artist: Artist = Agent(
        settings.model,
        deps_type=MemberDeps,
        output_type=str,
        instructions=instructions(),
        capabilities=capabilities,
        model_settings={'cache': True},
        # An answer that is no recipe is asked for once more, inside the same run: one limit of time and money.
        retries={'output': 1},
        defer_model_check=True,
    )
    artist.output_validator(_a_recipe)
    return artist


def _a_recipe(answer: str) -> str:
    """What is no recipe never reaches the app: the model is told what was wrong and asked once more."""
    try:
        recipe_in(answer, 'x')
    except NoRecipeError as wrong:
        raise ModelRetry(_NO_RECIPE.format(why=wrong)) from None
    return answer


@dataclass
class _UnderWay:
    """A drawing that is being made: a print of what was asked, and the task that makes it."""

    asked: str
    task: asyncio.Task[Drawing]


@dataclass(frozen=True)
class AvatarDrawings:
    """Makes a member's drawings and keeps them for a day."""

    settings: Settings
    agent: Artist
    kept: Drawings
    now: Callable[[], datetime]
    under_way: dict[tuple[str, str], _UnderWay] = field(default_factory=dict[tuple[str, str], _UnderWay])
    """What is being made now, by member and by what it is: a new drawing by its request, a next try by its drawing."""
    models: WhichModel = field(default_factory=AsGiven)
    """Says which model draws for a member."""

    @classmethod
    def of(
        cls,
        settings: Settings,
        members_dir: Path,
        now: Callable[[], datetime],
        spending: BatchSpendStore | None,
        models: WhichModel | None = None,
    ) -> 'AvatarDrawings':
        return cls(
            settings, build_artist(settings, spending), Drawings(members_dir, now), now, models=models or AsGiven()
        )

    async def new(
        self,
        member: Member,
        request: str,
        words: str,
        changed_from: dict[str, Any] | None,
        language: Language = ENGLISH,
    ) -> tuple[Drawing, bool]:
        """A first drawing for these words; with `changed_from`, that avatar of the member's own changed as the
        words say. Gives the drawing, and whether it was made now: False when this `request` had made it before.
        Raises what stopped the model, also when twice no recipe came; then nothing is kept."""
        asked = hashlib.sha256(_compact([words, changed_from]).encode()).hexdigest()
        there = self.kept.of_request(member.id, request)
        if there is not None:
            if there.asked != asked:
                raise OtherRequestError
            return there, False
        told: list[UserContent] = []
        if changed_from is not None:
            told = [_compact(changed_from), 'Change this avatar as asked and keep the rest as it is.']
        drawing = Drawing(secrets.token_hex(4), words, 1, {}, self.now().replace(microsecond=0), request, asked)
        # The member's words last, and alone: never inside the text the model is told.
        make = self._made(member, drawing, [*told, words], language)
        return await self._one(member.id, f'new {request}', asked, make), True

    async def again(
        self,
        member: Member,
        drawing: Drawing,
        tries: int,
        faults: Sequence[str],
        picture: bytes | None,
        language: Language = ENGLISH,
    ) -> tuple[Drawing, bool]:
        """The whole drawing made again, without what the app found wrong with try `tries`. Gives the drawing, and
        whether it was made now: False when it is at a later try already. Raises NoMoreTriesError after the third;
        when no recipe comes of it, the drawing stays as it was and that was no try."""
        if tries > drawing.tries:
            raise NotTakenError(f'try is at most {drawing.tries}, the try this drawing is at')
        if tries < drawing.tries:
            return drawing, False
        if drawing.tries >= MOST_TRIES:
            raise NoMoreTriesError
        told: list[UserContent] = [drawing.words, _compact(drawing.recipe), *faults]
        if picture is not None and self._every_model_reads_pictures(member.id):
            told.append(BinaryContent(picture, media_type='image/png'))
        told.append(_AGAIN)
        make = self._made(member, replace(drawing, tries=drawing.tries + 1), told, language)
        return await self._one(member.id, f'again {drawing.id}', str(tries), make), True

    def _every_model_reads_pictures(self, member_id: str) -> bool:
        """Whether the model that draws for this member takes a picture, and so does the one that answers when it
        cannot. A request with a picture would fail at a model that takes none, and then nobody answers: so the
        picture goes along only when both read it, and else the words alone."""
        answers = self.models.answers(member_id, 'drawing')
        return reads_pictures(answers.model or self.agent.model) and reads_pictures(answers.second)

    async def _one(self, member_id: str, what: str, asked: str, make: Coroutine[Any, Any, Drawing]) -> Drawing:
        """Make it, or wait for the same that is being made already. In a task of its own: whoever waits may go,
        as an app whose connection closes, and it is finished and kept all the same."""
        going = self.under_way.get((member_id, what))
        if going is None:
            if sum(member == member_id for member, _ in self.under_way) >= MOST_AT_ONE_TIME:
                make.close()
                raise TooManyError
            going = _UnderWay(asked, asyncio.create_task(make))
            self.under_way[member_id, what] = going
            going.task.add_done_callback(partial(self._done, member_id, what))
        else:
            make.close()
            if going.asked != asked:
                raise OtherRequestError
        return await asyncio.shield(going.task)

    def _done(self, member_id: str, what: str, task: asyncio.Task[Drawing]) -> None:
        del self.under_way[member_id, what]
        if not task.cancelled():
            # Looked at here, so that a failure nobody waited for any more is not logged as never looked at.
            task.exception()

    async def _made(self, member: Member, drawing: Drawing, told: Sequence[UserContent], language: Language) -> Drawing:
        # Nothing of the member goes along: the model is not told their name.
        answers = self.models.answers(member.id, 'drawing')
        deps = replace(MemberDeps.of(member, language=language), name='', free=answers.free)
        async with asyncio.timeout(self.settings.max_seconds_per_drawing):
            answered = await self.agent.run(told, model=answers.model, capabilities=answers.then, deps=deps)
        recipe = recipe_in(answered.output, drawing.id)
        made = replace(drawing, recipe=recipe)
        self.kept.keep(member.id, made)
        return made


def reads_pictures(model: Model | str | None) -> bool:
    """Whether this model takes a picture. One that does not is sent the words alone."""
    if model is None:
        return True
    try:
        profile = (infer_model(model) if isinstance(model, str) else model).profile
    except Exception:
        # A model that cannot be made, as one without its key: the run says so itself.
        return True
    return profile.get('supports_image_input', True)


_REFUSED: dict[type[Exception], tuple[int, Said | str]] = {
    OtherRequestError: (409, 'this request was used for another drawing'),
    NoMoreTriesError: (409, 'this drawing was made three times'),
    TooManyError: (429, TOO_MANY),
}


def why_not(error: Exception) -> tuple[int, Said | str]:
    """What an app is answered when no drawing came of it: the status, and the sentence for the member."""
    if isinstance(error, NotTakenError):
        return 422, str(error)
    if type(error) in _REFUSED:
        return _REFUSED[type(error)]
    if isinstance(error, SpendLimitExceeded) and not spent_its_own_limit(error):
        return 429, DAILY_LIMIT
    if isinstance(error, KeyMissingError):
        return 503, error.said
    _log.warning('No drawing of an avatar came of it: %s: %s', type(error).__name__, str(error)[:200])
    return 503, NOT_MADE


def _compact(recipe: object) -> str:
    return json.dumps(recipe, separators=(',', ':'), ensure_ascii=False)
