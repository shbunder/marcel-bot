"""The link a device keeps open, over which the server asks it things (docs/contract.md, "The link").

The device here is the stand-in of `tests/support/stand_in_device.py`: a real MCP server over the WebSocket.
"""

import json
import socket
import threading
import time
from base64 import b64encode
from collections.abc import Callable, Generator
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from starlette.testclient import WebSocketDenialResponse, WebSocketTestSession

from factory.install import _SERVE  # pyright: ignore[reportPrivateUsage]
from marcel_server.family import hash_token
from marcel_server.link import (
    DeviceOffError,
    LinkError,
    Links,
    NoAnswerError,
    NotOfferedError,
    Timing,
)
from tests.support.app_driver import AppDriver
from tests.support.contract import example, form
from tests.support.held_port import address_of, hold_a_port
from tests.support.stand_in_device import StandInDevice, keep_linked

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
MAC_TOOLS = ['list_files', 'list_folders', 'read_file', 'search_files']


def until(holds: Callable[[], object], *, within: float = 10.0) -> None:
    """Wait until this holds: what a link does comes a moment after what was sent over it."""
    end = time.monotonic() + within
    while not holds():
        assert time.monotonic() < end, 'it did not come to hold'
        time.sleep(0.01)


def a_mac(marcel: AppDriver, member: str = 'ann') -> tuple[str, str]:
    """One more device of this member, a Mac: its id and its app token."""
    signed_in = marcel.family.sign_in(member, name='MacBook', kind='mac', let_in_by=hash_token(f'{member}-app-token'))
    assert signed_in is not None
    return signed_in[0].phones[-1].device, signed_in[1]


def listed(marcel: AppDriver, device: str, who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = marcel.client.get('/devices', headers=who)
    assert answer.status_code == 200, answer.text
    [found] = [one for one in answer.json()['devices'] if one['id'] == device]
    return found


def links(marcel: AppDriver) -> Links:
    return marcel.server.state.links


def ask(marcel: AppDriver, member: str, device: str, tool: str, **arguments: object) -> dict[str, Any]:
    """Ask a device something on behalf of a member, as the server does it for a sidekick."""
    portal = marcel.client.portal
    assert portal is not None
    return portal.call(links(marcel).call, member, device, tool, arguments)


def asking(marcel: AppDriver, member: str, device: str, tool: str, **arguments: object) -> Future[dict[str, Any]]:
    """The same, without waiting for the answer."""
    portal = marcel.client.portal
    assert portal is not None
    return portal.start_task_soon(links(marcel).call, member, device, tool, arguments)


@pytest.fixture
def garden(tmp_path: Path) -> Path:
    folder = tmp_path / 'garden'
    (folder / 'drawings').mkdir(parents=True)
    (folder / 'quote.txt').write_text('Stones: 1,240 euros\nSand: 90 euros\n')
    (folder / '.env').write_text('KEY=made-up\n')
    (tmp_path / 'outside.txt').write_text('Not lent.\n')
    return folder


@pytest.fixture
def linked_mac(marcel: AppDriver, garden: Path) -> Generator[tuple[str, StandInDevice]]:
    """Ann's Mac with its link open and its tools known: its id and the stand-in."""
    device, token = a_mac(marcel)
    mac = StandInDevice('mac', {'Garden plans': garden})
    with mac.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])
        yield device, mac


# ---- on, and what a device offers ------------------------------------------------------------


def test_a_device_is_on_while_its_link_is_open_and_the_list_says_what_it_offers(
    marcel: AppDriver, garden: Path
) -> None:
    device, token = a_mac(marcel)
    before = listed(marcel, device)
    marcel.clock.passes(hours=1)

    with StandInDevice('mac', {'Garden plans': garden}).linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])
        marcel.clock.passes(hours=1)
        on = listed(marcel, device)
        marcel.clock.passes(hours=1)
    until(lambda: not listed(marcel, device)['on'])
    marcel.clock.passes(hours=1)
    off = listed(marcel, device)

    assert (before['on'], before['offers']) == (False, [])
    assert on == {**before, 'on': True, 'offers': MAC_TOOLS, 'seen_at': '2026-12-13T11:00:00+00:00'}
    # What it offered stays in the list while it is off, and it was last seen when its link closed.
    assert off == {**on, 'on': False, 'seen_at': '2026-12-13T12:00:00+00:00'}
    assert form({**on, 'this_one': True}) == form(example('devices')['devices'][0])


