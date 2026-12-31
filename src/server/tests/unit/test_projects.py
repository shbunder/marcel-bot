"""A member's projects, each with a sidekick that reads the folders a Mac lends (docs/contract.md, "Projects").

The Mac here is the stand-in of `tests/support/stand_in_device.py`, and every sidekick a scripted model.
"""

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx2 import Response
from pydantic_ai import DeferredToolRequests
from pydantic_ai.capabilities import ModelFallback
from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai_harness.spend_limits import SpendLimits, Spent

from marcel_server.at_the_limit import ASKED
from marcel_server.config import Settings
from marcel_server.export import export
from marcel_server.family import hash_token
from marcel_server.link import DeviceOffError, NotTheFormError, RefusedError
from marcel_server.outside import is_outside
from marcel_server.project_runs import ProjectRuns
from marcel_server.projects import Project, Projects
from marcel_server.sidekick import LONGEST_RESULT, Reach, build_sidekick
from tests.support.app_driver import (
    SIDEKICK_MODEL,
    AppDriver,
    WhoIsAskedFor,
    events_in,
    reply_text,
    start_marcel,
    turn_body,
)
from tests.support.cached_steps import PRICED_MODEL
from tests.support.computer_zone import computer_on
from tests.support.contract import example, form
from tests.support.stand_in_device import StandInDevice

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
ANNS_PHONE = 'a1' * 32

TINY = Decimal('0.000001')
"""A limit that one priced step goes over."""


def until(holds: Callable[[], object], *, within: float = 20.0) -> None:
    """Wait until this holds: what the server does on its own comes a moment later."""
    end = time.monotonic() + within
    while not holds():
        assert time.monotonic() < end, 'it did not come to hold'
        time.sleep(0.01)


def a_mac(marcel: AppDriver, member: str = 'ann', name: str = 'MacBook') -> tuple[str, str]:
    """One more device of this member, a Mac: its id and its app token."""
    signed_in = marcel.family.sign_in(member, name=name, kind='mac', let_in_by=hash_token(f'{member}-app-token'))
    assert signed_in is not None
    return signed_in[0].phones[-1].device, signed_in[1]


def lent(tmp_path: Path) -> StandInDevice:
    """A Mac that lends one folder, "Garden plans", with a quote in it."""
    (tmp_path / 'quote.txt').write_text('Stones: 40 euros a square metre\nSand: 12 euros\n')
    return StandInDevice(folders={'Garden plans': tmp_path})


def given(mac: str | None = None, **changed: object) -> dict[str, Any]:
    """What an app sends for a new project: the contract's example, lent by this Mac."""
    body = example('project_new')
    body['folders'] = [] if mac is None else [{**body['folders'][0], 'device': mac, 'folder': 'fld_garden_plans'}]
    return {**body, **changed}


def new_project(marcel: AppDriver, mac: str | None = None, who: dict[str, str] = ANN, **changed: object) -> str:
    answer = marcel.client.post('/projects', json=given(mac, **changed), headers=who)
    assert answer.status_code == 201, answer.text
    return answer.json()['id']


