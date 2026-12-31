"""An avatar of the member's own from their words: the AI writes the recipe (docs/contract.md, "Avatars")."""

import asyncio
import base64
import json
import threading
import time
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.usage import RequestUsage
from pydantic_ai_harness.spend_limits import SpendLimits

from marcel_server import avatar_drawings
from marcel_server.avatar_drawings import EXAMPLES, AvatarDrawings, Drawing, Drawings, instructions, reads_pictures
from marcel_server.config import NoSpendingAllowedError, Settings
from marcel_server.family import LARGEST_RECIPE
from marcel_server.no_key import KeyMissingError, sentence
from marcel_server.which_model import Answers, What, when_it_cannot_answer
from tests.support import app_driver
from tests.support.app_driver import AppDriver, WhoIsAskedFor, move_the_loops_clock, start_marcel
from tests.support.cached_steps import PRICED_MODEL
from tests.support.contract import example, form, repository

PRICED = RequestUsage(input_tokens=20_000, output_tokens=2_000)

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
DUTCH = {'Accept-Language': 'nl'}

FROG = {**example('avatar_drawing')['recipe'], 'name': 'own'}
MOUSE = 'a grey mouse with a red bow'
PNG = b'\x89PNG\r\n\x1a\n' + b'a picture'
APPS_RECIPES = repository() / 'src/apps/AvatarKit/Sources/AvatarKit/Resources/recipes'


def until(holds: Callable[[], object], *, within: float = 20.0) -> None:
    end = time.monotonic() + within
    while not holds():
        assert time.monotonic() < end, 'it did not come to hold'
        time.sleep(0.01)


class Artist:
    """The scripted model that draws: it gives these answers one after the other, the last one ever after, and keeps
    what it was sent. `held`: it waits before each answer until it is let go."""

    def __init__(
        self,
        marcel: AppDriver,
        *answers: str | Exception,
        held: bool = False,
        name: str = 'scripted-artist',
        pictures: bool = True,
        usage: RequestUsage | None = None,
    ) -> None:
        self.sent: list[tuple[list[ModelMessage], AgentInfo]] = []
        self.go_on = threading.Event()
        if not held:
            self.go_on.set()
        given = list(answers) or [json.dumps(FROG)]

        async def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.sent.append((list(messages), info))
            now = given[min(len(self.sent), len(given)) - 1]
            while not self.go_on.is_set():
                await asyncio.sleep(0.01)
            if isinstance(now, Exception):
                raise now
            return ModelResponse(parts=[TextPart(now)], usage=usage or RequestUsage())

        profile = None if pictures else ModelProfile(supports_image_input=False)
        marcel.drawings.agent.model = FunctionModel(answer, model_name=name, profile=profile)

    @property
    def asked(self) -> int:
        return len(self.sent)

    def told(self, request: int = -1) -> list[Any]:
        """What the user's message of a request held, part by part."""
        last = self.sent[request][0][-1]
        assert isinstance(last, ModelRequest)
        [prompt] = [part for part in last.parts if isinstance(part, UserPromptPart)]
        return [prompt.content] if isinstance(prompt.content, str) else list(prompt.content)


