"""The marcel-server the app is tried against on the laptop (APP-TEST-1): the real backend, the scripted model."""

import asyncio
import json
import secrets
import shlex
import time
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import AgentInfo

from marcel_server.family import FamilyFile
from tests.support.app_driver import (
    AN_IPHONE,
    PATIENCE,
    events_in,
    move_the_loops_clock,
    nothing_else_moves,
    reply_text,
    turn_body,
)
from tests.support.stand_in_backend import HELD, PHONE_SAID, PUSHED, HeldBack, _came_of, add_mac, main, start
from tests.support.stand_in_device import StandInDevice, read_arguments


def test_pairs_a_phone_and_answers_with_the_scripted_model(tmp_path: Path) -> None:
    app, link = start(tmp_path, port=7466)
    address, _, code = link.partition('/pair#')
    assert address == 'http://127.0.0.1:7466'
    with TestClient(app) as client:
        paired = client.post('/pair', json={'code': code, 'device': AN_IPHONE})
        assert paired.status_code == 200, paired.text
        token = paired.json()['token']
        first = client.post('/agent', json=turn_body('Hello'), headers={'Authorization': f'Bearer {token}'})
        second = client.post('/agent', json=turn_body('And again'), headers={'Authorization': f'Bearer {token}'})
    assert reply_text(first.text) == 'Heard 1. Last: Hello'
    assert reply_text(second.text) == 'Heard 2. Last: And again'


def test_a_notification_is_written_down_for_the_phone_that_did_not_show_the_reply(tmp_path: Path) -> None:
    """MAR-306: two phones of Tess, each with its own address; the one that showed the reply is not told."""
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        phone = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        code = FamilyFile(tmp_path / 'family.json').another_phone('tess')
        ipad = client.post('/pair', json={'code': code, 'device': AN_IPHONE}).json()['token']
        for token, address in ((phone, 'a1' * 32), (ipad, 'b2' * 32)):
            given = client.put('/push', json={'address': address, 'sandbox': True}, headers=_bearer(token))
            assert given.status_code == 204
        # The stand-in goes by the real clock: with quiet hours this would be without sound every night.
        version = client.get('/settings/mine', headers=_bearer(phone)).json()['version']
        off = client.patch(
            '/settings/mine', json={'version': version, 'changes': {'quiet_hours': 'off'}}, headers=_bearer(phone)
        )
        assert off.status_code == 200, off.text
        shown = client.post('/agent', json=turn_body('Hello'), headers=_bearer(phone)).text
        [run_id] = [event['runId'] for event in events_in(shown) if event['type'] == 'RUN_STARTED']
        assert client.post('/agent/seen', json={'runId': run_id}, headers=_bearer(phone)).status_code == 204
        deadline = time.monotonic() + 30
        while not (tmp_path / PUSHED).exists():
            assert time.monotonic() < deadline, 'nothing was written down'
            time.sleep(0.1)
    assert [json.loads(line) for line in (tmp_path / PUSHED).read_text().splitlines()] == [
        {'address': 'b2' * 32, 'sandbox': True, 'title': 'Marcel', 'body': 'Answered your message.', 'sound': True}
    ]