def test_what_a_device_offered_is_still_known_after_a_restart(
    marcel: AppDriver, linked_mac: tuple[str, object]
) -> None:
    device, _ = linked_mac
    kept = marcel.family.path.with_name('devices-offers.json')

    assert json.loads(kept.read_text()) == {device: MAC_TOOLS}
    assert kept.stat().st_mode & 0o777 == 0o600
    assert Links(kept).offers(device) == MAC_TOOLS
    assert Links(kept.with_name('another.json')).offers(device) == []


@pytest.mark.parametrize(
    ('kind', 'offers'),
    [('mac', MAC_TOOLS), ('iphone', ['where_am_i'])],
)
def test_only_the_tools_the_contract_names_for_that_kind_of_device_count(
    marcel: AppDriver, garden: Path, kind: str, offers: list[str]
) -> None:
    """An app that was tampered with cannot bring in a tool of its own, nor a phone the tools of a Mac."""
    device, token = a_mac(marcel)
    if kind == 'iphone':
        device, token = 'dev_ann1', 'ann-app-token'
    everything = ('run_anything', 'where_am_i', 'list_folders', 'read_file', 'list_files', 'search_files')
    extra = tuple(name for name in everything if name not in offers)
    tampered = StandInDevice(kind, {'Garden plans': garden}, extra=extra)  # type: ignore[arg-type]

    with tampered.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])

        assert listed(marcel, device)['offers'] == offers
        with pytest.raises(NotOfferedError, match='That device does not offer run_anything right now'):
            ask(marcel, 'ann', device, 'run_anything')
    assert tampered.calls == []


@pytest.mark.parametrize('headers', [{}, {'Authorization': 'Bearer nobodys'}, {'Authorization': 'Basic ann-app-token'}])
def test_a_token_the_server_does_not_know_gets_no_link(marcel: AppDriver, headers: dict[str, str]) -> None:
    with (
        pytest.raises(WebSocketDenialResponse) as refused,
        marcel.client.websocket_connect('/devices/link', headers=headers),
    ):
        pass

    assert refused.value.status_code == 401
    assert refused.value.json() == {'detail': 'unknown or missing app token'}


def test_the_bearer_scheme_of_a_link_is_taken_in_any_letter_case(marcel: AppDriver) -> None:
    with marcel.client.websocket_connect('/devices/link', headers={'Authorization': 'bearer ann-app-token'}):
        until(lambda: listed(marcel, 'dev_ann1')['on'])


# ---- asking a device ---------------------------------------------------------------------------


def test_each_tool_of_a_mac_answers_in_the_form_the_contract_shows(
    marcel: AppDriver, linked_mac: tuple[str, StandInDevice]
) -> None:
    device, mac = linked_mac

    folders = ask(marcel, 'ann', device, 'list_folders')
    files = ask(marcel, 'ann', device, 'list_files', folder='fld_garden_plans')
    read = ask(marcel, 'ann', device, 'read_file', folder='fld_garden_plans', path='quote.txt')
    found = ask(marcel, 'ann', device, 'search_files', folder='fld_garden_plans', words='stones')

    assert folders == {'folders': [{'id': 'fld_garden_plans', 'name': 'Garden plans'}]}
    assert form(folders) == form(example('list_folders'))
    assert [(entry['name'], entry['kind'], entry['size']) for entry in files['entries']] == [
        ('.env', 'file', 12),
        ('drawings', 'folder', None),
        ('quote.txt', 'file', 35),
    ]
    assert {name: form(value) for name, value in files['entries'][2].items()} == form(
        example('list_files')['entries'][0]
    )
    assert read == example('read_file')
    assert found == example('search_files')
    assert mac.calls == ['list_folders', 'list_files', 'read_file', 'search_files']


