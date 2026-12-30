"""Projects where something goes against the grain: two Macs of which one is off, a stop, a restart, text that
cannot be kept, a Mac that is signed out, two folders with one name (docs/contract.md, "Projects").

The helpers are those of `test_projects.py`.
"""

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Mapping
from contextlib import ExitStack
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel

from marcel_server.config import Settings
from marcel_server.link import DeviceOffError
from marcel_server.projects import MOST_TRIES, Projects
from tests.support import app_driver
from tests.support.app_driver import AppDriver, start_marcel, turn_body
from tests.support.cached_steps import PRICED_MODEL
from tests.support.stand_in_device import StandInDevice
from tests.unit.test_projects import (
    ANN,
    ANNS_PHONE,
    BEN,
    READ_THE_QUOTE,
    _returned_this_turn,  # pyright: ignore[reportPrivateUsage]
    a_mac,
    conversation,
    given,
    lent,
    look,
    new_project,
    notes,
    project,
    projects,
    runs,
    say,
    say_and_hang_up,
    sidekick_does,
    until,
    waits,
)

READ_THE_OTHER = ('read_file', {'folder': 'House plans', 'path': 'quote.txt'})


@pytest.fixture
def quick(marcel: AppDriver) -> AppDriver:
    """A Marcel that tells the devices at once of work done on its own."""
    runs(marcel).seen_within = 0.05
    return marcel


def two_macs(marcel: AppDriver) -> tuple[str, str, str, str]:
    """A project with a folder of each of two Macs: the project, the first Mac's id and token, the other's id."""
    mac, token = a_mac(marcel)
    other, _ = a_mac(marcel, name='Mac mini')
    folders = [
        {'device': mac, 'folder': 'fld_garden_plans', 'name': 'Garden plans'},
        {'device': other, 'folder': 'fld_garden_plans', 'name': 'House plans'},
    ]
    return new_project(marcel, folders=folders), mac, token, other


def tries(marcel: AppDriver, member: str = 'ann') -> list[int]:
    return [one.tries for one in projects(marcel).of(member)[0].waiting]


# MARK: Work that has to wait again


def test_work_that_needs_a_mac_that_is_off_waits_for_that_mac_and_is_not_done_over_and_over(
    quick: AppDriver, tmp_path: Path
) -> None:
    made, mac, token, other = two_macs(quick)
    waits(quick, made, mac)
    [before] = project(quick, made)['waiting']
    sent = sidekick_does(quick, READ_THE_QUOTE, READ_THE_OTHER)

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: project(quick, made)['waiting'] not in ([], [before]))
        asked = len(sent)
        for _ in range(5):
            look(quick)

        # It waits for the Mac that was off, which is off still: nothing more is asked of the model.
        assert project(quick, made)['waiting'] == [{**before, 'device': other}]
        assert len(sent) == asked == 3
        assert notes(quick, made) == []


def test_work_that_has_to_wait_again_is_tried_three_times_and_then_given_up_with_one_line(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    sent = sidekick_does(quick, READ_THE_QUOTE)

    async def off(*_: object) -> dict[str, Any]:
        raise DeviceOffError

    quick.sidekicks.reach.call = off  # type: ignore[method-assign]

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: tries(quick) == [1])
        quick.settle()
        look(quick)
        assert tries(quick) == [2]
        assert notes(quick, made) == []

        look(quick)

        assert project(quick, made)['waiting'] == []
        [note] = notes(quick, made)
        assert note['text'].startswith('This waited for the Mac, and could not be done now that it is on')
        asked = len(sent)
        look(quick)
        assert len(sent) == asked == 6