def _bearer(token: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {token}'}


def test_the_family_is_one_member_called_tess_whose_marcel_has_no_avatar_yet(tmp_path: Path) -> None:
    start(tmp_path, port=7466)
    [member] = json.loads((tmp_path / 'family.json').read_text())
    assert (member['name'], member['role']) == ('Tess', 'owner')
    assert member['assistant'] == {'name': 'Marcel', 'tone': 'plain', 'avatar': None, 'changes': 0}


def test_a_new_start_makes_a_new_family_in_an_empty_folder(tmp_path: Path) -> None:
    start(tmp_path, port=7466)
    with pytest.raises(FileExistsError):
        start(tmp_path, port=7466)


def test_no_model_named_in_the_shell_is_ever_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A shell that loaded the family's settings names real models; the stand-in backend uses none of them, side chats
    included."""
    for setting in ('MARCEL_MODEL', 'MARCEL_FALLBACK_MODEL', 'MARCEL_SIDE_CHAT_MODEL', 'MARCEL_JOB_MODEL'):
        monkeypatch.setenv(setting, 'anthropic:claude-opus-5-5')
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        side_chat = client.post('/side-chats', headers=headers).json()['id']
        on_the_side = client.post(f'/side-chats/{side_chat}/agent', json=turn_body('Hi'), headers=headers)
        main_turn = client.post('/agent', json=turn_body('Hello'), headers=headers)
    assert events_in(on_the_side.text)[-1]['type'] == 'RUN_FINISHED'
    assert reply_text(main_turn.text) == 'Heard 1. Last: Hello'


def test_a_side_chat_answers_as_the_scripted_model_and_asks_the_phone_for_nothing(tmp_path: Path) -> None:
    """BAR-1: a side chat is answered by the scripted model too, not by the library's stand-in that calls every tool."""
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        side_chat = client.post('/side-chats', headers=headers).json()['id']
        on_the_side = client.post(
            f'/side-chats/{side_chat}/agent', json=turn_body('Is it dry where I am'), headers=headers
        )
    assert reply_text(on_the_side.text) == 'Heard 1. Last: Is it dry where I am'
    assert [event for event in events_in(on_the_side.text) if event['type'].startswith('TOOL_CALL')] == []


def test_a_note_added_from_outside_is_in_the_conversation_of_a_running_backend(tmp_path: Path) -> None:
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        client.post('/agent', json=turn_body('Hello'), headers=headers)
        main(['--folder', str(tmp_path), '--add-note', 'The bins go out tonight.'], serve=never)
        *_, last = client.get('/conversation', headers=headers).json()['messages']
        after = client.post('/agent', json=turn_body('And again'), headers=headers)
    assert last['activityType'] == 'job_note'
    assert last['content']['text'] == 'The bins go out tonight.'
    assert reply_text(after.text) == 'Heard 2. Last: And again'


def test_it_asks_the_phone_where_it_is_and_takes_the_answer_later(tmp_path: Path) -> None:
    """MAR-119: so the app can be tried on a question about the place."""
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        client.post('/agent', json=turn_body('Is it dry where I am'), headers=headers)
        [call] = client.get('/conversation', headers=headers).json()['messages'][-1]['toolCalls']
        answer = turn_body('')
        answer['messages'] = [{'id': 'a', 'role': 'tool', 'toolCallId': call['id'], 'content': '{"place": "Gent"}'}]
        answered = client.post('/agent', json=answer, headers=headers)
    assert call['function'] == {'name': 'phone_location', 'arguments': '{}'}
    assert reply_text(answered.text) == 'Heard 1. Last: Is it dry where I am'
    assert (tmp_path / PHONE_SAID).read_text() == '{"place":"Gent"}\n'


def test_it_asks_the_phone_for_the_calendar_and_takes_the_answer_later(tmp_path: Path) -> None:
    """MAR-113: the app reads the open question from the conversation, and answers it when it can."""
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        client.post('/agent', json=turn_body('What is in my calendar'), headers=headers)
        message, waiting = client.get('/conversation', headers=headers).json()['messages']
        [call] = waiting['toolCalls']
        answer = turn_body('')
        answer['messages'] = [{'id': 'a', 'role': 'tool', 'toolCallId': call['id'], 'content': '{"events": []}'}]
        answered = client.post('/agent', json=answer, headers=headers)
        after = client.get('/conversation', headers=headers).json()['messages']
    assert call['function'] == {'name': 'phone_calendar', 'arguments': '{}'}
    assert reply_text(answered.text) == 'Heard 1. Last: What is in my calendar'
    assert [said['role'] for said in after] == ['user', 'assistant', 'tool', 'assistant']
    assert after[0] == message


ANNA = {
    'people': [
        {'name': 'Anna Peeters', 'phones': [{'label': 'mobile', 'number': '+32 470 12 34 56'}], 'mails': []},
    ]
}


def _answer(client: TestClient, headers: dict[str, str], content: str) -> tuple[str, dict[str, Any]]:
    """The phone answers the question the conversation ends with. Gives the answer's stream, and the conversation."""
    [call] = client.get('/conversation', headers=headers).json()['messages'][-1]['toolCalls']
    answer = turn_body('')
    answer['messages'] = [{'id': 'a', 'role': 'tool', 'toolCallId': call['id'], 'content': content}]
    answered = client.post('/agent', json=answer, headers=headers)
    return answered.text, call


def test_text_someone_finds_them_in_the_contacts_then_hands_off_the_message(tmp_path: Path) -> None:
    """MAR-231: the find-then-hand-off journey. The phone gets both questions; the member sends, so the answer comes as
    always once the phone has opened the message."""
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        client.post('/agent', json=turn_body('Text Anna I am late'), headers=headers)
        found, find = _answer(client, headers, json.dumps(ANNA))
        answered, hand_off = _answer(client, headers, '{"opened":"message"}')
    assert find['function'] == {'name': 'phone_contacts', 'arguments': '{"name":"Anna"}'}
    assert [event['toolCallName'] for event in events_in(found) if event['type'] == 'TOOL_CALL_START'] == [
        'phone_hand_off'
    ]
    assert hand_off['function']['name'] == 'phone_hand_off'
    assert json.loads(hand_off['function']['arguments']) == {
        'kind': 'message',
        'to': '+32 470 12 34 56',
        'text': 'I am late',
    }
    assert reply_text(answered) == 'Heard 1. Last: Text Anna I am late'
    assert (tmp_path / PHONE_SAID).read_text() == json.dumps(ANNA, separators=(',', ':')) + '\n{"opened":"message"}\n'


@pytest.mark.parametrize(
    'phone_says',
    [
        '{"error":"The member has not allowed Marcel to see their contacts."}',
        '{"people":[]}',
        '{"people":[{"name":"Anna Peeters","phones":[],"mails":["anna@example.com"]}]}',
    ],
)
def test_without_a_number_to_text_it_answers_at_once(tmp_path: Path, phone_says: str) -> None:
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        client.post('/agent', json=turn_body('Text Anna I am late'), headers=headers)
        answered, _ = _answer(client, headers, phone_says)
    assert reply_text(answered) == 'Heard 1. Last: Text Anna I am late'
    assert (tmp_path / PHONE_SAID).read_text() == phone_says + '\n'


def test_find_someone_asks_the_contacts_by_the_name_typed(tmp_path: Path) -> None:
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        client.post('/agent', json=turn_body('Find Anna'), headers=headers)
        answered, find = _answer(client, headers, json.dumps(ANNA))
    assert find['function'] == {'name': 'phone_contacts', 'arguments': '{"name":"Anna"}'}
    assert reply_text(answered) == 'Heard 1. Last: Find Anna'


def test_an_answer_is_held_back_as_long_as_the_file_says(tmp_path: Path) -> None:
    app, link = start(tmp_path, port=7466)
    held = tmp_path / HELD
    held.write_text('0\n')
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        headers = {'Authorization': f'Bearer {token}'}
        with ThreadPoolExecutor() as phone:
            asked = phone.submit(client.post, '/agent', json=turn_body('Hello'), headers=headers)
            for pieces in ('1\n', None):
                _wait_until_running(client, headers)
                # A held answer cannot end; the pause only gives an answer that is not held time to end.
                time.sleep(0.3)
                assert not asked.done()
                assert client.get('/conversation', headers=headers).json()['running'] is True
                held.unlink() if pieces is None else held.write_text(pieces)
            answer = asked.result(timeout=PATIENCE)
    assert reply_text(answer.text) == 'Heard 1. Last: Hello'


def _wait_until_running(client: TestClient, headers: dict[str, str]) -> None:
    """Waits until the backend shows the turn as running: the phone's request has reached the turn, however long
    that took on a busy machine. Fails after the patience (`PATIENCE`), when it never does."""
    deadline = time.monotonic() + PATIENCE
    while not client.get('/conversation', headers=headers).json()['running']:
        assert time.monotonic() < deadline, 'the turn never showed as running'
        time.sleep(0.01)


@pytest.mark.anyio
async def test_the_file_says_how_many_pieces_of_an_answer_may_come(tmp_path: Path) -> None:
    file = tmp_path / HELD
    info = AgentInfo(
        function_tools=[], allow_text_output=True, output_tools=[], model_settings=None,
        model_request_parameters=ModelRequestParameters(), instructions=None,
    )  # fmt: skip
    for says, comes in (('', 0), ('0', 0), ('1', 1)):
        file.write_text(says)
        answer = HeldBack(tmp_path).reply([ModelRequest(parts=[UserPromptPart('Hello')])], info)
        came = [await asyncio.wait_for(anext(answer), PATIENCE) for _ in range(comes)]
        assert came == ['Heard 1. '][:comes]
        assert not await _comes_while_the_file_stays(answer), f'a piece came while the file said {says!r}'


async def _comes_while_the_file_stays(answer: AsyncIterator[str]) -> bool:
    """Whether the answer's next piece comes while the file stays as it is. The held answer looks at the file again
    and again: the loop's clock is moved on past many of its looks, so how slow the machine is decides nothing."""
    next_piece = asyncio.ensure_future(anext(answer))
    for _ in range(20):
        await nothing_else_moves()
        move_the_loops_clock(1)
    await nothing_else_moves()
    came = next_piece.done()
    next_piece.cancel()
    return came


def test_a_note_needs_the_folder_of_a_backend(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(['--add-note', 'The bins go out tonight.'], serve=never)
    assert '--add-note needs --folder' in capsys.readouterr().err


def never(*_: object, **__: object) -> None:
    raise AssertionError('it served')


Served = list[tuple[object, str, int]]


def serve_into(served: Served) -> Callable[..., None]:
    return lambda app, host, port: served.append((app, host, port))


def test_main_prints_the_link_and_serves_on_this_machine_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    served: Served = []
    main(['--port', '7499', '--folder', str(tmp_path)], serve=serve_into(served))
    [(_, host, port)] = served
    assert (host, port) == ('127.0.0.1', 7499)
    out = capsys.readouterr().out
    link = out.split('\n')[0].removeprefix('Pair the app with: ')
    assert link.startswith('http://127.0.0.1:7499/pair#')
    assert out == f'Pair the app with: {link}\nIts data is in {tmp_path}\n'
    assert (tmp_path / 'family.json').exists()


def test_main_serves_on_7466_in_a_new_folder_that_goes_when_it_stops(capsys: pytest.CaptureFixture[str]) -> None:
    folders: list[Path] = []

    def serve(app: object, host: str, port: int) -> None:
        assert port == 7466
        folder = Path(capsys.readouterr().out.split('Its data is in ')[1].strip())
        assert folder.name.startswith('marcel-stand-in-')
        [member] = json.loads((folder / 'family.json').read_text())
        assert member['name'] == 'Tess'
        folders.append(folder)

    main([], serve=serve)
    [folder] = folders
    assert not folder.exists()


def test_whoever_asks_the_stand_in_for_an_avatar_gets_the_contracts_frog(tmp_path: Path) -> None:
    app, link = start(tmp_path, port=7466)
    with TestClient(app) as client:
        token = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        asked = {'request': 'try1', 'words': 'a grey mouse with a red bow'}

        drawn = client.post('/avatar-drawings', json=asked, headers={'Authorization': f'Bearer {token}'})

    assert drawn.status_code == 201, drawn.text
    assert drawn.json()['recipe']['words'] == 'a green frog with a scarf'


# MARK: A sidekick that reads a file in a lent folder


class _Garden:
    """Tess's phone, a Mac that lends "Garden plans" with a quote in it, and a project with that folder."""

    def __init__(self, client: TestClient, app: FastAPI, link: str, folder: Path, lent: Path) -> None:
        self.client = client
        self.runs = app.state.project_runs
        phone = client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE}).json()['token']
        self.headers = {'Authorization': f'Bearer {phone}'}
        said = add_mac(folder, 'MacBook')
        self.mac = said.split('Its id: ')[1].splitlines()[0]
        self.token = said.split('Its app token: ')[1].splitlines()[0]
        lent.mkdir()
        (lent / 'quote.txt').write_text('Stones: 40 euros a square metre\nSand: 12 euros\n')
        (lent / 'keys.pem').write_text('nobody reads this')
        self.device = StandInDevice(folders={'Garden plans': lent})
        made = client.post(
            '/projects',
            json={
                'name': 'Garden',
                'goal': 'A new terrace',
                'sidekick': {'name': 'Moss', 'avatar': 'frog', 'tone': 'warm', 'model': 'auto'},
                'folders': [{'device': self.mac, 'folder': 'fld_garden_plans', 'name': 'Garden plans'}],
            },
            headers=self.headers,
        )
        assert made.status_code == 201, made.text
        self.project = made.json()['id']

    def say(self, text: str) -> str:
        answer = self.client.post(f'/projects/{self.project}/agent', json=turn_body(text), headers=self.headers)
        assert answer.status_code == 200, answer.text
        return reply_text(answer.text)

    def can_be_asked(self) -> None:
        _until(lambda: self.runs.ready(self.mac))

    def waiting(self) -> list[str]:
        shown = self.client.get(f'/projects/{self.project}', headers=self.headers).json()
        return [one['what'] for one in shown['waiting']]

    def said(self) -> list[str]:
        """Every line of the project's conversation, the member's and the sidekick's."""
        shown = self.client.get(f'/projects/{self.project}/conversation', headers=self.headers).json()
        return [str(message.get('text', message)) for message in shown['messages']]