def test_a_phone_says_where_it_is(marcel: AppDriver) -> None:
    with StandInDevice('iphone').linked(marcel.client, 'ann-app-token'):
        until(lambda: listed(marcel, 'dev_ann1')['offers'])

        where = ask(marcel, 'ann', 'dev_ann1', 'where_am_i')

    assert form(where) == form(example('where_am_i'))


@pytest.mark.parametrize(
    ('path', 'why'),
    [('../outside.txt', 'That path leaves the lent folder.'), ('.env', 'That file holds secrets.')],
)
def test_what_the_device_refuses_comes_back_as_one_sentence(
    marcel: AppDriver, linked_mac: tuple[str, StandInDevice], path: str, why: str
) -> None:
    device, _ = linked_mac

    with pytest.raises(LinkError) as refused:
        ask(marcel, 'ann', device, 'read_file', folder='fld_garden_plans', path=path)

    assert refused.value.said.en == f'The device refused: Error executing tool read_file: {why}'
    assert refused.value.said.nl == f'Het apparaat weigerde: Error executing tool read_file: {why}'
    assert listed(marcel, device)['on'] is True


def test_one_member_never_reaches_the_device_of_another(
    marcel: AppDriver, linked_mac: tuple[str, StandInDevice]
) -> None:
    device, mac = linked_mac

    with pytest.raises(DeviceOffError):
        ask(marcel, 'ben', device, 'list_folders')
    with pytest.raises(DeviceOffError):
        ask(marcel, '', device, 'list_folders')

    assert mac.calls == []
    assert marcel.client.delete(f'/devices/{device}', headers=BEN).status_code == 404
    assert listed(marcel, device)['on'] is True


def test_a_device_that_is_off_or_not_known_cannot_be_asked(marcel: AppDriver) -> None:
    device, _ = a_mac(marcel)

    for which in (device, 'dev_00000000'):
        with pytest.raises(DeviceOffError) as off:
            ask(marcel, 'ann', which, 'list_folders')
        assert off.value.said.en == 'That device is off or out of reach right now, so this could not be done.'
        assert off.value.said.nl == 'Dat apparaat staat uit of is nu niet bereikbaar, dus dit kon niet.'


def test_a_device_that_does_not_answer_in_time_is_waited_for_no_longer_and_stays_on(
    marcel: AppDriver, garden: Path
) -> None:
    device, token = a_mac(marcel)
    slow = StandInDevice('mac', {'Garden plans': garden})
    with slow.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])
        links(marcel).timing = Timing(answer_within=0.2)
        slow.slow = 30

        with pytest.raises(NoAnswerError) as late:
            ask(marcel, 'ann', device, 'list_folders')

        assert late.value.said.en == (
            'The device did not answer within 60 seconds, so this was stopped. Ask for less at one time.'
        )
        assert listed(marcel, device)['on'] is True
        slow.slow = 0
        assert ask(marcel, 'ann', device, 'list_folders')['folders']


def test_a_device_gets_at_most_four_calls_at_one_time(marcel: AppDriver, garden: Path) -> None:
    device, token = a_mac(marcel)
    mac = StandInDevice('mac', {'Garden plans': garden}, slow=0.3)
    with mac.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])

        waiting = [asking(marcel, 'ann', device, 'list_folders') for _ in range(7)]
        answers = [one.result(30) for one in waiting]

    assert len(answers) == 7
    assert mac.most_at_one_time == 4


def test_a_link_that_closes_before_the_answer_ends_the_wait(marcel: AppDriver, garden: Path) -> None:
    device, token = a_mac(marcel)
    mac = StandInDevice('mac', {'Garden plans': garden}, slow=30)
    with mac.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])
        waiting = asking(marcel, 'ann', device, 'list_folders')
        until(lambda: mac.calls)

    with pytest.raises(DeviceOffError):
        waiting.result(30)