def test_how_often_something_was_tried_is_kept_and_never_shown(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    waits(marcel, made, mac)
    [waiting] = projects(marcel).of('ann')[0].waiting
    assert projects(marcel).no_longer_waits('ann', made, waiting.id) == waiting
    again = replace(waiting, tries=2)
    assert projects(marcel).wait_again('ann', made, again)

    read_anew = Projects(marcel.conversations.members_dir, marcel.clock)

    assert read_anew.of('ann')[0].waiting == (again,)
    assert not read_anew.wait_again('ann', 'prj_nothing', again)
    assert set(project(marcel, made)['waiting'][0]) == {'id', 'device', 'what', 'since'}


def test_a_mac_whose_tools_were_not_read_yet_is_not_asked_to_do_what_waits(quick: AppDriver) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    sent = sidekick_does(quick, READ_THE_QUOTE)

    # The link is open, and the Mac has not yet said which tools it has.
    with quick.client.websocket_connect('/devices/link', headers={'Authorization': f'Bearer {token}'}):
        until(lambda: project(quick, made)['folders'][0]['on'])
        look(quick)

        assert sent == []
        assert len(project(quick, made)['waiting']) == 1
        assert tries(quick) == [0]


def test_at_the_daily_limit_what_waits_keeps_waiting_and_is_done_once_the_member_can_spend_again(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick, 'ben')
    quick.client.put('/push', json={'address': ANNS_PHONE, 'sandbox': True}, headers=BEN)
    made = new_project(quick, mac, BEN)
    assert projects(quick).wait('ben', made, mac, 'Read the price of the stones')
    [before] = project(quick, made, BEN)['waiting']
    with quick.agent.override(model=FunctionModel(stream_function=quick.model.reply, model_name=PRICED_MODEL)):
        quick.say('ben', 'Hello')
    quick.family.change('ben', daily_budget_usd=Decimal('0.000001'))
    sent = sidekick_does(quick, READ_THE_QUOTE)

    def notes_of_ben() -> list[Any]:
        said = conversation(quick, made, BEN)['messages']
        return [message for message in said if message.get('activityType') == 'job_note']

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: runs(quick)._at_the_limit)  # pyright: ignore[reportPrivateUsage]
        quick.settle()
        # Nothing was asked of the model, nothing is said, and it waits as it did: that was no try.
        assert sent == []
        assert project(quick, made, BEN)['waiting'] == [before]
        assert tries(quick, 'ben') == [0]
        assert notes_of_ben() == []

        # Not tried every minute: a parent raises the limit, and it is still left alone for the hour.
        quick.family.change('ben', daily_budget_usd=Decimal('100'))
        look(quick)
        assert project(quick, made, BEN)['waiting'] == [before]

        quick.clock.passes(hours=1)
        look(quick)

        assert project(quick, made, BEN)['waiting'] == []
        assert len(notes_of_ben()) == 1
    until(lambda: quick.pushed)
    assert quick.pushed[-1][2] == 'Did something you asked for.'


def test_work_that_costs_more_than_one_piece_of_work_may_stops_there_and_says_so_once(tmp_path: Path) -> None:
    with start_marcel(Settings(max_usd_per_job=Decimal('0.000001'))) as marcel:
        runs(marcel).seen_within = 0.05
        mac, token = a_mac(marcel)
        made = new_project(marcel, mac)
        assert projects(marcel).wait('ann', made, mac, 'Read the price of the stones')
        sent = sidekick_does(marcel, READ_THE_QUOTE)
        model = marcel.sidekicks.agent.model
        assert isinstance(model, FunctionModel) and model.stream_function is not None
        marcel.sidekicks.agent.model = FunctionModel(stream_function=model.stream_function, model_name=PRICED_MODEL)

        with lent(tmp_path).linked(marcel.client, token):
            until(lambda: notes(marcel, made))

            # Stopped after its first step, and not tried again: the member's money is not spent three times.
            assert len(sent) == 1
            assert project(marcel, made)['waiting'] == []
            [line] = notes(marcel, made)
            assert line['instruction'] == 'Read the price of the stones'
            assert 'reached the most that one job may spend' in line['text']


# MARK: The member's stop


class Slowly:
    """A sidekick that calls its tools, and then stays mid-sentence."""

    def __init__(self, marcel: AppDriver, *steps: tuple[str, Mapping[str, object]]) -> None:
        self.writing = False

        async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
            returned = _returned_this_turn(messages)
            if len(returned) < len(steps):
                name, arguments = steps[len(returned)]
                yield {0: DeltaToolCall(name=name, json_args=json.dumps(arguments))}
            else:
                yield 'I could not read it, '
                self.writing = True
                await asyncio.Event().wait()

        marcel.sidekicks.agent.model = FunctionModel(stream_function=stream, model_name='sidekick-that-is-slow')

    def stopped_while_writing(self, marcel: AppDriver, project_id: str) -> None:
        with marcel.client.stream(
            'POST', f'/projects/{project_id}/agent', json=turn_body('What do the stones cost?'), headers=ANN
        ) as response:
            assert response.status_code == 200, response.read()
            until(lambda: self.writing)
            assert marcel.client.post(f'/projects/{project_id}/agent/stop', headers=ANN).status_code == 204