def _until(holds: Callable[[], object]) -> None:
    deadline = time.monotonic() + 30
    while not holds():
        assert time.monotonic() < deadline, 'it did not come to hold'
        time.sleep(0.02)


def test_with_the_mac_on_the_sidekick_reads_the_file_the_message_names(tmp_path: Path) -> None:
    app, link = start(tmp_path / 'data', port=7466)
    with TestClient(app) as client:
        garden = _Garden(client, app, link, tmp_path / 'data', tmp_path / 'lent')
        with garden.device.linked(client, garden.token):
            garden.can_be_asked()

            assert garden.say('How much are the stones in quote.txt?') == (
                'quote.txt says: Stones: 40 euros a square metre'
            )
            assert garden.device.calls == ['read_file']
            # Anything else is answered as in the main conversation.
            assert garden.say('Thank you') == 'Heard 2. Last: Thank you'
            assert garden.device.calls == ['read_file']
            assert garden.waiting() == []


def test_with_the_mac_off_the_reading_waits_and_is_done_once_when_the_mac_is_back(tmp_path: Path) -> None:
    app, link = start(tmp_path / 'data', port=7466)
    with TestClient(app) as client:
        garden = _Garden(client, app, link, tmp_path / 'data', tmp_path / 'lent')

        assert garden.say('How much are the stones in quote.txt?') == (
            'Garden plans is on a Mac that is off. I read quote.txt once it is on.'
        )
        assert garden.waiting() == ['Read quote.txt']
        before = len(garden.said())

        with garden.device.linked(client, garden.token):
            _until(lambda: garden.waiting() == [] and len(garden.said()) > before)
            # Nothing more comes of it: one answer, and nothing waits.
            time.sleep(0.5)

        assert garden.waiting() == []
        assert len(garden.said()) == before + 1
        assert 'quote.txt says: Stones: 40 euros a square metre' in garden.said()[-1]
        assert garden.device.calls == ['read_file']