# ---- signed out, and a second link -------------------------------------------------------------


def test_signing_a_device_out_in_an_app_closes_its_link_at_once(
    marcel: AppDriver, linked_mac: tuple[str, StandInDevice]
) -> None:
    device, mac = linked_mac

    assert marcel.client.delete(f'/devices/{device}', headers=ANN).status_code == 204

    until(lambda: mac.closed_with is not None)
    assert mac.closed_with == 4401
    assert not links(marcel).on(device)
    assert links(marcel).offers(device) == []
    assert json.loads(marcel.family.path.with_name('devices-offers.json').read_text()) == {}


def test_a_device_that_signs_itself_out_the_older_way_has_its_link_closed_too(marcel: AppDriver) -> None:
    phone = StandInDevice('iphone')
    with phone.linked(marcel.client, 'ann-app-token'):
        until(lambda: listed(marcel, 'dev_ann1')['offers'])

        assert marcel.client.delete('/phone', headers=ANN).status_code == 204

        until(lambda: phone.closed_with is not None)
    assert phone.closed_with == 4401
    assert not links(marcel).on('dev_ann1')


def test_a_device_the_owner_signed_out_with_the_command_loses_its_link_within_seconds(
    marcel: AppDriver, garden: Path
) -> None:
    links(marcel).timing = Timing(look_every=0.05)
    device, token = a_mac(marcel)
    mac = StandInDevice('mac', {'Garden plans': garden})
    with mac.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])

        marcel.family.relink('ann')

        until(lambda: mac.closed_with is not None)
    assert mac.closed_with == 4401
    assert not links(marcel).on(device)


def test_a_device_signed_out_a_moment_ago_is_asked_nothing(
    marcel: AppDriver, linked_mac: tuple[str, StandInDevice]
) -> None:
    """Before the server looked again: it looks just before every call too."""
    device, mac = linked_mac

    marcel.family.relink('ann')
    with pytest.raises(DeviceOffError):
        ask(marcel, 'ann', device, 'list_folders')

    assert mac.calls == []
    until(lambda: mac.closed_with is not None)
    assert mac.closed_with == 4401


def test_the_answer_of_a_device_signed_out_while_it_worked_is_not_used(marcel: AppDriver, garden: Path) -> None:
    device, token = a_mac(marcel)
    mac = StandInDevice('mac', {'Garden plans': garden}, slow=0.5)
    with mac.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])
        waiting = asking(marcel, 'ann', device, 'list_folders')
        until(lambda: mac.calls)

        marcel.family.relink('ann')

        with pytest.raises(DeviceOffError):
            waiting.result(30)
        until(lambda: mac.closed_with is not None)
    assert mac.closed_with == 4401


def test_a_second_link_of_the_same_device_takes_over_from_the_first(marcel: AppDriver, garden: Path) -> None:
    device, token = a_mac(marcel)
    first, second = StandInDevice('mac', {'Garden plans': garden}), StandInDevice('mac', {'Garden plans': garden})
    with first.linked(marcel.client, token):
        until(lambda: listed(marcel, device)['offers'])

        with second.linked(marcel.client, token):
            until(lambda: first.closed_with is not None)

            assert first.closed_with == 4409
            assert listed(marcel, device)['on'] is True
            until(lambda: links(marcel).on(device) and second.calls == [] and _answers(marcel, device))
            assert (first.calls, second.calls) == ([], ['list_folders'])
    until(lambda: not listed(marcel, device)['on'])


def _answers(marcel: AppDriver, device: str) -> bool:
    try:
        ask(marcel, 'ann', device, 'list_folders')
    except DeviceOffError:
        return False
    return True


# ---- a device that does not keep to MCP --------------------------------------------------------


@contextmanager
def raw_link(marcel: AppDriver, token: str = 'ann-app-token') -> Generator[WebSocketTestSession]:
    with marcel.client.websocket_connect('/devices/link', headers={'Authorization': f'Bearer {token}'}) as link:
        yield link