def test_after_the_members_stop_the_server_keeps_nothing_to_wait(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)

    Slowly(marcel, READ_THE_QUOTE).stopped_while_writing(marcel, made)

    assert project(marcel, made)['waiting'] == []
    assert conversation(marcel, made)['running'] is False


def test_what_the_sidekick_kept_before_the_stop_stays(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    keeps = ('do_when_on', {'folder': 'Garden plans', 'what': 'Read the price of the stones'})

    Slowly(marcel, READ_THE_QUOTE, keeps).stopped_while_writing(marcel, made)

    assert [one['what'] for one in project(marcel, made)['waiting']] == ['Read the price of the stones']


# MARK: A restart


def test_a_first_message_cut_off_by_a_restart_is_kept_with_a_line_that_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_driver, 'members_folder', lambda: tmp_path)
    with start_marcel() as marcel:
        made = new_project(marcel)
        say_and_hang_up(marcel, made, 'What is the plan?')

        with start_marcel() as restarted:
            so_far = conversation(restarted, made)

    typed, line = so_far['messages']
    assert (typed['role'], typed['content']) == ('user', 'What is the plan?')
    assert line['role'] == 'activity'
    assert 'was cut off by a restart of the home server' in line['content']['text']
    assert so_far['number'] == 2


def test_a_turn_cut_off_by_a_restart_brings_no_deleted_project_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_driver, 'members_folder', lambda: tmp_path)
    with start_marcel() as marcel:
        made = new_project(marcel)
        say_and_hang_up(marcel, made, 'What is the plan?')
        # Gone from the file, as when it was deleted just as the server went down.
        projects(marcel).remove('ann', made)

        with start_marcel() as restarted:
            portal = restarted.client.portal
            assert portal is not None
            assert portal.call(restarted.conversations.of('ann').load, made) is None


# MARK: Text that cannot be kept

HALF = '\ud800'
AS_JSON = {**ANN, 'Content-Type': 'application/json'}


@pytest.mark.parametrize(
    'changed',
    [
        {'name': f'Garden{HALF}'},
        {'goal': f'A terrace{HALF}'},
        {'sidekick': {'name': f'Moss{HALF}', 'avatar': 'frog', 'tone': 'warm', 'model': 'auto'}},
        {'sidekick': {'name': 'Moss', 'avatar': 'frog', 'tone': 'warm', 'model': f'anthropic:claude{HALF}'}},
        {'sidekick': {'name': 'Moss', 'avatar': {'name': 'own-4f2a', 'body': HALF}, 'tone': 'warm', 'model': 'auto'}},
        {'folders': [{'device': 'dev_mac', 'folder': 'fld_garden', 'name': f'Garden{HALF}'}]},
        {'folders': [{'device': 'dev_mac', 'folder': f'fld_{HALF}', 'name': 'Garden'}]},
        {'folders': [{'device': f'dev_{HALF}', 'folder': 'fld_garden', 'name': 'Garden'}]},
    ],
    ids=['name', 'goal', 'sidekick name', 'model', 'recipe', 'folder name', 'folder id', 'device'],
)
def test_half_a_character_in_any_text_of_a_project_is_refused_and_nothing_is_kept(
    marcel: AppDriver, changed: dict[str, Any]
) -> None:
    made = new_project(marcel)
    before = marcel.client.get('/projects', headers=ANN).json()

    # As an app can send it: escaped, which is valid JSON.
    added = marcel.client.post('/projects', content=json.dumps(given(**changed)), headers=AS_JSON)
    patched = marcel.client.patch(f'/projects/{made}', content=json.dumps(changed), headers=AS_JSON)

    assert (added.status_code, patched.status_code) == (422, 422), (added.text, patched.text)
    after = marcel.client.get('/projects', headers=ANN)
    assert after.status_code == 200
    assert after.json() == before
    assert Projects(marcel.conversations.members_dir, marcel.clock).of('ann') == projects(marcel).of('ann')


def test_what_waits_holds_no_half_character_either(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)

    assert not projects(marcel).wait('ann', made, mac, f'Read the quote{HALF}')
    assert project(marcel, made)['waiting'] == []