def test_a_file_that_is_not_there_or_that_the_mac_refuses_is_told_in_the_tools_own_sentence(tmp_path: Path) -> None:
    app, link = start(tmp_path / 'data', port=7466)
    with TestClient(app) as client:
        garden = _Garden(client, app, link, tmp_path / 'data', tmp_path / 'lent')
        with garden.device.linked(client, garden.token):
            garden.can_be_asked()

            missing = garden.say('What is in plans/nothing.txt?')
            refused = garden.say('Read keys.pem for me')

    assert garden.device.calls == ['read_file', 'read_file']
    assert missing == 'The device refused: Error executing tool read_file: There is no file at that path.'
    assert refused == 'The device refused: Error executing tool read_file: That file holds secrets.'
    assert garden.waiting() == []


def test_a_project_without_a_folder_and_a_message_without_a_file_are_answered_as_always(tmp_path: Path) -> None:
    app, link = start(tmp_path / 'data', port=7466)
    with TestClient(app) as client:
        garden = _Garden(client, app, link, tmp_path / 'data', tmp_path / 'lent')
        bare = client.post(
            '/projects',
            json={'name': 'Bare', 'goal': '', 'sidekick': {'name': 'Moss', 'avatar': 'frog'}, 'folders': []},
            headers=garden.headers,
        ).json()['id']
        answer = client.post(f'/projects/{bare}/agent', json=turn_body('Read quote.txt'), headers=garden.headers)

        assert reply_text(answer.text) == 'Heard 1. Last: Read quote.txt'
        assert garden.say('Hello. How are you') == 'Heard 1. Last: Hello. How are you'


