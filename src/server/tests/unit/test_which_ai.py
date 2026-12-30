"""Which AI answers each member, seen from their app: the family's accounts, the levels, what was chosen."""

import asyncio
import json
import logging
import tempfile
import threading
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic_ai import models
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import Model
from pydantic_ai.models.function import FunctionModel

from marcel_server.ai_accounts import Account, Level, parted
from marcel_server.ai_file import FILE, FamilyAI, usual
from marcel_server.costs import answers_in
from marcel_server.export import export
from marcel_server.main import show_marcels_log
from marcel_server.which_model import Models, with_keys
from tests.support.app_driver import AppDriver, events_in, start_marcel, turn_body
from tests.support.contract import example
from tests.unit.test_job_runs import BINS, FOOTBALL, NOW
from tests.unit.test_own_settings import change as change_mine
from tests.unit.test_own_settings import mistakes as own_mistakes
from tests.unit.test_own_settings import typed as type_mine
from tests.unit.test_project_settings import change as change_project
from tests.unit.test_project_settings import mistakes as project_mistakes
from tests.unit.test_project_settings import typed as type_project
from tests.unit.test_projects import new_project, say

HOME = usual('home', 'anthropic')
WORK = Account('work', 'openai', quick='gpt-5-mini', normal='gpt-5', deep='gpt-5-pro')
"""A second account, at another provider. Its models have a price."""
GIFT = Account('gift', 'openai', quick='gpt-5-mini', normal='gpt-5', deep='gpt-5-pro', free=True)
"""The same models on an account that costs nothing."""

EVERY_LEVEL: tuple[Level, ...] = ('quick', 'normal', 'deep')
WHO = {member: {'Authorization': f'Bearer {member}-app-token'} for member in ('ann', 'ben')}

TINY = Decimal('0.000001')
"""A daily limit that one answer of a priced model goes over."""


def scripted(marcel: AppDriver) -> Callable[[Account, str], Model]:
    """Makes the scripted stand-in under the name of the model that was asked for."""

    def make(account: Account, model: str) -> Model:
        return FunctionModel(marcel.model.answer, stream_function=marcel.model.reply, model_name=parted(model)[1])

    return make


def the_family_has(marcel: AppDriver, *accounts: Account, **people: tuple[str, tuple[Level, ...]]) -> FamilyAI:
    """The family's accounts, and from now on they say which model answers. None: only the one of the settings."""
    ai = FamilyAI(Path(tempfile.mkdtemp()) / FILE, HOME)
    if accounts:
        ai.keep(accounts, people)
    marcel.models.now = Models(ai, scripted(marcel), marcel.own.model)
    return ai


def answered_by(marcel: AppDriver, member: str, conversation: str | None = None) -> list[str | None]:
    """The model behind each answer kept in a conversation of the member."""
    kept = asyncio.run(marcel.conversations.of(member).load(conversation or member, scope=member))
    assert kept is not None
    return [message.model_name for message in kept.messages if isinstance(message, ModelResponse)]


def how_it_ended(marcel: AppDriver, member: str, text: str) -> str:
    """`answered`, or the code of the error the member's app got."""
    events = events_in(marcel.post_turn(text, token=f'{member}-app-token').text)
    return next((str(event['code']) for event in events if event['type'] == 'RUN_ERROR'), 'answered')


def models_asked(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str]]:
    """The model behind each answer since the start of the test and the kind of run it was, from the server's log."""
    lines = [text.split() for record in caplog.records if (text := record.getMessage()).startswith('model answered: ')]
    return [(line[2].removeprefix('model='), line[-1].removeprefix('run=')) for line in lines]


@pytest.fixture
def marcel(caplog: pytest.LogCaptureFixture) -> Iterator[AppDriver]:
    with caplog.at_level(logging.INFO, logger='marcel_server.agent'), start_marcel() as driver:
        yield driver


