"""The settings of the family, the file `family` (docs/contract.md, "Settings" and "Which AI")."""

import json
import logging
import threading
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from marcel_server.ai_accounts import Account
from marcel_server.export import export
from marcel_server.family import CHANGES, FamilyFile
from marcel_server.projects import MOST_TRIES
from marcel_server.which_model import Models
from tests.support.app_driver import AppDriver, start_marcel
from tests.support.contract import example, form
from tests.support.setting_names import well_named
from tests.unit.test_job_runs import BINS, NOW, job_notes
from tests.unit.test_projects import (
    a_mac,
    can_be_asked,
    lent,
    look,
    new_project,
    notes,
    project,
    runs,
    stream_of,
    until,
    waits,
)
from tests.unit.test_which_ai import TINY, answered_by, how_it_ended, scripted

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
DUTCH = {'Accept-Language': 'nl-BE'}

WORK: dict[str, object] = {
    'accounts.work.provider': 'openai',
    'accounts.work.quick': 'gpt-5-mini',
    'accounts.work.normal': 'gpt-5',
    'accounts.work.deep': 'gpt-5-pro',
}
"""A second account, at another provider, as a change makes it. Its models have a price."""

A_KEY = 'sk-proj-Zx81kQ0aaaaBBBBccccDDDD9999eeeeFFFF'
"""What a key looks like. Made up."""


@pytest.fixture
def marcel() -> Iterator[AppDriver]:
    with start_marcel() as driver:
        # From now on the family's accounts say which model answers, under the name of the model asked for.
        driver.models.now = Models(driver.ai, scripted(driver), driver.own.model)
        yield driver


@pytest.fixture
def quick(marcel: AppDriver) -> AppDriver:
    """A Marcel whose stream looks often."""
    marcel.server.state.live._tick = 0.01  # pyright: ignore[reportPrivateUsage]
    return marcel