@pytest.mark.parametrize(
    'recipe',
    [
        '{"name": "own-4f2a", "body": ' + '[' * 9000 + ']' * 9000 + '}',
        '{"name": "own-4f2a", "body": ' + '[' * 33 + ']' * 33 + '}',
        '{"name": "own-4f2a", "size": 1e999}',
        '{"name": "own-4f2a", "size": NaN}',
        '{"name": "own-4f2a", "size": -Infinity}',
    ],
    ids=['nested 9000 deep', 'nested one too deep', 'a number too large', 'not a number', 'infinity'],
)
def test_a_recipe_that_is_not_plain_json_is_refused_for_a_sidekick_and_for_the_assistant(
    marcel: AppDriver, recipe: str
) -> None:
    sidekick = '{"name": "Moss", "tone": "warm", "model": "auto", "avatar": ' + recipe + '}'
    a_project = '{"name": "Garden", "goal": "", "folders": [], "sidekick": ' + sidekick + '}'

    for_a_sidekick = marcel.client.post('/projects', content=a_project, headers=AS_JSON)
    for_the_assistant = marcel.client.patch('/assistant', content='{"avatar": ' + recipe + '}', headers=AS_JSON)

    assert (for_a_sidekick.status_code, for_the_assistant.status_code) == (422, 422)
    assert marcel.client.get('/projects', headers=ANN).json() == {'projects': []}
    assert marcel.client.get('/conversation', headers=ANN).json()['assistant']['avatar'] is None


@pytest.mark.parametrize('change', [{'name': f'Juno{HALF}'}, {'avatar': {'name': 'own-4f2a', 'body': HALF}}])
def test_half_a_character_in_a_text_of_the_assistant_is_refused(marcel: AppDriver, change: dict[str, Any]) -> None:
    answer = marcel.client.patch('/assistant', content=json.dumps(change), headers=AS_JSON)

    assert answer.status_code == 422, answer.text
    assert marcel.client.get('/conversation', headers=ANN).json()['assistant'] == {
        'name': 'Marcel',
        'tone': 'plain',
        'avatar': None,
    }


def test_a_provider_with_a_hyphen_in_its_name_is_taken(marcel: AppDriver) -> None:
    sidekick = {'name': 'Moss', 'avatar': 'frog', 'tone': 'warm', 'model': 'google-gla:gemini-3-pro'}

    made = new_project(marcel, sidekick=sidekick)

    assert project(marcel, made)['sidekick']['model'] == 'google-gla:gemini-3-pro'
    for wrong in ('Google:gemini', '-gla:gemini', ':gemini', 'google-gla:', 'google gla:gemini'):
        refused = marcel.client.post('/projects', json=given(sidekick={**sidekick, 'model': wrong}), headers=ANN)
        assert refused.status_code == 422, wrong


# MARK: A Mac that is signed out


def test_a_mac_that_is_signed_out_is_taken_out_of_the_projects_with_a_line_for_what_waited(quick: AppDriver) -> None:
    made, mac, _, other = two_macs(quick)
    untouched = new_project(quick, other)
    waits(quick, made, mac, 'Read the garden quote')
    waits(quick, made, other, 'Read the house quote')

    assert quick.client.delete(f'/devices/{mac}', headers=ANN).status_code == 204

    until(lambda: len(project(quick, made)['folders']) == 1)
    assert [folder['device'] for folder in project(quick, made)['folders']] == [other]
    assert [one['what'] for one in project(quick, made)['waiting']] == ['Read the house quote']
    until(lambda: notes(quick, made))
    assert notes(quick, made) == [
        {
            'instruction': 'Read the garden quote',
            'text': 'This waited for a Mac that is signed out since, so it waits no longer: Read the garden quote',
        }
    ]
    assert len(project(quick, untouched)['folders']) == 1
    assert quick.pushed == []


def test_a_mac_signed_out_by_the_owners_command_is_taken_out_at_the_next_look(quick: AppDriver) -> None:
    made, mac, _, other = two_macs(quick)

    assert quick.family.sign_out('ann', mac) is not None
    look(quick)

    assert [folder['device'] for folder in project(quick, made)['folders']] == [other]
    # Nothing waited for it, so nothing is said.
    assert conversation(quick, made)['messages'] == []


def test_a_signed_out_mac_does_not_stand_in_the_way_of_a_change(quick: AppDriver) -> None:
    made, mac, _, other = two_macs(quick)
    third, _ = a_mac(quick, name='Mac Studio')
    assert quick.family.sign_out('ann', mac) is not None
    # The app still has the old list, and sends it with one folder more, before the server looked.
    sent = [
        *[{key: folder[key] for key in ('device', 'folder', 'name')} for folder in project(quick, made)['folders']],
        {'device': third, 'folder': 'fld_attic', 'name': 'Attic'},
    ]
    assert [folder['device'] for folder in sent] == [mac, other, third]

    answer = quick.client.patch(f'/projects/{made}', json={'folders': sent}, headers=ANN)

    assert answer.status_code == 200, answer.text
    assert [folder['device'] for folder in answer.json()['folders']] == [other, third]
    # A new project gets no such leave: there it is a mistake.
    assert quick.client.post('/projects', json=given(mac), headers=ANN).status_code == 422


