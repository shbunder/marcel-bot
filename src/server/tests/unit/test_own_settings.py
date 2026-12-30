"""The settings a member keeps for themselves, the file `mine` (docs/contract.md, "Settings")."""

import json
import stat
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx2
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from marcel_server.config import Settings
from marcel_server.own_settings import SETTINGS, OwnSettings, Setting, wanted_with
from marcel_server.push import ANSWERED, PushAddress
from marcel_server.settings_text import MistakesError
from tests.support.app_driver import AppDriver, start_marcel
from tests.support.contract import example
from tests.unit.test_push import _apple

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
DUTCH = {'Accept-Language': 'nl-BE'}
ANNS_PHONE = PushAddress('a1' * 32, sandbox=True)


@pytest.fixture
def marcel() -> Iterator[AppDriver]:
    with start_marcel(Settings()) as driver:
        yield driver


def mine(marcel: AppDriver, who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = marcel.client.get('/settings/mine', headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def values(marcel: AppDriver, who: dict[str, str] = ANN) -> dict[str, object]:
    return {setting['key']: setting['value'] for setting in mine(marcel, who)['settings']}


def change(marcel: AppDriver, changes: dict[str, object], who: dict[str, str] = ANN, version: int | None = None) -> Any:
    version = mine(marcel, who)['version'] if version is None else version
    return marcel.client.patch('/settings/mine', json={'version': version, 'changes': changes}, headers=who)


def changed(marcel: AppDriver, changes: dict[str, object], who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = change(marcel, changes, who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def typed(marcel: AppDriver, text: str, who: dict[str, str] = ANN, version: int | None = None) -> Any:
    version = mine(marcel, who)['version'] if version is None else version
    return marcel.client.put('/settings/mine', json={'version': version, 'text': text}, headers=who)


def mistakes(answer: Any) -> list[tuple[int, str | None, str]]:
    assert answer.status_code == 422, answer.text
    return [(mistake['line'], mistake['key'], mistake['says']) for mistake in answer.json()['mistakes']]


WHOLE = '{\n  "look": "light",\n  "marcel": {\n    "model": "quick"\n  }\n}\n'


# MARK: Reading them


def test_a_member_may_change_the_file_mine(marcel: AppDriver) -> None:
    assert marcel.client.get('/settings', headers=ANN).json() == {'files': ['mine']}
    assert marcel.client.get('/settings', headers=BEN).json() == {'files': ['mine']}


def test_nobody_reads_or_changes_settings_without_a_token(marcel: AppDriver) -> None:
    assert marcel.client.get('/settings').status_code == 401
    assert marcel.client.get('/settings/mine').status_code == 401
    assert marcel.client.patch('/settings/mine', json={'version': 1, 'changes': {}}).status_code == 401
    assert marcel.client.put('/settings/mine', json={'version': 1, 'text': '{}'}).status_code == 401


@pytest.mark.parametrize('file', ['family', 'projects/prj_garden', 'mine/more', 'other'])
def test_a_file_that_is_not_this_members_is_not_there(marcel: AppDriver, file: str) -> None:
    assert marcel.client.get(f'/settings/{file}', headers=ANN).status_code == 404
    assert marcel.client.patch(f'/settings/{file}', json={'version': 1, 'changes': {}}, headers=ANN).status_code == 404
    assert marcel.client.put(f'/settings/{file}', json={'version': 1, 'text': '{}'}, headers=ANN).status_code == 404


def test_before_anything_is_changed_every_setting_is_normal(marcel: AppDriver) -> None:
    shown = mine(marcel)

    assert shown['version'] == 1
    assert values(marcel) == {
        'look': 'device',
        'language': 'device',
        'quiet_hours': '22:00-07:00',
        'marcel.name': 'Marcel',
        'marcel.tone': 'plain',
        'marcel.model': 'auto',
    }
    assert all(setting['value'] == setting['normal'] and not setting['changed'] for setting in shown['settings'])
    assert not any(setting['fixed'] for setting in shown['settings'])
    # Reading writes nothing.
    assert not list(marcel.own._members_dir.glob('*/settings.json'))


def test_what_a_member_gets_is_the_example_of_the_contract(marcel: AppDriver) -> None:
    changed(marcel, {'look': 'dark'})
    changed(marcel, {'marcel.tone': 'warm'})
    shown = changed(marcel, {'quiet_hours': '22:00-07:00'})

    agreed = example('settings_mine')
    # The example shows a member who may not use `deep`; who may use what comes with the family's AI accounts.
    [model] = [setting for setting in agreed['settings'] if setting['key'] == 'marcel.model']
    model['choices'] = ['auto', 'quick', 'normal', 'deep']
    assert shown == agreed
    assert mine(marcel) == agreed


def test_every_setting_that_can_cost_money_says_so(marcel: AppDriver) -> None:
    assert {setting.key for setting in SETTINGS if setting.risks} == {'marcel.model'}
    assert [setting['risks'] for setting in mine(marcel)['settings'] if setting['key'] == 'marcel.model'] == [['money']]


def test_what_a_setting_says_is_in_the_members_language(marcel: AppDriver) -> None:
    dutch = marcel.client.get('/settings/mine', headers=ANN | DUTCH).json()

    assert dutch['settings'][0]['says'] == 'Licht, donker, of zoals je toestel'
    assert '  // Licht, donker, of zoals je toestel\n  "look": "device",' in dutch['text']
    assert all(setting['says'] for setting in dutch['settings'])
    assert all(setting.says.en != setting.says.nl for setting in SETTINGS)


# MARK: Changing some


def test_a_change_leaves_the_other_settings_and_each_member_has_their_own(marcel: AppDriver) -> None:
    changed(marcel, {'look': 'dark', 'language': 'nl'})
    shown = changed(marcel, {'quiet_hours': '21:30-06:00'})

    assert shown['version'] == 3
    assert values(marcel) | {} == {
        'look': 'dark',
        'language': 'nl',
        'quiet_hours': '21:30-06:00',
        'marcel.name': 'Marcel',
        'marcel.tone': 'plain',
        'marcel.model': 'auto',
    }
    assert [setting['key'] for setting in shown['settings'] if setting['changed']] == [
        'look',
        'language',
        'quiet_hours',
    ]
    assert values(marcel, BEN)['look'] == 'device'
    assert mine(marcel, BEN)['version'] == 1


def test_null_puts_a_setting_back_to_normal(marcel: AppDriver) -> None:
    changed(marcel, {'look': 'dark', 'marcel.name': 'Pip', 'marcel.tone': 'playful', 'marcel.model': 'deep'})

    changed(marcel, {'look': None, 'marcel.name': None, 'marcel.tone': None, 'marcel.model': None})

    assert not any(setting['changed'] for setting in mine(marcel)['settings'])
    assert values(marcel)['marcel.name'] == 'Marcel'


def test_the_file_is_the_members_alone_and_keeps_only_what_differs(marcel: AppDriver) -> None:
    changed(marcel, {'look': 'dark', 'language': 'device', 'marcel.name': 'Pip'})

    [kept] = marcel.own._members_dir.glob('*/settings.json')
    assert kept.parent.name == 'ann'
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert json.loads(kept.read_text()) == {'version': 2, 'values': {'look': 'dark'}}
    assert not list(kept.parent.glob('*.new'))


@pytest.mark.parametrize(
    ('changes', 'says'),
    [
        ({'look': 'drak'}, [(0, 'look', '"drak" is not a choice for "look". Did you mean "dark"?')]),
        ({'look': 'x'}, [(0, 'look', '"x" is not a choice for "look".')]),
        ({'look': 3}, [(0, 'look', '3 is not a choice for "look".')]),
        ({'language': 'fr'}, [(0, 'language', '"fr" is not a choice for "language".')]),
        (
            {'marcel.tone': 'Warm and short'},
            [(0, 'marcel.tone', '"Warm and short" is not a choice for "marcel.tone".')],
        ),
        ({'loook': 'dark'}, [(0, None, '"loook" is not a setting of this file. Did you mean "look"?')]),
        ({'avatar': 'frog'}, [(0, None, '"avatar" is not a setting of this file.')]),
        ({'marcel': {'model': 'auto'}}, [(0, None, '"marcel" is not a setting of this file.')]),
        *(
            (
                {'quiet_hours': hours},
                [
                    (
                        0,
                        'quiet_hours',
                        '"quiet_hours" is two different times of the day, such as "22:00-07:00", or "off".',
                    )
                ],
            )
            for hours in (
                '22:00',
                '24:00-07:00',
                '22:60-07:00',
                '9:00-17:00',
                '22:00-22:00',
                '22:00-07:00 ',
                22,
                'Off',
                '',
            )
        ),
        *(
            (
                {'marcel.name': name},
                [(0, 'marcel.name', '"marcel.name" is 1 to 30 characters on one line, without < or >.')],
            )
            for name in ('', '  ', 'x' * 31, 'a\nb', '<system>', 7)
        ),
        *(
            (
                {'marcel.model': model},
                [
                    (
                        0,
                        'marcel.model',
                        '"marcel.model" is auto, quick, normal, deep, or an exact model such as '
                        '"anthropic:claude-opus-5-6".',
                    )
                ],
            )
            for model in ('fast', 'claude-opus-5-6', 'anthropic:', ':x', 'anthropic:a b', 5, ['auto'])
        ),
    ],
)
def test_a_value_a_setting_does_not_take_is_a_mistake_and_nothing_is_changed(
    marcel: AppDriver, changes: dict[str, object], says: list[tuple[int, str | None, str]]
) -> None:
    before = mine(marcel)

    assert mistakes(change(marcel, {'language': 'nl', **changes} if 'language' not in changes else changes)) == says

    assert mine(marcel) == before


def test_all_mistakes_of_one_request_come_together(marcel: AppDriver) -> None:
    answer = change(marcel, {'look': 'drak', 'nothing': 1, 'marcel.tone': 'loud', 'language': 'nl'})

    assert [(line, key) for line, key, _ in mistakes(answer)] == [(0, 'look'), (0, None), (0, 'marcel.tone')]
    assert values(marcel)['language'] == 'device'


def test_a_mistake_has_the_form_of_the_contract(marcel: AppDriver) -> None:
    answer = typed(marcel, '{\n  // Light or dark\n  "look": "drak",\n  "marcel": {"model": "auto"}\n}')

    assert answer.status_code == 422
    assert answer.json() == example('settings_mistakes')


def test_an_exact_model_is_kept_as_given(marcel: AppDriver) -> None:
    changed(marcel, {'marcel.model': 'anthropic:claude-opus-5-6'})

    assert values(marcel)['marcel.model'] == 'anthropic:claude-opus-5-6'
    assert marcel.own.model('ann') == 'anthropic:claude-opus-5-6'
    assert marcel.own.model('ben') == 'auto'


@pytest.mark.parametrize(
    'body',
    [
        {'version': '1', 'changes': {}},
        {'version': 1.5, 'changes': {}},
        {'changes': {}},
        {'version': 1},
        {'version': 1, 'changes': []},
    ],
)
def test_a_change_that_is_no_change_is_refused(marcel: AppDriver, body: dict[str, object]) -> None:
    assert marcel.client.patch('/settings/mine', json=body, headers=ANN).status_code == 422
    assert mine(marcel)['version'] == 1


# MARK: Two that save


def test_of_two_devices_that_save_what_they_read_at_one_moment_the_second_reads_again(marcel: AppDriver) -> None:
    read_by_both = mine(marcel)['version']

    first = change(marcel, {'look': 'dark'}, version=read_by_both)
    second = change(marcel, {'look': 'light'}, version=read_by_both)
    as_text = typed(marcel, WHOLE, version=read_by_both)

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json() == {'detail': 'Somebody saved these settings in between. Read them again.'}
    assert as_text.status_code == 409
    assert values(marcel)['look'] == 'dark'
    assert mine(marcel)['version'] == read_by_both + 1


def test_a_version_that_is_not_the_servers_is_refused_before_the_text_is_read(marcel: AppDriver) -> None:
    assert change(marcel, {'look': 'drak'}, version=7).status_code == 409
    assert typed(marcel, 'no file at all', version=0).status_code == 409
    answer = marcel.client.put('/settings/mine', json={'version': 0, 'text': '{}'}, headers=ANN | DUTCH)
    assert answer.json() == {'detail': 'Iemand heeft deze instellingen intussen opgeslagen. Lees ze opnieuw.'}


# MARK: The whole file as typed


def test_the_text_the_server_wrote_can_be_saved_as_it_is(marcel: AppDriver) -> None:
    before = changed(marcel, {'look': 'dark', 'marcel.name': 'Pip', 'marcel.model': 'quick'})

    answer = typed(marcel, before['text'])

    assert answer.status_code == 200, answer.text
    assert answer.json() == before | {'version': before['version'] + 1}


def test_a_setting_the_text_leaves_out_goes_back_to_normal(marcel: AppDriver) -> None:
    changed(marcel, {'language': 'nl', 'quiet_hours': 'off', 'marcel.name': 'Pip', 'marcel.tone': 'warm'})

    answer = typed(marcel, WHOLE)

    assert answer.status_code == 200, answer.text
    assert values(marcel) == {
        'look': 'light',
        'language': 'device',
        'quiet_hours': '22:00-07:00',
        'marcel.name': 'Marcel',
        'marcel.tone': 'plain',
        'marcel.model': 'quick',
    }


def test_a_setting_with_a_risk_that_the_text_leaves_out_is_a_mistake_that_names_it(marcel: AppDriver) -> None:
    changed(marcel, {'marcel.model': 'deep'})

    answer = typed(marcel, '{\n  "look": "light"\n}')

    assert mistakes(answer) == [
        (
            0,
            'marcel.model',
            '"marcel.model" is missing. A setting that can cost money, share or send something is not put back by '
            'leaving it out.',
        )
    ]
    assert values(marcel)['marcel.model'] == 'deep'
    assert values(marcel)['look'] == 'device'


def test_null_in_the_text_puts_a_setting_back_also_one_with_a_risk(marcel: AppDriver) -> None:
    changed(marcel, {'marcel.model': 'deep', 'look': 'dark'})

    assert typed(marcel, '{"look": null, "marcel": {"model": null}}').status_code == 200

    assert values(marcel)['marcel.model'] == 'auto'
    assert values(marcel)['look'] == 'device'


def test_a_comment_a_quote_or_two_slashes_in_a_value_and_a_comma_after_the_last_are_read(marcel: AppDriver) -> None:
    text = (
        '{\n  /* my own note */\n  "look": "dark", // not "light"\n'
        '  "marcel": {\n    "name": "Pip \\"the\\" // great",\n    "model": "auto",\n  },\n}\n'
    )

    answer = typed(marcel, text)

    assert answer.status_code == 200, answer.text
    assert values(marcel)['marcel.name'] == 'Pip "the" // great'
    assert values(marcel)['look'] == 'dark'
    # A comment the member adds is not kept: the server writes the text from the values.
    assert 'my own note' not in answer.json()['text']
    assert '"name": "Pip \\"the\\" // great"' in answer.json()['text']


@pytest.mark.parametrize(
    ('text', 'says'),
    [
        (
            '{\n  "look": "dark",\n  ,\n  "marcel": {"model": "auto"}\n}',
            [(3, None, 'A name between quotes is missing here.')],
        ),
        ('{\n  "look": "dark"\n  "marcel": {"model": "auto"}\n}', [(3, None, 'A comma or } is missing here.')]),
        ('', [(1, None, 'The { the file begins with is missing here.')]),
        (
            '{\n  "marcel": {"model": "auto"},\n\n  "look": "light",\n  "look": "dark"\n}',
            [(5, None, '"look" is here twice.')],
        ),
        (
            '{\n  "marcel": "Pip"\n}',
            [
                (
                    0,
                    'marcel.model',
                    '"marcel.model" is missing. A setting that can cost money, share or send something '
                    'is not put back by leaving it out.',
                ),
                (2, None, '"marcel" is not a setting of this file.'),
            ],
        ),
        (
            '{\n  "look": "drak",\n  "marcel": {\n    "model": "auto",\n    "tone": "loud",\n    "voice": 1\n  }\n}',
            [
                (2, 'look', '"drak" is not a choice for "look". Did you mean "dark"?'),
                (5, 'marcel.tone', '"loud" is not a choice for "marcel.tone".'),
                (6, None, '"marcel.voice" is not a setting of this file.'),
            ],
        ),
    ],
)
def test_what_is_wrong_in_the_text_is_told_with_its_line_and_nothing_is_changed(
    marcel: AppDriver, text: str, says: list[tuple[int, str | None, str]]
) -> None:
    before = mine(marcel)

    assert mistakes(typed(marcel, text)) == says

    assert mine(marcel) == before


def test_a_mistake_is_told_in_the_members_language(marcel: AppDriver) -> None:
    answer = marcel.client.put('/settings/mine', json={'version': 1, 'text': '{"look": "drak"}'}, headers=ANN | DUTCH)

    assert mistakes(answer) == [
        (
            0,
            'marcel.model',
            '"marcel.model" ontbreekt. Een instelling die geld kan kosten of iets kan delen of versturen, zet je niet '
            'terug door ze weg te laten.',
        ),
        (1, 'look', '"drak" is geen keuze voor "look". Bedoelde je "dark"?'),
    ]


# MARK: One value, whichever door changed it


def test_the_name_and_the_tone_are_those_of_the_assistant(marcel: AppDriver) -> None:
    changed(marcel, {'marcel.name': '  Pip ', 'marcel.tone': 'playful'})

    ann = next(member for member in marcel.family.members() if member.id == 'ann')
    assert (ann.assistant.name, ann.assistant.tone) == ('Pip', 'playful')
    assert values(marcel)['marcel.name'] == 'Pip'

    marcel.client.patch('/assistant', json={'name': 'Otto', 'tone': 'warm', 'avatar': 'frog'}, headers=ANN)

    assert values(marcel)['marcel.name'] == 'Otto'
    assert values(marcel)['marcel.tone'] == 'warm'
    # A change of the settings leaves the avatar, which has no place in the file.
    changed(marcel, {'marcel.tone': 'plain', 'look': 'dark'})
    ann = next(member for member in marcel.family.members() if member.id == 'ann')
    assert (ann.assistant.name, ann.assistant.tone, ann.assistant.avatar) == ('Otto', 'plain', 'frog')
    assert 'avatar' not in mine(marcel)['text']


# MARK: The language


def test_a_language_the_member_chose_wins_over_that_of_the_device_on_every_device(marcel: AppDriver) -> None:
    changed(marcel, {'language': 'nl'})

    in_english = {'Accept-Language': 'en-GB,en;q=0.9'}
    assert (
        marcel.client.get('/settings/mine', headers=ANN | in_english).json()['settings'][0]['says'].startswith('Licht')
    )
    assert marcel.client.get('/settings/mine', headers=ANN).json()['settings'][0]['says'].startswith('Licht')
    # Everything the server writes for them, also a refusal.
    refused = change(marcel, {'look': 'dark'}, version=40)
    assert refused.json()['detail'].startswith('Iemand heeft')
    # Nobody else's.
    assert mine(marcel, BEN)['settings'][0]['says'].startswith('Light')

    changed(marcel, {'language': 'en'})
    assert marcel.client.get('/settings/mine', headers=ANN | DUTCH).json()['settings'][0]['says'].startswith('Light')

    changed(marcel, {'language': 'device'})
    assert marcel.client.get('/settings/mine', headers=ANN | DUTCH).json()['settings'][0]['says'].startswith('Licht')
    assert marcel.client.get('/settings/mine', headers=ANN).json()['settings'][0]['says'].startswith('Light')


def test_a_request_without_a_known_token_is_answered_in_the_language_it_asks_for(marcel: AppDriver) -> None:
    changed(marcel, {'language': 'nl'})

    assert marcel.client.get('/settings/mine', headers={'Authorization': 'Bearer nobody'}).status_code == 401
    assert marcel.client.get('/health').status_code == 200


def give_address(marcel: AppDriver, language: str = 'en') -> None:
    body = {'address': ANNS_PHONE.address, 'sandbox': True}
    assert marcel.client.put('/push', json=body, headers=ANN | {'Accept-Language': language}).status_code == 204


def announced(marcel: AppDriver) -> tuple[list[str], list[str]]:
    """What Ann's phone is told of a reply nobody saw: every notification, and those without sound."""
    marcel.apple.sent.clear()
    marcel.apple.silent.clear()
    marcel.say_and_lose_the_connection('ann', 'Plan my week')
    marcel.wait_for_the_reply('ann')
    return [body for _, _, body in marcel.apple.sent], [body for _, _, body in marcel.apple.silent]


def test_a_notification_is_in_the_language_the_member_chose(marcel: AppDriver) -> None:
    give_address(marcel, 'en')
    changed(marcel, {'language': 'nl', 'quiet_hours': 'off'})

    assert announced(marcel) == ([ANSWERED.nl], [])

    changed(marcel, {'language': 'device'})
    assert announced(marcel) == ([ANSWERED.en], [])


# MARK: The hours without sound


def test_within_the_quiet_hours_a_notification_still_comes_without_sound(marcel: AppDriver) -> None:
    give_address(marcel)
    # Nine in the morning, on the test's clock.
    assert announced(marcel) == ([ANSWERED.en], [])

    marcel.clock.passes(hours=13)
    assert announced(marcel) == ([ANSWERED.en], [ANSWERED.en])

    changed(marcel, {'quiet_hours': 'off'})
    assert announced(marcel) == ([ANSWERED.en], [])

    changed(marcel, {'quiet_hours': '08:00-09:00'})
    assert announced(marcel) == ([ANSWERED.en], [])


@pytest.mark.parametrize(
    ('hours', 'at', 'quiet'),
    [
        ('22:00-07:00', '21:59', False),
        ('22:00-07:00', '22:00', True),
        ('22:00-07:00', '23:59', True),
        ('22:00-07:00', '00:00', True),
        ('22:00-07:00', '06:59', True),
        ('22:00-07:00', '07:00', False),
        ('22:00-07:00', '12:00', False),
        ('13:00-14:30', '12:59', False),
        ('13:00-14:30', '13:00', True),
        ('13:00-14:30', '14:29', True),
        ('13:00-14:30', '14:30', False),
        ('13:00-14:30', '23:00', False),
        ('off', '23:00', False),
    ],
)
def test_the_quiet_hours_begin_at_the_first_time_and_end_before_the_last(
    marcel: AppDriver, hours: str, at: str, quiet: bool
) -> None:
    changed(marcel, {'quiet_hours': hours})

    moment = datetime.fromisoformat(f'2026-12-13T{at}:59.999999+00:00')
    assert marcel.own.quiet('ann', moment) is quiet
    # Somebody else's hours are their own: the normal ones.
    assert marcel.own.quiet('ben', datetime(2026, 12, 13, 12, 0, tzinfo=UTC)) is False
    assert marcel.own.quiet('ben', datetime(2026, 12, 13, 23, 0, tzinfo=UTC)) is True


def test_the_quiet_hours_are_in_the_time_zone_of_the_family(marcel: AppDriver) -> None:
    elsewhere = OwnSettings(marcel.own._members_dir, marcel.family, ZoneInfo('Asia/Tokyo'))

    # Noon in UTC is nine in the evening there, and one in the afternoon in UTC is ten.
    assert elsewhere.quiet('ann', datetime(2026, 12, 13, 12, 0, tzinfo=UTC)) is False
    assert elsewhere.quiet('ann', datetime(2026, 12, 13, 13, 0, tzinfo=UTC)) is True
    assert marcel.own.quiet('ann', datetime(2026, 12, 13, 13, 0, tzinfo=UTC)) is False


@pytest.fixture
def anyio_backend() -> str:
    return 'asyncio'


@pytest.fixture
def key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@pytest.mark.anyio
async def test_a_notification_without_sound_asks_apple_for_none(key: ec.EllipticCurvePrivateKey) -> None:
    seen: list[httpx2.Request] = []
    apple = _apple(key, httpx2.Response(200), seen, [1_790_000_000.0])

    await apple.send(ANNS_PHONE, title='Marcel', body='Answered your message.', sound=False)
    await apple.send(ANNS_PHONE, title='Marcel', body='Answered your message.')

    assert json.loads(seen[0].content) == {'aps': {'alert': {'title': 'Marcel', 'body': 'Answered your message.'}}}
    assert json.loads(seen[1].content)['aps']['sound'] == 'default'


# MARK: A setting that only shows how things are


def test_a_fixed_setting_cannot_be_changed_and_may_be_left_out_of_the_text() -> None:
    settings = [
        Setting('look', SETTINGS[0].says, 'device', 'choice', SETTINGS[0].check),
        Setting('has_key', SETTINGS[0].says, False, 'yes_no', lambda _key, value: value, fixed=True),
    ]
    now = {'look': 'dark', 'has_key': True}

    for given, line in (({'has_key': (False, 0)}, 0), ({'look': ('light', 2), 'has_key': (None, 4)}, 4)):
        with pytest.raises(MistakesError) as refused:
            wanted_with(settings, now, given, whole=line > 0)
        [mistake] = refused.value.mistakes
        assert mistake.shown() == {'line': line, 'key': 'has_key', 'says': '"has_key" cannot be changed here.'}
        assert mistake.says.nl == '"has_key" kan hier niet gewijzigd worden.'

    assert wanted_with(settings, now, {}, whole=True) == {'look': 'device', 'has_key': True}
    assert settings[1].shown(True, 'en')['fixed'] is True