def family(marcel: AppDriver, who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = marcel.client.get('/settings/family', headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def values(marcel: AppDriver) -> dict[str, object]:
    return {setting['key']: setting['value'] for setting in family(marcel)['settings']}


def setting(marcel: AppDriver, key: str, who: dict[str, str] = ANN) -> dict[str, Any]:
    return next(setting for setting in family(marcel, who)['settings'] if setting['key'] == key)


def change(marcel: AppDriver, changes: dict[str, object], who: dict[str, str] = ANN, version: int | None = None) -> Any:
    version = family(marcel)['version'] if version is None else version
    return marcel.client.patch('/settings/family', json={'version': version, 'changes': changes}, headers=who)


def changed(marcel: AppDriver, changes: dict[str, object], who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = change(marcel, changes, who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def typed(marcel: AppDriver, text: str, who: dict[str, str] = ANN, version: int | None = None) -> Any:
    version = family(marcel)['version'] if version is None else version
    return marcel.client.put('/settings/family', json={'version': version, 'text': text}, headers=who)


def mistakes(answer: Any) -> list[tuple[int, str | None, str]]:
    assert answer.status_code == 422, answer.text
    return [(mistake['line'], mistake['key'], mistake['says']) for mistake in answer.json()['mistakes']]


def said(answer: Any) -> list[str]:
    return [says for _, _, says in mistakes(answer)]


def is_a_parent(marcel: AppDriver, member: str = 'ben', role: Any = 'parent') -> None:
    marcel.family.change(member, role=role)


def text_with(marcel: AppDriver, old: str, new: str) -> str:
    text = family(marcel)['text']
    assert old in text, text
    return text.replace(old, new)


# MARK: Who it is for


def test_the_owner_and_a_parent_have_the_file_and_another_member_has_not(marcel: AppDriver) -> None:
    is_a_parent(marcel, 'ben', 'member')
    garden = marcel.client.post('/projects', json=example('project_new') | {'folders': []}, headers=ANN).json()['id']

    assert marcel.client.get('/settings', headers=ANN).json() == {'files': ['mine', 'family', f'projects/{garden}']}
    assert marcel.client.get('/settings', headers=BEN).json() == {'files': ['mine']}
    nothing = {'detail': 'There is no file of settings with that name.'}
    assert marcel.client.get('/settings/nothing', headers=BEN).json() == nothing
    for answer in (
        marcel.client.get('/settings/family', headers=BEN),
        change(marcel, {'people.ben.dollars_a_day': None}, BEN),
        typed(marcel, family(marcel)['text'], BEN),
    ):
        # As for a file that is not there: nothing is given away.
        assert (answer.status_code, answer.json()) == (404, nothing)
    assert values(marcel)['people.ben.dollars_a_day'] == 2.5


def test_a_parent_may_change_every_line_their_own_and_the_owners_too(marcel: AppDriver) -> None:
    is_a_parent(marcel)

    assert marcel.client.get('/settings', headers=BEN).json() == {'files': ['mine', 'family']}
    after = changed(marcel, {'people.ben.dollars_a_day': None, 'people.ann.levels': ['quick']}, BEN)

    assert after == family(marcel, BEN) == family(marcel)
    assert values(marcel)['people.ben.dollars_a_day'] is None
    assert values(marcel)['people.ann.levels'] == ['quick']


def test_somebody_who_was_a_parent_a_moment_ago_has_the_file_no_longer(marcel: AppDriver) -> None:
    is_a_parent(marcel)
    read = family(marcel, BEN)
    is_a_parent(marcel, 'ben', 'member')

    answers = [
        marcel.client.get('/settings/family', headers=BEN),
        change(marcel, {'people.ben.dollars_a_day': None}, BEN, read['version']),
        typed(marcel, read['text'], BEN, read['version']),
    ]

    assert [answer.status_code for answer in answers] == [404, 404, 404]
    assert marcel.client.get('/settings', headers=BEN).json() == {'files': ['mine']}
    assert values(marcel)['people.ben.dollars_a_day'] == 2.5


def test_nobody_reads_it_without_signing_in(marcel: AppDriver) -> None:
    assert marcel.client.get('/settings/family').status_code == 401


# MARK: Reading it


def test_before_the_first_save_it_shows_the_one_account_of_the_servers_settings_and_writes_nothing(
    marcel: AppDriver,
) -> None:
    shown = family(marcel)

    assert shown['version'] == 1
    of_home = [setting for setting in shown['settings'] if setting['key'].startswith('accounts.')]
    assert [(setting['key'], setting['value'], setting['changed']) for setting in of_home] == [
        ('accounts.home.provider', 'anthropic', False),
        ('accounts.home.quick', 'claude-haiku-5-5', False),
        ('accounts.home.normal', 'claude-sonnet-5-6', False),
        ('accounts.home.deep', 'claude-opus-5-6', False),
        ('accounts.home.free', False, False),
        ('accounts.home.has_key', True, False),
    ]
    assert not marcel.ai.path.exists()
    assert marcel.ai.saves() == 0


def test_the_file_has_the_contracts_form_and_its_words(marcel: AppDriver) -> None:
    # With an account that has no key yet, so that the example shows what that says.
    changed(marcel, WORK | {'people.ben.levels': ['quick', 'normal'], 'people.ben.dollars_a_day': 2})
    shown = family(marcel)
    agreed = example('settings_family')

    assert form(shown) == form(agreed)
    assert shown['text'] == agreed['text']
    assert shown['settings'] == agreed['settings']
    assert shown['version'] == agreed['version']


def test_the_text_holds_every_setting_but_whether_an_account_has_its_key(marcel: AppDriver) -> None:
    shown = family(marcel)
    lines = shown['text'].splitlines()

    for each in shown['settings']:
        if each['fixed']:
            assert each['key'].endswith('.has_key')
            continue
        name = each['key'].rpartition('.')[2]
        # The same sentence as on a page; only the daily limit names the word somebody types for an empty field.
        above = each['says'].replace('; empty is', '; null is')
        at = next(at for at, line in enumerate(lines) if line.strip() == f'// {above}')
        assert lines[at + 1].strip().rstrip(',') == f'{json.dumps(name)}: {json.dumps(each["value"])}'
    assert 'has_key' not in shown['text']
    # Typed back as it is, it is the same file.
    assert typed(marcel, shown['text']).json()['settings'] == shown['settings']


def test_what_can_cost_money_or_share_something_says_so(marcel: AppDriver) -> None:
    risks = {setting['key'].rpartition('.')[2]: setting['risks'] for setting in family(marcel)['settings']}

    assert risks == {
        'provider': ['money'],
        'quick': ['money'],
        'normal': ['money'],
        'deep': ['money'],
        'free': ['money'],
        'has_key': [],
        'account': ['money'],
        'levels': ['money'],
        'dollars_a_day': ['money'],
        'web': ['share'],
    }


def test_every_setting_has_a_short_name_in_both_languages_without_whose_it_is(marcel: AppDriver) -> None:
    # Two accounts and every member: the same name comes back under each, and never twice under one.
    changed(marcel, WORK)
    english, dutch = family(marcel), family(marcel, ANN | DUTCH)

    well_named(english['settings'])
    well_named(dutch['settings'])
    # Whose it is stands above it, in `about`: the name is the same for every account and for every member.
    for shown in (english, dutch):
        by_kind: dict[str, set[str]] = {}
        for each in shown['settings']:
            by_kind.setdefault(each['key'].rpartition('.')[2], set()).add(each['name'])
        assert all(len(names) == 1 for names in by_kind.values()), by_kind
    names = {setting['key'].rpartition('.')[2]: setting['name'] for setting in english['settings']}
    assert names == {
        'provider': 'AI company',
        'quick': 'Model for quick work',
        'normal': 'Model for normal work',
        'deep': 'Model for deep work',
        'free': 'Costs nothing',
        'has_key': 'Key on the server',
        'account': 'AI account',
        'levels': 'Levels they may use',
        'dollars_a_day': 'Dollars a day',
        'web': 'May use the web',
    }
    assert {setting['key'].rpartition('.')[2]: setting['name'] for setting in dutch['settings']} == {
        'provider': 'AI-bedrijf',
        'quick': 'Model voor snel werk',
        'normal': 'Model voor gewoon werk',
        'deep': 'Model voor diep werk',
        'free': 'Kost niets',
        'has_key': 'Sleutel op de server',
        'account': 'AI-account',
        'levels': 'Toegestane niveaus',
        'dollars_a_day': 'Dollar per dag',
        'web': 'Mag het web gebruiken',
    }
    # An account without its key says what to do in `says`; its name stays what it is.
    assert setting(marcel, 'accounts.work.has_key')['name'] == 'Key on the server'


def test_it_is_written_in_the_language_of_who_reads(marcel: AppDriver) -> None:
    shown = family(marcel, ANN | DUTCH)

    assert [setting['says'] for setting in shown['settings']][:6] == [
        'Bij welk AI-bedrijf het account "home" is',
        'Het model van "home" voor snel werk: kleine dingen op de achtergrond, en gesprekken die op snel staan',
        'Het model van "home" voor gewoon werk: Marcel, de sidekicks en taken',
        'Het model van "home" voor diep werk, voor wie het beste mag vragen',
        '"home" kost niets, dus wat het antwoordt telt bij niemands limiet',
        'Of de server de sleutel van "home" heeft',
    ]
    assert [setting['says'] for setting in shown['settings']][-4:] == [
        'Welk AI-account Ben gebruikt',
        'Welke niveaus Ben mag gebruiken: quick, normal, deep',
        'Hoeveel dollar Ben per dag mag uitgeven; leeg is geen limiet',
        "Marcel mag voor Ben op het web zoeken en pagina's lezen",
    ]
    assert '// heeft zijn sleutel: ja' in shown['text']
    # In the text somebody types the word, so only there the line names it.
    assert '// Hoeveel dollar Ben per dag mag uitgeven; null is geen limiet\n      "dollars_a_day"' in shown['text']
    assert 'leeg is geen limiet' not in shown['text']
    # The text itself says each setting in that language too, above its line.
    assert '      // Bij welk AI-bedrijf het account "home" is\n      "provider": "anthropic",' in shown['text']
    assert '// Which AI company' not in shown['text']
    wrong = said(change(marcel, {'people.ben.web': 'yes', 'accounts.home': None}, ANN | DUTCH))
    assert wrong == [
        'Het account "home" kan niet weggenomen worden: de familie heeft er minstens één nodig.',
        '"people.ben.web" is true of false.',
    ]


# MARK: The key of an account


def test_an_account_without_its_key_says_so_with_the_name_of_the_variable_and_stands_with_what_changed(
    marcel: AppDriver,
) -> None:
    shown = changed(marcel, WORK)

    has_key = next(setting for setting in shown['settings'] if setting['key'] == 'accounts.work.has_key')
    assert (has_key['value'], has_key['normal'], has_key['changed'], has_key['fixed']) == (False, True, True, True)
    # What it says is what to do, for an app that shows the sentence and not the text.
    assert has_key['says'] == 'The server has no key for "work": put MARCEL_KEY_WORK in the server\'s secrets file'
    assert setting(marcel, 'accounts.work.has_key', ANN | DUTCH)['says'] == (
        'De server heeft geen sleutel voor "work": zet MARCEL_KEY_WORK in het bestand met geheimen van de server'
    )
    assert setting(marcel, 'accounts.home.has_key')['says'] == 'Whether the server has the key of "home"'
    assert "// has its key: no, put MARCEL_KEY_WORK in the server's secrets file" in shown['text']
    assert shown['text'].count('// has its key: yes') == 1
    dutch = family(marcel, ANN | DUTCH)['text']
    assert '// heeft zijn sleutel: nee, zet MARCEL_KEY_WORK in het bestand met geheimen van de server' in dutch

    marcel.keys['MARCEL_KEY_WORK'] = A_KEY

    assert setting(marcel, 'accounts.work.has_key')['value'] is True
    assert setting(marcel, 'accounts.work.has_key')['says'] == 'Whether the server has the key of "work"'
    assert family(marcel)['text'].count('// has its key: yes') == 2


def test_every_setting_says_whose_it_is_by_the_name_to_show(marcel: AppDriver) -> None:
    shown = changed(marcel, WORK)

    about = {each['key']: each['about'] for each in shown['settings']}
    assert set(about.values()) == {'home', 'work', 'Ann', 'Ben'}
    for key, name in about.items():
        group, who, _ = key.split('.')
        # An account is shown by its name; a member by their name, which is not their id.
        assert name == (who if group == 'accounts' else who.capitalize())
    assert shown == family(marcel)


@pytest.mark.parametrize('how', ['changes', 'text'])
def test_whether_an_account_has_its_key_cannot_be_changed_here(marcel: AppDriver, how: str) -> None:
    if how == 'changes':
        answer = change(marcel, {'accounts.home.has_key': False})
        line = 0
    else:
        answer = typed(
            marcel, text_with(marcel, '"provider": "anthropic",', '"has_key": true, "provider": "anthropic",')
        )
        line = 7

    assert mistakes(answer) == [(line, 'accounts.home.has_key', '"accounts.home.has_key" cannot be changed here.')]


def test_no_key_and_no_place_of_the_secrets_file_is_ever_in_an_answer(marcel: AppDriver) -> None:
    marcel.keys['MARCEL_KEY_WORK'] = A_KEY
    changed(marcel, WORK)

    everything = json.dumps(
        [family(marcel), family(marcel, ANN | DUTCH), marcel.client.get('/settings', headers=ANN).json()]
    )

    assert A_KEY not in everything
    assert marcel.keys['MARCEL_KEY_HOME'] not in everything
    assert A_KEY[:12] not in everything
    assert '/' not in everything.replace('// ', '')
    assert A_KEY not in marcel.ai.path.read_text()


@pytest.mark.parametrize(
    'changes',
    [
        {'accounts.home.normal': A_KEY},
        {f'accounts.{A_KEY}.provider': 'openai'},
        {f'accounts.{A_KEY.lower()}': None},
        {'accounts.home.provider': A_KEY},
        {'people.ben.account': A_KEY},
        {f'people.{A_KEY}.web': True},
        {A_KEY: 1},
    ],
)
def test_a_key_typed_by_mistake_where_a_name_belongs_is_not_quoted_back_and_not_logged(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture, changes: dict[str, object]
) -> None:
    with caplog.at_level(logging.DEBUG):
        by_changes = change(marcel, changes)
        value = next(iter(changes.values()))
        by_text = typed(marcel, text_with(marcel, '"provider": "anthropic"', f'"provider": {json.dumps(value)}'))

    for answer in (by_changes, by_text):
        assert answer.status_code == 422
        for part in (A_KEY, A_KEY.lower(), A_KEY[:20], A_KEY[:20].lower(), A_KEY[-12:], A_KEY[-12:].lower()):
            assert part not in answer.text
    assert A_KEY[:12].lower() not in caplog.text.lower()
    assert not marcel.ai.path.exists()


# MARK: The accounts


def test_setting_the_provider_of_a_name_that_is_not_there_makes_the_account_with_its_levels(marcel: AppDriver) -> None:
    shown = changed(marcel, WORK)

    assert [key for key in values(marcel) if key.startswith('accounts.')] == [
        *(f'accounts.home.{what}' for what in ('provider', 'quick', 'normal', 'deep', 'free', 'has_key')),
        *(f'accounts.work.{what}' for what in ('provider', 'quick', 'normal', 'deep', 'free', 'has_key')),
    ]
    assert values(marcel) | WORK == values(marcel)
    assert values(marcel)['accounts.work.free'] is False
    assert shown['version'] == 2
    # The first save keeps all of it: the account of the server's settings too.
    assert [account.name for account in marcel.ai.accounts()] == ['home', 'work']
    assert marcel.ai.saves() == 1
    assert setting(marcel, 'people.ann.account')['choices'] == ['home', 'work']


def test_a_new_account_of_a_provider_the_server_knows_gets_its_usual_models(marcel: AppDriver) -> None:
    changed(marcel, {'accounts.second.provider': 'anthropic', 'accounts.second.deep': 'claude-opus-5-5'})

    now = values(marcel)
    assert (now['accounts.second.quick'], now['accounts.second.normal']) == ('claude-haiku-5-5', 'claude-sonnet-5-6')
    assert now['accounts.second.deep'] == 'claude-opus-5-5'
    deep = setting(marcel, 'accounts.second.deep')
    assert (deep['normal'], deep['changed']) == ('claude-opus-5-6', True)
    # Put back with null.
    changed(marcel, {'accounts.second.deep': None})
    assert values(marcel)['accounts.second.deep'] == 'claude-opus-5-6'


def test_a_new_account_of_a_provider_without_usual_models_needs_its_three_levels(marcel: AppDriver) -> None:
    answer = change(marcel, {'accounts.work.provider': 'openai', 'accounts.work.normal': 'gpt-5'})

    needed = '"{key}" is needed: the server knows no usual model for this AI company.'
    assert mistakes(answer) == [
        (0, 'accounts.work.quick', needed.format(key='accounts.work.quick')),
        (0, 'accounts.work.deep', needed.format(key='accounts.work.deep')),
    ]
    assert not marcel.ai.path.exists()


def test_a_setting_without_a_normal_value_shows_its_own_and_cannot_be_put_back(marcel: AppDriver) -> None:
    changed(marcel, WORK)

    for key in ('accounts.work.provider', 'accounts.work.quick', 'accounts.home.provider'):
        shown = setting(marcel, key)
        assert (shown['normal'], shown['changed']) == (shown['value'], False)
    assert said(change(marcel, {'accounts.work.provider': None})) == [
        '"accounts.work.provider" is needed: an account is with one AI company.'
    ]
    assert said(change(marcel, {'accounts.work.quick': None})) == [
        '"accounts.work.quick" is needed: the server knows no usual model for this AI company.'
    ]


@pytest.mark.parametrize(
    'name',
    ['Work', '9lives', 'a' * 21, 'with-dash', 'wörk', 'two words', '', 'a.b'],
)
def test_an_account_has_a_name_of_1_to_20_small_letters_or_digits_that_starts_with_a_letter(
    marcel: AppDriver, name: str
) -> None:
    answer = change(marcel, {f'accounts.{name}.provider': 'anthropic'})

    assert answer.status_code == 422, answer.text
    assert not marcel.ai.path.exists()


@pytest.mark.parametrize('name', ['constructor', 'null', 'a', 'a' * 20, 'accounts', 'people', 'tostring', 'home2'])
def test_an_account_may_have_a_name_that_means_something_to_a_program(marcel: AppDriver, name: str) -> None:
    changed(marcel, {f'accounts.{name}.provider': 'anthropic', 'people.ben.account': name})

    assert values(marcel)['people.ben.account'] == name
    assert marcel.ai.of('ben')[0].name == name
    assert f'"{name}": {{' in family(marcel)['text']
    # And it goes away again, typed.
    text = family(marcel)['text'].replace(f'"account": "{name}"', '"account": "home"')
    start = text.index(f'    "{name}": {{')
    end = text.index('    }', start) + len('    }')
    without = typed(marcel, f'{text[:start]}    "{name}": null{text[end:]}')
    assert without.status_code == 200, without.text
    assert [account.name for account in marcel.ai.accounts()] == ['home']


def test_fields_of_an_account_that_is_not_there_do_not_make_it(marcel: AppDriver) -> None:
    answer = change(marcel, {'accounts.work.quick': 'gpt-5-mini', 'accounts.work.free': True})

    assert mistakes(answer) == [
        (0, 'accounts.work.quick', 'There is no account "work". To make it, set "accounts.work.provider".')
    ]


def test_a_provider_is_one_of_the_eight(marcel: AppDriver) -> None:
    assert setting(marcel, 'accounts.home.provider')['choices'] == [
        'anthropic',
        'openai',
        'google',
        'groq',
        'mistral',
        'cohere',
        'xai',
        'bedrock',
    ]
    assert said(change(marcel, {'accounts.work.provider': 'opnai'})) == [
        '"opnai" is not a choice for "accounts.work.provider". Did you mean "openai"?'
    ]
    assert said(change(marcel, {'accounts.home.provider': 7})) == ['7 is not a choice for "accounts.home.provider".']


@pytest.mark.parametrize(
    ('model', 'says'),
    [
        (
            'anthropic:claude-sonnet-5-6',
            '"accounts.work.normal": a model is written without its AI company in front, as "claude-sonnet-5-6". '
            'The account says which company it is.',
        ),
        (
            'openai:gpt-5',
            '"accounts.work.normal": a model is written without its AI company in front, as "claude-sonnet-5-6". '
            'The account says which company it is.',
        ),
        (
            'claude-sonnet-5-6',
            '"accounts.work.normal": the price list does not know "claude-sonnet-5-6", so no daily limit could count '
            'it. Choose a model it knows, or say that the account is free.',
        ),
        (
            'gpt-of-next-year',
            '"accounts.work.normal": the price list does not know "gpt-of-next-year", so no daily limit could count '
            'it. Choose a model it knows, or say that the account is free.',
        ),
        ('', None),
        ('two words', None),
        ('x' * 101, None),
        (5, None),
        (['gpt-5'], None),
        ('line\nbreak', None),
    ],
)
def test_a_model_is_written_without_its_provider_and_has_a_price(
    marcel: AppDriver, model: object, says: str | None
) -> None:
    changed(marcel, WORK)

    answer = change(marcel, {'accounts.work.normal': model})

    no_model = (
        '"accounts.work.normal" is the name of a model, of at most 100 characters without a space, such as '
        '"claude-sonnet-5-6".'
    )
    assert mistakes(answer) == [(0, 'accounts.work.normal', says or no_model)]
    assert values(marcel)['accounts.work.normal'] == 'gpt-5'


def test_on_a_free_account_a_model_needs_no_price(marcel: AppDriver) -> None:
    changed(marcel, {**WORK, 'accounts.work.normal': 'gpt-of-next-year', 'accounts.work.free': True})

    assert values(marcel)['accounts.work.normal'] == 'gpt-of-next-year'
    # No longer free: the model without a price is a mistake then, though it is not named in the change.
    assert mistakes(change(marcel, {'accounts.work.free': False})) == [
        (
            0,
            'accounts.work.normal',
            '"accounts.work.normal": the price list does not know "gpt-of-next-year", so no daily limit could count '
            'it. Choose a model it knows, or say that the account is free.',
        )
    ]
    changed(marcel, {'accounts.work.free': None, 'accounts.work.normal': 'gpt-5'})
    assert values(marcel)['accounts.work.free'] is False


def test_another_provider_for_an_account_looks_at_its_models_again(marcel: AppDriver) -> None:
    answer = change(marcel, {'accounts.home.provider': 'openai'})

    assert [key for _, key, _ in mistakes(answer)] == [
        f'accounts.home.{level}' for level in ('quick', 'normal', 'deep')
    ]
    changed(
        marcel,
        {'accounts.home.provider': 'openai', **{key.replace('work', 'home'): value for key, value in WORK.items()}},
    )
    assert values(marcel)['accounts.home.deep'] == 'gpt-5-pro'


def test_a_value_that_stays_as_it_was_is_not_looked_at_again(marcel: AppDriver) -> None:
    # Saved when the price list knew it, or on an account that was free then: it counts as `auto` meanwhile.
    marcel.ai.keep([Account('home', 'anthropic', 'claude-haiku-5-5', 'claude-of-last-year', 'claude-opus-5-6')], {})

    assert typed(marcel, family(marcel)['text']).status_code == 200
    changed(marcel, {'accounts.home.quick': 'claude-haiku-5-5', 'people.ben.web': False})
    assert values(marcel)['accounts.home.normal'] == 'claude-of-last-year'


def test_free_is_true_or_false(marcel: AppDriver) -> None:
    assert said(change(marcel, {'accounts.home.free': 'yes'})) == ['"accounts.home.free" is true or false.']
    assert said(change(marcel, {'accounts.home.free': 1})) == ['"accounts.home.free" is true or false.']


# MARK: Taking an account away


def test_null_takes_a_whole_account_away_in_changes_and_in_typed_text(marcel: AppDriver) -> None:
    changed(marcel, WORK)
    changed(marcel, {'accounts.work': None})
    assert [account.name for account in marcel.ai.accounts()] == ['home']

    changed(marcel, WORK)
    text = family(marcel)['text']
    start = text.index('    "work": {')
    answer = typed(marcel, text[:start] + '    "work": null\n  },' + text[text.index('\n\n  "people"') :])

    assert answer.status_code == 200, answer.text
    assert [account.name for account in marcel.ai.accounts()] == ['home']
    assert '"work"' not in family(marcel)['text']


def test_an_account_left_out_of_typed_text_is_a_mistake_that_says_how_to_take_it_away(marcel: AppDriver) -> None:
    changed(marcel, WORK)
    text = family(marcel)['text']
    start = text.index(',\n\n    "work": {')

    answer = typed(marcel, text[:start] + '\n  },' + text[text.index('\n\n  "people"') :])

    assert mistakes(answer) == [
        (0, 'accounts.work.provider', '"work" is missing. To remove an account, write "work": null.')
    ]
    assert [account.name for account in marcel.ai.accounts()] == ['home', 'work']


def test_an_account_in_typed_text_holds_its_provider_its_three_levels_and_free(marcel: AppDriver) -> None:
    answer = typed(marcel, text_with(marcel, '"free": false', '').replace('"deep": "claude-opus-5-6",', ''))

    left_out = (
        '"{key}" is missing. A setting that can cost money, share or send something is not put back by leaving it out.'
    )
    assert mistakes(answer) == [
        (0, 'accounts.home.deep', left_out.format(key='accounts.home.deep')),
        (0, 'accounts.home.free', left_out.format(key='accounts.home.free')),
    ]


def test_the_last_account_cannot_be_taken_away(marcel: AppDriver) -> None:
    answer = change(marcel, {'accounts.home': None})

    assert mistakes(answer) == [
        (0, 'accounts.home.provider', 'The account "home" cannot be taken away: the family needs at least one.')
    ]
    changed(marcel, WORK)
    both = change(marcel, {'accounts.home': None, 'accounts.work': None})
    assert [key for _, key, _ in mistakes(both)] == ['accounts.home.provider', 'accounts.work.provider']
    # With another one made in the same change it is not the last.
    changed(
        marcel,
        {
            'accounts.home': None,
            'accounts.work': None,
            'accounts.third.provider': 'anthropic',
            'people.ann.account': 'third',
            'people.ben.account': 'third',
        },
    )
    assert [account.name for account in marcel.ai.accounts()] == ['third']


def test_an_account_a_member_uses_cannot_be_taken_away_and_the_mistake_names_them(marcel: AppDriver) -> None:
    changed(marcel, {**WORK, 'people.ben.account': 'work'})

    assert mistakes(change(marcel, {'accounts.work': None})) == [
        (
            0,
            'accounts.work.provider',
            'The account "work" is still used by Ben. Put them on another account first, or in the same change.',
        )
    ]
    # Also when they have it as the normal one: Ann was never put on `home`, it is the first.
    marcel.ai.keep(marcel.ai.accounts(), {'ben': ('work', ('quick', 'normal', 'deep'))})
    assert said(change(marcel, {'accounts.home': None})) == [
        'The account "home" is still used by Ann. Put them on another account first, or in the same change.'
    ]
    assert [account.name for account in marcel.ai.accounts()] == ['home', 'work']


@pytest.mark.parametrize('first', ['the account', 'the member'])
def test_an_account_is_taken_away_in_the_request_that_moves_its_last_member_whichever_comes_first(
    marcel: AppDriver, first: str
) -> None:
    changed(marcel, {**WORK, 'people.ben.account': 'work'})
    two: list[tuple[str, object]] = [('accounts.work', None), ('people.ben.account', 'home')]

    changed(marcel, dict(two if first == 'the account' else reversed(two)))

    assert [account.name for account in marcel.ai.accounts()] == ['home']
    assert values(marcel)['people.ben.account'] == 'home'


@pytest.mark.parametrize('first', ['the account', 'the member'])
def test_the_same_in_typed_text_whichever_stands_first(marcel: AppDriver, first: str) -> None:
    changed(marcel, {**WORK, 'people.ben.account': 'work'})
    text = family(marcel)['text'].replace('"account": "work"', '"account": "home"')
    accounts = text[text.index('  "accounts"') : text.index(',\n\n  "people"')]
    people = text[text.index('  "people"') : text.rindex('\n}')]
    accounts = accounts[: accounts.index(',\n\n    "work": {')] + ',\n    "work": null\n  }'
    parts = [accounts, people] if first == 'the account' else [people, accounts]

    answer = typed(marcel, '{\n' + ',\n\n'.join(parts) + '\n}\n')

    assert answer.status_code == 200, answer.text
    assert [account.name for account in marcel.ai.accounts()] == ['home']
    assert marcel.ai.of('ben')[0].name == 'home'


def test_a_member_put_back_to_the_normal_account_gets_the_first_one_that_stays(marcel: AppDriver) -> None:
    changed(marcel, WORK)

    changed(marcel, {'accounts.home': None, 'people.ann.account': None, 'people.ben.account': None})

    assert values(marcel)['people.ann.account'] == values(marcel)['people.ben.account'] == 'work'
    assert setting(marcel, 'people.ann.account')['normal'] == 'work'


def test_an_account_that_is_not_there_cannot_be_taken_away_nor_changed_while_it_is(marcel: AppDriver) -> None:
    changed(marcel, WORK)

    assert said(change(marcel, {'accounts.nothing': None})) == ['There is no account "nothing" to take away.']
    assert said(change(marcel, {'accounts.work': None, 'accounts.work.free': True})) == [
        '"accounts.work.free": the account "work" is taken away in the same change.'
    ]
    assert said(change(marcel, {'accounts.work': 'gone'})) == ['"accounts.work" is not a setting of this file.']


# MARK: The members


def test_a_new_account_and_a_member_on_it_in_one_request(marcel: AppDriver) -> None:
    changed(marcel, {**WORK, 'people.ben.account': 'work', 'people.ben.levels': ['deep', 'quick']})

    assert values(marcel)['people.ben.account'] == 'work'
    # In their order, however they were given.
    assert values(marcel)['people.ben.levels'] == ['quick', 'deep']
    marcel.say('ben', 'Hello')
    marcel.say('ann', 'Hello')
    # Normal is not Ben's: the nearest level below.
    assert answered_by(marcel, 'ben') == ['gpt-5-mini']
    assert answered_by(marcel, 'ann') == ['claude-sonnet-5-6']


def test_every_member_has_their_four_settings_from_the_day_they_are_in_the_family(marcel: AppDriver) -> None:
    before = family(marcel)['version']
    marcel.family.add(name='Cleo', role='member')

    now = values(marcel)

    assert {key: value for key, value in now.items() if key.startswith('people.cleo.')} == {
        'people.cleo.account': 'home',
        'people.cleo.levels': ['quick', 'normal', 'deep'],
        'people.cleo.dollars_a_day': None,
        'people.cleo.web': True,
    }
    assert setting(marcel, 'people.cleo.web')['says'] == 'Marcel may search the web and read pages for Cleo'
    assert family(marcel)['version'] == before + 1
    marcel.family.remove('cleo')
    assert not any(key.startswith('people.cleo.') for key in values(marcel))
    assert family(marcel)['version'] == before + 2


def test_a_key_of_an_id_that_is_no_member_is_a_mistake(marcel: AppDriver) -> None:
    assert mistakes(change(marcel, {'people.zed.web': False, 'people.zed.account': 'home'})) == [
        (0, None, '"people.zed.web": the family has no member with the id "zed".'),
        (0, None, '"people.zed.account": the family has no member with the id "zed".'),
    ]


def test_the_text_with_a_member_who_left_since_it_was_read_is_not_saved(marcel: AppDriver) -> None:
    marcel.family.add(name='Cleo', role='member')
    read = family(marcel)
    marcel.family.remove('cleo')

    # Somebody left: the file is another one.
    assert typed(marcel, read['text'], version=read['version']).status_code == 409
    # And read again but typed with the old text: the lines of who left are mistakes, each with its line.
    answer = typed(marcel, read['text'])
    assert [key for _, key, _ in mistakes(answer)] == [None] * 4
    assert all('the family has no member with the id "cleo"' in says for says in said(answer))
    assert all(line > 0 for line, _, _ in mistakes(answer))


def test_a_member_who_came_since_the_text_was_read_makes_it_another_file(marcel: AppDriver) -> None:
    read = family(marcel)
    marcel.family.add(name='Cleo', role='member')

    assert typed(marcel, read['text'], version=read['version']).status_code == 409
    left_out = said(typed(marcel, read['text']))
    assert len(left_out) == 4
    assert all(says.startswith('"people.cleo.') and 'is missing' in says for says in left_out)


def test_in_typed_text_every_member_is_there_with_all_four(marcel: AppDriver) -> None:
    answer = typed(marcel, text_with(marcel, '"dollars_a_day": 2.5,', '').replace('"web": true', '', 1))

    assert [(line, key) for line, key, _ in mistakes(answer)] == [
        (0, 'people.ann.web'),
        (0, 'people.ben.dollars_a_day'),
    ]


def test_an_account_of_a_member_is_one_that_is_there(marcel: AppDriver) -> None:
    changed(marcel, WORK)

    assert said(change(marcel, {'people.ben.account': 'wrok'})) == [
        '"wrok" is not a choice for "people.ben.account". Did you mean "work"?'
    ]
    assert said(change(marcel, {'people.ben.account': 5})) == ['5 is not a choice for "people.ben.account".']


@pytest.mark.parametrize(
    'levels', [[], ['quick', 'quick'], ['fast'], 'quick', ['quick', 5], [['quick']], {'quick': True}, 3]
)
def test_levels_are_some_of_the_three_each_once_and_at_least_one(marcel: AppDriver, levels: object) -> None:
    assert said(change(marcel, {'people.ben.levels': levels})) == [
        '"people.ben.levels" is a list of at least one of "quick", "normal" and "deep", each once.'
    ]


def test_levels_put_back_to_normal_are_all_three(marcel: AppDriver) -> None:
    changed(marcel, {'people.ben.levels': ['deep']})
    levels = setting(marcel, 'people.ben.levels')
    assert (levels['value'], levels['kind'], levels['choices']) == (['deep'], 'choices', ['quick', 'normal', 'deep'])

    changed(marcel, {'people.ben.levels': None})

    assert values(marcel)['people.ben.levels'] == ['quick', 'normal', 'deep']


@pytest.mark.parametrize('amount', [0, -1, 0.001, 2.555, '2', True, [2], 1e400, -0.0])
def test_a_daily_limit_is_above_zero_with_at_most_two_decimals(marcel: AppDriver, amount: object) -> None:
    body = json.dumps({'version': 1, 'changes': {'people.ben.dollars_a_day': amount}}).replace('Infinity', '1e400')
    answer = marcel.client.patch('/settings/family', content=body, headers=ANN | {'Content-Type': 'application/json'})

    assert answer.status_code == 422, answer.text
    assert marcel.family.members()[1].daily_budget_usd == Decimal('2.50')


@pytest.mark.parametrize(
    ('amount', 'kept', 'shown'),
    [
        (2, '2', 2),
        (0.01, '0.01', 0.01),
        (2.5, '2.5', 2.5),
        (1999.99, '1999.99', 1999.99),
        (3.0, '3.0', 3),
        (None, None, None),
    ],
)
def test_a_daily_limit_is_the_members_one_limit_in_the_family_file(
    marcel: AppDriver, amount: float | None, kept: str | None, shown: object
) -> None:
    changed(marcel, {'people.ben.dollars_a_day': amount})

    assert marcel.family.members()[1].daily_budget_usd == (None if kept is None else Decimal(kept))
    limit = setting(marcel, 'people.ben.dollars_a_day')
    assert (limit['value'], limit['normal'], limit['kind']) == (shown, None, 'number')
    assert type(limit['value']) is type(shown)


def test_the_limit_holds_from_the_members_next_message(marcel: AppDriver) -> None:
    changed(marcel, {'people.ann.dollars_a_day': 0.01})
    marcel.family.change('ann', daily_budget_usd=TINY)

    assert how_it_ended(marcel, 'ann', 'One') == 'answered'
    assert how_it_ended(marcel, 'ann', 'Two') == 'daily_limit'
    changed(marcel, {'people.ann.dollars_a_day': None})
    assert how_it_ended(marcel, 'ann', 'Three') == 'answered'


def test_the_web_is_true_or_false_and_is_the_members_own_in_the_family_file(marcel: AppDriver) -> None:
    changed(marcel, {'people.ben.web': False})

    assert marcel.family.members()[1].web is False
    assert said(change(marcel, {'people.ben.web': 'no'})) == ['"people.ben.web" is true or false.']
    changed(marcel, {'people.ben.web': None})
    assert marcel.family.members()[1].web is True


def test_all_mistakes_of_one_request_come_together_and_nothing_is_changed(marcel: AppDriver) -> None:
    answer = change(
        marcel,
        {
            'people.ben.dollars_a_day': 5,
            'people.ben.web': 'no',
            'accounts.home.free': True,
            'accounts.home.quick': 'two words',
            'nothing': 1,
            'accounts': None,
            'people.ben': None,
            'accounts.home.colour': 'red',
        },
    )

    assert [key for _, key, _ in mistakes(answer)] == [None, None, None, None, 'accounts.home.quick', 'people.ben.web']
    assert marcel.family.members()[1].daily_budget_usd == Decimal('2.50')
    assert not marcel.ai.path.exists()
    assert family(marcel)['version'] == 1


def test_a_mistake_in_typed_text_has_its_line(marcel: AppDriver) -> None:
    text = family(marcel)['text'].replace('"levels": ["quick", "normal", "deep"]', '"levels": []', 1)

    answer = typed(marcel, text.replace('"free": false', '"free": "no"'))

    lines = text.splitlines()
    assert mistakes(answer) == [
        (lines.index('      "free": false') + 1, 'accounts.home.free', '"accounts.home.free" is true or false.'),
        (
            lines.index('      "levels": [],') + 1,
            'people.ann.levels',
            '"people.ann.levels" is a list of at least one of "quick", "normal" and "deep", each once.',
        ),
    ]


def test_text_that_cannot_be_read_is_one_mistake_about_the_text(marcel: AppDriver) -> None:
    assert mistakes(typed(marcel, '{ "accounts": ')) == [(1, None, 'A value is missing here.')]
    assert typed(marcel, '{}').status_code == 422


# MARK: The version


def test_the_version_goes_up_with_every_save_and_an_older_one_is_refused(marcel: AppDriver) -> None:
    read = family(marcel)
    assert changed(marcel, {'people.ben.levels': ['quick']})['version'] == 2

    for late in (
        change(marcel, {'people.ben.levels': ['deep']}, version=read['version']),
        typed(marcel, read['text'], version=read['version']),
        change(marcel, {'nothing': 1}, version=7),
    ):
        assert (late.status_code, late.json()) == (
            409,
            {'detail': 'Somebody saved these settings in between. Read them again.'},
        )
    assert values(marcel)['people.ben.levels'] == ['quick']
    # A save that changes nothing is a save too.
    assert changed(marcel, {})['version'] == 3


def test_the_owners_command_changing_a_limit_while_a_parent_types_makes_theirs_too_late(marcel: AppDriver) -> None:
    read = family(marcel)
    # The owner's command is another program, with the family file of its own.
    command = FamilyFile(marcel.family.path)
    command.change('ben', daily_budget_usd=Decimal('9'))

    late = typed(marcel, read['text'], version=read['version'])

    assert late.status_code == 409
    assert family(marcel)['version'] == read['version'] + 1
    assert values(marcel)['people.ben.dollars_a_day'] == 9
    for moves, does in (
        (True, lambda: command.switch_web('ben', on=False)),
        (True, lambda: command.change('ben', no_daily_limit=True)),
        # Not shown in the file: no other version.
        (False, lambda: command.change('ben', role='parent')),
        (False, lambda: command.change_assistant('ben', name='Bolt')),
        (False, lambda: command.change('ben', no_daily_limit=True)),
        (False, lambda: command.switch_web('ben', on=False)),
    ):
        before = family(marcel)['version']
        does()
        assert family(marcel)['version'] == before + (1 if moves else 0)


def test_two_saves_at_the_same_moment_do_not_both_get_through(marcel: AppDriver) -> None:
    together = threading.Barrier(6)
    answers: list[Any] = []

    def save(levels: list[str]) -> None:
        together.wait()
        answers.append(change(marcel, {'people.ben.levels': levels}, version=1))

    threads = [threading.Thread(target=save, args=([level],)) for level in ('quick', 'normal', 'deep') * 2]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(answer.status_code for answer in answers) == [200, 409, 409, 409, 409, 409]
    assert marcel.ai.saves() == 1


def test_the_count_of_changes_of_the_family_file_only_goes_up_and_survives_what_it_cannot_read(
    marcel: AppDriver,
) -> None:
    count = marcel.family.path.with_name(CHANGES)
    marcel.family.change('ben', daily_budget_usd=Decimal('4'))
    assert (count.read_text(), marcel.family.changes()) == ('1', 1)

    count.write_text('not a number')

    assert marcel.family.changes() == 0
    marcel.family.switch_web('ben', on=False)
    assert marcel.family.changes() == 1


# MARK: What a change does


def test_a_change_holds_from_a_members_next_message_and_the_conversation_stays(marcel: AppDriver) -> None:
    marcel.say('ben', 'One')

    changed(marcel, {**WORK, 'people.ben.account': 'work'})
    marcel.say('ben', 'Two')
    changed(marcel, {'people.ben.levels': ['quick']})
    reply = marcel.say('ben', 'Three')

    assert answered_by(marcel, 'ben') == ['claude-sonnet-5-6', 'gpt-5', 'gpt-5-mini']
    assert reply == 'Heard 3. Last: Three'


def test_a_turn_that_runs_ends_on_the_model_it_began_with(marcel: AppDriver) -> None:
    marcel.say_and_lose_the_connection('ben', 'One', marcel_finishes=False)

    changed(marcel, {**WORK, 'people.ben.account': 'work', 'people.ben.levels': ['quick']})
    marcel.let_marcel_finish()
    marcel.wait_for_the_reply('ben')
    marcel.say('ben', 'Two')

    assert answered_by(marcel, 'ben') == ['claude-sonnet-5-6', 'gpt-5-mini']


def test_a_members_limit_counts_what_runs_on_two_accounts(marcel: AppDriver) -> None:
    changed(marcel, WORK)
    marcel.family.change('ben', daily_budget_usd=TINY)

    assert how_it_ended(marcel, 'ben', 'On home') == 'answered'
    changed(marcel, {'people.ben.account': 'work'})

    # What was spent on the first account counts on the second.
    assert how_it_ended(marcel, 'ben', 'On work') == 'daily_limit'
    assert answered_by(marcel, 'ben') == ['claude-sonnet-5-6']


def test_a_model_with_a_price_of_zero_is_a_model_with_a_price(
    marcel: AppDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr('marcel_server.family_settings.priced', lambda model: model == 'openai:costs-nothing')

    changed(marcel, {'accounts.work.provider': 'openai', **dict.fromkeys(list(WORK)[1:], 'costs-nothing')})

    assert values(marcel)['accounts.work.normal'] == 'costs-nothing'
    assert values(marcel)['accounts.work.free'] is False


def test_no_key_is_in_an_export_or_in_the_file_of_the_accounts(marcel: AppDriver, tmp_path: Any) -> None:
    marcel.keys['MARCEL_KEY_WORK'] = A_KEY
    changed(marcel, {**WORK, 'people.ann.account': 'work'})
    marcel.say('ann', 'Hello')
    members = marcel.conversations.members_dir

    export('ann', tmp_path / 'out', family=marcel.family, data=members, members=members, timezone=ZoneInfo('UTC'))

    kept = [file.read_bytes() for file in (tmp_path / 'out').rglob('*') if file.is_file()]
    kept.append(marcel.ai.path.read_bytes())
    assert kept
    assert not any(A_KEY.encode() in content or b'the-key-of-home' in content for content in kept)


def test_with_a_file_of_accounts_that_cannot_be_read_the_file_answers_503_and_names_no_place(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    changed(marcel, WORK)
    read = family(marcel)
    marcel.ai.path.write_bytes(b'\xff\xfe\x00')

    with caplog.at_level(logging.ERROR, logger='marcel_server.api'):
        answers = [
            marcel.client.get('/settings/family', headers=ANN),
            change(marcel, {'people.ben.web': False}, version=read['version']),
            typed(marcel, read['text'], version=read['version']),
        ]

    for answer in answers:
        assert (answer.status_code, answer.json()) == (
            503,
            {'detail': "Marcel cannot answer now: the family's AI accounts cannot be read on the server."},
        )
        assert str(marcel.ai.path.parent) not in answer.text
    assert marcel.family.members()[1].web is True
    assert marcel.ai.path.read_bytes() == b'\xff\xfe\x00'
    assert [record.getMessage() for record in caplog.records] == [
        'ai.json is not text: it holds bytes that are no UTF-8. No message is answered until it can be read.'
    ] * 3
    # Their own file is still theirs to read.
    assert marcel.client.get('/settings/mine', headers=ANN).status_code == 200


# MARK: What the review found


def test_the_file_is_read_as_it_stands_at_one_moment_also_while_the_owners_command_changes_a_limit(
    marcel: AppDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = FamilyFile(marcel.family.path)
    changing = threading.Thread(target=lambda: command.change('ben', daily_budget_usd=Decimal('0.50')))
    accounts = marcel.ai.accounts

    def while_the_command_runs() -> tuple[Account, ...]:
        # Between the read of the members and the read of the version. The command, another program, waits for
        # the file meanwhile: it is not through within this time.
        if not changing.ident:
            changing.start()
            changing.join(0.3)
        return accounts()

    monkeypatch.setattr(marcel.ai, 'accounts', while_the_command_runs)
    read = family(marcel)
    changing.join()

    limit = next(each['value'] for each in read['settings'] if each['key'] == 'people.ben.dollars_a_day')
    assert (limit, read['version']) == (2.5, 1)
    # What was read is of before the change: saving it comes too late, and the change stays.
    assert typed(marcel, read['text'], version=read['version']).status_code == 409
    assert (values(marcel)['people.ben.dollars_a_day'], family(marcel)['version']) == (0.5, 2)


@pytest.mark.parametrize('allowed_by_the_command', ['0', '0.005', '1234567.891'])
def test_a_limit_the_owners_command_set_outside_the_rules_does_not_stop_a_save_of_something_else(
    marcel: AppDriver, allowed_by_the_command: str
) -> None:
    marcel.family.change('ben', daily_budget_usd=Decimal(allowed_by_the_command))
    shown = values(marcel)['people.ben.dollars_a_day']
    text = family(marcel)['text']

    # The same text, and one with something else changed.
    assert typed(marcel, text).status_code == 200
    assert (
        typed(marcel, text.replace('"levels": ["quick", "normal", "deep"]', '"levels": ["quick"]')).status_code == 200
    )
    changed(marcel, {'people.ben.dollars_a_day': shown, 'people.ben.web': False})

    assert marcel.family.members()[1].daily_budget_usd == Decimal(allowed_by_the_command)
    assert values(marcel)['people.ben.levels'] == ['quick']
    # A new value keeps the rule: not that of another member either.
    assert said(change(marcel, {'people.ann.dollars_a_day': shown})) == [
        '"people.ann.dollars_a_day" is a number above 0 and at most 1000000, with at most two decimals, or null for '
        'no limit.'
    ]


@pytest.mark.parametrize('amount', ['1' + '0' * 400, '12345678901234567890.12', '1000000.01', '1000001', '1e7'])
def test_a_limit_is_at_most_a_million_dollars_a_day(marcel: AppDriver, amount: str) -> None:
    body = f'{{"version": 1, "changes": {{"people.ben.dollars_a_day": {amount}}}}}'
    by_changes = marcel.client.patch(
        '/settings/family', content=body, headers=ANN | {'Content-Type': 'application/json'}
    )
    by_text = typed(marcel, text_with(marcel, '"dollars_a_day": 2.5', f'"dollars_a_day": {amount}'))

    for answer in (by_changes, by_text):
        assert said(answer) == [
            '"people.ben.dollars_a_day" is a number above 0 and at most 1000000, with at most two decimals, or null '
            'for no limit.'
        ]
    changed(marcel, {'people.ben.dollars_a_day': 1000000})
    assert marcel.family.members()[1].daily_budget_usd == Decimal(1000000)


@pytest.mark.parametrize('level', ['quick', 'normal', 'deep'])
def test_a_key_typed_as_a_model_of_a_free_account_is_not_kept(marcel: AppDriver, level: str) -> None:
    changed(marcel, {**WORK, 'accounts.work.free': True})
    marcel.keys['MARCEL_KEY_WORK'] = 'the-key-of-work-0123456789'

    answers = [
        change(marcel, {f'accounts.work.{level}': A_KEY}),
        typed(marcel, text_with(marcel, f'"{level}": "{WORK[f"accounts.work.{level}"]}"', f'"{level}": "{A_KEY}"')),
        change(
            marcel, {'accounts.gift.provider': 'openai', 'accounts.gift.free': True, f'accounts.gift.{level}': A_KEY}
        ),
    ]

    for answer, account in zip(answers, ('work', 'work', 'gift'), strict=True):
        key = f'accounts.{account}.{level}'
        mistake = next(mistake for mistake in answer.json()['mistakes'] if mistake['key'] == key)
        assert mistake['says'] == (
            f'"{key}": this looks like a key, and a key is never a setting. Put it in the server\'s secrets file as '
            f'MARCEL_KEY_{account.upper()}, and write the name of a model here.'
        )
        assert A_KEY[:12] not in answer.text
    assert A_KEY[:12] not in marcel.ai.path.read_text()
    assert A_KEY[:12] not in json.dumps(family(marcel))
    assert [account.name for account in marcel.ai.accounts()] == ['home', 'work']


def test_a_key_typed_as_an_exact_model_is_not_kept_for_marcel_nor_for_a_sidekick(marcel: AppDriver) -> None:
    changed(marcel, {**WORK, 'accounts.work.free': True, 'people.ann.account': 'work'})
    garden = new_project(marcel)
    as_a_model = f'openai:{A_KEY}'

    mine = marcel.client.patch(
        '/settings/mine', json={'version': 1, 'changes': {'marcel.model': as_a_model}}, headers=ANN
    )
    of_the_project = marcel.client.patch(
        f'/settings/projects/{garden}', json={'version': 1, 'changes': {'sidekick.model': as_a_model}}, headers=ANN
    )
    by_the_door = marcel.client.patch(f'/projects/{garden}', json={'sidekick': {'model': as_a_model}}, headers=ANN)

    for answer, key in ((mine, 'marcel.model'), (of_the_project, 'sidekick.model')):
        assert said(answer) == [
            f'"{key}": this looks like a key, and a key is never a setting. Keys are kept on the server, in its '
            'secrets file.'
        ]
    assert by_the_door.status_code == 422
    for answer in (mine, of_the_project, by_the_door):
        assert A_KEY[:12] not in answer.text
    assert marcel.own.model('ann') == 'auto'
    assert project(marcel, garden)['sidekick']['model'] == 'auto'
    # A model that only has the name of its own stays a choice.
    assert (
        marcel.client.patch(
            '/settings/mine', json={'version': 1, 'changes': {'marcel.model': 'openai:gpt-of-next-year'}}, headers=ANN
        ).status_code
        == 200
    )


# MARK: Hearing of a change


def _told(events: list[dict[str, Any]]) -> list[int]:
    """The versions of the family's file a device was told, in their order."""
    return [event['version'] for event in events if event['event'] == 'settings_changed' and event['file'] == 'family']


def test_the_owner_and_a_parent_are_told_of_the_file_when_the_stream_opens_and_when_its_version_moves(
    quick: AppDriver,
) -> None:
    is_a_parent(quick)

    with stream_of(quick, 'ann-app-token') as anns, stream_of(quick, 'ben-app-token') as bens:
        until(lambda: _told(anns) == [1] and _told(bens) == [1])
        # Saved by the one, by a change and by typed text.
        changed(quick, {'people.ben.levels': ['quick']}, BEN)
        until(lambda: _told(anns) == [1, 2] and _told(bens) == [1, 2])
        assert typed(quick, family(quick)['text']).status_code == 200
        until(lambda: _told(anns) == [1, 2, 3] and _told(bens) == [1, 2, 3])
        # By the owner's command, another program: a limit, and somebody new.
        command = FamilyFile(quick.family.path)
        command.change('ben', daily_budget_usd=Decimal('9'))
        until(lambda: _told(anns) == [1, 2, 3, 4] and _told(bens) == [1, 2, 3, 4])
        command.add(name='Cleo', role='member')
        until(lambda: _told(anns)[-1] == 5 and _told(bens)[-1] == 5)
        # A mistake and a save that came too late change nothing, and nothing is told.
        assert change(quick, {'people.ben.web': 'no'}).status_code == 422
        assert change(quick, {'people.ben.web': False}, version=1).status_code == 409
        quick.own.change('ann', 1, {'look': 'dark'})
        until(lambda: [event['version'] for event in anns if event.get('file') == 'mine'] == [1, 2])

    assert _told(anns) == _told(bens) == [1, 2, 3, 4, 5]
    assert family(quick)['version'] == 5


def test_another_member_is_told_nothing_of_the_file(quick: AppDriver) -> None:
    with stream_of(quick, 'ann-app-token') as anns, stream_of(quick, 'ben-app-token') as bens:
        changed(quick, {'people.ben.levels': ['quick']})
        until(lambda: _told(anns) == [1, 2])
        quick.own.change('ben', 1, {'look': 'dark'})
        until(lambda: [event['version'] for event in bens if event.get('file') == 'mine'] == [1, 2])

    assert _told(bens) == []
    assert all(event.get('file') != 'family' for event in bens)


def test_who_becomes_a_parent_is_told_at_once_and_who_stops_being_one_no_longer(quick: AppDriver) -> None:
    with stream_of(quick, 'ann-app-token') as anns, stream_of(quick, 'ben-app-token') as bens:
        until(lambda: _told(anns) == [1])
        assert _told(bens) == []

        is_a_parent(quick)
        until(lambda: _told(bens) == [1])

        is_a_parent(quick, 'ben', 'member')
        changed(quick, {'people.ben.levels': ['quick']})
        until(lambda: _told(anns) == [1, 2])
        changed(quick, {'people.ben.levels': ['deep']})
        until(lambda: _told(anns) == [1, 2, 3])
        assert _told(bens) == [1]

        # A parent again: told how it stands now, also when that is what they were told last.
        is_a_parent(quick)
        until(lambda: _told(bens) == [1, 3])


def test_while_the_accounts_cannot_be_read_the_stream_stays_open_and_tells_again_after(quick: AppDriver) -> None:
    changed(quick, WORK)
    kept = quick.ai.path.read_bytes()

    with stream_of(quick, 'ann-app-token') as anns:
        until(lambda: _told(anns) == [2])
        quick.ai.path.write_text('{"saves": 1, "accou')
        quick.own.change('ann', 1, {'look': 'dark'})
        # The stream goes on: the member's own file is told.
        until(lambda: [event['version'] for event in anns if event.get('file') == 'mine'] == [1, 2])
        assert _told(anns) == [2]

        quick.ai.path.write_bytes(kept)
        quick.family.switch_web('ben', on=False)
        until(lambda: _told(anns) == [2, 2, 3] or _told(anns) == [2, 3])

    assert _told(anns)[-1] == 3


# MARK: Work on its own while the accounts cannot be read


def test_a_job_that_comes_due_while_the_accounts_cannot_be_read_could_not_be_done_and_says_so(
    marcel: AppDriver, caplog: pytest.LogCaptureFixture
) -> None:
    changed(marcel, WORK)
    kept = marcel.ai.path.read_bytes()
    marcel.jobs.add('ann', BINS, NOW, 'daily')
    marcel.ai.path.write_text('{"saves": 1, "accou')

    with caplog.at_level(logging.ERROR, logger='marcel_server.job_runs'):
        marcel.run_due_jobs()
        marcel.run_due_jobs()

    # Said once, as for any job that failed, and not tried again at once. Nobody was asked.
    assert job_notes(marcel) == [{'instruction': BINS, 'text': f'This job could not be done this time: {BINS}'}]
    assert [record.getMessage() for record in caplog.records] == ['A job could not be done']
    assert marcel.model.sent == []
    # Once the file can be read, the next time it is due it is done.
    marcel.ai.path.write_bytes(kept)
    marcel.clock.now += timedelta(days=1)
    marcel.run_due_jobs()
    assert len(job_notes(marcel)) == 2
    assert len(marcel.model.sent) == 1


def test_work_that_waited_while_the_accounts_cannot_be_read_could_not_be_done_and_says_so(
    marcel: AppDriver, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    mac, token = a_mac(marcel)
    garden = new_project(marcel, mac)
    waits(marcel, garden, mac)
    runs(marcel).seen_within = 0.05
    changed(marcel, WORK)
    marcel.ai.path.write_text('{"saves": 1, "accou')

    with (
        caplog.at_level(logging.ERROR, logger='marcel_server.project_runs'),
        lent(tmp_path).linked(marcel.client, token),
    ):
        for _ in range(MOST_TRIES + 1):
            can_be_asked(marcel, mac)
            look(marcel)

    # Each try is counted, and after the last one it is said and waits no longer.
    said_of_it = 'This waited for the Mac, and could not be done now that it is on: Read the price of the stones'
    assert [note['text'] for note in notes(marcel, garden)] == [said_of_it]
    assert project(marcel, garden)['waiting'] == []
    assert marcel.model.sent == []
    assert {record.getMessage() for record in caplog.records} == {'What waited in a project could not be done'}


# MARK: Faults a member would see, which no test noticed when they were planted


def test_taking_the_last_account_away_is_a_mistake_also_when_a_member_is_put_back_to_the_normal_one(
    marcel: AppDriver,
) -> None:
    """With no account left there is none to put a member on. That is said of the account, in a sentence, and is no
    error of the server."""
    last = (0, 'accounts.home.provider', 'The account "home" cannot be taken away: the family needs at least one.')

    assert mistakes(change(marcel, {'accounts.home': None, 'people.ann.account': None})) == [last]
    assert mistakes(change(marcel, {'accounts.home': None, 'people.ann.account': 'home'})) == [last]
    assert values(marcel)['people.ann.account'] == 'home'


def test_a_colon_in_the_name_of_a_model_is_the_company_in_front_only_when_the_name_starts_with_one(
    marcel: AppDriver,
) -> None:
    """A model somebody trained further has colons in its name. Kept with a company in front it would fail at the
    first answer; refused for its colons it could not be used at all."""
    changed(marcel, {**WORK, 'accounts.work.free': True})

    changed(marcel, {'accounts.work.normal': 'ft:gpt-5:family'})
    answer = change(marcel, {'accounts.work.deep': 'openai:ft:gpt-5'})

    assert values(marcel)['accounts.work.normal'] == 'ft:gpt-5:family'
    assert mistakes(answer) == [
        (
            0,
            'accounts.work.deep',
            '"accounts.work.deep": a model is written without its AI company in front, as "claude-sonnet-5-6". '
            'The account says which company it is.',
        )
    ]


def test_a_mistake_about_an_account_in_typed_text_stands_on_the_line_it_was_typed_on(marcel: AppDriver) -> None:
    """The app on the Mac points at that line."""
    text = family(marcel)['text']
    accounts = '  "accounts": {\n'

    no_such = typed(marcel, text.replace(accounts, f'{accounts}    "nothing": null,\n', 1))
    no_name = typed(
        marcel, text.replace(accounts, f'{accounts}    "Bad Name": {{\n      "provider": "openai"\n    }},\n', 1)
    )
    no_price = typed(marcel, text.replace('"normal": "claude-sonnet-5-6"', '"normal": "claude-of-next-year"'))

    assert [(line, key) for line, key, _ in mistakes(no_such)] == [(3, None)]
    assert [(line, key) for line, key, _ in mistakes(no_name)] == [(4, None)]
    assert [(line, key) for line, key, _ in mistakes(no_price)] == [
        (text.splitlines().index('      "normal": "claude-sonnet-5-6",') + 1, 'accounts.home.normal')
    ]


def test_a_mistake_in_a_change_that_is_not_typed_text_has_line_0(marcel: AppDriver) -> None:
    changed(marcel, WORK)

    both = change(marcel, {'accounts.work': None, 'accounts.work.free': True})

    assert mistakes(both) == [(0, None, '"accounts.work.free": the account "work" is taken away in the same change.')]


def test_a_line_beside_a_switch_says_what_is_on_and_an_empty_field_is_called_empty(marcel: AppDriver) -> None:
    shown = family(marcel, ANN)
    says = {each['key']: each['says'] for each in shown['settings']}

    assert says['accounts.home.free'] == '"home" costs nothing, so what it answers counts in nobody\'s limit'
    assert says['people.ben.web'] == 'Marcel may search the web and read pages for Ben'
    assert says['people.ben.dollars_a_day'] == 'How many dollars Ben may spend in a day; empty is no limit'
    # A page shows an empty field; in the text somebody has to type the word, so only its comment names it.
    assert '      // How many dollars Ben may spend in a day; null is no limit\n      "dollars_a_day"' in shown['text']
    assert '      // Marcel may search the web and read pages for Ben\n      "web"' in shown['text']
    assert '      // "home" costs nothing, so what it answers counts in nobody\'s limit\n      "free"' in shown['text']
    assert 'empty is no limit' not in shown['text']