def test_a_sidekicks_answer_about_a_file_is_held_back_as_long_as_the_file_says(tmp_path: Path) -> None:
    app, link = start(tmp_path / 'data', port=7466)
    (tmp_path / 'data' / HELD).write_text('0')
    with TestClient(app) as client:
        garden = _Garden(client, app, link, tmp_path / 'data', tmp_path / 'lent')
        with ThreadPoolExecutor() as pool:
            answer = pool.submit(garden.say, 'How much are the stones in quote.txt?')
            _until(lambda: garden.waiting() == ['Read quote.txt'])
            time.sleep(0.3)
            assert not answer.done()
            (tmp_path / 'data' / HELD).unlink()

            assert answer.result(timeout=30) == 'Garden plans is on a Mac that is off. I read quote.txt once it is on.'


def test_a_mac_is_let_in_from_the_command_line_once_a_phone_is_paired(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app, link = start(tmp_path, port=7466)

    with pytest.raises(SystemExit):
        main(['--folder', str(tmp_path), '--add-mac', 'MacBook'])
    assert 'Pair the app first' in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(['--add-mac', 'MacBook'])
    assert '--add-mac needs --folder' in capsys.readouterr().err

    with TestClient(app) as client:
        client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE})
        main(['--folder', str(tmp_path), '--add-mac', 'MacBook', '--port', '7470'])
        said = capsys.readouterr().out
        token = said.split('Its app token: ')[1].splitlines()[0]
        devices = client.get('/devices', headers={'Authorization': f'Bearer {token}'}).json()['devices']

    [mac] = [device for device in devices if device['kind'] == 'mac']
    assert mac['name'] == 'MacBook'
    assert f'Its id: {mac["id"]}\n' in said
    assert (
        f'  uv run python -m tests.support.stand_in_device --server http://127.0.0.1:7470 --token={token} '
        '--kind mac --folder <a folder>\n'
    ) in said


