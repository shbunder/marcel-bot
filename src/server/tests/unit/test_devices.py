"""Signing a member's next device in, the list of their devices, and signing one out (docs/contract.md).

The answers are checked against the example messages in `src/contract/`, which the apps' tests read too.
"""

import asyncio
import json
import re
import stat
import tempfile
from collections.abc import MutableMapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from starlette.responses import PlainTextResponse
from starlette.types import Receive, Scope, Send

from marcel_server.api import _NotesWhoAsked  # pyright: ignore[reportPrivateUsage]
from marcel_server.config import Settings
from marcel_server.devices import MOST_WAITING, Seen, SignInRequests, as_typed
from marcel_server.family import FamilyFile, hash_token
from tests.support.app_driver import AN_IPHONE, AppDriver, Clock, start_marcel
from tests.support.contract import example, form

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
DUTCH = {'Accept-Language': 'nl-BE;q=1, en-BE;q=0.9'}
MACBOOK = {'client_id': 'marcel-app', 'device_name': "Ann's MacBook", 'device_kind': 'mac'}
DEVICE_GRANT = 'urn:ietf:params:oauth:grant-type:device_code'


def ask(marcel: AppDriver, **changed: str) -> Response:
    """What a new device does first: ask for a code to show."""
    return marcel.client.post('/device_authorization', data={**MACBOOK, **changed})


def asked(marcel: AppDriver) -> tuple[str, str]:
    """A new device that waits to be let in: its secret device code and the code it shows."""
    answer = ask(marcel)
    assert answer.status_code == 200, answer.text
    return answer.json()['device_code'], answer.json()['user_code']


def collect(marcel: AppDriver, device_code: str, **changed: str) -> Response:
    """What the new device does every few seconds: ask whether it is let in yet. Time passes first, as it does
    between two of its questions."""
    marcel.clock.passes(seconds=3)
    form = {'client_id': 'marcel-app', 'device_code': device_code, 'grant_type': DEVICE_GRANT, **changed}
    return marcel.client.post('/token', data=form)


def say_yes(marcel: AppDriver, user_code: str, who: dict[str, str] = ANN, *, approve: bool = True) -> Response:
    return marcel.client.post(f'/sign-in-requests/{user_code}', json={'approve': approve}, headers=who)