def closed_with(link: WebSocketTestSession) -> int:
    """The code the server closes the link with, after whatever it still sent."""
    while True:
        message = link.receive()
        if message['type'] == 'websocket.close':
            return message['code']


def test_the_server_asks_first_which_mcp_the_device_speaks_and_names_itself(marcel: AppDriver) -> None:
    with raw_link(marcel) as link:
        first = link.receive_json()

    assert (first['jsonrpc'], first['method']) == ('2.0', 'initialize')
    assert first['params']['clientInfo']['name'] == 'marcel'


@pytest.mark.parametrize(
    ('sent', 'code'),
    [('hello', 1002), ('{"jsonrpc": "1.0"}', 1002), (b'\x00\x01', 1002), ('x' * (2 * 1024 * 1024 + 1), 1009)],
)
def test_what_is_not_mcp_or_too_large_closes_the_link(marcel: AppDriver, sent: str | bytes, code: int) -> None:
    with raw_link(marcel) as link:
        link.receive_json()

        if isinstance(sent, bytes):
            link.send_bytes(sent)
        else:
            link.send_text(sent)

        assert closed_with(link) == code
    assert not links(marcel).on('dev_ann1')


def test_a_message_of_two_megabytes_is_still_read(marcel: AppDriver) -> None:
    with raw_link(marcel) as link:
        asked = link.receive_json()
        padding = 'x' * (2 * 1024 * 1024 - 200)
        answer = {'jsonrpc': '2.0', 'id': asked['id'], 'error': {'code': -32603, 'message': padding}}
        text = json.dumps(answer)
        assert len(text) <= 2 * 1024 * 1024

        link.send_text(text)

        # Read, and refused as an answer to the first question: the device does not speak MCP.
        assert closed_with(link) == 1002


def test_a_device_that_does_not_answer_the_first_question_in_time_is_closed(marcel: AppDriver) -> None:
    links(marcel).timing = Timing(start_within=0.2)

    with raw_link(marcel) as link:
        assert closed_with(link) == 1002


def _answer_the_start(link: WebSocketTestSession, tools: list[str]) -> None:
    """Be an MCP server by hand for the server's first questions, and for one more list of the tools."""
    while True:
        asked = link.receive_json()
        if asked['method'] == 'initialize':
            result: dict[str, Any] = {
                'protocolVersion': asked['params']['protocolVersion'],
                'capabilities': {'tools': {'listChanged': True}},
                'serverInfo': {'name': 'by-hand', 'version': '1'},
            }
        elif asked['method'] == 'tools/list':
            result = {'tools': [{'name': name, 'inputSchema': {'type': 'object'}} for name in tools]}
        else:
            continue
        link.send_json({'jsonrpc': '2.0', 'id': asked['id'], 'result': result})
        if asked['method'] == 'tools/list':
            return


def test_when_a_device_says_its_tools_changed_the_server_asks_for_them_again(marcel: AppDriver) -> None:
    device, token = a_mac(marcel)
    with raw_link(marcel, token) as link:
        _answer_the_start(link, ['list_folders'])
        until(lambda: listed(marcel, device)['offers'] == ['list_folders'])

        link.send_json({'jsonrpc': '2.0', 'method': 'notifications/tools/list_changed'})
        _answer_the_start(link, ['read_file', 'list_folders', 'list_files'])

        until(lambda: listed(marcel, device)['offers'] == ['list_files', 'list_folders', 'read_file'])
        # Any other thing it says of itself changes nothing.
        link.send_json({'jsonrpc': '2.0', 'method': 'notifications/resources/list_changed'})
        link.send_json({'jsonrpc': '2.0', 'method': 'notifications/tools/list_changed'})
        _answer_the_start(link, [])
        until(lambda: listed(marcel, device)['offers'] == [])