def test_a_mac_is_not_taken_out_while_the_sidekick_answers_and_is_at_the_next_look(quick: AppDriver) -> None:
    made, mac, _, other = two_macs(quick)
    waits(quick, made, mac, 'Read the garden quote')
    say_and_hang_up(quick, made, 'What is the plan?')
    assert quick.family.sign_out('ann', mac) is not None

    look(quick)
    assert len(project(quick, made)['folders']) == 2

    quick.let_marcel_finish()
    until(lambda: not conversation(quick, made)['running'])
    look(quick)

    assert [folder['device'] for folder in project(quick, made)['folders']] == [other]
    assert len(notes(quick, made)) == 1
    assert projects(quick).without_devices('ann', 'prj_nothing', []) == []


# MARK: Two folders with one name


def test_two_folders_with_one_name_are_told_apart_by_their_mac(marcel: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(marcel, name='MacBook')
    other, others_token = a_mac(marcel, name='Mac mini')
    folders = [
        {'device': mac, 'folder': 'fld_documents', 'name': 'Documents'},
        {'device': other, 'folder': 'fld_documents', 'name': 'Documents'},
        {'device': other, 'folder': 'fld_garden_plans', 'name': 'Garden plans'},
    ]
    made = new_project(marcel, folders=folders)
    (tmp_path / 'first').mkdir()
    (tmp_path / 'second').mkdir()
    (tmp_path / 'first' / 'note.txt').write_text('On the MacBook\n')
    (tmp_path / 'second' / 'note.txt').write_text('On the Mac mini\n')
    first = StandInDevice(folders={'Documents': tmp_path / 'first'})
    second = StandInDevice(folders={'Documents': tmp_path / 'second'})
    sidekick_does(
        marcel,
        ('read_file', {'folder': 'Documents (Mac mini)', 'path': 'note.txt'}),
        ('read_file', {'folder': 'Documents (MacBook)', 'path': 'note.txt'}),
        ('read_file', {'folder': 'Documents', 'path': 'note.txt'}),
        ('read_file', {'folder': 'fld_documents', 'path': 'note.txt'}),
        ('read_file', {'folder': 'fld_garden_plans', 'path': 'note.txt'}),
    )

    with first.linked(marcel.client, token), second.linked(marcel.client, others_token):
        until(lambda: all(folder['on'] for folder in project(marcel, made)['folders']))
        reply = say(marcel, made, 'What do the notes say?')

    from_the_mini, from_the_macbook, by_the_bare_name, by_the_id, by_an_id_of_one = reply.removeprefix('Got: ').split(
        ' | '
    )
    assert 'On the Mac mini' in from_the_mini
    assert 'On the MacBook' in from_the_macbook
    its_folders = 'Its folders: "Documents (MacBook)", "Documents (Mac mini)", "Garden plans".'
    assert by_the_bare_name == f'This project has no folder named "Documents". {its_folders}'
    assert by_the_id == f'This project has no folder named "fld_documents". {its_folders}'
    # An id only one folder has still names it: the Mac was asked, and refused what it does not lend.
    assert by_an_id_of_one.startswith('The device refused')
    assert (first.calls, second.calls) == (['read_file'], ['read_file', 'read_file'])


def test_two_folders_with_one_name_on_macs_with_one_name_are_numbered(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    other, _ = a_mac(marcel)
    folders = [
        {'device': mac, 'folder': 'fld_documents', 'name': 'Documents'},
        {'device': other, 'folder': 'fld_documents', 'name': 'Documents'},
    ]
    made = new_project(marcel, folders=folders)

    say(marcel, made, 'Hello')

    instructions, _ = marcel.model.sent[-1]
    assert instructions is not None
    assert 'by the names your tools take: "Documents (MacBook)", "Documents (MacBook) 2"' in instructions


# MARK: A restart while what waits is being done


class Held:
    """A sidekick that stays at its first step until it is let go, and then answers."""

    def __init__(self, marcel: AppDriver) -> None:
        self.asked = 0
        self.go_on = threading.Event()

        async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
            self.asked += 1
            while not self.go_on.is_set():
                await asyncio.sleep(0.01)
            yield 'The stones cost 40 euros.'

        marcel.sidekicks.agent.model = FunctionModel(stream_function=stream, model_name='sidekick-that-is-held')


@pytest.mark.parametrize('ended', ['killed', 'stopped'])
def test_what_waits_is_not_lost_when_the_server_restarts_while_it_is_being_done(
    ended: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, garden = tmp_path / 'members', tmp_path / 'garden'
    kept.mkdir()
    garden.mkdir()
    monkeypatch.setattr(app_driver, 'members_folder', lambda: kept)
    # The family too: the Mac is the same one after the restart.
    family = app_driver.family_file(app_driver.FAMILY)
    monkeypatch.setattr(app_driver, 'family_file', lambda members: family)
    with ExitStack() as before:
        marcel = before.enter_context(start_marcel())
        mac, token = a_mac(marcel)
        made = new_project(marcel, mac)
        waits(marcel, made, mac)
        held = Held(marcel)
        before.enter_context(lent(garden).linked(marcel.client, token))
        until(lambda: held.asked)
        # It is still waiting, for an app too, and this try is counted before it ends.
        assert [one['what'] for one in project(marcel, made)['waiting']] == ['Read the price of the stones']
        assert tries(marcel) == [1]
        if ended == 'stopped':
            before.close()

        with start_marcel() as restarted:
            runs(restarted).seen_within = 0.05
            assert [one['what'] for one in project(restarted, made)['waiting']] == ['Read the price of the stones']
            assert notes(restarted, made) == []
            assert tries(restarted) == [1]

            sent = sidekick_does(restarted, READ_THE_QUOTE)
            with lent(garden).linked(restarted.client, token):
                until(lambda: notes(restarted, made))

                assert project(restarted, made)['waiting'] == []
                [line] = notes(restarted, made)
                assert line['text'].startswith('Got: ')
                assert len(sent) == 2


def test_work_that_ended_the_server_three_times_is_given_up_with_one_line_and_not_tried_again(
    quick: AppDriver, tmp_path: Path
) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    [waiting] = projects(quick).of('ann')[0].waiting
    assert projects(quick).waits_as('ann', made, replace(waiting, tries=MOST_TRIES))
    sent = sidekick_does(quick, READ_THE_QUOTE)

    with lent(tmp_path).linked(quick.client, token):
        until(lambda: notes(quick, made))
        quick.settle()

    assert sent == []
    assert project(quick, made)['waiting'] == []
    [line] = notes(quick, made)
    assert 'could not be done now that it is on: Read the price of the stones' in line['text']


def test_a_line_kept_just_before_a_restart_is_not_written_a_second_time(quick: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    [waiting] = projects(quick).of('ann')[0].waiting
    sent = sidekick_does(quick, READ_THE_QUOTE)
    with lent(tmp_path).linked(quick.client, token):
        until(lambda: notes(quick, made))
        until(lambda: project(quick, made)['waiting'] == [])
        asked = len(sent)
        # As it is when the server stops between keeping the line and taking out what waited.
        assert projects(quick).wait_again('ann', made, replace(waiting, tries=1))

        look(quick)

        assert project(quick, made)['waiting'] == []
        assert len(notes(quick, made)) == 1
        assert len(sent) == asked


def test_what_the_member_takes_away_while_it_is_being_done_is_not_written(quick: AppDriver, tmp_path: Path) -> None:
    mac, token = a_mac(quick)
    made = new_project(quick, mac)
    waits(quick, made, mac)
    held = Held(quick)
    with lent(tmp_path).linked(quick.client, token):
        until(lambda: held.asked)
        [waiting] = project(quick, made)['waiting']
        assert quick.client.delete(f'/projects/{made}/waiting/{waiting["id"]}', headers=ANN).status_code == 204

        held.go_on.set()
        until(lambda: not runs(quick).turns.running(made))
        quick.settle()

    assert project(quick, made)['waiting'] == []
    assert notes(quick, made) == []
    assert quick.pushed == []


def test_what_the_member_took_away_is_not_brought_back_by_work_that_would_wait_on(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    waits(marcel, made, mac)
    [waiting] = projects(marcel).of('ann')[0].waiting
    assert projects(marcel).no_longer_waits('ann', made, waiting.id) == waiting

    assert not projects(marcel).waits_as('ann', made, replace(waiting, tries=1))
    assert projects(marcel).tried('ann', made, waiting.id) is None

    assert project(marcel, made)['waiting'] == []