def test_the_line_it_prints_starts_the_stand_in_device_also_when_the_token_begins_with_a_dash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token is random letters, digits, `-` and `_`: about one in sixty-four begins with a dash. As a word of its
    own after `--token` the stand-in device took that for an option and stopped, so the Mac never came on."""
    app, link = start(tmp_path, port=7466)

    with TestClient(app) as client:
        client.post('/pair', json={'code': link.partition('#')[2], 'device': AN_IPHONE})
        monkeypatch.setattr(secrets, 'token_urlsafe', lambda: '-Zq_x7-a-made-up-token-that-begins-with-a-dash')
        main(['--folder', str(tmp_path), '--add-mac', 'MacBook', '--port', '7470'])
        monkeypatch.undo()
        said = capsys.readouterr().out
        token = said.split('Its app token: ')[1].splitlines()[0]
        devices = client.get('/devices', headers={'Authorization': f'Bearer {token}'}).json()['devices']

    assert token.startswith('-')
    assert [device['name'] for device in devices if device['kind'] == 'mac'] == ['MacBook']
    # The printed line, read the way the stand-in device reads its own arguments.
    line = said.split('uv run python -m tests.support.stand_in_device ')[1].splitlines()[0]
    given = read_arguments(shlex.split(line.replace('<a folder>', 'Garden')))
    assert given.token == token
    assert given.server == 'http://127.0.0.1:7470'
    assert given.kind == 'mac'
    assert given.folder == [Path('Garden')]


def test_reading_that_waited_and_waits_again_is_said_in_one_line() -> None:
    again = 'This is what waited, and it waits again: the Mac went off. Say so in one line.'

    assert _came_of(again, 'Garden plans', 'quote.txt') == (
        'Garden plans is on a Mac that went off again. I read quote.txt once it is on.'
    )
    assert _came_of('{"text": ""}', 'Garden plans', 'empty.txt') == 'empty.txt says: '
    assert _came_of('[1]', 'Garden plans', 'quote.txt') == '[1]'