def test_each_member_is_answered_by_their_own_account_whatever_the_work(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    the_family_has(marcel, HOME, WORK, ben=('work', EVERY_LEVEL))
    for member in ('ann', 'ben'):
        marcel.say(member, 'Hello')
        marcel.say_on_the_side(member, marcel.start_side_chat(member), 'On the side')
        garden = new_project(marcel, who=WHO[member])
        say(marcel, garden, 'In the garden', WHO[member])
        marcel.jobs.add(member, BINS, NOW, 'once')
    marcel.run_due_jobs()

    asked = models_asked(caplog)
    assert asked[:6] == [*[('claude-sonnet-5-6', 'message')] * 3, *[('gpt-5', 'message')] * 3]
    # The two jobs run side by side.
    assert sorted(asked[6:]) == [('claude-sonnet-5-6', 'job'), ('gpt-5', 'job')]


def test_what_a_member_chose_for_marcel_holds_in_the_conversation_and_in_a_side_chat(marcel: AppDriver) -> None:
    the_family_has(marcel)
    marcel.own.change('ann', 1, {'marcel.model': 'deep'})

    marcel.say('ann', 'Hello')
    side = marcel.start_side_chat('ann')
    marcel.say_on_the_side('ann', side, 'On the side')

    assert answered_by(marcel, 'ann') == ['claude-opus-5-6']
    assert answered_by(marcel, 'ann', side) == ['claude-opus-5-6']
    # Ben chose nothing.
    marcel.say('ben', 'Hello')
    assert answered_by(marcel, 'ben') == ['claude-sonnet-5-6']


@pytest.mark.parametrize(('chosen', 'job_runs_on'), [('deep', 'claude-sonnet-5-6'), ('quick', 'claude-haiku-5-5')])
def test_a_job_is_never_above_what_was_chosen_for_marcel_and_never_above_normal(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture, chosen: str, job_runs_on: str
) -> None:
    the_family_has(marcel)
    marcel.own.change('ann', 1, {'marcel.model': chosen})
    marcel.jobs.add('ann', BINS, NOW, 'once')

    marcel.run_due_jobs()

    assert models_asked(caplog) == [(job_runs_on, 'job')]


def test_an_exact_model_chosen_for_marcel_changes_nothing_for_a_job(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    the_family_has(marcel)
    marcel.own.change('ann', 1, {'marcel.model': 'anthropic:claude-opus-4-8'})
    marcel.jobs.add('ann', BINS, NOW, 'once')

    marcel.say('ann', 'Hello')
    marcel.run_due_jobs()

    assert models_asked(caplog) == [('claude-opus-4-8', 'message'), ('claude-sonnet-5-6', 'job')]


def test_a_projects_talk_uses_what_its_sidekick_is_set_to_and_not_what_was_chosen_for_marcel(
    marcel: AppDriver,
) -> None:
    the_family_has(marcel)
    marcel.own.change('ann', 1, {'marcel.model': 'deep'})
    quick = new_project(marcel, sidekick={**example('project_new')['sidekick'], 'model': 'quick'})
    as_it_comes = new_project(marcel, name='Shed')

    say(marcel, quick, 'In the garden')
    say(marcel, as_it_comes, 'In the shed')

    assert answered_by(marcel, 'ann', quick) == ['claude-haiku-5-5']
    assert answered_by(marcel, 'ann', as_it_comes) == ['claude-sonnet-5-6']


def test_a_member_who_may_use_quick_only_gets_quick_also_with_an_exact_model_saved_before(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    ai = the_family_has(marcel)
    marcel.own.change('ben', 1, {'marcel.model': 'anthropic:claude-opus-5-6'})
    deep_sidekick = {**example('project_new')['sidekick'], 'model': 'deep'}
    garden = new_project(marcel, who=WHO['ben'], sidekick=deep_sidekick)
    marcel.say('ben', 'While I may use every level')
    assert models_asked(caplog) == [('claude-opus-5-6', 'message')]
    caplog.clear()

    ai.keep([HOME], {'ben': ('home', ('quick',))})
    marcel.say('ben', 'Hello')
    marcel.say_on_the_side('ben', marcel.start_side_chat('ben'), 'On the side')
    say(marcel, garden, 'In the garden', WHO['ben'])
    marcel.jobs.add('ben', FOOTBALL, NOW, 'once')
    marcel.run_due_jobs()

    assert models_asked(caplog) == [*[('claude-haiku-5-5', 'message')] * 3, ('claude-haiku-5-5', 'job')]
    # What he chose is still his: with every level back, it holds again.
    assert marcel.own.model('ben') == 'anthropic:claude-opus-5-6'


def test_a_level_a_member_may_not_use_becomes_the_nearest_below_and_only_then_the_nearest_above(
    marcel: AppDriver,
) -> None:
    the_family_has(marcel, HOME, ann=('home', ('quick', 'deep')), ben=('home', ('deep',)))

    marcel.say('ann', 'Hello')
    marcel.say('ben', 'Hello')

    assert answered_by(marcel, 'ann') == ['claude-haiku-5-5']
    assert answered_by(marcel, 'ben') == ['claude-opus-5-6']


# Moving to another account, and to another provider


def test_a_conversation_goes_on_when_its_member_moves_to_an_account_at_another_provider_and_back(
    marcel: AppDriver,
) -> None:
    ai = the_family_has(marcel, HOME, WORK)

    first = marcel.say('ann', 'One')
    ai.keep([HOME, WORK], {'ann': ('work', EVERY_LEVEL)})
    second = marcel.say('ann', 'Two')
    ai.keep([HOME, WORK], {})
    third = marcel.say('ann', 'Three')

    assert (first, second, third) == ('Heard 1. Last: One', 'Heard 2. Last: Two', 'Heard 3. Last: Three')
    assert answered_by(marcel, 'ann') == ['claude-sonnet-5-6', 'gpt-5', 'claude-sonnet-5-6']


def test_a_turn_that_runs_while_the_accounts_change_ends_on_the_model_it_began_with(marcel: AppDriver) -> None:
    ai = the_family_has(marcel, HOME, WORK)

    marcel.say_and_lose_the_connection('ann', 'One', marcel_finishes=False)
    ai.keep([WORK], {})
    marcel.let_marcel_finish()
    marcel.wait_for_the_reply('ann')
    marcel.say('ann', 'Two')

    assert answered_by(marcel, 'ann') == ['claude-sonnet-5-6', 'gpt-5']


# A file of accounts that cannot be read


@pytest.mark.parametrize(
    'text', ['', '{"saves": 1, "accou', '{"saves": 1, "accounts": {"home": {"key": 1}}, "people": {}}']
)
def test_with_a_file_of_accounts_that_cannot_be_read_nobody_is_answered_and_the_log_says_it_in_one_line(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture, text: str
) -> None:
    ai = the_family_has(marcel, HOME, WORK, ben=('work', EVERY_LEVEL))
    marcel.say('ben', 'Hello')
    caplog.clear()
    ai.path.write_text(text)

    with caplog.at_level(logging.ERROR, logger='marcel_server.api'):
        refused = marcel.post_turn('And now?', token='ben-app-token')

    assert refused.status_code == 503
    assert refused.json() == {
        'detail': "Marcel cannot answer now: the family's AI accounts cannot be read on the server."
    }
    (line,) = [record for record in caplog.records if record.name == 'marcel_server.api']
    assert line.getMessage().startswith('ai.json')
    assert line.getMessage().endswith('. No message is answered until it can be read.')
    assert line.exc_info is None
    # Nobody answered, on no account.
    assert answered_by(marcel, 'ben') == ['gpt-5']
    # In the language of who asks.
    dutch = marcel.client.post('/agent', json=turn_body('En nu?'), headers=WHO['ben'] | {'Accept-Language': 'nl'})
    assert (dutch.status_code, dutch.json()) == (
        503,
        {
            'detail': 'Marcel kan nu niet antwoorden: de AI-accounts van de familie kunnen op de server niet gelezen '
            'worden.'
        },
    )


# A model the price list does not know

NO_PRICE = 'openai:gpt-of-next-year'
"""A model of the account's provider that the price list does not know: the daily limit would count it as nothing."""


def test_an_exact_model_without_a_price_is_refused_at_the_save_on_its_line(marcel: AppDriver) -> None:
    the_family_has(marcel, WORK)
    says = (
        '"marcel.model": the price list does not know "openai:gpt-of-next-year", so your daily limit could not '
        'count it. Choose a model it knows, or a level.'
    )

    assert own_mistakes(change_mine(marcel, {'marcel.model': NO_PRICE})) == [(0, 'marcel.model', says)]
    text = '{\n  "marcel": {\n    "model": "openai:gpt-of-next-year"\n  }\n}\n'
    assert own_mistakes(type_mine(marcel, text)) == [(3, 'marcel.model', says)]
    assert marcel.own.model('ann') == 'auto'
    # One the list knows is taken.
    assert change_mine(marcel, {'marcel.model': 'openai:gpt-5-pro'}).status_code == 200


def test_a_sidekicks_exact_model_without_a_price_is_refused_at_the_save_on_its_line(marcel: AppDriver) -> None:
    the_family_has(marcel, WORK)
    garden = new_project(marcel)
    says = (
        '"sidekick.model": the price list does not know "openai:gpt-of-next-year", so your daily limit could not '
        'count it. Choose a model it knows, or a level.'
    )

    assert project_mistakes(change_project(marcel, garden, {'sidekick.model': NO_PRICE})) == [
        (0, 'sidekick.model', says)
    ]
    sidekick = '{\n    "name": "Fern",\n    "model": "openai:gpt-of-next-year"\n  }'
    text = '{\n  "name": "Terrace",\n  "sidekick": ' + sidekick + '\n}\n'
    assert project_mistakes(type_project(marcel, garden, text)) == [(5, 'sidekick.model', says)]
    assert change_project(marcel, garden, {'sidekick.model': 'openai:gpt-5-pro'}).status_code == 200


def test_on_a_free_account_an_exact_model_without_a_price_is_taken_and_answers(marcel: AppDriver) -> None:
    the_family_has(marcel, GIFT)
    garden = new_project(marcel)

    assert change_mine(marcel, {'marcel.model': NO_PRICE}).status_code == 200
    assert change_project(marcel, garden, {'sidekick.model': NO_PRICE}).status_code == 200
    marcel.say('ann', 'Hello')
    say(marcel, garden, 'In the garden')

    assert answered_by(marcel, 'ann') == ['gpt-of-next-year']
    assert answered_by(marcel, 'ann', garden) == ['gpt-of-next-year']


def test_an_exact_model_without_a_price_saved_before_gets_nobody_past_their_daily_limit(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    ai = the_family_has(marcel, GIFT)
    garden = new_project(marcel, who=WHO['ben'])
    assert change_mine(marcel, {'marcel.model': NO_PRICE}, WHO['ben']).status_code == 200
    sidekick = {'version': 1, 'changes': {'sidekick.model': NO_PRICE}}
    assert marcel.client.patch(f'/settings/projects/{garden}', json=sidekick, headers=WHO['ben']).status_code == 200
    marcel.family.change('ben', daily_budget_usd=TINY)

    # The account stops being free: what was saved while it was counts as `auto`, for every kind of work.
    ai.keep([WORK], {})
    marcel.say('ben', 'Hello')

    assert models_asked(caplog) == [('gpt-5', 'message')]
    # And it is counted: the next message is over his limit, in the conversation and in the project.
    assert how_it_ended(marcel, 'ben', 'Two') == 'daily_limit'
    say(marcel, garden, 'In the garden', WHO['ben'])
    assert models_asked(caplog) == [('gpt-5', 'message')]
    # What he chose is still his.
    assert marcel.own.model('ben') == NO_PRICE


# What counts in a member's daily limit


def test_what_runs_on_a_second_account_counts_in_the_members_daily_limit(marcel: AppDriver) -> None:
    the_family_has(marcel, HOME, WORK, ben=('work', EVERY_LEVEL))
    marcel.family.change('ben', daily_budget_usd=TINY)

    assert how_it_ended(marcel, 'ben', 'One') == 'answered'
    assert how_it_ended(marcel, 'ben', 'Two') == 'daily_limit'
    assert answered_by(marcel, 'ben') == ['gpt-5']


def test_one_limit_holds_over_both_accounts_of_a_member_who_moved(marcel: AppDriver) -> None:
    ai = the_family_has(marcel, HOME, WORK)
    marcel.family.change('ben', daily_budget_usd=TINY)

    assert how_it_ended(marcel, 'ben', 'One') == 'answered'
    ai.keep([HOME, WORK], {'ben': ('work', EVERY_LEVEL)})

    assert how_it_ended(marcel, 'ben', 'Two') == 'daily_limit'


def test_what_a_free_account_answers_counts_in_nobodys_limit(marcel: AppDriver) -> None:
    ai = the_family_has(marcel, HOME, GIFT, ben=('gift', EVERY_LEVEL))
    marcel.family.change('ben', daily_budget_usd=TINY)

    # The same models as the account that is paid for: it is the account that is free, not a missing price.
    assert [how_it_ended(marcel, 'ben', text) for text in ('One', 'Two', 'Three')] == ['answered'] * 3
    assert answered_by(marcel, 'ben') == ['gpt-5'] * 3

    # Nothing of it was counted: on an account that costs something, his first message is still answered.
    ai.keep([HOME, GIFT], {})
    assert how_it_ended(marcel, 'ben', 'Four') == 'answered'
    assert how_it_ended(marcel, 'ben', 'Five') == 'daily_limit'


def test_a_member_at_their_limit_is_answered_again_on_a_free_account(marcel: AppDriver) -> None:
    ai = the_family_has(marcel, HOME, GIFT)
    marcel.family.change('ben', daily_budget_usd=TINY)
    assert how_it_ended(marcel, 'ben', 'One') == 'answered'
    assert how_it_ended(marcel, 'ben', 'Two') == 'daily_limit'

    ai.keep([HOME, GIFT], {'ben': ('gift', EVERY_LEVEL)})

    assert how_it_ended(marcel, 'ben', 'Three') == 'answered'


# The key of an account


class Refuses:
    """A stand-in for Claude's address on this computer that refuses every key, and quotes it back as a provider may."""

    def __init__(self) -> None:
        self.keys: list[str] = []

    @contextmanager
    def listening(self) -> Generator[str]:
        refuses = self

        class Asked(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                key = str(self.headers.get('x-api-key') or self.headers.get('authorization')).removeprefix('Bearer ')
                refuses.keys.append(key)
                self.rfile.read(int(self.headers['content-length']))
                error = {'type': 'authentication_error', 'message': f'invalid x-api-key: {key}'}
                body = json.dumps({'type': 'error', 'error': error}).encode()
                self.send_response(401)
                self.send_header('content-type', 'application/json')
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002  (the name the library gives it)
                """Nothing: the test reads `keys`."""

        server = ThreadingHTTPServer(('127.0.0.1', 0), Asked)
        answering = threading.Thread(target=server.serve_forever, daemon=True)
        answering.start()
        try:
            yield f'http://127.0.0.1:{server.server_address[1]}'
        finally:
            server.shutdown()
            server.server_close()
            answering.join()


A_KEY = 'sk-ant-not-a-real-key-0123456789'


def test_an_accounts_key_goes_to_its_provider_and_nowhere_else_also_when_the_provider_quotes_it_back(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The real road: the account's models made with its key, the model library, and HTTP to a stand-in on this
    computer. Nothing leaves this computer, and the key is made up."""
    refuses = Refuses()
    monkeypatch.setenv('MARCEL_KEY_WORK', A_KEY)
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'the-providers-own-is-not-for-this-account')
    log = logging.getLogger('marcel_server')
    before = list(log.handlers)
    with refuses.listening() as address, start_marcel() as marcel, models.override_allow_model_requests(True):
        monkeypatch.setenv('ANTHROPIC_BASE_URL', address)
        # The server's own log, as it writes it when it runs.
        show_marcels_log()
        try:
            (tmp_path / 'data').mkdir()
            ai = FamilyAI(tmp_path / 'data' / FILE, HOME)
            ai.keep([HOME, usual('work', 'anthropic')], {'ben': ('work', EVERY_LEVEL)})
            marcel.models.now = Models(ai, with_keys('/etc/marcel/secrets.env'), marcel.own.model)

            answer = marcel.post_turn('Hello', token='ben-app-token').text
            shown = marcel.client.get('/conversation', headers=WHO['ben']).text
            took_along = export(
                'ben',
                tmp_path / 'for-ben',
                family=marcel.family,
                data=tmp_path / 'data',
                members=marcel.conversations.members_dir,
                timezone=ZoneInfo('UTC'),
            )
        finally:
            for handler in [handler for handler in log.handlers if handler not in before]:
                log.removeHandler(handler)

    logged = capsys.readouterr().err
    # It was asked with the account's key: the model itself, and the next level down after it. No other key.
    assert set(refuses.keys) == {A_KEY}
    assert [event['code'] for event in events_in(answer) if event['type'] == 'RUN_ERROR'] == ['failed']
    # The provider's own words reached the log, without the key in them.
    assert 'invalid x-api-key: [a key]' in logged
    everything = [answer, shown, logged, ai_text := (tmp_path / 'data' / FILE).read_text()]
    everything += [file.read_text(errors='replace') for file in took_along.rglob('*') if file.is_file()]
    assert ai_text
    for text in everything:
        assert 'not-a-real-key' not in text


def test_the_log_says_which_answers_were_on_a_free_account_and_the_cost_report_reads_it(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    the_family_has(marcel, HOME, GIFT, ben=('gift', EVERY_LEVEL))

    marcel.say('ann', 'Hello')
    marcel.say('ben', 'Hello')

    lines = [text for record in caplog.records if (text := record.getMessage()).startswith('model answered: ')]
    assert [line.rpartition(' run=')[2] for line in lines] == ['message', 'message free=yes']
    read = answers_in(f'2026-12-14T08:00:00Z INFO marcel_server.agent: {line}' for line in lines)
    assert [(answer.member, answer.free) for answer in read] == [('ann', False), ('ben', True)]