def test_an_answer_without_what_the_contract_asks_for_is_refused(marcel: AppDriver) -> None:
    """A result with only text, where `structuredContent` was to be."""
    device, token = a_mac(marcel)
    with raw_link(marcel, token) as link:
        _answer_the_start(link, ['list_folders'])
        until(lambda: listed(marcel, device)['offers'])
        waiting = asking(marcel, 'ann', device, 'list_folders')
        asked = link.receive_json()
        assert (asked['method'], asked['params']['name']) == ('tools/call', 'list_folders')

        link.send_json({'jsonrpc': '2.0', 'id': asked['id'], 'result': {'content': [{'type': 'text', 'text': 'Two.'}]}})

        with pytest.raises(LinkError, match='The device refused: Two'):
            waiting.result(30)


# ---- with a real server: the handshake, the pings, the command ----------------------------------


@contextmanager
def served(marcel: AppDriver, ping_every: float = 20.0) -> Generator[str]:
    """The app behind a real web server on a free port: its address. The pings as the installed server sends
    them, at the pace given."""
    held = hold_a_port()
    server = uvicorn.Server(
        uvicorn.Config(
            marcel.server, log_level='warning', lifespan='off', ws_ping_interval=ping_every, ws_ping_timeout=ping_every
        )
    )
    running = threading.Thread(target=server.run, kwargs={'sockets': [held]}, daemon=True)
    running.start()
    until(lambda: server.started)
    try:
        yield address_of(held)
    finally:
        server.should_exit = True
        running.join(10)


def _handshake(address: str, token: str) -> tuple[socket.socket, bytes]:
    """Open a WebSocket by hand and read nothing after the answer: a device that went silent."""
    host, _, port = address.removeprefix('http://').partition(':')
    plain = socket.create_connection((host, int(port)), timeout=10)
    key = b64encode(b'sixteen bytes!!!').decode()
    plain.sendall(
        (
            f'GET /devices/link HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nAuthorization: Bearer {token}\r\n\r\n'
        ).encode()
    )
    return plain, plain.recv(4096)


def test_a_device_that_stops_answering_the_pings_is_off(marcel: AppDriver) -> None:
    with served(marcel, ping_every=0.2) as address:
        silent, answer = _handshake(address, 'ann-app-token')
        try:
            assert answer.startswith(b'HTTP/1.1 101')
            until(lambda: links(marcel).on('dev_ann1'))

            until(lambda: not links(marcel).on('dev_ann1'), within=10)
        finally:
            silent.close()


def test_a_real_server_answers_an_unknown_token_with_401_and_opens_nothing(marcel: AppDriver) -> None:
    with served(marcel) as address:
        refused, answer = _handshake(address, 'nobodys')
        refused.close()

    assert answer.startswith(b'HTTP/1.1 401')
    assert b'unknown or missing app token' in answer


def test_the_installed_server_and_make_run_send_the_pings_the_contract_names() -> None:
    wanted = '--ws-ping-interval 20 --ws-ping-timeout 20 --ws-max-size 2097152'

    assert wanted in _SERVE
    assert wanted in (Path(__file__).parents[2] / 'Makefile').read_text()


def test_the_stand_in_keeps_its_link_as_an_app_does_and_stops_when_it_is_signed_out(
    marcel: AppDriver, garden: Path
) -> None:
    import asyncio

    device, token = a_mac(marcel)
    mac = StandInDevice('mac', {'Garden plans': garden})
    said: list[str] = []
    with served(marcel) as address:
        kept = threading.Thread(target=lambda: asyncio.run(keep_linked(mac, address, token, said.append)), daemon=True)
        kept.start()
        until(lambda: links(marcel).offers(device) == MAC_TOOLS)

        assert marcel.client.delete(f'/devices/{device}', headers=ANN).status_code == 204
        kept.join(10)

        assert not kept.is_alive()
        assert said == ['The link is open.', 'Signed out.']
        again: list[str] = []
        asyncio.run(keep_linked(mac, address, token, again.append))
        assert again == ['Not let in: 401. Sign in again.']