def project(marcel: AppDriver, project_id: str, who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = marcel.client.get(f'/projects/{project_id}', headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def post_turn(marcel: AppDriver, project_id: str, text: str, who: dict[str, str] = ANN) -> Response:
    return marcel.client.post(f'/projects/{project_id}/agent', json=turn_body(text), headers=who)


def say(marcel: AppDriver, project_id: str, text: str, who: dict[str, str] = ANN) -> str:
    answer = post_turn(marcel, project_id, text, who)
    assert answer.status_code == 200, answer.text
    return reply_text(answer.text)


def say_and_hang_up(marcel: AppDriver, project_id: str, text: str) -> None:
    """Send a message and hang up at the sidekick's first words. It stays mid-sentence until it is let go."""
    marcel.model.hold()
    arrived = ''
    with marcel.client.stream('POST', f'/projects/{project_id}/agent', json=turn_body(text), headers=ANN) as response:
        assert response.status_code == 200, response.read()
        for piece in response.iter_text():
            arrived += piece
            if 'TEXT_MESSAGE_CONTENT' in arrived:
                break


def conversation(marcel: AppDriver, project_id: str, who: dict[str, str] = ANN, **asked: int) -> dict[str, Any]:
    answer = marcel.client.get(f'/projects/{project_id}/conversation', params=asked, headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def notes(marcel: AppDriver, project_id: str) -> list[dict[str, Any]]:
    """The lines of work done on its own in a project's conversation."""
    return [
        message['content']
        for message in conversation(marcel, project_id)['messages']
        if message.get('activityType') == 'job_note'
    ]


def runs(marcel: AppDriver) -> ProjectRuns:
    return marcel.server.state.project_runs


def projects(marcel: AppDriver) -> Projects:
    return marcel.sidekicks.projects


def look(marcel: AppDriver) -> None:
    """What the server does every minute: do what waits for a device that is on, and drop what waited too long."""
    portal = marcel.client.portal
    assert portal is not None
    portal.call(runs(marcel).look)


def can_be_asked(marcel: AppDriver, mac: str) -> None:
    """Wait until this Mac's tools were read. A project shows it as on a moment before that, and a look in between
    passes its work by."""
    until(lambda: runs(marcel).ready(mac))


def waits(marcel: AppDriver, project_id: str, mac: str, what: str = 'Read the price of the stones') -> None:
    assert projects(marcel).wait('ann', project_id, mac, what)


def _returned_this_turn(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    returned: list[ToolReturnPart] = []
    for message in reversed(messages):
        if isinstance(message, ModelRequest):
            returned = [part for part in message.parts if isinstance(part, ToolReturnPart)] + returned
            if any(type(part) is UserPromptPart for part in message.parts):
                break
    return returned


def sidekick_does(marcel: AppDriver, *steps: tuple[str, Mapping[str, object]]) -> list[list[ModelMessage]]:
    """From now on the sidekick calls these tools, one after the other, and then says what each gave. Gives what
    the model was sent, request by request."""
    sent: list[list[ModelMessage]] = []

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        sent.append(list(messages))
        returned = _returned_this_turn(messages)
        if len(returned) < len(steps):
            name, arguments = steps[len(returned)]
            yield {0: DeltaToolCall(name=name, json_args=json.dumps(arguments))}
        else:
            yield 'Got: ' + ' | '.join(str(part.content) for part in returned)

    marcel.sidekicks.agent.model = FunctionModel(stream_function=stream, model_name='sidekick-with-tools')
    return sent


READ_THE_QUOTE = ('read_file', {'folder': 'Garden plans', 'path': 'quote.txt'})


@pytest.fixture
def quick(marcel: AppDriver) -> AppDriver:
    """A Marcel that tells the devices at once of work done on its own, and whose stream looks often."""
    runs(marcel).seen_within = 0.05
    marcel.server.state.live._tick = 0.01  # pyright: ignore[reportPrivateUsage]
    return marcel


@contextmanager
def stream_of(marcel: AppDriver, token: str) -> Generator[list[dict[str, Any]]]:
    """What a device hears on its one open stream, as it comes in."""
    live = marcel.server.state.live
    member = marcel.family.authenticate(token)
    assert member is not None
    events: list[dict[str, Any]] = []

    async def hear() -> None:
        async for piece in live.stream(member, token):
            # What one look found comes as one piece: events with an empty line after each.
            for text in piece.split('\n\n'):
                if text.startswith('event: '):
                    name, data = text.split('\n')
                    events.append({'event': name.removeprefix('event: '), **json.loads(data.removeprefix('data: '))})

    portal = marcel.client.portal
    assert portal is not None
    hearing = portal.start_task_soon(hear)
    try:
        yield events
    finally:
        hearing.cancel()


def of_projects(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [event for event in events if event['event'] == 'project_changed']


# MARK: A project is made, read, changed and deleted


def test_a_new_project_is_answered_in_the_contracts_form(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)

    answer = marcel.client.post('/projects', json=given(mac), headers=ANN)

    assert answer.status_code == 201
    made = answer.json()
    assert made['id'].startswith('prj_')
    assert len(made['id']) == len('prj_') + 8
    assert {**made, 'id': 'prj_garden'} == {
        **example('project'),
        'folders': [{'device': mac, 'folder': 'fld_garden_plans', 'name': 'Garden plans', 'on': False}],
        'waiting': [],
    }


def test_a_project_and_the_list_have_the_contracts_form_also_with_something_waiting(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    waits(marcel, made, mac)

    one = project(marcel, made)
    every = marcel.client.get('/projects', headers=ANN).json()

    assert form(one) == form(example('project'))
    assert form(every) == form(example('projects'))
    assert every == {'projects': [one]}
    [waiting] = one['waiting']
    assert waiting['id'].startswith('wait_')
    assert len(waiting['id']) == len('wait_') + 8
    assert waiting == {
        'id': waiting['id'],
        'device': mac,
        'what': 'Read the price of the stones',
        'since': '2026-12-13T09:00:00+00:00',
    }


def test_a_new_store_reads_everything_of_a_project_as_it_was_kept(marcel: AppDriver) -> None:
    """As after a restart: the folders a Mac lends, each with its Mac, its id and its name, what waits, the
    request that made it, and the version of its settings."""
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac, request='r4nd0m')
    waits(marcel, made, mac)
    address = f'/settings/projects/{made}'
    changed = marcel.client.patch(address, json={'version': 1, 'changes': {'goal': 'Other'}}, headers=ANN)
    assert changed.status_code == 200, changed.text

    [kept] = projects(marcel).of('ann')
    [read] = Projects(marcel.conversations.members_dir, marcel.clock).of('ann')

    assert read == kept
    assert [(folder.device, folder.folder, folder.name) for folder in read.folders] == [
        (mac, 'fld_garden_plans', 'Garden plans')
    ]
    assert [(waiting.device, waiting.what, waiting.tries) for waiting in read.waiting] == [
        (mac, 'Read the price of the stones', 0)
    ]
    assert (read.goal, read.version, read.request) == ('Other', 2, 'r4nd0m')


def test_a_project_is_kept_in_the_members_own_folder_and_read_by_a_new_store(marcel: AppDriver) -> None:
    made = new_project(marcel)

    again = Projects(marcel.conversations.members_dir, marcel.clock)

    assert [one.id for one in again.of('ann')] == [made]
    assert again.of('ben') == []
    assert (marcel.conversations.members_dir / 'ann' / 'projects.json').stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('name', ['a\nb', 'a\r\nb', 'a\tb', 'a\x00b', 'a\x1bb', 'a\u2028b', 'a\u2029b', 'a\x85b'])
def test_a_name_is_one_line_when_a_project_is_made_and_when_it_is_changed(marcel: AppDriver, name: str) -> None:
    """It is one line in every list and in what the sidekick is told."""
    made = new_project(marcel)

    new = marcel.client.post('/projects', json=given(name=name), headers=ANN)
    change = marcel.client.patch(f'/projects/{made}', json={'name': name}, headers=ANN)

    for answer in (new, change):
        assert (answer.status_code, answer.json()) == (422, {'detail': 'name is 1 to 60 characters on one line'})
    listed = marcel.client.get('/projects', headers=ANN).json()['projects']
    assert [one['name'] for one in listed] == [given()['name']]


def test_a_line_break_around_a_name_is_taken_off_and_a_goal_keeps_its_lines(marcel: AppDriver) -> None:
    made = new_project(marcel)

    answer = marcel.client.patch(
        f'/projects/{made}', json={'name': '\n Garden \n', 'goal': 'A path.\nA pond.'}, headers=ANN
    )

    assert answer.status_code == 200, answer.text
    assert (answer.json()['name'], answer.json()['goal']) == ('Garden', 'A path.\nA pond.')


@pytest.mark.parametrize(
    'changed',
    [
        {'name': ''},
        {'name': '   '},
        {'name': 'x' * 61},
        {'name': 7},
        {'goal': 'x' * 2001},
        {'goal': None},
        {'sidekick': None},
        {'sidekick': {'name': '', 'avatar': 'frog', 'tone': 'warm', 'model': 'auto'}},
        {'sidekick': {'name': 'Moss', 'avatar': 'frog', 'tone': 'loud', 'model': 'auto'}},
        {'sidekick': {'name': 'Moss', 'avatar': 'no such animal', 'tone': 'warm', 'model': 'auto'}},
        {'sidekick': {'name': 'Moss', 'avatar': 'frog', 'tone': 'warm', 'model': 'the best one'}},
        {'sidekick': {'name': 'Moss', 'avatar': 'frog', 'tone': 'warm', 'model': 7}},
        {'folders': 'all of them'},
        {'folders': ['fld_garden']},
        {'folders': [{'device': 'dev_ann1', 'folder': 'fld_garden', 'name': 'Garden'}]},
        {'folders': [{'device': 'dev_nobody', 'folder': 'fld_garden', 'name': 'Garden'}]},
        {'folders': [{'device': 'dev_ann1', 'folder': 'fld_garden'}]},
    ],
)
def test_a_mistake_in_a_new_project_is_refused_with_one_sentence(marcel: AppDriver, changed: dict[str, Any]) -> None:
    answer = marcel.client.post('/projects', json=given(**changed), headers=ANN)

    assert answer.status_code == 422, answer.text
    assert isinstance(answer.json()['detail'], str)
    assert marcel.client.get('/projects', headers=ANN).json() == {'projects': []}


def test_what_is_no_project_at_all_is_refused(marcel: AppDriver) -> None:
    assert marcel.client.post('/projects', json=['Garden'], headers=ANN).status_code == 422
    assert marcel.client.post('/projects', json=given()).status_code == 401


def test_the_sizes_at_their_limit_are_taken(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    folders = [{'device': mac, 'folder': f'fld_{n}', 'name': f'Folder {n}'} for n in range(10)]

    made = new_project(marcel, name='x' * 60, goal='y' * 2000, folders=folders)

    assert len(project(marcel, made)['folders']) == 10
    assert marcel.client.post('/projects', json=given(folders=[*folders, folders[0]]), headers=ANN).status_code == 422


def test_a_goal_may_be_empty_and_a_folder_named_twice_is_kept_once(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    folder = {'device': mac, 'folder': 'fld_garden', 'name': 'Garden'}

    made = new_project(marcel, goal='', folders=[folder, folder])

    assert project(marcel, made)['goal'] == ''
    assert project(marcel, made)['folders'] == [{**folder, 'on': False}]


def test_a_member_has_at_most_twenty_projects(marcel: AppDriver) -> None:
    for _ in range(20):
        new_project(marcel)

    answer = marcel.client.post('/projects', json=given(), headers=ANN)

    assert answer.status_code == 422
    assert answer.json()['detail'] == 'You have 20 projects, and that is the most.'
    in_dutch = marcel.client.post('/projects', json=given(), headers={**ANN, 'Accept-Language': 'nl'})
    assert in_dutch.json()['detail'] == 'Je hebt 20 projecten, en meer kan niet.'
    # Another member's count is their own.
    new_project(marcel, who=BEN)


def test_a_folder_is_lent_by_a_mac_of_the_member_only(marcel: AppDriver) -> None:
    bens_mac, _ = a_mac(marcel, 'ben')

    answer = marcel.client.post('/projects', json=given(bens_mac), headers=ANN)

    assert answer.status_code == 422
    assert answer.json()['detail'] == 'That folder is not on a Mac of yours.'
    in_dutch = marcel.client.post('/projects', json=given(bens_mac), headers={**ANN, 'Accept-Language': 'nl'})
    assert in_dutch.json()['detail'] == 'Die map staat niet op een Mac van jou.'


def test_a_sidekick_may_have_a_drawing_of_its_own_and_an_exact_model(marcel: AppDriver) -> None:
    drawing = {'name': 'own-4f2a', 'body': {'color': 'green', 'paws': True}}
    sidekick = {'name': 'Moss', 'avatar': drawing, 'tone': 'plain', 'model': 'anthropic:claude-opus-5-6'}

    made = new_project(marcel, sidekick=sidekick)

    assert project(marcel, made)['sidekick'] == sidekick
    assert Projects(marcel.conversations.members_dir, marcel.clock).of('ann')[0].sidekick.model == sidekick['model']


def test_nobody_else_sees_a_project_or_anything_of_it(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    waits(marcel, made, mac)
    [waiting] = project(marcel, made)['waiting']
    client = marcel.client

    answers = [
        client.get(f'/projects/{made}', headers=BEN),
        client.patch(f'/projects/{made}', json={'name': 'Mine now'}, headers=BEN),
        client.delete(f'/projects/{made}', headers=BEN),
        client.delete(f'/projects/{made}/waiting/{waiting["id"]}', headers=BEN),
        client.get(f'/projects/{made}/conversation', headers=BEN),
        post_turn(marcel, made, 'What is in here?', BEN),
        client.get(f'/projects/{made}/agent', headers=BEN),
        client.post(f'/projects/{made}/agent/stop', headers=BEN),
        client.get('/projects/prj_nothing', headers=ANN),
    ]

    assert [answer.status_code for answer in answers] == [404] * len(answers)
    assert {answer.json()['detail'] for answer in answers} == {'There is no project with that id.'}
    assert client.get('/projects', headers=BEN).json() == {'projects': []}
    assert project(marcel, made)['name'] == 'Garden'
    assert project(marcel, made)['waiting'] == [waiting]
    assert client.get(f'/projects/{made}').status_code == 401


def test_a_change_takes_what_is_given_and_leaves_the_rest(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    before = project(marcel, made)

    answer = marcel.client.patch(f'/projects/{made}', json={'name': 'Terrace', 'goal': ''}, headers=ANN)

    assert answer.status_code == 200
    assert answer.json() == {**before, 'name': 'Terrace', 'goal': ''}
    assert project(marcel, made) == answer.json()


def test_a_change_of_the_sidekick_replaces_it_whole(marcel: AppDriver) -> None:
    made = new_project(marcel)
    sidekick = {'name': 'Fern', 'avatar': 'duck', 'tone': 'playful', 'model': 'deep'}

    answer = marcel.client.patch(f'/projects/{made}', json={'sidekick': sidekick}, headers=ANN)

    assert answer.json()['sidekick'] == sidekick


@pytest.mark.parametrize('changed', [{'name': ''}, {'goal': 'x' * 2001}, {'sidekick': {}}, {'folders': 'none'}])
def test_a_mistake_in_a_change_changes_nothing(marcel: AppDriver, changed: dict[str, Any]) -> None:
    made = new_project(marcel)
    before = project(marcel, made)

    answer = marcel.client.patch(f'/projects/{made}', json=changed, headers=ANN)

    assert answer.status_code == 422
    assert isinstance(answer.json()['detail'], str)
    assert project(marcel, made) == before


def test_new_folders_replace_the_list_and_what_waited_for_a_device_no_longer_in_it_is_dropped(
    marcel: AppDriver,
) -> None:
    mac, _ = a_mac(marcel)
    other, _ = a_mac(marcel)
    both = [
        {'device': mac, 'folder': 'fld_garden', 'name': 'Garden'},
        {'device': other, 'folder': 'fld_house', 'name': 'House'},
    ]
    made = new_project(marcel, folders=both)
    waits(marcel, made, mac, 'Read the quote')
    waits(marcel, made, other, 'Read the deed')

    answer = marcel.client.patch(f'/projects/{made}', json={'folders': both[1:]}, headers=ANN)

    assert answer.json()['folders'] == [{**both[1], 'on': False}]
    assert [one['what'] for one in answer.json()['waiting']] == ['Read the deed']


def test_a_folder_is_on_while_its_macs_link_is_open(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)

    with lent(tmp_path).linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        assert marcel.client.get('/projects', headers=ANN).json()['projects'][0]['folders'][0]['on'] is True

    until(lambda: not project(marcel, made)['folders'][0]['on'])


def test_one_thing_that_waits_is_taken_away(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    waits(marcel, made, mac, 'Read the quote')
    waits(marcel, made, mac, 'Read the plan')
    first, second = project(marcel, made)['waiting']

    answer = marcel.client.delete(f'/projects/{made}/waiting/{first["id"]}', headers=ANN)

    assert answer.status_code == 204
    assert project(marcel, made)['waiting'] == [second]
    # Taken before, by another device: the same answer, and nothing else goes.
    assert marcel.client.delete(f'/projects/{made}/waiting/{first["id"]}', headers=ANN).status_code == 204
    assert project(marcel, made)['waiting'] == [second]


def test_a_deleted_project_is_gone_with_its_conversation_and_what_waited(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    kept = new_project(marcel)
    say(marcel, made, 'What is the plan?')
    waits(marcel, made, mac)

    answer = marcel.client.delete(f'/projects/{made}', headers=ANN)

    assert answer.status_code == 204
    assert marcel.client.get(f'/projects/{made}', headers=ANN).status_code == 404
    assert marcel.client.get(f'/projects/{made}/conversation', headers=ANN).status_code == 404
    assert [one['id'] for one in marcel.client.get('/projects', headers=ANN).json()['projects']] == [kept]
    portal = marcel.client.portal
    assert portal is not None
    assert portal.call(marcel.conversations.of('ann').load, made) is None
    assert marcel.client.delete(f'/projects/{made}', headers=ANN).status_code == 404


# MARK: The talk with the sidekick


def test_the_sidekick_answers_in_a_conversation_of_the_project(marcel: AppDriver) -> None:
    made = new_project(marcel)

    first = say(marcel, made, 'What is the plan?')
    second = say(marcel, made, 'And the cost?')

    assert first == 'Heard 1. Last: What is the plan?'
    assert second == 'Heard 2. Last: And the cost?'
    so_far = conversation(marcel, made)
    assert [(message['role'], message['content']) for message in so_far['messages']] == [
        ('user', 'What is the plan?'),
        ('assistant', first),
        ('user', 'And the cost?'),
        ('assistant', second),
    ]
    assert so_far['running'] is False
    assert so_far['number'] == 4
    assert set(so_far) == {'messages', 'times', 'running', 'number'}
    assert set(so_far['times']) == {message['id'] for message in so_far['messages']}


def test_the_sidekick_is_told_who_it_is_and_what_the_project_is(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)

    say(marcel, made, 'Hello')

    instructions, _ = marcel.model.sent[-1]
    assert instructions is not None
    assert 'You are the sidekick of one project of one person.' in instructions
    assert 'Your name is Moss. Your tone is warm' in instructions
    assert 'The project is named: Garden' in instructions
    assert 'Its goal, in the words of the person: A new terrace before summer' in instructions
    assert 'The folders lent to it, by the names your tools take: "Garden plans"' in instructions
    assert 'Ann' in instructions
    # Not the member's own assistant, and nothing of what that one is told.
    assert 'Marcel' not in instructions
    assert 'memory' not in instructions


def test_a_project_without_a_goal_or_a_folder_says_so(marcel: AppDriver) -> None:
    made = new_project(marcel, goal='')

    say(marcel, made, 'Hello')

    instructions, _ = marcel.model.sent[-1]
    assert instructions is not None
    assert 'Its goal' not in instructions
    assert 'No folder is lent to it yet' in instructions


def test_the_sidekick_has_its_three_tools_and_keeping_what_waits_and_nothing_else(marcel: AppDriver) -> None:
    made = new_project(marcel)

    say(marcel, made, 'Hello')

    # `go_on` is the question at a spending limit, as in every conversation.
    assert marcel.model.offered[-1] == {'list_files', 'read_file', 'search_files', 'do_when_on', 'go_on'}


def test_every_sidekick_runs_on_the_servers_one_model_whatever_its_project_names(marcel: AppDriver) -> None:
    sidekick = {'name': 'Moss', 'avatar': 'frog', 'tone': 'warm', 'model': 'openai:gpt-9'}
    made = new_project(marcel, sidekick=sidekick)

    say(marcel, made, 'Hello')

    portal = marcel.client.portal
    assert portal is not None
    kept = portal.call(marcel.conversations.of('ann').load, made)
    assert kept is not None
    answered = kept.messages[-1]
    assert isinstance(answered, ModelResponse)
    assert answered.model_name == SIDEKICK_MODEL


def test_the_sidekick_gets_nothing_of_the_main_conversation_and_leaves_nothing_in_it(marcel: AppDriver) -> None:
    marcel.say('ann', 'My bank code is 4321')
    made = new_project(marcel)
    other = new_project(marcel, name='House')

    say(marcel, made, 'What do you know of me?')
    say(marcel, other, 'And you?')

    _, messages = marcel.model.sent[-1]
    assert '4321' not in str(messages)
    assert 'What do you know of me?' not in str(messages)
    main = marcel.client.get('/conversation', headers=ANN).json()
    assert [message['content'] for message in main['messages'] if message['role'] == 'user'] == ['My bank code is 4321']


def test_a_message_while_the_sidekick_still_answers_is_refused(marcel: AppDriver) -> None:
    made = new_project(marcel)
    say_and_hang_up(marcel, made, 'What is the plan?')

    answer = post_turn(marcel, made, 'And the cost?')

    assert answer.status_code == 409
    assert answer.json()['detail'] == 'The sidekick is still answering your last message in this project'
    assert conversation(marcel, made)['running'] is True
    marcel.let_marcel_finish()
    until(lambda: not conversation(marcel, made)['running'])


def test_the_latest_turn_can_be_followed_again(marcel: AppDriver) -> None:
    made = new_project(marcel)
    assert marcel.client.get(f'/projects/{made}/agent', headers=ANN).status_code == 204

    reply = say(marcel, made, 'What is the plan?')

    again = marcel.client.get(f'/projects/{made}/agent', headers=ANN)
    assert again.status_code == 200
    assert reply_text(again.text) == reply


def test_a_turn_is_stopped_and_what_was_written_is_kept(marcel: AppDriver) -> None:
    made = new_project(marcel)
    say_and_hang_up(marcel, made, 'What is the plan?')

    answer = marcel.client.post(f'/projects/{made}/agent/stop', headers=ANN)

    assert answer.status_code == 204
    so_far = conversation(marcel, made)
    assert so_far['running'] is False
    assert [message['content'] for message in so_far['messages']] == ['What is the plan?', 'Heard 1. ']
    # Nothing runs now: stopping again changes nothing.
    assert marcel.client.post(f'/projects/{made}/agent/stop', headers=ANN).status_code == 204
    assert say(marcel, made, 'Go on') == 'Heard 2. Last: Go on'


def test_a_photo_or_a_file_in_a_message_is_refused_for_now(marcel: AppDriver) -> None:
    made = new_project(marcel)
    body = turn_body('What is this?')
    body['messages'] = [
        {
            'id': 'm1',
            'role': 'user',
            'content': [
                {'type': 'text', 'text': 'What is this?'},
                {'type': 'image', 'source': {'type': 'data', 'value': 'iVBORw0KGgo=', 'mimeType': 'image/png'}},
            ],
        }
    ]

    answer = marcel.client.post(f'/projects/{made}/agent', json=body, headers=ANN)

    assert answer.status_code == 422
    assert answer.json()['detail'] == 'A message in a project holds only words for now: no photo and no file.'
    assert conversation(marcel, made)['messages'] == []


def test_what_is_no_turn_is_refused_by_the_model_library_as_elsewhere(marcel: AppDriver) -> None:
    made = new_project(marcel)

    answer = marcel.client.post(f'/projects/{made}/agent', json={'nothing': 'of a turn'}, headers=ANN)

    assert answer.status_code == 422


def test_what_the_sidekick_spends_is_counted_where_the_members_assistant_counts(marcel: AppDriver) -> None:
    made = new_project(marcel, who=BEN)

    def counted() -> int:
        [limits] = [one for one in marcel.agent.root_capability.capabilities if isinstance(one, SpendLimits)]
        kept: dict[str, tuple[Spent, object]] = vars(limits.store)['_entries']
        return sum(spent.requests for key, (spent, _) in kept.items() if key.startswith('daily|day|ben|'))

    before = counted()
    say(marcel, made, 'Hello', BEN)

    assert counted() > before


def test_the_sidekick_stops_at_the_days_limit_with_the_sentence_and_the_question(marcel: AppDriver) -> None:
    """As the member's assistant does: the step done is kept and said, and a yes is asked for before going on."""
    made = new_project(marcel, who=BEN)
    marcel.family.change('ben', daily_budget_usd=TINY)
    requests = 0

    async def works(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        nonlocal requests
        requests += 1
        yield {0: DeltaToolCall(name='list_files', json_args=json.dumps({'folder': 'Garden plans'}))}

    # Priced, so the first step spends the day's limit.
    marcel.sidekicks.agent.model = FunctionModel(stream_function=works, model_name=PRICED_MODEL)

    answer = post_turn(marcel, made, 'List it all', BEN)

    assert answer.status_code == 200, answer.text
    assert reply_text(answer.text).startswith("You have reached today's spending limit, so I stopped here.")
    outcome = events_in(answer.text)[-1]['outcome']
    assert outcome['type'] == 'interrupt', outcome
    [question] = outcome['interrupts']
    assert question['metadata']['card']['says'] == [{'words': ASKED}]
    # The model was not asked a second time.
    assert requests == 1


def test_the_sidekick_is_told_the_hour_where_the_family_lives_not_where_the_computer_stands() -> None:
    with computer_on('UTC'), start_marcel(Settings(timezone='Asia/Tokyo')) as marcel:
        made = new_project(marcel)
        before = datetime.now(ZoneInfo('Asia/Tokyo'))
        say(marcel, made, 'What day is it?')
        after = datetime.now(ZoneInfo('Asia/Tokyo'))
        instructions, _ = marcel.model.sent[-1]

    assert instructions is not None
    [told] = [line for line in instructions.splitlines() if 'Asia/Tokyo' in line]
    # The hour told is that of the moment the message was sent, between the two read here: when the hour turns while
    # this runs, either is right. On the computer's clock (UTC) it would be nine hours earlier.
    hours = {moment.strftime('%Y-%m-%dT%H:00') for moment in (before, after)}
    assert any(hour in told for hour in hours), told


# MARK: Reading the folders a Mac lends


def test_the_sidekick_reads_a_file_of_a_lent_folder_over_the_macs_link(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    device = lent(tmp_path)
    sidekick_does(marcel, READ_THE_QUOTE)

    with device.linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, made, 'What do the stones cost?')

    assert 'Stones: 40 euros a square metre' in reply
    assert device.calls == ['read_file']
    assert project(marcel, made)['waiting'] == []


def test_what_a_mac_gives_is_kept_as_text_from_outside(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    sidekick_does(marcel, READ_THE_QUOTE)

    with lent(tmp_path).linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        say(marcel, made, 'What do the stones cost?')

    portal = marcel.client.portal
    assert portal is not None
    kept = portal.call(marcel.conversations.of('ann').load, made)
    assert kept is not None
    [result] = [part for message in kept.messages for part in message.parts if isinstance(part, ToolReturnPart)]
    assert is_outside(result)
    assert json.loads(str(result.content))['text'].startswith('Stones: 40 euros')


def test_the_sidekick_lists_and_searches_a_lent_folder(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    device = lent(tmp_path)
    (tmp_path / 'plans').mkdir()
    (tmp_path / 'plans' / 'terrace.txt').write_text('Lay the sand first\n')
    sidekick_does(
        marcel,
        ('list_files', {'folder': 'Garden plans'}),
        ('list_files', {'folder': 'fld_garden_plans', 'path': 'plans'}),
        ('search_files', {'folder': 'Garden plans', 'words': 'sand', 'path': 'plans'}),
        ('read_file', {'folder': 'Garden plans', 'path': 'quote.txt', 'from_line': 2, 'lines': 1}),
    )

    with device.linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, made, 'What is there?')

    first, second, found, read = [json.loads(part) for part in reply.removeprefix('Got: ').split(' | ')]
    assert [entry['name'] for entry in first['entries']] == ['plans', 'quote.txt']
    assert [entry['name'] for entry in second['entries']] == ['terrace.txt']
    assert found == {'found': [{'path': 'plans/terrace.txt', 'line': 1, 'text': 'Lay the sand first'}], 'more': False}
    assert read == {'text': 'Sand: 12 euros\n', 'from_line': 2, 'lines': 1, 'more': False}


def test_a_file_is_read_in_parts_of_at_most_five_hundred_lines(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    device = lent(tmp_path)
    (tmp_path / 'long.txt').write_text(''.join(f'line {n}\n' for n in range(1, 801)))
    sidekick_does(
        marcel,
        ('read_file', {'folder': 'Garden plans', 'path': 'long.txt', 'from_line': -4, 'lines': 9000}),
        ('read_file', {'folder': 'Garden plans', 'path': 'long.txt', 'lines': 0}),
    )

    with device.linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, made, 'Read it all')

    most, least = [json.loads(part) for part in reply.removeprefix('Got: ').split(' | ')]
    assert (most['from_line'], most['lines'], most['more']) == (1, 500, True)
    assert (least['from_line'], least['lines']) == (1, 1)


def test_more_than_a_model_can_read_at_once_is_cut_and_says_so(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    device = lent(tmp_path)
    (tmp_path / 'wide.txt').write_text(''.join('x' * 9000 + '\n' for _ in range(10)))
    sent = sidekick_does(marcel, ('read_file', {'folder': 'Garden plans', 'path': 'wide.txt'}))

    with device.linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        say(marcel, made, 'Read it all')

    [result] = _returned_this_turn(sent[-1])
    text = str(result.content)
    assert LONGEST_RESULT < len(text) < LONGEST_RESULT + 200
    assert text.endswith('Ask for fewer lines, or a narrower path or words.]')
    assert is_outside(result)


def test_the_sidekick_reads_no_folder_that_its_project_does_not_lend(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    elsewhere = new_project(marcel, name='House')
    device = lent(tmp_path)
    sidekick_does(marcel, READ_THE_QUOTE, ('do_when_on', {'folder': 'Garden plans', 'what': 'Read the quote'}))

    with device.linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, elsewhere, 'What do the stones cost?')

    no_such = 'This project has no folder named "Garden plans". Its folders: none.'
    assert reply == f'Got: {no_such} | {no_such}'
    assert device.calls == []
    assert project(marcel, elsewhere)['waiting'] == []


def test_a_folder_the_mac_does_not_lend_is_refused_by_the_mac_itself(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    folders = [{'device': mac, 'folder': 'fld_taxes', 'name': 'Taxes'}]
    made = new_project(marcel, folders=folders)
    sent = sidekick_does(marcel, ('read_file', {'folder': 'Taxes', 'path': 'quote.txt'}))

    with lent(tmp_path).linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, made, 'What did I pay?')

    assert reply == 'Got: The device refused: Error executing tool read_file: That folder is not lent.'
    # The Mac's own words are text from outside too.
    assert is_outside(_returned_this_turn(sent[-1])[0])


def test_an_answer_of_the_mac_in_no_known_form_ends_as_a_sentence(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    sent = sidekick_does(marcel, READ_THE_QUOTE)

    async def in_no_form(*_: object) -> dict[str, Any]:
        raise NotTheFormError

    marcel.sidekicks.reach.call = in_no_form  # type: ignore[method-assign]
    reply = say(marcel, made, 'What do the stones cost?')

    assert reply == 'Got: The device answered in a form Marcel does not know, so its answer was not used.'
    assert not is_outside(_returned_this_turn(sent[-1])[0])
    assert RefusedError('no').from_outside


def test_a_project_deleted_while_its_sidekick_reads_gives_it_nothing_more(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    device = lent(tmp_path)
    steps = [READ_THE_QUOTE, ('do_when_on', {'folder': 'Garden plans', 'what': 'Read the quote'})]

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        projects(marcel).remove('ann', made)
        returned = _returned_this_turn(messages)
        if len(returned) < len(steps):
            name, arguments = steps[len(returned)]
            yield {0: DeltaToolCall(name=name, json_args=json.dumps(arguments))}
        else:
            yield ' | '.join(str(part.content) for part in returned)

    marcel.sidekicks.agent.model = FunctionModel(stream_function=stream, model_name='sidekick-of-a-deleted-project')

    with device.linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, made, 'What do the stones cost?')

    gone = 'This project was deleted, so nothing can be read for it.'
    assert reply == f'{gone} | {gone}'
    assert device.calls == []


def test_before_the_app_is_put_together_every_device_is_off(marcel: AppDriver) -> None:
    reach = Reach(projects(marcel))

    assert not reach.on('dev_ann1')
    with pytest.raises(DeviceOffError):
        asyncio.run(reach.call('ann', 'dev_ann1', 'read_file', {}))


def test_a_sidekick_itself_names_no_model_for_when_one_cannot_answer(marcel: AppDriver) -> None:
    # That is the next level down of the member's own AI account, handed to each run (which_model.py).
    sidekick = build_sidekick(Settings(), Reach(projects(marcel)), None)

    assert not any(isinstance(one, ModelFallback) for one in sidekick.root_capability.capabilities)


# MARK: When the Mac is off


def test_when_the_mac_is_off_the_sidekick_still_answers_and_keeps_what_waits_in_its_own_words(
    marcel: AppDriver,
) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    sidekick_does(
        marcel, READ_THE_QUOTE, ('do_when_on', {'folder': 'Garden plans', 'what': '  Read the price of\nthe stones  '})
    )

    reply = say(marcel, made, 'What do the stones cost?')

    off, kept = reply.removeprefix('Got: ').split(' | ')
    assert off.startswith('The Mac that lends this folder is off or out of reach right now')
    assert kept.startswith('Kept. It is done once the Mac is on')
    [waiting] = project(marcel, made)['waiting']
    assert (waiting['device'], waiting['what']) == (mac, 'Read the price of the stones')
    assert waiting['since'] == '2026-12-13T09:00:00+00:00'


def test_when_the_sidekick_kept_nothing_itself_the_members_message_waits_cut_to_200_characters(
    marcel: AppDriver,
) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    sidekick_does(marcel, READ_THE_QUOTE)
    asked = 'What do the stones cost? ' + 'And the sand? ' * 30

    say(marcel, made, asked)

    [waiting] = project(marcel, made)['waiting']
    assert waiting['what'] == asked[:200]
    assert len(waiting['what']) == 200
    assert waiting['device'] == mac


def test_a_turn_that_needed_no_mac_leaves_nothing_waiting(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)

    say(marcel, made, 'What shall we do first?')

    assert project(marcel, made)['waiting'] == []


def test_a_turn_that_fails_after_the_mac_was_off_still_leaves_the_message_waiting(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        if not _returned_this_turn(messages):
            yield {0: DeltaToolCall(name='read_file', json_args=json.dumps(READ_THE_QUOTE[1]))}
        else:
            raise RuntimeError('the model went away')

    marcel.sidekicks.agent.model = FunctionModel(stream_function=stream, model_name='sidekick-that-breaks')

    answer = post_turn(marcel, made, 'What do the stones cost?')

    assert 'RUN_ERROR' in answer.text
    assert [one['what'] for one in project(marcel, made)['waiting']] == ['What do the stones cost?']


def test_nothing_is_kept_to_wait_for_a_mac_that_is_on(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel)
    made = new_project(marcel, mac)
    sidekick_does(marcel, ('do_when_on', {'folder': 'Garden plans', 'what': 'Read the quote'}))

    with lent(tmp_path).linked(marcel.client, token):
        until(lambda: project(marcel, made)['folders'][0]['on'])
        reply = say(marcel, made, 'Read it later')

    assert reply == 'Got: That Mac is on right now: do it now, with your tools.'
    assert project(marcel, made)['waiting'] == []


def test_at_most_ten_things_wait_in_a_project(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    for n in range(10):
        waits(marcel, made, mac, f'Read file {n}')
    sidekick_does(marcel, ('do_when_on', {'folder': 'Garden plans', 'what': 'Read one more'}))

    reply = say(marcel, made, 'And one more')

    assert (
        reply == 'Got: 10 things wait in this project already, and that is the most. Tell the person this one does not.'
    )
    assert len(project(marcel, made)['waiting']) == 10
    assert not projects(marcel).wait('ann', made, mac, 'Read one more')
    assert not projects(marcel).wait('ann', 'prj_nothing', mac, 'Read one more')
    assert not projects(marcel).wait('ann', new_project(marcel, mac), mac, '   ')


# MARK: The work that waited is done once the Mac is on


def test_once_the_mac_is_on_what_waited_is_done_and_its_answer_is_added_to_the_conversation(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    say(quick, made, 'We need the price of the stones')
    waits(quick, made, mac)
    sent = sidekick_does(quick, READ_THE_QUOTE)
    device = lent(tmp_path)

    with device.linked(quick.client, token):
        until(lambda: notes(quick, made))

        [note] = notes(quick, made)
        assert note['instruction'] == 'Read the price of the stones'
        assert 'Stones: 40 euros a square metre' in note['text']
        assert project(quick, made)['waiting'] == []
        assert device.calls == ['read_file']
        # It had the project's conversation to read, and was told what waited.
        assert 'We need the price of the stones' in str(sent[0])
        assert 'Do now what waited for it: Read the price of the stones' in str(sent[0])
        # Done once: another look finds nothing to do.
        look(quick)
        assert len(notes(quick, made)) == 1
        assert device.calls == ['read_file']

    so_far = conversation(quick, made)
    assert so_far['number'] == 3
    assert [message['role'] for message in so_far['messages']] == ['user', 'assistant', 'activity']


def test_what_waited_is_done_on_the_members_account_with_the_model_they_chose_for_the_sidekick(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    version = quick.client.get(f'/settings/projects/{made}', headers=ANN).json()['version']
    chosen = quick.client.patch(
        f'/settings/projects/{made}', json={'version': version, 'changes': {'sidekick.model': 'quick'}}, headers=ANN
    )
    assert chosen.status_code == 200, chosen.text
    waits(quick, made, mac)
    sidekick_does(quick, READ_THE_QUOTE)
    asked = quick.models.now = WhoIsAskedFor(quick.models.now)

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: notes(quick, made))

    # Nobody is there when it runs: it still runs as Ann's, on what she set for this sidekick.
    assert asked.asked == [('ann', 'project', 'quick')]


def test_the_run_on_its_own_is_not_kept_only_its_answer(quick: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    sidekick_does(quick, READ_THE_QUOTE)

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: notes(quick, made))

    portal = quick.client.portal
    assert portal is not None
    kept = portal.call(quick.conversations.of('ann').load, made)
    assert kept is not None
    assert len(kept.messages) == 1
    assert not any(isinstance(part, ToolCallPart | ToolReturnPart) for part in kept.messages[0].parts)


def test_the_members_devices_are_told_that_waiting_work_was_done(quick: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    sidekick_does(quick, READ_THE_QUOTE)

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: quick.pushed)

    [(to, _, body)] = quick.pushed
    assert to.address == ANNS_PHONE
    # Fixed words only: never what the sidekick said.
    assert body == 'Did something you asked for.'


def test_a_device_that_is_showing_the_conversation_is_not_told(quick: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(quick)
    runs(quick).seen_within = 1.5
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    on_the_mac = {'Authorization': f'Bearer {token}'}
    quick.client.put('/push', json={'address': 'b2' * 32, 'sandbox': True}, headers=on_the_mac)
    made = new_project(quick, mac)
    # The phone had the conversation before the answer: that does not count as showing the answer.
    conversation(quick, made, ANN)
    waits(quick, made, mac)
    sidekick_does(quick, READ_THE_QUOTE)

    with lent(tmp_path).linked(quick.client, token):
        # The Mac's app shows the conversation: it asks for it as soon as the answer is there.
        until(lambda: conversation(quick, made, on_the_mac, after=0)['messages'])
        until(lambda: quick.pushed)

    assert [to.address for to, _, _ in quick.pushed] == [ANNS_PHONE]


def test_when_the_mac_goes_off_during_the_work_it_waits_again_since_when_it_first_did(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    [before] = project(quick, made)['waiting']
    quick.clock.passes(hours=5)
    sent = sidekick_does(quick, READ_THE_QUOTE, ('do_when_on', {'folder': 'Garden plans', 'what': 'Read it'}))

    async def off(*_: object) -> dict[str, Any]:
        raise DeviceOffError

    quick.sidekicks.reach.call = off  # type: ignore[method-assign]

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: len(sent) == 3)
        quick.settle()

        [after] = project(quick, made)['waiting']
        assert after == before
        assert notes(quick, made) == []
        assert 'it waits again: the Mac went off' in str(_returned_this_turn(sent[-1]))
        time.sleep(0.2)
        assert quick.pushed == []


def test_when_the_work_fails_another_way_one_line_says_so_and_it_waits_no_longer(
    quick: AppDriver, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    mac, token = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    waits(quick, made, mac)

    async def broken(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        raise RuntimeError('the model went away')
        yield ''

    quick.sidekicks.agent.model = FunctionModel(stream_function=broken, model_name='sidekick-that-breaks')

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: quick.pushed)

    assert notes(quick, made) == [
        {
            'instruction': 'Read the price of the stones',
            'text': 'This waited for the Mac, and could not be done now that it is on: Read the price of the stones',
        }
    ]
    assert project(quick, made)['waiting'] == []
    assert [body for _, _, body in quick.pushed] == ['Something you asked for could not be done.']
    assert 'What waited in a project could not be done' in caplog.messages


def test_what_waited_for_longer_than_seven_days_is_dropped_and_the_conversation_says_so(quick: AppDriver) -> None:
    mac, _ = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    waits(quick, made, mac, 'Read the old quote')
    quick.clock.passes(days=7)
    waits(quick, made, mac, 'Read the new quote')
    look(quick)
    assert len(project(quick, made)['waiting']) == 2

    quick.clock.passes(seconds=1)
    look(quick)

    assert [one['what'] for one in project(quick, made)['waiting']] == ['Read the new quote']
    assert notes(quick, made) == [
        {
            'instruction': 'Read the old quote',
            'text': 'This waited for the Mac for longer than 7 days, so it waits no longer: Read the old quote',
        }
    ]
    assert quick.pushed == []


def test_nothing_is_done_while_the_sidekick_answers_and_it_is_done_at_the_next_look(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    say_and_hang_up(quick, made, 'What is the plan?')

    with lent(tmp_path).linked(quick.client, token):
        can_be_asked(quick, mac)
        look(quick)
        assert len(project(quick, made)['waiting']) == 1
        assert notes(quick, made) == []

        quick.let_marcel_finish()
        until(lambda: not conversation(quick, made)['running'])
        look(quick)

        assert project(quick, made)['waiting'] == []
        assert len(notes(quick, made)) == 1


def test_a_mac_that_comes_on_while_other_work_is_being_done_is_not_left_until_the_next_look(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    other, others_token = a_mac(quick)
    folders = [
        {'device': mac, 'folder': 'fld_garden_plans', 'name': 'Garden plans'},
        {'device': other, 'folder': 'fld_garden_plans', 'name': 'More plans'},
    ]
    # The older project is looked at first.
    second = new_project(quick, folders=folders[1:])
    first = new_project(quick, folders=folders[:1])
    waits(quick, second, other, 'Read the other quote')
    waits(quick, first, mac)
    begun: list[asyncio.Event] = []

    async def held(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        begun.append(asyncio.Event())
        await begun[-1].wait()
        yield 'Done.'

    quick.sidekicks.agent.model = FunctionModel(stream_function=held, model_name='sidekick-that-is-held')
    portal = quick.client.portal
    assert portal is not None

    with lent(tmp_path).linked(quick.client, token):
        # The work for the first Mac is under way, and the second project was passed by: its Mac was off.
        until(lambda: begun)
        with lent(tmp_path).linked(quick.client, others_token):
            can_be_asked(quick, other)
            quick.settle()
            portal.call(begun[0].set)
            until(lambda: len(begun) == 2)
            portal.call(begun[1].set)

            until(lambda: notes(quick, second))

    assert [note['instruction'] for note in notes(quick, first)] == ['Read the price of the stones']
    assert [note['instruction'] for note in notes(quick, second)] == ['Read the other quote']


def test_nothing_is_added_between_a_question_of_the_sidekick_and_the_members_answer(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    portal = quick.client.portal
    assert portal is not None
    asked = ToolCallPart('go_on', {}, tool_call_id='call-1')
    open_question = Conversation(conversation_id=made, deferred_tool_requests=DeferredToolRequests(approvals=[asked]))
    portal.call(lambda: quick.conversations.of('ann').save(open_question, scope='ann'))

    with lent(tmp_path).linked(quick.client, token):
        can_be_asked(quick, mac)
        look(quick)

        assert len(project(quick, made)['waiting']) == 1


def test_what_a_device_took_away_meanwhile_is_not_done(quick: AppDriver) -> None:
    mac, _ = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    [waiting] = projects(quick).of('ann')[0].waiting
    [member] = [one for one in quick.family.members() if one.id == 'ann']
    quick.client.delete(f'/projects/{made}/waiting/{waiting.id}', headers=ANN)
    portal = quick.client.portal
    assert portal is not None

    told = portal.call(runs(quick)._write, member, projects(quick).of('ann')[0], waiting)  # pyright: ignore[reportPrivateUsage]

    assert told is None
    assert notes(quick, made) == []


def test_work_of_a_member_who_is_gone_is_left_alone(quick: AppDriver) -> None:
    portal = quick.client.portal
    assert portal is not None

    async def gone() -> None:
        quick.server.state.project_runs.device_on('nobody')
        await asyncio.sleep(0)

    portal.call(gone)
    quick.settle()


def test_a_look_that_fails_is_logged_and_the_next_one_goes_on(
    quick: AppDriver, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    mac, _ = a_mac(quick)
    made = new_project(quick, mac)
    with monkeypatch.context() as broken:
        broken.setattr(projects(quick), 'old', lambda member: [][0])

        look(quick)

    assert 'The waiting work of a project could not be done' in caplog.messages
    look(quick)
    assert project(quick, made)['waiting'] == []


# MARK: A project deleted while something of it is under way


def test_a_project_deleted_while_its_sidekick_answers_stops_the_answer_and_keeps_nothing(
    quick: AppDriver,
) -> None:
    mac, _ = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    say(quick, made, 'First this')
    portal = quick.client.portal
    assert portal is not None

    with stream_of(quick, 'ann-app-token') as events:
        until(lambda: of_projects(events))
        say_and_hang_up(quick, made, 'What is the plan?')

        answer = quick.client.delete(f'/projects/{made}', headers=ANN)

        assert answer.status_code == 204
        assert quick.model.stopped_mid_reply
        turn = quick.server.state.cut_off.side_turns.latest(made)
        assert not turn.running
        quick.settle()
        assert portal.call(quick.conversations.of('ann').load, made) is None
        assert projects(quick).of('ann') == []
        until(lambda: of_projects(events)[-1] == {'event': 'project_changed', 'project': made, 'number': 2})
        time.sleep(0.2)
        gone = [event for event in of_projects(events) if event == of_projects(events)[-1]]
        # Told once when the stream opened, and once that it is gone.
        assert len(gone) == 2
        assert quick.pushed == []


def test_a_project_deleted_while_waiting_work_is_done_gets_nothing_written_back_and_nobody_is_told(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    say(quick, made, 'First this')
    waits(quick, made, mac)
    begun: list[asyncio.Event] = []

    async def held(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
        begun.append(asyncio.Event())
        await begun[0].wait()
        yield 'The stones cost 40 euros.'

    quick.sidekicks.agent.model = FunctionModel(stream_function=held, model_name='sidekick-that-is-held')
    portal = quick.client.portal
    assert portal is not None

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: begun)

        assert quick.client.delete(f'/projects/{made}', headers=ANN).status_code == 204
        portal.call(begun[0].set)
        until(lambda: runs(quick)._working['ann'].done())  # pyright: ignore[reportPrivateUsage]

    assert portal.call(quick.conversations.of('ann').load, made) is None
    assert projects(quick).of('ann') == []
    time.sleep(0.2)
    assert quick.pushed == []


def test_a_project_deleted_just_as_the_answer_was_written_keeps_nothing_of_it(
    quick: AppDriver, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mac, token = a_mac(quick)
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    sidekick_does(quick)
    store = quick.conversations.of('ann')
    save = store.save

    async def save_and_then_it_is_deleted(*given: Any, **named: Any) -> Any:
        saved = await save(*given, **named)
        projects(quick).remove('ann', made)
        return saved

    monkeypatch.setattr(store, 'save', save_and_then_it_is_deleted)
    portal = quick.client.portal
    assert portal is not None

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: projects(quick).of('ann') == [])
        until(lambda: runs(quick)._working['ann'].done())  # pyright: ignore[reportPrivateUsage]

    assert portal.call(store.load, made) is None
    time.sleep(0.2)
    assert quick.pushed == []


def test_a_project_deleted_while_the_devices_are_about_to_be_told_tells_nobody(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    runs(quick).seen_within = 1.0
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=ANN)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    sidekick_does(quick)

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: notes(quick, made))
        assert quick.client.delete(f'/projects/{made}', headers=ANN).status_code == 204
        until(lambda: runs(quick)._working['ann'].done())  # pyright: ignore[reportPrivateUsage]

    assert quick.pushed == []


# MARK: Only what came after a number


def test_asking_after_a_number_gives_only_what_came_after_it(marcel: AppDriver) -> None:
    made = new_project(marcel)
    say(marcel, made, 'What is the plan?')
    whole = conversation(marcel, made)
    say(marcel, made, 'And the cost?')

    later = conversation(marcel, made, after=whole['number'])

    assert later['fits'] is True
    assert later['number'] == 4
    assert [message['content'] for message in later['messages']] == ['And the cost?', 'Heard 2. Last: And the cost?']
    assert set(later['times']) == {message['id'] for message in later['messages']}
    assert conversation(marcel, made)['messages'] == [*whole['messages'], *later['messages']]


def test_asking_after_the_newest_number_gives_nothing_new(marcel: AppDriver) -> None:
    made = new_project(marcel)
    say(marcel, made, 'What is the plan?')

    later = conversation(marcel, made, after=2)

    assert later == {'messages': [], 'times': {}, 'running': False, 'number': 2, 'fits': True}
    assert conversation(marcel, made, after=0)['messages'] == conversation(marcel, made)['messages']
    assert conversation(marcel, made, after=0)['fits'] is True


def test_a_number_the_server_does_not_have_does_not_fit_and_the_app_asks_again_without(marcel: AppDriver) -> None:
    made = new_project(marcel)
    say(marcel, made, 'What is the plan?')

    later = conversation(marcel, made, after=3)

    assert later == {'messages': [], 'times': {}, 'running': False, 'number': 2, 'fits': False}
    assert 'fits' not in conversation(marcel, made)
    assert marcel.client.get(f'/projects/{made}/conversation?after=-1', headers=ANN).status_code == 422


def test_a_project_nothing_was_said_in_has_number_zero(marcel: AppDriver) -> None:
    made = new_project(marcel)

    assert conversation(marcel, made) == {'messages': [], 'times': {}, 'running': False, 'number': 0}


# MARK: Hearing of changes


def test_an_opening_stream_tells_of_each_project_with_its_number(quick: AppDriver) -> None:
    first = new_project(quick)
    second = new_project(quick, name='House')
    say(quick, second, 'What is the plan?')

    with stream_of(quick, 'ann-app-token') as events:
        until(lambda: len(of_projects(events)) == 2)
        time.sleep(0.2)

        assert of_projects(events) == [
            {'event': 'project_changed', 'project': first, 'number': 0},
            {'event': 'project_changed', 'project': second, 'number': 2},
        ]
        # The main conversation's own event carries no project, as before.
        assert [event for event in events if event['event'] == 'changed'] == [{'event': 'changed', 'number': 0}]


def test_the_stream_tells_when_a_projects_number_moves(quick: AppDriver) -> None:
    made = new_project(quick)

    with stream_of(quick, 'ann-app-token') as events:
        until(lambda: of_projects(events))
        say(quick, made, 'What is the plan?')

        until(lambda: of_projects(events)[-1] == {'event': 'project_changed', 'project': made, 'number': 2})
        # What it tells is what the conversation gives after the number the app had.
        assert len(conversation(quick, made, after=0)['messages']) == 2


def test_the_stream_tells_of_everything_else_an_app_shows_of_a_project(quick: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(quick)

    with stream_of(quick, 'ann-app-token') as events:
        until(lambda: events)
        told = lambda: len(of_projects(events))  # noqa: E731

        made = new_project(quick, mac)
        until(lambda: told() == 1)
        with lent(tmp_path).linked(quick.client, token):
            until(lambda: told() == 2)
            assert project(quick, made)['folders'][0]['on'] is True
        until(lambda: told() == 3)
        waits(quick, made, mac)
        until(lambda: told() == 4)
        [waiting] = project(quick, made)['waiting']
        quick.client.delete(f'/projects/{made}/waiting/{waiting["id"]}', headers=ANN)
        until(lambda: told() == 5)
        quick.client.patch(f'/projects/{made}', json={'name': 'Terrace'}, headers=ANN)
        until(lambda: told() == 6)
        quick.client.delete(f'/projects/{made}', headers=ANN)
        until(lambda: told() == 7)
        time.sleep(0.2)

        assert of_projects(events) == [{'event': 'project_changed', 'project': made, 'number': 0}] * 7
        assert quick.client.get(f'/projects/{made}', headers=ANN).status_code == 404


def test_the_stream_tells_a_member_of_their_own_projects_only_also_when_one_is_deleted(quick: AppDriver) -> None:
    anns = new_project(quick)
    bens = new_project(quick, who=BEN)

    with stream_of(quick, 'ben-app-token') as heard_by_ben, stream_of(quick, 'ann-app-token') as heard_by_ann:
        until(lambda: of_projects(heard_by_ben) and of_projects(heard_by_ann))
        say(quick, anns, 'What is the plan?')
        until(lambda: len(of_projects(heard_by_ann)) == 2)
        quick.client.patch(f'/projects/{anns}', json={'name': 'Terrace'}, headers=ANN)
        until(lambda: len(of_projects(heard_by_ann)) == 3)
        quick.client.delete(f'/projects/{anns}', headers=ANN)
        until(lambda: len(of_projects(heard_by_ann)) == 4)
        new_project(quick)
        until(lambda: len({event['project'] for event in of_projects(heard_by_ann)}) == 2)
        time.sleep(0.2)

        assert of_projects(heard_by_ben) == [{'event': 'project_changed', 'project': bens, 'number': 0}]
        assert bens not in {event['project'] for event in of_projects(heard_by_ann)}
        assert of_projects(heard_by_ann)[-2] == {'event': 'project_changed', 'project': anns, 'number': 2}


# `request`: an answer that got lost does not make a second project


def made_with(marcel: AppDriver, request: object, who: dict[str, str] = ANN, **changed: object) -> Response:
    return marcel.client.post('/projects', json={**given(), **changed, 'request': request}, headers=who)


def listed(marcel: AppDriver, who: dict[str, str] = ANN) -> list[dict[str, Any]]:
    return marcel.client.get('/projects', headers=who).json()['projects']


def test_the_same_request_again_gets_the_project_it_made_and_makes_no_second_one(marcel: AppDriver) -> None:
    first = made_with(marcel, 'r4nd0m')
    again = made_with(marcel, 'r4nd0m')

    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert [one['id'] for one in listed(marcel)] == [first.json()['id']]
    # It is the app's own word for its request: no part of a project.
    assert 'request' not in first.json()
    assert 'r4nd0m' not in json.dumps(listed(marcel))


def test_without_a_request_every_request_makes_a_project(marcel: AppDriver) -> None:
    assert new_project(marcel) != new_project(marcel)
    assert len(listed(marcel)) == 2


def test_another_request_makes_another_project(marcel: AppDriver) -> None:
    first, second = made_with(marcel, 'one'), made_with(marcel, 'two')

    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()['id'] != second.json()['id']


def test_the_same_request_gets_the_project_as_it_is_now_whatever_else_is_sent(marcel: AppDriver) -> None:
    made = made_with(marcel, 'r4nd0m').json()['id']
    marcel.client.patch(f'/projects/{made}', json={'name': 'Terrace'}, headers=ANN)

    # Not even looked at: the project exists.
    again = made_with(marcel, 'r4nd0m', name='', goal=5, sidekick='nobody', folders='none')

    assert again.status_code == 200
    assert (again.json()['id'], again.json()['name']) == (made, 'Terrace')
    assert [one['name'] for one in listed(marcel)] == ['Terrace']


def test_two_of_the_same_request_at_the_same_moment_make_one_project(marcel: AppDriver) -> None:
    together = threading.Barrier(8)
    answers: list[Response] = []

    def make() -> None:
        together.wait()
        answers.append(made_with(marcel, 'r4nd0m'))

    threads = [threading.Thread(target=make) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(answer.status_code for answer in answers) == [200] * 7 + [201]
    assert len({answer.json()['id'] for answer in answers}) == 1
    assert len(listed(marcel)) == 1


def test_two_of_the_same_request_on_two_threads_make_one_project_however_slow_the_disk_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A tool of the sidekick changes the file on a worker thread, so the door is not the only one that writes.
    kept = Projects(tmp_path, lambda: datetime(2026, 5, 4, tzinfo=UTC))
    keep, together = kept._keep, threading.Barrier(4)

    def slowly(member_id: str, projects: Sequence[Project]) -> None:
        time.sleep(0.05)
        keep(member_id, projects)

    monkeypatch.setattr(kept, '_keep', slowly)
    made: list[tuple[Project, bool]] = []

    def make() -> None:
        together.wait()
        made.append(kept.add('ann', given(request='r4nd0m'), []))

    threads = [threading.Thread(target=make) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(now for _, now in made) == [False, False, False, True]
    assert len({project.id for project, _ in made}) == 1
    assert len(kept.of('ann')) == 1


def test_of_a_deleted_project_nothing_is_kept_so_its_request_makes_a_new_one(marcel: AppDriver) -> None:
    made = made_with(marcel, 'r4nd0m').json()['id']
    assert marcel.client.delete(f'/projects/{made}', headers=ANN).status_code == 204

    again = made_with(marcel, 'r4nd0m')

    assert again.status_code == 201
    assert again.json()['id'] != made
    assert 'r4nd0m' in (marcel.conversations.members_dir / 'ann' / 'projects.json').read_text()


def test_the_same_request_after_a_restart_of_the_server_still_gets_its_project(marcel: AppDriver) -> None:
    made = made_with(marcel, 'r4nd0m').json()['id']

    after_a_restart = Projects(marcel.conversations.members_dir, marcel.clock)
    project, made_now = after_a_restart.add('ann', given(request='r4nd0m'), [])

    assert (project.id, made_now) == (made, False)
    assert len(after_a_restart.of('ann')) == 1


def test_another_members_same_request_has_nothing_to_do_with_it(marcel: AppDriver) -> None:
    anns, bens = made_with(marcel, 'r4nd0m'), made_with(marcel, 'r4nd0m', BEN)

    assert (anns.status_code, bens.status_code) == (201, 201)
    assert anns.json()['id'] != bens.json()['id']
    assert [one['id'] for one in listed(marcel, BEN)] == [bens.json()['id']]


@pytest.mark.parametrize('request_', ['', 'With-Capitals', 'x' * 41, 'two words', 'é', 5, None, ['r4nd0m']])
def test_a_request_that_is_not_1_to_40_small_letters_or_digits_is_refused(marcel: AppDriver, request_: object) -> None:
    refused = made_with(marcel, request_)

    assert refused.status_code == 422
    assert refused.json() == {'detail': 'request is 1 to 40 small letters or digits'}
    assert listed(marcel) == []


def test_a_request_of_40_characters_is_taken(marcel: AppDriver) -> None:
    assert made_with(marcel, 'x' * 40).status_code == 201


def test_the_request_of_a_project_cannot_be_changed_afterwards(marcel: AppDriver) -> None:
    made = made_with(marcel, 'r4nd0m').json()['id']

    marcel.client.patch(f'/projects/{made}', json={'request': 'other', 'goal': 'New'}, headers=ANN)

    assert made_with(marcel, 'r4nd0m').json()['goal'] == 'New'
    assert made_with(marcel, 'other').status_code == 201


def test_a_members_export_holds_the_request_with_the_rest_of_the_projects_record(
    marcel: AppDriver, tmp_path: Path
) -> None:
    made_with(marcel, 'r4nd0m')

    members = marcel.conversations.members_dir
    export(
        'ann',
        tmp_path / 'out',
        family=marcel.family,
        data=members,
        members=members,
        timezone=ZoneInfo('Europe/Brussels'),
    )

    kept = [
        file for file in (tmp_path / 'out').rglob('*') if file.is_file() and 'r4nd0m' in file.read_text(errors='ignore')
    ]
    assert [file.name for file in kept] == ['projects.json']