def asked_for(marcel: AppDriver, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What was asked of the drawings from here on, one entry as soon as a request is in: it makes its drawing, or
    waits for the one being made. A test that needs a second request to be in waits for its entry, not for a time."""
    drawings = type(marcel.drawings)
    one = drawings._one
    seen: list[str] = []

    async def counted(
        self: AvatarDrawings, member_id: str, what: str, asked: str, make: Coroutine[Any, Any, Drawing]
    ) -> Drawing:
        # No turn of the loop lies between this and the wait for the drawing, so the artist cannot answer in between.
        seen.append(what)
        return await one(self, member_id, what, asked, make)

    # Around a method of the product's own, and only here: the product has nothing else that shows a request is in,
    # and the wait it replaces went by the real clock (a fifth of a second).
    monkeypatch.setattr(drawings, '_one', counted)
    return seen


def draw(marcel: AppDriver, who: dict[str, str] = ANN, /, **body: object) -> Response:
    return marcel.client.post('/avatar-drawings', json={'request': 'r1', 'words': MOUSE, **body}, headers=who)


def again(marcel: AppDriver, drawing_id: str, who: dict[str, str] = ANN, /, **body: object) -> Response:
    asked = {'try': 1, 'faults': ['An eye is on the outline, at 10, 5.'], 'picture': None, **body}
    return marcel.client.post(f'/avatar-drawings/{drawing_id}/again', json=asked, headers=who)


def as_it_stands(marcel: AppDriver, drawing_id: str, who: dict[str, str] = ANN) -> Response:
    return marcel.client.get(f'/avatar-drawings/{drawing_id}', headers=who)


def made(marcel: AppDriver, who: dict[str, str] = ANN, /, **body: object) -> dict[str, Any]:
    answer = draw(marcel, who, **body)
    assert answer.status_code == 201, answer.text
    return answer.json()


# MARK: A first drawing


def test_a_drawing_is_the_recipe_the_ai_wrote_under_a_name_the_server_gives(marcel: AppDriver) -> None:
    artist = Artist(marcel, json.dumps({**FROG, 'name': 'giraffe', 'words': 'een grijze muis'}))

    drawing = made(marcel)

    assert form(drawing) == form(example('avatar_drawing'))
    assert (drawing['words'], drawing['try']) == (MOUSE, 1)
    # Never taken for a ready-made one, whatever the model wrote; the phrase for who cannot see it is the model's.
    assert drawing['recipe'] == {**FROG, 'name': f'own-{drawing["id"]}', 'words': 'een grijze muis'}
    assert artist.asked == 1


def test_the_model_is_told_the_brief_then_the_five_examples_and_last_the_members_words_alone(
    marcel: AppDriver,
) -> None:
    artist = Artist(marcel)

    made(marcel, words='  a grey mouse\nwith a red bow ')

    messages, info = artist.sent[0]
    assert info.instructions == instructions()
    assert info.instructions.startswith("You draw an avatar for a family's AI assistant.")
    places = [info.instructions.index(f'## {name}\n') for name in EXAMPLES]
    assert EXAMPLES == ('giraffe', 'duck', 'narwhal', 'bat', 'frog')
    assert places == sorted(places) and places[0] > info.instructions.index('8. Paws and a laptop')
    assert artist.told() == [MOUSE]
    # No tools, and nothing of the member: not their name, their memory or their conversation.
    assert info.function_tools == []
    assert len(messages) == 1
    assert 'Ann' not in str(messages) + info.instructions


@pytest.mark.parametrize('name', EXAMPLES)
def test_an_example_the_model_is_shown_is_the_recipe_the_apps_hold(name: str) -> None:
    ours = Path(avatar_drawings.__file__).parent / 'avatar_examples' / f'{name}.json'

    assert ours.read_bytes() == (APPS_RECIPES / f'{name}.json').read_bytes()
    # Sent without spaces or line breaks.
    assert json.dumps(json.loads(ours.read_text()), separators=(',', ':')) in instructions()


def test_an_avatar_to_change_goes_along_before_the_members_words(marcel: AppDriver) -> None:
    artist = Artist(marcel)
    now = {**FROG, 'name': 'own-4f2a'}

    drawing = made(marcel, words='with a blue scarf', **{'from': now})

    assert artist.told() == [
        json.dumps(now, separators=(',', ':')),
        'Change this avatar as asked and keep the rest as it is.',
        'with a blue scarf',
    ]
    assert drawing['recipe']['name'] == f'own-{drawing["id"]}'


@pytest.mark.parametrize(
    ('body', 'why'),
    [
        ({'request': None}, 'request is 1 to 40 small letters or digits'),
        ({'request': 'R1'}, 'request is 1 to 40 small letters or digits'),
        ({'request': 'a' * 41}, 'request is 1 to 40 small letters or digits'),
        ({'request': 7}, 'request is 1 to 40 small letters or digits'),
        ({'words': None}, 'words is missing'),
        ({'words': '  \n '}, 'words is missing'),
        ({'words': 7}, 'words is missing'),
        ({'words': 'a' * 301}, 'words is at most 300 characters'),
        ({'from': 'frog'}, 'from is the recipe of an avatar of your own'),
        (
            {'from': {**FROG, 'name': 'frog'}},
            'from: the name of an avatar of your own is own- and an id, such as own-4f2a',
        ),
        ({'from': {'name': 'own-1', 'x': 'y' * LARGEST_RECIPE}}, 'from: the recipe of an avatar is at most 20 kB'),
        ({'from': [1]}, 'from: an avatar is a code like giraffe'),
    ],
)
def test_what_cannot_be_drawn_from_is_refused_and_the_model_is_not_asked(
    marcel: AppDriver, body: dict[str, object], why: str
) -> None:
    artist = Artist(marcel)

    answer = draw(marcel, **body)

    assert (answer.status_code, answer.json()) == (422, {'detail': why})
    assert artist.asked == 0


def test_words_of_300_characters_are_taken_and_half_a_character_is_not(marcel: AppDriver) -> None:
    artist = Artist(marcel)

    assert draw(marcel, words='a' * 300).status_code == 201
    half = json.dumps({'request': 'r2', 'words': 'a mouse \ud83d'})
    answer = marcel.client.post('/avatar-drawings', content=half, headers={**ANN, 'Content-Type': 'application/json'})

    assert (answer.status_code, answer.json()) == (422, {'detail': 'words holds half a character'})
    assert artist.asked == 1


def test_only_a_member_draws(marcel: AppDriver) -> None:
    artist = Artist(marcel)
    drawing = made(marcel)

    assert marcel.client.post('/avatar-drawings', json={'request': 'r2', 'words': MOUSE}).status_code == 401
    assert (
        marcel.client.post(f'/avatar-drawings/{drawing["id"]}/again', json={'try': 1, 'faults': []}).status_code == 401
    )
    assert marcel.client.get(f'/avatar-drawings/{drawing["id"]}').status_code == 401
    assert artist.asked == 1


# MARK: The drawing made again


def test_a_drawing_is_made_again_whole_with_the_next_try_and_the_same_name(marcel: AppDriver) -> None:
    drawing = made(marcel)
    artist = Artist(marcel, json.dumps({**FROG, 'mouth': 'drawn'}))

    answer = again(marcel, drawing['id'], faults=['An eye is on the outline, at 10, 5.', ' Cut off  at the top. ', ' '])

    assert answer.status_code == 201, answer.text
    assert answer.json() == {**drawing, 'try': 2, 'recipe': {**drawing['recipe'], 'mouth': 'drawn'}}
    assert artist.told() == [
        MOUSE,
        json.dumps(drawing['recipe'], separators=(',', ':')),
        'An eye is on the outline, at 10, 5.',
        'Cut off at the top.',
        'The app refused this drawing. Make the whole drawing again, with every fault mended. Answer with the whole '
        'recipe.',
    ]
    assert artist.sent[0][1].instructions == instructions()
    assert as_it_stands(marcel, drawing['id']).json() == answer.json()


def test_the_picture_the_app_drew_goes_to_a_model_that_reads_pictures(marcel: AppDriver) -> None:
    drawing = made(marcel)
    artist = Artist(marcel)

    assert again(marcel, drawing['id'], picture=base64.b64encode(PNG).decode()).status_code == 201

    told = artist.told()
    assert told[-2] == BinaryContent(PNG, media_type='image/png')
    assert told[-1].startswith('The app refused this drawing.')


def test_a_model_that_reads_no_pictures_gets_the_words_alone(marcel: AppDriver) -> None:
    drawing = made(marcel)
    artist = Artist(marcel, pictures=False)

    assert again(marcel, drawing['id'], picture=base64.b64encode(PNG).decode()).status_code == 201

    assert all(isinstance(part, str) for part in artist.told())


def test_which_model_reads_pictures_is_what_the_model_library_says() -> None:
    assert reads_pictures(None)
    # One that cannot be made, as without its key: the run says so itself.
    assert reads_pictures('nobody:no-such-model')
    assert reads_pictures('test')


@pytest.mark.parametrize(
    ('body', 'why'),
    [
        ({'try': None}, 'try is a whole number from 1'),
        ({'try': 0}, 'try is a whole number from 1'),
        ({'try': True}, 'try is a whole number from 1'),
        ({'try': '1'}, 'try is a whole number from 1'),
        ({'try': 2}, 'try is at most 1, the try this drawing is at'),
        ({'faults': None}, 'faults is a list of at most 20'),
        ({'faults': []}, 'faults holds at least one fault: without one there is nothing to mend'),
        ({'faults': [' ', '']}, 'faults holds at least one fault: without one there is nothing to mend'),
        ({'faults': 'cut off'}, 'faults is a list of at most 20'),
        ({'faults': ['cut off'] * 21}, 'faults is a list of at most 20'),
        ({'faults': [7]}, 'a fault is a text of at most 300 characters'),
        ({'faults': ['a' * 301]}, 'a fault is a text of at most 300 characters'),
        ({'picture': 7}, 'picture is a PNG as base64, or null'),
        ({'picture': 'not base64!'}, 'picture is a PNG as base64, or null'),
        ({'picture': base64.b64encode(b'GIF89a a picture').decode()}, 'picture is a PNG as base64, or null'),
        ({'picture': base64.b64encode(PNG + b'a' * 1_000_000).decode()}, 'picture is at most 1 MB'),
    ],
)
def test_what_a_drawing_cannot_be_made_again_from_is_refused_and_the_model_is_not_asked(
    marcel: AppDriver, body: dict[str, object], why: str
) -> None:
    drawing = made(marcel)
    artist = Artist(marcel)

    answer = again(marcel, drawing['id'], **body)

    assert (answer.status_code, answer.json()) == (422, {'detail': why})
    assert artist.asked == 0
    assert as_it_stands(marcel, drawing['id']).json() == drawing


def test_twenty_faults_of_300_characters_and_a_picture_of_one_megabyte_are_taken(marcel: AppDriver) -> None:
    drawing = made(marcel)
    largest = base64.b64encode(PNG + b'a' * (1_000_000 - len(PNG))).decode()

    assert again(marcel, drawing['id'], faults=['a' * 300] * 20, picture=largest).status_code == 201


def test_a_drawing_is_made_three_times_at_most(marcel: AppDriver) -> None:
    drawing = made(marcel)
    assert again(marcel, drawing['id'], **{'try': 1}).json()['try'] == 2
    third = again(marcel, drawing['id'], **{'try': 2})
    assert (third.status_code, third.json()['try']) == (201, 3)
    artist = Artist(marcel)

    refused = again(marcel, drawing['id'], **{'try': 3})

    assert (refused.status_code, refused.json()) == (409, {'detail': 'this drawing was made three times'})
    assert artist.asked == 0
    assert as_it_stands(marcel, drawing['id']).json() == third.json()


# MARK: The drawing as it stands


def test_a_drawing_is_given_as_it_stands_to_its_member_only(marcel: AppDriver) -> None:
    drawing = made(marcel)

    assert as_it_stands(marcel, drawing['id']).json() == drawing
    for answer in (
        as_it_stands(marcel, drawing['id'], BEN),
        as_it_stands(marcel, 'nothing'),
        again(marcel, drawing['id'], BEN),
        again(marcel, 'nothing'),
    ):
        assert (answer.status_code, answer.json()) == (404, {'detail': 'no such drawing'})


def test_a_drawing_is_kept_for_a_day(marcel: AppDriver) -> None:
    drawing = made(marcel)
    artist = Artist(marcel)

    marcel.clock.passes(hours=23, minutes=59)
    assert as_it_stands(marcel, drawing['id']).status_code == 200
    marcel.clock.passes(minutes=1)

    assert as_it_stands(marcel, drawing['id']).status_code == 404
    assert again(marcel, drawing['id']).status_code == 404
    assert artist.asked == 0
    # Its request is free again: the same one draws anew.
    assert made(marcel)['id'] != drawing['id']


def test_a_drawing_is_still_there_after_a_restart_in_a_file_only_marcel_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_driver, 'members_folder', lambda: tmp_path)
    with start_marcel() as marcel:
        drawing = made(marcel)

        with start_marcel() as restarted:
            assert as_it_stands(restarted, drawing['id']).json() == drawing

    kept = tmp_path / 'ann' / 'avatar-drawings.json'
    assert kept.stat().st_mode & 0o777 == 0o600


def test_the_newest_twelve_drawings_of_a_member_are_kept(marcel: AppDriver) -> None:
    kept = Drawings(marcel.conversations.members_dir, marcel.clock)
    for number in range(13):
        kept.keep('ann', Drawing(f'd{number}', MOUSE, 1, FROG, marcel.clock(), f'r{number}', 'print'))
    kept.keep('ben', Drawing('d0', MOUSE, 1, FROG, marcel.clock(), 'r0', 'print'))

    assert kept.find('ann', 'd0') is None
    assert [kept.find('ann', f'd{number}') is not None for number in (1, 12)] == [True, True]
    assert kept.find('ben', 'd0') is not None


# MARK: An answer that is no recipe


@pytest.mark.parametrize(
    ('first', 'why'),
    [
        ('Here is your mouse!', 'the answer is not JSON'),
        ('[1, 2]', 'the answer is not JSON'),
        ('"a mouse"', 'the answer is not JSON'),
        ('{"version": 1', 'the answer is not JSON'),
        (f'[{json.dumps(FROG)}]', 'the answer is no object'),
        (json.dumps({**FROG, 'parts': 'p' * LARGEST_RECIPE}), 'the recipe of an avatar is at most 20 kB'),
    ],
)
def test_an_answer_that_is_no_recipe_is_asked_once_more_in_the_same_try(
    marcel: AppDriver, first: str, why: str
) -> None:
    artist = Artist(marcel, first, json.dumps(FROG))

    drawing = made(marcel)

    assert drawing['try'] == 1
    assert drawing['recipe'] == {**FROG, 'name': f'own-{drawing["id"]}'}
    assert artist.asked == 2
    # Told what was wrong, as feedback of the app and not as words of the member.
    wrong = f'The app cannot read that: {why}. Answer with the whole recipe as one JSON object, and nothing else.'
    assert wrong in str(artist.sent[1][0][-1])
    assert MOUSE not in str(artist.sent[1][0][-1])
    # With what it was asked and what it answered before.
    assert len(artist.sent[1][0]) == 3


def test_when_still_no_recipe_comes_the_member_gets_a_sentence_and_nothing_is_kept(marcel: AppDriver) -> None:
    artist = Artist(marcel, 'Here is your mouse!', 'Sorry, here it is.')

    english = draw(marcel)
    dutch = draw(marcel, {**ANN, **DUTCH})

    assert (english.status_code, english.json()) == (
        503,
        {'detail': 'The drawing could not be made. Try again in a moment.'},
    )
    assert dutch.json() == {'detail': 'De tekening kon niet gemaakt worden. Probeer het zo meteen opnieuw.'}
    # Nothing was kept, so the same request started anew, and does so again.
    assert artist.asked == 4
    Artist(marcel)
    assert draw(marcel).status_code == 201


def test_a_next_try_that_gives_no_recipe_leaves_the_drawing_as_it_was_and_is_no_try(marcel: AppDriver) -> None:
    drawing = made(marcel)
    Artist(marcel, 'No.')

    assert again(marcel, drawing['id']).status_code == 503

    assert as_it_stands(marcel, drawing['id']).json() == drawing
    Artist(marcel)
    assert again(marcel, drawing['id']).json()['try'] == 2


def test_a_model_that_fails_or_has_no_key_gives_a_sentence(marcel: AppDriver) -> None:
    Artist(marcel, RuntimeError('the provider is down'))
    failed = draw(marcel)
    Artist(marcel, KeyMissingError(sentence('ANTHROPIC_API_KEY', '')))
    no_key = draw(marcel, {**ANN, **DUTCH})

    assert (failed.status_code, failed.json()) == (
        503,
        {'detail': 'The drawing could not be made. Try again in a moment.'},
    )
    assert no_key.status_code == 503
    assert no_key.json()['detail'].startswith('Marcel heeft nog geen sleutel voor zijn AI')


def test_a_try_that_takes_longer_than_a_try_may_is_ended_with_a_sentence() -> None:
    with start_marcel(Settings(max_seconds_per_drawing=0.2)) as marcel:
        artist = Artist(marcel, held=True)

        answer = draw(marcel)

        assert (answer.status_code, answer.json()) == (
            503,
            {'detail': 'The drawing could not be made. Try again in a moment.'},
        )
        assert marcel.drawings.under_way == {}
        artist.go_on.set()


@pytest.mark.parametrize(
    'answer',
    [
        f'Here you go:\n```json\r\n{json.dumps(FROG)}\r\n```\nEnjoy!',
        f'\ufeff{json.dumps(FROG, indent=2)}\n',
        f'```\n{json.dumps(FROG)}\n```',
    ],
)
def test_words_or_a_fence_around_the_recipe_are_left_out_and_not_paid_for_twice(marcel: AppDriver, answer: str) -> None:
    artist = Artist(marcel, answer)

    drawing = made(marcel)

    assert drawing['recipe'] == {**FROG, 'name': f'own-{drawing["id"]}'}
    assert artist.asked == 1


async def passes(seconds: float) -> None:
    """This much time passes at once on the clock of the loop that runs this, and what was due by then happens.

    A test that says how long something took sets the clock itself: a real wait takes as long as a busy computer
    likes."""
    move_the_loops_clock(seconds)
    # Twice: in the first turn of the loop what is due is put in line behind this, in the second it has happened.
    await asyncio.sleep(0)
    await asyncio.sleep(0)


def test_one_try_has_a_time_limit_of_its_own_for_both_questions_together() -> None:
    assert Settings().max_seconds_per_drawing == 180
    assert Settings().max_seconds_per_drawing < Settings().max_seconds_per_turn
    with start_marcel(Settings(max_seconds_per_drawing=50)) as marcel:
        artist = Artist(marcel, 'No recipe.', json.dumps(FROG))

        async def slowly(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            artist.sent.append((list(messages), info))
            await passes(30)
            return ModelResponse(parts=[TextPart('No recipe.' if artist.asked == 1 else json.dumps(FROG))])

        marcel.drawings.agent.model = FunctionModel(slowly, model_name='slow-artist')

        answer = draw(marcel)

        # Each question alone was within the limit; together they were not.
        assert (answer.status_code, artist.asked) == (503, 2)


def test_one_try_has_a_money_limit_of_its_own_for_both_questions_together() -> None:
    assert Settings().max_usd_per_drawing == Decimal('0.50')
    with pytest.raises(NoSpendingAllowedError, match='MARCEL_MAX_USD_PER_DRAWING'):
        Settings(max_usd_per_drawing=Decimal(0))
    with start_marcel(Settings(max_usd_per_drawing=Decimal('0.000001'))) as marcel:
        artist = Artist(marcel, 'No recipe.', json.dumps(FROG), name=PRICED_MODEL, usage=PRICED)

        answer = draw(marcel)

        # The first question cost more than a try may: the second is not asked.
        assert (answer.status_code, answer.json()) == (
            503,
            {'detail': 'The drawing could not be made. Try again in a moment.'},
        )
        assert artist.asked == 1
    with start_marcel() as marcel:
        artist = Artist(marcel, 'No recipe.', json.dumps(FROG), name=PRICED_MODEL, usage=PRICED)

        assert draw(marcel).status_code == 201
        assert artist.asked == 2


# MARK: What a drawing costs


def spent(marcel: AppDriver, member: str) -> Decimal:
    """What the member spent today, where their assistant's spending is counted too."""
    [limits] = [one for one in marcel.agent.root_capability.capabilities if isinstance(one, SpendLimits)]
    kept: dict[str, tuple[Any, object]] = vars(limits.store)['_entries']
    return sum((one.usd for key, (one, _) in kept.items() if key.startswith(f'daily|day|{member}|')), Decimal(0))


def test_a_drawing_counts_in_the_daily_limit_of_its_member_and_of_nobody_else(marcel: AppDriver) -> None:
    Artist(marcel, name=PRICED_MODEL, usage=PRICED)

    made(marcel, BEN)

    assert spent(marcel, 'ben') > 0
    assert spent(marcel, 'ann') == 0


def test_what_a_failed_drawing_cost_counts_in_the_daily_limit_though_the_try_does_not(marcel: AppDriver) -> None:
    drawing = made(marcel, BEN)
    Artist(marcel, 'No recipe.', 'Still none.', name=PRICED_MODEL, usage=PRICED)

    assert again(marcel, drawing['id'], BEN).status_code == 503
    after_one = spent(marcel, 'ben')
    assert draw(marcel, BEN, request='r2').status_code == 503

    assert after_one > 0
    assert spent(marcel, 'ben') == 2 * after_one
    assert as_it_stands(marcel, drawing['id'], BEN).json()['try'] == 1


def test_at_the_daily_limit_nothing_is_drawn_and_the_member_reads_why(marcel: AppDriver) -> None:
    Artist(marcel, name=PRICED_MODEL, usage=PRICED)
    drawing = made(marcel, BEN)
    marcel.family.change('ben', daily_budget_usd=Decimal('0.000001'))
    artist = Artist(marcel, name=PRICED_MODEL, usage=PRICED)

    new = draw(marcel, {**BEN, **DUTCH}, request='r2')
    next_try = again(marcel, drawing['id'], BEN)

    assert (new.status_code, new.json()) == (
        429,
        {'detail': 'Je hebt de uitgavenlimiet van vandaag bereikt. Een ouder kan ze verhogen.'},
    )
    assert (next_try.status_code, next_try.json()) == (
        429,
        {'detail': "You have reached today's spending limit. A parent can raise it."},
    )
    assert artist.asked == 0
    assert as_it_stands(marcel, drawing['id'], BEN).json() == drawing


# MARK: Safe to send twice


def test_the_same_request_again_gets_the_same_drawing_and_the_model_is_not_asked_again(marcel: AppDriver) -> None:
    artist = Artist(marcel)
    drawing = made(marcel)

    repeated = draw(marcel)

    assert (repeated.status_code, repeated.json()) == (200, drawing)
    assert artist.asked == 1


def test_two_equal_requests_at_one_moment_make_one_model_request(
    marcel: AppDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    artist = Artist(marcel, held=True)
    asked = asked_for(marcel, monkeypatch)
    with ThreadPoolExecutor() as both:
        first, second = both.submit(draw, marcel), both.submit(draw, marcel)
        # Both are in: the second waits for the first one's drawing.
        until(lambda: artist.asked and len(asked) == 2)
        artist.go_on.set()

        answers = [first.result(), second.result()]

    assert [answer.status_code for answer in answers] == [201, 201]
    assert answers[0].json() == answers[1].json()
    assert artist.asked == 1
    assert marcel.drawings.under_way == {}


def test_the_same_request_for_other_words_or_another_avatar_is_refused(marcel: AppDriver) -> None:
    artist = Artist(marcel)
    made(marcel)

    for other in ({'words': 'a knight'}, {'from': {**FROG, 'name': 'own-4f2a'}}):
        answer = draw(marcel, **other)
        assert (answer.status_code, answer.json()) == (409, {'detail': 'this request was used for another drawing'})
    assert artist.asked == 1


def test_the_same_request_for_other_words_is_refused_while_the_first_is_being_made(marcel: AppDriver) -> None:
    artist = Artist(marcel, held=True)
    with ThreadPoolExecutor() as background:
        first = background.submit(draw, marcel)
        until(lambda: artist.asked)

        other = draw(marcel, words='a knight')

        artist.go_on.set()
        assert first.result().status_code == 201
    assert other.status_code == 409
    assert artist.asked == 1


def left_halfway(marcel: AppDriver, artist: Artist) -> None:
    """Ann's app asks for a drawing and is gone before the answer: its connection closes."""
    portal = marcel.client.portal
    assert portal is not None
    member = marcel.family.authenticate('ann-app-token')
    assert member is not None
    asking = portal.start_task_soon(marcel.drawings.new, member, 'r1', MOUSE, None)
    until(lambda: artist.asked)
    asking.cancel()
    until(asking.done)


def test_a_connection_that_closes_halfway_does_not_stop_the_drawing_and_the_same_request_waits_for_it(
    marcel: AppDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    artist = Artist(marcel, held=True)
    left_halfway(marcel, artist)
    asked = asked_for(marcel, monkeypatch)
    with ThreadPoolExecutor() as background:
        repeated = background.submit(draw, marcel)
        until(lambda: asked)
        artist.go_on.set()

        answer = repeated.result()

    assert answer.status_code == 201
    assert artist.asked == 1
    assert as_it_stands(marcel, answer.json()['id']).json() == answer.json()


def test_a_drawing_whose_app_was_gone_is_finished_and_kept_for_the_same_request(marcel: AppDriver) -> None:
    artist = Artist(marcel, held=True)
    left_halfway(marcel, artist)

    artist.go_on.set()
    until(lambda: not marcel.drawings.under_way)
    answer = draw(marcel)

    assert answer.status_code == 200
    assert artist.asked == 1


def test_a_failure_nobody_waits_for_any_more_leaves_nothing_behind(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    artist = Artist(marcel, RuntimeError('the provider is down'), held=True)
    left_halfway(marcel, artist)

    artist.go_on.set()
    until(lambda: not marcel.drawings.under_way)

    assert [record for record in caplog.records if record.levelname == 'ERROR'] == []
    Artist(marcel)
    assert draw(marcel).status_code == 201


def test_a_next_try_repeated_after_its_answer_was_lost_gets_the_drawing_as_it_stands(marcel: AppDriver) -> None:
    drawing = made(marcel)
    second = again(marcel, drawing['id'], **{'try': 1})
    artist = Artist(marcel)

    repeated = again(marcel, drawing['id'], **{'try': 1})

    # Not the faults of the first try once more, and no third try burnt.
    assert (repeated.status_code, repeated.json()) == (200, second.json())
    assert repeated.json()['try'] == 2
    assert artist.asked == 0


def test_a_next_try_repeated_while_it_is_being_made_waits_for_it(
    marcel: AppDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawing = made(marcel)
    artist = Artist(marcel, held=True)
    asked = asked_for(marcel, monkeypatch)
    with ThreadPoolExecutor() as both:
        first = both.submit(again, marcel, drawing['id'])
        second = both.submit(again, marcel, drawing['id'])
        until(lambda: artist.asked and len(asked) == 2)
        artist.go_on.set()

        answers = [first.result(), second.result()]

    assert [(answer.status_code, answer.json()['try']) for answer in answers] == [(201, 2), (201, 2)]
    assert artist.asked == 1


def test_the_same_request_of_two_members_gives_two_drawings(marcel: AppDriver) -> None:
    artist = Artist(marcel)

    anns, bens = made(marcel), made(marcel, BEN)

    assert anns['id'] != bens['id']
    assert artist.asked == 2
    assert as_it_stands(marcel, anns['id'], BEN).status_code == 404


def test_a_member_has_three_drawings_being_made_at_most(marcel: AppDriver) -> None:
    artist = Artist(marcel, held=True)
    with ThreadPoolExecutor() as background:
        three = [background.submit(draw, marcel, request=f'r{number}') for number in range(3)]
        until(lambda: artist.asked == 3)

        fourth = draw(marcel, {**ANN, **DUTCH}, request='r3')
        bens = background.submit(draw, marcel, BEN)
        until(lambda: artist.asked == 4)

        artist.go_on.set()
        assert [answer.result().status_code for answer in [*three, bens]] == [201] * 4
    assert (fourth.status_code, fourth.json()) == (
        429,
        {'detail': 'Er worden al drie tekeningen gemaakt. Wacht tot er een klaar is.'},
    )
    # Once one is there, the next may start.
    assert draw(marcel, request='r3').status_code == 201


@pytest.mark.parametrize('ended', ['killed', 'stopped'])
def test_a_server_that_restarts_halfway_keeps_nothing_and_the_same_request_starts_anew(
    ended: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_driver, 'members_folder', lambda: tmp_path)
    with ExitStack() as before:
        marcel = before.enter_context(start_marcel())
        drawing = made(marcel)
        artist = Artist(marcel, held=True)
        background = before.enter_context(ThreadPoolExecutor())
        before.callback(artist.go_on.set)
        background.submit(draw, marcel, request='r2')
        background.submit(again, marcel, drawing['id'])
        until(lambda: artist.asked == 2)
        if ended == 'stopped':
            # The server goes down with both under way: neither is finished.
            marcel.drawings.under_way['ann', 'new r2'].task.cancel()
            marcel.drawings.under_way['ann', f'again {drawing["id"]}'].task.cancel()
            until(lambda: not marcel.drawings.under_way)

        with start_marcel() as restarted:
            # Only the try that was under way is lost: the drawing is at its last try.
            assert as_it_stands(restarted, drawing['id']).json() == drawing
            anew = Artist(restarted)

            assert draw(restarted, request='r2').status_code == 201
            assert again(restarted, drawing['id']).json()['try'] == 2
            assert anew.asked == 2


class _TwoModels:
    """A member's drawing is made by one model, and by another when that one cannot answer."""

    def __init__(self, first: Model, second: Model) -> None:
        self._answers = Answers(first, (when_it_cannot_answer(second),), second=second)

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        return self._answers

    def takes(self, member_id: str, exact: str) -> bool:
        return True


@pytest.mark.parametrize(
    ('first_reads', 'second_reads', 'goes_along'),
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
def test_the_picture_goes_along_only_when_the_model_that_answers_next_reads_pictures_too(
    marcel: AppDriver, first_reads: bool, second_reads: bool, goes_along: bool
) -> None:
    drawing = made(marcel)
    handed: list[list[Any]] = []

    def artist(name: str, reads: bool, fails: bool) -> Model:
        def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            last = messages[-1]
            assert isinstance(last, ModelRequest)
            [prompt] = [part for part in last.parts if isinstance(part, UserPromptPart)]
            handed.append([name, *prompt.content])
            if fails:
                raise ModelHTTPError(529, name)
            return ModelResponse(parts=[TextPart(json.dumps(FROG))])

        profile = None if reads else ModelProfile(supports_image_input=False)
        return FunctionModel(answer, model_name=name, profile=profile)

    # The first cannot answer now, so the second does: with what the first was handed.
    marcel.models.now = _TwoModels(artist('first', first_reads, True), artist('second', second_reads, False))

    assert again(marcel, drawing['id'], picture=base64.b64encode(PNG).decode()).status_code == 201

    assert [told[0] for told in handed] == ['first', 'second']
    for told in handed:
        assert any(isinstance(part, BinaryContent) for part in told) is goes_along


def test_a_drawing_is_made_with_the_model_of_the_member_who_asked_for_it(marcel: AppDriver) -> None:
    asked = WhoIsAskedFor(marcel.models.now)
    marcel.models.now = asked

    drawing = made(marcel, BEN)
    assert again(marcel, drawing['id'], BEN, picture=base64.b64encode(PNG).decode()).status_code == 201

    # Asked for Ben, whose drawing it is: for nobody, or for somebody else, it would be drawn on another account.
    # Once for each try, and once to see whether the model of his account reads the picture.
    assert asked.asked == [('ben', 'drawing', None)] * 3