def devices(marcel: AppDriver, who: dict[str, str] = ANN) -> list[dict[str, Any]]:
    answer = marcel.client.get('/devices', headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()['devices']


def refused(answer: Response) -> tuple[int, object]:
    return answer.status_code, answer.json()


# ---- the first device: the pairing link ------------------------------------------------------


def test_a_device_that_pairs_says_what_it_is_and_is_told_what_it_is_known_by(marcel: AppDriver) -> None:
    code = marcel.add_member('Cas').partition('#')[2]

    answer = marcel.client.post('/pair', json={'code': code, 'device': {'name': " Cas's iPhone ", 'kind': 'iphone'}})

    paired = answer.json()
    assert answer.status_code == 200
    assert re.fullmatch(r'dev_[0-9a-f]{8}', paired['device']['id'])
    assert paired['device'] == {'id': paired['device']['id'], 'name': "Cas's iPhone", 'kind': 'iphone'}
    # As the answer to `POST /token`, but for the token's own name.
    told = {name: paired[name] for name in ('member', 'assistant', 'device')}
    assert form(told) == form({name: example('token')[name] for name in told})
    assert devices(marcel, {'Authorization': f'Bearer {paired["token"]}'}) == [
        {**paired['device'], 'on': False, 'seen_at': '2026-12-13T09:00:00+00:00', 'this_one': True, 'offers': []}
    ]


def test_a_device_that_does_not_say_what_it_is_pairs_as_an_iphone(marcel: AppDriver) -> None:
    paired = marcel.try_to_pair(marcel.add_member('Cas')).json()

    assert (paired['device']['name'], paired['device']['kind']) == ('iPhone', 'iphone')


@pytest.mark.parametrize(
    ('device', 'why'),
    [
        ({'name': 'A watch', 'kind': 'watch'}, 'the kind of a device is iphone or mac'),
        ({'name': '  ', 'kind': 'mac'}, 'a device needs a name'),
        ({'name': 'x' * 61, 'kind': 'mac'}, 'the name of a device is one line of at most 60 characters'),
        ({'name': 'Two\nlines', 'kind': 'mac'}, 'the name of a device is one line of at most 60 characters'),
    ],
)
def test_a_device_that_names_itself_wrongly_does_not_pair_and_the_code_stays_good(
    marcel: AppDriver, device: dict[str, str], why: str
) -> None:
    link = marcel.add_member('Cas')
    code = link.partition('#')[2]

    answer = marcel.client.post('/pair', json={'code': code, 'device': device})

    assert refused(answer) == (422, {'detail': why})
    assert marcel.try_to_pair(link).status_code == 200


def test_a_name_of_sixty_characters_is_taken(marcel: AppDriver) -> None:
    code = marcel.add_member('Cas').partition('#')[2]

    answer = marcel.client.post('/pair', json={'code': code, 'device': {'name': 'x' * 60, 'kind': 'mac'}})

    assert answer.json()['device']['name'] == 'x' * 60


# ---- the next device: a code, and a yes from a device that is signed in ---------------------


def test_a_new_device_gets_a_code_to_show_and_the_address_to_scan(marcel: AppDriver) -> None:
    answer = ask(marcel)

    told = answer.json()
    assert answer.status_code == 200
    assert answer.headers['cache-control'] == 'no-store'
    assert form(told) == form(example('device_authorization'))
    assert re.fullmatch(r'[BCDFGHJKLMNPQRSTVWXZ]{4}-[BCDFGHJKLMNPQRSTVWXZ]{4}', told['user_code'])
    assert (told['expires_in'], told['interval']) == (600, 3)
    # The address the device itself asked at, while the owner set no other.
    assert told['verification_uri'] == 'http://testserver/sign-in'
    assert told['verification_uri_complete'] == f'http://testserver/sign-in?user_code={told["user_code"]}'
    assert len(told['device_code']) >= 43


def test_the_address_to_scan_is_the_servers_public_one_when_the_owner_set_it() -> None:
    with start_marcel(Settings(public_url='https://marcel.example.org/')) as marcel:
        told = ask(marcel).json()

    assert told['verification_uri'] == 'https://marcel.example.org/sign-in'
    assert told['verification_uri_complete'] == f'https://marcel.example.org/sign-in?user_code={told["user_code"]}'


def test_a_signed_in_device_reads_who_asks_before_it_says_yes(marcel: AppDriver) -> None:
    _, user_code = asked(marcel)

    answer = marcel.client.get(f'/sign-in-requests/{user_code}', headers=ANN)

    assert answer.status_code == 200
    assert form(answer.json()) == form(example('sign_in_request'))
    assert answer.json() == {
        'device': {'name': "Ann's MacBook", 'kind': 'mac'},
        'asked_at': '2026-12-13T09:00:00+00:00',
    }


def test_a_code_can_be_typed_in_small_letters_and_without_its_dash(marcel: AppDriver) -> None:
    _, user_code = asked(marcel)
    typed = user_code.replace('-', ' ').lower()

    assert marcel.client.get(f'/sign-in-requests/{typed}', headers=ANN).status_code == 200
    assert as_typed(' wdjb mjht ') == 'WDJB-MJHT'


def test_after_a_yes_the_new_device_is_the_members_with_a_token_of_its_own(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    waiting = collect(marcel, device_code)
    assert refused(waiting) == (400, example('token_pending'))
    assert waiting.headers['cache-control'] == 'no-store'

    assert say_yes(marcel, user_code).status_code == 204
    answer = collect(marcel, device_code)

    told = answer.json()
    assert answer.status_code == 200
    assert answer.headers['cache-control'] == 'no-store'
    assert form(told) == form(example('token'))
    assert (told['token_type'], told['member']) == ('Bearer', {'id': 'ann', 'name': 'Ann', 'role': 'owner'})
    assert (told['device']['name'], told['device']['kind']) == ("Ann's MacBook", 'mac')
    assert marcel.say_with(told['access_token'], 'Hello') == 'Heard 1. Last: Hello'
    # The device that said yes stays signed in, and Ben got nothing.
    assert [device['name'] for device in devices(marcel)] == ['iPhone', "Ann's MacBook"]
    assert [device['name'] for device in devices(marcel, BEN)] == ['iPhone']


def test_a_yes_is_collected_once(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    say_yes(marcel, user_code)
    assert collect(marcel, device_code).status_code == 200

    assert refused(collect(marcel, device_code)) == (400, {'error': 'expired_token'})
    assert len(devices(marcel)) == 2


def test_after_a_no_the_new_device_is_told_so_and_gets_nothing(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)

    assert say_yes(marcel, user_code, approve=False).status_code == 204

    assert refused(collect(marcel, device_code)) == (400, {'error': 'access_denied'})
    assert refused(collect(marcel, device_code)) == (400, {'error': 'expired_token'})
    assert len(devices(marcel)) == 1


def test_a_code_is_answered_once(marcel: AppDriver) -> None:
    for first in (True, False):
        device_code, user_code = asked(marcel)
        say_yes(marcel, user_code, approve=first)

        assert say_yes(marcel, user_code, BEN, approve=True).status_code == 404
        assert marcel.client.get(f'/sign-in-requests/{user_code}', headers=BEN).status_code == 404
        collected = collect(marcel, device_code).json()
        assert collected.get('member', {}).get('id') == ('ann' if first else None)


def test_a_code_works_for_ten_minutes(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    other_device, other_code = asked(marcel)
    marcel.clock.passes(minutes=10, seconds=-3)
    assert say_yes(marcel, user_code).status_code == 204
    assert collect(marcel, device_code).status_code == 200

    marcel.clock.passes(seconds=1)

    assert marcel.client.get(f'/sign-in-requests/{other_code}', headers=ANN).status_code == 404
    assert say_yes(marcel, other_code).status_code == 404
    assert refused(collect(marcel, other_device)) == (400, {'error': 'expired_token'})


def test_a_yes_that_was_not_collected_in_time_is_worth_nothing(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    say_yes(marcel, user_code)

    marcel.clock.passes(minutes=10)

    assert refused(collect(marcel, device_code)) == (400, {'error': 'expired_token'})
    assert len(devices(marcel)) == 1


def test_a_new_device_that_asks_too_often_is_told_to_slow_down(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    form = {'client_id': 'marcel-app', 'device_code': device_code, 'grant_type': DEVICE_GRANT}
    assert refused(marcel.client.post('/token', data=form)) == (400, {'error': 'authorization_pending'})

    marcel.clock.passes(seconds=1.9)
    too_soon = marcel.client.post('/token', data=form)
    say_yes(marcel, user_code)
    marcel.clock.passes(seconds=2)
    in_time = marcel.client.post('/token', data=form)

    assert refused(too_soon) == (400, {'error': 'slow_down'})
    assert in_time.status_code == 200


def test_a_device_code_nobody_was_given_is_refused_like_an_old_one(marcel: AppDriver) -> None:
    asked(marcel)

    assert refused(collect(marcel, 'never-given-out')) == (400, {'error': 'expired_token'})
    assert refused(collect(marcel, '')) == (400, {'error': 'expired_token'})


def test_a_member_removed_after_their_yes_lets_nobody_in(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    say_yes(marcel, user_code, BEN)
    marcel.family.remove('ben')

    assert refused(collect(marcel, device_code)) == (400, {'error': 'access_denied'})


@pytest.mark.parametrize(
    ('changed', 'error'),
    [
        ({'client_id': 'another-app'}, 'invalid_client'),
        ({'device_kind': 'watch'}, 'invalid_request'),
        ({'device_name': ''}, 'invalid_request'),
    ],
)
def test_a_new_device_that_asks_wrongly_is_refused_in_oauths_words(
    marcel: AppDriver, changed: dict[str, str], error: str
) -> None:
    assert refused(ask(marcel, **changed)) == (400, {'error': error})


def test_only_the_device_grant_collects_a_token(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)
    say_yes(marcel, user_code)

    assert refused(collect(marcel, device_code, grant_type='password')) == (400, {'error': 'unsupported_grant_type'})
    assert refused(collect(marcel, device_code, client_id='another-app')) == (400, {'error': 'invalid_client'})
    assert collect(marcel, device_code).status_code == 200


def test_no_more_than_a_hundred_codes_wait_at_one_time(marcel: AppDriver) -> None:
    for _ in range(MOST_WAITING):
        assert ask(marcel).status_code == 200

    assert refused(ask(marcel)) == (400, {'error': 'slow_down'})
    marcel.clock.passes(minutes=10, seconds=1)
    assert ask(marcel).status_code == 200


def test_a_form_larger_than_any_real_one_is_refused(marcel: AppDriver) -> None:
    assert ask(marcel, device_name='x' * 4096).status_code == 413
    assert ask(marcel, device_name='x' * 3000).status_code == 400


def test_who_asks_and_the_yes_need_a_device_that_is_signed_in(marcel: AppDriver) -> None:
    device_code, user_code = asked(marcel)

    assert marcel.client.get(f'/sign-in-requests/{user_code}').status_code == 401
    assert marcel.client.post(f'/sign-in-requests/{user_code}', json={'approve': True}).status_code == 401
    assert say_yes(marcel, user_code, {'Authorization': 'Bearer nobodys'}).status_code == 401
    assert marcel.client.post(f'/sign-in-requests/{user_code}', json={}, headers=ANN).status_code == 422
    assert refused(collect(marcel, device_code)) == (400, {'error': 'authorization_pending'})


def test_a_code_no_device_shows_is_refused_in_the_members_language(marcel: AppDriver) -> None:
    english = marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN)
    dutch = marcel.client.post('/sign-in-requests/BBBB-BBBB', json={'approve': True}, headers={**ANN, **DUTCH})

    assert refused(english) == (
        404,
        {
            'detail': 'No device is waiting with that code. Look at the code on the new device again; '
            'it works for ten minutes.'
        },
    )
    assert refused(dutch) == (
        404,
        {
            'detail': 'Er wacht geen apparaat met die code. Kijk nog eens naar de code op het nieuwe apparaat; '
            'ze werkt tien minuten.'
        },
    )


def test_ten_wrong_codes_in_ten_minutes_close_the_door_to_that_device_for_ten_minutes(marcel: AppDriver) -> None:
    _, user_code = asked(marcel)
    for _ in range(5):
        assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 404
        assert say_yes(marcel, 'BBBB-BBBB').status_code == 404

    closed = marcel.client.get(f'/sign-in-requests/{user_code}', headers=ANN)

    assert refused(closed) == (429, {'detail': 'Too many wrong codes from this device. Try again in ten minutes.'})
    assert refused(say_yes(marcel, user_code, {**ANN, **DUTCH})) == (
        429,
        {'detail': 'Te veel verkeerde codes vanaf dit apparaat. Probeer het over tien minuten opnieuw.'},
    )
    # Another device is not held to it.
    assert marcel.client.get(f'/sign-in-requests/{user_code}', headers=BEN).status_code == 200
    marcel.clock.passes(minutes=9, seconds=59)
    assert marcel.client.get(f'/sign-in-requests/{user_code}', headers=ANN).status_code == 429
    marcel.clock.passes(seconds=1)
    assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 404
    # And it starts counting again from nothing.
    for _ in range(8):
        assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 404
    assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 404
    assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 429


def test_nine_wrong_codes_in_ten_minutes_close_nothing(marcel: AppDriver) -> None:
    marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN)
    marcel.clock.passes(minutes=10)
    for _ in range(9):
        assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 404

    assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 404
    assert marcel.client.get('/sign-in-requests/BBBB-BBBB', headers=ANN).status_code == 429


def test_a_code_scanned_with_the_camera_says_to_scan_it_inside_the_app(marcel: AppDriver) -> None:
    english = marcel.client.get('/sign-in?user_code=WDJB-MJHT')
    dutch = marcel.client.get('/sign-in?user_code=WDJB-MJHT', headers=DUTCH)

    assert english.status_code == 200
    assert english.headers['content-type'].startswith('text/html')
    assert english.headers['cache-control'] == 'no-store'
    assert '<h1>Scan this code inside the Marcel app</h1>' in english.text
    assert 'Open Marcel on a device where you are signed in already' in english.text
    assert '<h1>Scan deze code in de Marcel-app</h1>' in dutch.text
    assert 'WDJB' not in english.text


def test_the_page_for_a_scanned_code_shows_the_owners_line_on_getting_the_app() -> None:
    with start_marcel(Settings(get_the_app=' Ask <Ann> for the app. ')) as marcel:
        page = marcel.client.get('/sign-in').text

    assert '<p>Ask &lt;Ann&gt; for the app.</p>' in page


def test_each_code_is_its_own() -> None:
    requests = SignInRequests(Clock())

    codes = {requests.ask('A Mac', 'mac') for _ in range(50)}

    assert len({device_code for device_code, _ in codes}) == 50
    assert len({user_code for _, user_code in codes}) == 50


# ---- the list of a member's devices, and signing one out ------------------------------------


def signed_in(marcel: AppDriver, who: dict[str, str] = ANN) -> dict[str, Any]:
    """One more device of this member: what it was told when it was let in."""
    device_code, user_code = asked(marcel)
    assert say_yes(marcel, user_code, who).status_code == 204
    return collect(marcel, device_code).json()


def test_a_member_sees_their_own_devices_and_which_one_asks(marcel: AppDriver) -> None:
    macbook = signed_in(marcel)

    answer = marcel.client.get('/devices', headers=ANN).json()

    # No device offers anything yet, so the list of what it offers is empty where the example names tools.
    assert form({**answer['devices'][0], 'offers': ['a_tool']}) == form(example('devices')['devices'][0])
    assert answer == {
        'devices': [
            {
                'id': 'dev_ann1',
                'name': 'iPhone',
                'kind': 'iphone',
                'on': False,
                'seen_at': '2026-12-13T09:00:03+00:00',
                'this_one': True,
                'offers': [],
            },
            {
                **macbook['device'],
                'on': False,
                'seen_at': '2026-12-13T09:00:03+00:00',
                'this_one': False,
                'offers': [],
            },
        ]
    }
    theirs = devices(marcel, {'Authorization': f'Bearer {macbook["access_token"]}'})
    assert [device['this_one'] for device in theirs] == [False, True]
    assert [device['id'] for device in devices(marcel, BEN)] == ['dev_ben1']


def test_the_list_says_when_each_device_last_asked_something(marcel: AppDriver) -> None:
    macbook = {'Authorization': f'Bearer {signed_in(marcel)["access_token"]}'}
    marcel.clock.passes(hours=1)
    marcel.client.get('/conversation', headers=macbook)
    marcel.clock.passes(hours=1)

    seen = [device['seen_at'] for device in devices(marcel)]

    assert seen == ['2026-12-13T11:00:03+00:00', '2026-12-13T10:00:03+00:00']


def test_a_device_that_is_refused_was_not_seen(marcel: AppDriver) -> None:
    devices(marcel)
    marcel.clock.passes(hours=1)

    assert marcel.client.get('/devices/', headers=ANN, follow_redirects=False).status_code == 307
    assert marcel.client.patch('/assistant', json={'name': ''}, headers=ANN).status_code == 422
    marcel.clock.passes(hours=1)

    assert [device['seen_at'] for device in devices(marcel, BEN)] == ['2026-12-13T11:00:00+00:00']
    signed_in = marcel.family.sign_in('ann', name='A Mac', kind='mac', let_in_by=hash_token('ann-app-token'))
    assert signed_in is not None
    assert [device['seen_at'] for device in devices(marcel, {'Authorization': f'Bearer {signed_in[1]}'})] == [
        '2026-12-13T09:00:00+00:00',
        '2026-12-13T11:00:00+00:00',
    ]


def test_a_device_signed_out_is_let_in_no_longer_and_the_others_stay(marcel: AppDriver) -> None:
    macbook = signed_in(marcel)
    its = {'Authorization': f'Bearer {macbook["access_token"]}'}
    given = marcel.client.put('/push', json={'address': 'a1' * 32, 'sandbox': True}, headers=its)
    assert given.status_code == 204, given.text
    [ann] = [member for member in marcel.family.members() if member.id == 'ann']
    assert len(marcel.server.state.cut_off.push.addresses.of(ann)) == 1

    answer = marcel.client.delete(f'/devices/{macbook["device"]["id"]}', headers=ANN)

    assert (answer.status_code, answer.content) == (204, b'')
    assert marcel.client.get('/devices', headers=its).status_code == 401
    assert [device['name'] for device in devices(marcel)] == ['iPhone']
    [ann] = [member for member in marcel.family.members() if member.id == 'ann']
    assert marcel.server.state.cut_off.push.addresses.of(ann) == {}
    assert marcel.client.delete(f'/devices/{macbook["device"]["id"]}', headers=ANN).status_code == 404


def test_a_device_can_sign_itself_out(marcel: AppDriver) -> None:
    [phone] = devices(marcel)

    assert marcel.client.delete(f'/devices/{phone["id"]}', headers=ANN).status_code == 204

    assert marcel.client.get('/devices', headers=ANN).status_code == 401
    assert len(devices(marcel, BEN)) == 1


def test_a_link_given_out_for_one_more_device_still_works_after_a_device_signed_out(marcel: AppDriver) -> None:
    code = marcel.family.another_phone('ann')

    assert marcel.client.delete('/devices/dev_ann1', headers=ANN).status_code == 204

    assert marcel.client.post('/pair', json={'code': code, 'device': AN_IPHONE}).status_code == 200


def test_nobody_signs_out_a_device_that_is_not_theirs(marcel: AppDriver) -> None:
    [bens] = devices(marcel, BEN)

    english = marcel.client.delete(f'/devices/{bens["id"]}', headers=ANN)
    dutch = marcel.client.delete('/devices/dev_00000000', headers={**ANN, **DUTCH})

    assert refused(english) == (404, {'detail': 'You have no such device.'})
    assert refused(dutch) == (404, {'detail': 'Zo een apparaat heb je niet.'})
    assert marcel.client.delete(f'/devices/{bens["id"]}').status_code == 401
    assert len(devices(marcel, BEN)) == 1


# ---- when a device was last seen, kept past a restart ---------------------------------------

NINE = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


class _At:
    def __init__(self) -> None:
        self.now = NINE

    def __call__(self) -> datetime:
        return self.now


def test_when_a_device_was_seen_is_kept_in_a_file_only_marcel_reads(tmp_path: Path) -> None:
    file, clock = tmp_path / 'devices-seen.json', _At()
    seen = Seen(file, clock)

    seen.now('t1')

    assert json.loads(file.read_text()) == {'t1': '2026-12-13T09:00:00+00:00'}
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert Seen(file, clock).at('t1') == NINE
    assert seen.at('t2') is None


def test_the_file_is_written_at_most_once_a_minute_for_a_device(tmp_path: Path) -> None:
    file, clock = tmp_path / 'devices-seen.json', _At()
    seen = Seen(file, clock)
    seen.now('t1')

    clock.now = NINE + timedelta(seconds=59)
    seen.now('t1')
    assert seen.at('t1') == NINE + timedelta(seconds=59)
    assert Seen(file, clock).at('t1') == NINE
    # Another device is written at once.
    seen.now('t2')
    assert Seen(file, clock).at('t2') == NINE + timedelta(seconds=59)

    clock.now = NINE + timedelta(seconds=60)
    seen.now('t1')
    assert Seen(file, clock).at('t1') == NINE + timedelta(seconds=60)


def test_a_device_signed_out_is_forgotten_in_the_file_too(tmp_path: Path) -> None:
    file, clock = tmp_path / 'devices-seen.json', _At()
    seen = Seen(file, clock)
    seen.now('t1')
    seen.now('t2')

    seen.forget('t1')
    written = file.stat().st_mtime_ns
    seen.forget('t1')

    assert (seen.at('t1'), seen.at('t2')) == (None, NINE)
    assert json.loads(file.read_text()) == {'t2': '2026-12-13T09:00:00+00:00'}
    assert file.stat().st_mtime_ns == written


def test_without_a_file_it_is_known_until_the_server_stops() -> None:
    seen = Seen(None, _At())

    seen.now('t1')
    seen.forget('t2')

    assert seen.at('t1') == NINE


def _asked_with(headers: list[tuple[bytes, bytes]], status: int, scope_type: str = 'http') -> Seen:
    """What is noted of one request with these headers that is answered with this status. Ann's phone has the
    token `ann-token`."""
    seen = Seen(None, _At())
    family = FamilyFile(Path(tempfile.mkdtemp()) / 'family.json')
    family.add(name='Ann')

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http':
            await PlainTextResponse('ok', status_code=status)(scope, receive, send)

    async def receive() -> MutableMapping[str, Any]:
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message: MutableMapping[str, Any]) -> None:
        pass

    scope = {'type': scope_type, 'method': 'GET', 'path': '/devices', 'headers': headers, 'query_string': b''}
    asyncio.run(_NotesWhoAsked(app, seen, family)(scope, receive, send))
    return seen


def test_only_a_request_that_was_answered_and_carries_a_token_is_noted() -> None:
    assert _asked_with([], 200).at(hash_token('')) is None
    assert _asked_with([(b'authorization', b'Bearer t1')], 200).at(hash_token('t1')) is None
    assert _asked_with([(b'authorization', b'Bearer t1')], 200, 'lifespan').at(hash_token('t1')) is None


@pytest.mark.parametrize(('status', 'noted'), [(200, True), (204, True), (299, True), (300, False), (401, False)])
def test_a_known_device_is_noted_when_it_was_answered(marcel: AppDriver, status: int, noted: bool) -> None:
    seen = Seen(None, marcel.clock)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await PlainTextResponse('ok', status_code=status)(scope, receive, send)

    async def receive() -> MutableMapping[str, Any]:
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message: MutableMapping[str, Any]) -> None:
        pass

    headers = [(b'authorization', b'Bearer ann-app-token')]
    scope = {'type': 'http', 'method': 'GET', 'path': '/devices', 'headers': headers, 'query_string': b''}
    asyncio.run(_NotesWhoAsked(app, seen, marcel.family)(scope, receive, send))

    assert (seen.at(hash_token('ann-app-token')) is not None) is noted


def _kept_seen(marcel: AppDriver) -> dict[str, str]:
    return json.loads(marcel.family.path.with_name('devices-seen.json').read_text())


def test_a_device_that_signs_itself_out_is_not_kept_as_seen(marcel: AppDriver) -> None:
    devices(marcel)
    devices(marcel, BEN)
    assert set(_kept_seen(marcel)) == {hash_token('ann-app-token'), hash_token('ben-app-token')}

    assert marcel.client.delete('/devices/dev_ann1', headers=ANN).status_code == 204

    assert set(_kept_seen(marcel)) == {hash_token('ben-app-token')}


def test_times_are_given_in_whole_seconds(marcel: AppDriver) -> None:
    marcel.clock.passes(microseconds=283931)
    _, user_code = asked(marcel)

    asked_at = marcel.client.get(f'/sign-in-requests/{user_code}', headers=ANN).json()['asked_at']
    macbook = signed_in(marcel)
    marcel.clock.passes(microseconds=5)
    seen = [device['seen_at'] for device in devices(marcel, {'Authorization': f'Bearer {macbook["access_token"]}'})]

    assert asked_at == '2026-12-13T09:00:00+00:00'
    assert seen == ['2026-12-13T09:00:00+00:00', '2026-12-13T09:00:03+00:00']
    assert list(_kept_seen(marcel).values()) == ['2026-12-13T09:00:00+00:00', '2026-12-13T09:00:03+00:00']


# ---- a yes does not outlive the device that gave it -----------------------------------------


@pytest.mark.parametrize('how', ['DELETE /devices/dev_ann1', 'relink', 'relink this phone'])
def test_a_yes_from_a_device_that_is_signed_out_before_it_is_collected_lets_nobody_in(
    marcel: AppDriver, how: str
) -> None:
    """Whoever holds a stolen phone cannot let a device of their own in just before the phone is cut off."""
    other = marcel.family.sign_in('ann', name='A Mac', kind='mac', let_in_by=hash_token('ann-app-token'))
    assert other is not None
    device_code, user_code = asked(marcel)
    assert say_yes(marcel, user_code).status_code == 204

    if how.startswith('DELETE'):
        assert marcel.client.delete(how.split()[1], headers=ANN).status_code == 204
    elif how == 'relink':
        marcel.family.relink('ann')
    else:
        marcel.family.relink('ann', phone='1')

    assert refused(collect(marcel, device_code)) == (400, {'error': 'access_denied'})
    assert refused(collect(marcel, device_code)) == (400, {'error': 'expired_token'})
    assert all(phone.name != "Ann's MacBook" for member in marcel.family.members() for phone in member.phones)


def test_a_yes_holds_while_another_device_of_the_member_is_signed_out(marcel: AppDriver) -> None:
    macbook = signed_in(marcel)
    device_code, user_code = asked(marcel)
    say_yes(marcel, user_code)

    assert marcel.client.delete(f'/devices/{macbook["device"]["id"]}', headers=ANN).status_code == 204

    assert collect(marcel, device_code).status_code == 200
