"""The settings of a project, the file `projects/{id}` (docs/contract.md, "Settings")."""

import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

from marcel_server.config import Settings
from marcel_server.project_settings import SETTINGS
from tests.support.app_driver import AppDriver, WhoIsAskedFor, start_marcel
from tests.support.contract import example
from tests.support.setting_names import well_named
from tests.unit.test_projects import (
    a_mac,
    conversation,
    new_project,
    of_projects,
    project,
    projects,
    say,
    say_and_hang_up,
    stream_of,
    until,
)

ANN = {'Authorization': 'Bearer ann-app-token'}
BEN = {'Authorization': 'Bearer ben-app-token'}
DUTCH = {'Accept-Language': 'nl'}


@pytest.fixture
def marcel() -> Iterator[AppDriver]:
    with start_marcel(Settings()) as driver:
        yield driver


def file(marcel: AppDriver, project_id: str, who: dict[str, str] = ANN) -> dict[str, Any]:
    answer = marcel.client.get(f'/settings/projects/{project_id}', headers=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


def values(marcel: AppDriver, project_id: str) -> dict[str, object]:
    return {setting['key']: setting['value'] for setting in file(marcel, project_id)['settings']}


def change(marcel: AppDriver, project_id: str, changes: dict[str, object], version: int | None = None) -> Any:
    version = file(marcel, project_id)['version'] if version is None else version
    body = {'version': version, 'changes': changes}
    return marcel.client.patch(f'/settings/projects/{project_id}', json=body, headers=ANN)


def changed(marcel: AppDriver, project_id: str, changes: dict[str, object]) -> dict[str, Any]:
    answer = change(marcel, project_id, changes)
    assert answer.status_code == 200, answer.text
    return answer.json()


def typed(marcel: AppDriver, project_id: str, text: str, version: int | None = None) -> Any:
    version = file(marcel, project_id)['version'] if version is None else version
    return marcel.client.put(f'/settings/projects/{project_id}', json={'version': version, 'text': text}, headers=ANN)


def mistakes(answer: Any) -> list[tuple[int, str | None, str]]:
    assert answer.status_code == 422, answer.text
    return [(mistake['line'], mistake['key'], mistake['says']) for mistake in answer.json()['mistakes']]


WHOLE = '{\n  "name": "Terrace",\n  "sidekick": {\n    "name": "Fern",\n    "model": "quick"\n  }\n}\n'


# MARK: Which files there are


def test_a_member_has_a_file_for_each_of_their_projects_in_their_order(marcel: AppDriver) -> None:
    first, second = new_project(marcel), new_project(marcel, name='Kitchen')
    bens = new_project(marcel, who=BEN)

    assert marcel.client.get('/settings', headers=ANN).json() == {
        'files': ['mine', 'family', f'projects/{first}', f'projects/{second}']
    }
    assert marcel.client.get('/settings', headers=BEN).json() == {'files': ['mine', f'projects/{bens}']}

    marcel.client.delete(f'/projects/{first}', headers=ANN)
    assert marcel.client.get('/settings', headers=ANN).json() == {'files': ['mine', 'family', f'projects/{second}']}


def test_the_file_of_a_project_that_is_gone_or_somebody_elses_is_not_there(marcel: AppDriver) -> None:
    anns, bens = new_project(marcel), new_project(marcel, who=BEN)
    marcel.client.delete(f'/projects/{anns}', headers=ANN)

    for gone in (anns, bens, 'prj_none', '', f'{bens}/more'):
        address = f'/settings/projects/{gone}'
        assert marcel.client.get(address, headers=ANN).status_code == 404
        assert marcel.client.patch(address, json={'version': 1, 'changes': {}}, headers=ANN).status_code == 404
        assert marcel.client.put(address, json={'version': 1, 'text': '{}'}, headers=ANN).status_code == 404
    refused = marcel.client.get(f'/settings/projects/{bens}', headers=ANN | DUTCH)
    assert refused.json() == {'detail': 'Er is geen bestand met instellingen met die naam.'}
    assert marcel.client.get('/settings/other', headers=ANN).json() == {
        'detail': 'There is no file of settings with that name.'
    }
    assert project(marcel, bens, BEN)['name'] == 'Garden'


def test_nobody_reads_the_file_of_a_project_without_a_token(marcel: AppDriver) -> None:
    made = new_project(marcel)

    assert marcel.client.get(f'/settings/projects/{made}').status_code == 401


def test_a_project_deleted_between_finding_and_saving_is_not_there(marcel: AppDriver) -> None:
    made = new_project(marcel)
    settings = marcel.server.state.project_settings

    marcel.client.delete(f'/projects/{made}', headers=ANN)

    with pytest.raises(LookupError):
        settings.shown('ann', made, 'en')
    with pytest.raises(LookupError):
        settings.change('ann', made, 1, {})


def test_a_project_deleted_while_its_file_is_saved_is_not_there(
    marcel: AppDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = new_project(marcel)
    kept = projects(marcel)
    monkeypatch.setattr(kept, 'change', lambda *_given, **_more: None)

    assert change(marcel, made, {'goal': 'x'}, version=1).status_code == 404


# MARK: Reading the file


def test_what_a_member_gets_is_the_example_of_the_contract(marcel: AppDriver) -> None:
    made = new_project(marcel)
    assert file(marcel, made)['version'] == 1

    shown = changed(marcel, made, {})

    agreed = example('settings_project')
    # The example shows a member who may not use `deep`; who may use what comes with the family's AI accounts.
    [model] = [setting for setting in agreed['settings'] if setting['key'] == 'sidekick.model']
    model['choices'] = ['auto', 'quick', 'normal', 'deep']
    assert shown == agreed
    assert file(marcel, made) == agreed


def test_a_name_has_no_normal_value_and_the_rest_has(marcel: AppDriver) -> None:
    made = new_project(marcel, goal='', sidekick={'name': 'Moss', 'avatar': 'frog'})

    by_key = {setting['key']: setting for setting in file(marcel, made)['settings']}

    assert [(key, setting['normal'], setting['changed']) for key, setting in by_key.items()] == [
        ('name', 'Garden', False),
        ('goal', '', False),
        ('sidekick.name', 'Moss', False),
        ('sidekick.tone', 'plain', False),
        ('sidekick.model', 'auto', False),
    ]
    assert {setting.key for setting in SETTINGS if setting.risks} == {'sidekick.model'}
    assert by_key['sidekick.model']['risks'] == ['money']
    assert all(setting.says.en != setting.says.nl for setting in SETTINGS)
    dutch = marcel.client.get(f'/settings/projects/{made}', headers=ANN | DUTCH).json()
    assert dutch['settings'][0]['says'] == 'Hoe het project heet'


def test_every_setting_has_a_short_name_in_both_languages(marcel: AppDriver) -> None:
    made = new_project(marcel)
    english = file(marcel, made)
    dutch = marcel.client.get(f'/settings/projects/{made}', headers=ANN | DUTCH).json()

    well_named(english['settings'])
    well_named(dutch['settings'])
    assert [setting['name'] for setting in english['settings']] == [
        'Name',
        'What it is for',
        "Sidekick's name",
        "Sidekick's tone",
        'Which AI',
    ]
    assert [setting['name'] for setting in dutch['settings']] == [
        'Naam',
        'Waarvoor het dient',
        'Naam van de sidekick',
        'Toon van de sidekick',
        'Welke AI',
    ]


# MARK: Changing some settings


def test_a_change_of_the_file_is_a_change_of_the_project_and_leaves_the_rest(marcel: AppDriver) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    before = project(marcel, made)

    shown = changed(marcel, made, {'name': '  Terrace ', 'sidekick.name': 'Fern', 'sidekick.model': 'deep'})

    assert shown['version'] == 2
    now = project(marcel, made)
    assert now['name'] == 'Terrace'
    assert now['sidekick'] == {'name': 'Fern', 'avatar': 'frog', 'tone': 'warm', 'model': 'deep'}
    assert (now['goal'], now['folders'], now['waiting']) == (before['goal'], before['folders'], before['waiting'])
    assert values(marcel, made)['name'] == 'Terrace'


def test_null_puts_back_what_has_a_normal_value_and_is_a_mistake_for_a_name(marcel: AppDriver) -> None:
    made = new_project(marcel)
    changed(marcel, made, {'sidekick.model': 'deep'})

    changed(marcel, made, {'goal': None, 'sidekick.tone': None, 'sidekick.model': None})
    assert values(marcel, made) == {
        'name': 'Garden',
        'goal': '',
        'sidekick.name': 'Moss',
        'sidekick.tone': 'plain',
        'sidekick.model': 'auto',
    }

    assert mistakes(change(marcel, made, {'name': None, 'sidekick.name': None, 'goal': 'More'})) == [
        (0, 'name', '"name" is needed: a project and a sidekick need a name.'),
        (0, 'sidekick.name', '"sidekick.name" is needed: a project and a sidekick need a name.'),
    ]
    assert values(marcel, made)['goal'] == ''


@pytest.mark.parametrize(
    ('changes', 'says'),
    [
        *(
            ({'name': name}, (0, 'name', '"name" is 1 to 60 characters on one line.'))
            for name in ('', '  ', 'x' * 61, 7, '\ud800', 'a\nb', 'a\r\nb', 'a\tb', 'a\x00b', 'a\u2028b', 'a\x85b')
        ),
        *(
            ({'goal': goal}, (0, 'goal', '"goal" is at most 2000 characters.'))
            for goal in ('x' * 2001, 3, ['a'], '\ud800')
        ),
        *(
            (
                {'sidekick.name': name},
                (0, 'sidekick.name', '"sidekick.name" is 1 to 30 characters on one line, without < or >.'),
            )
            for name in ('', 'x' * 31, 'a\nb', '<system>', '\ud800')
        ),
        ({'sidekick.tone': 'loud'}, (0, 'sidekick.tone', '"loud" is not a choice for "sidekick.tone".')),
        (
            {'sidekick.model': 'fast'},
            (
                0,
                'sidekick.model',
                '"sidekick.model" is auto, quick, normal, deep, or an exact model such as "anthropic:claude-opus-5-6".',
            ),
        ),
        ({'folders': []}, (0, None, '"folders" is not a setting of this file.')),
        ({'sidekick.avatar': 'duck'}, (0, None, '"sidekick.avatar" is not a setting of this file.')),
    ],
)
def test_a_value_a_setting_does_not_take_is_a_mistake_and_nothing_is_changed(
    marcel: AppDriver, changes: dict[str, object], says: tuple[int, str | None, str]
) -> None:
    made = new_project(marcel)
    before = project(marcel, made)

    # As its bytes: half a character can only be sent written out, as JSON does it.
    body = json.dumps({'version': 1, 'changes': {'goal': 'Other', **changes}})
    headers = ANN | {'Content-Type': 'application/json'}
    answer = marcel.client.patch(f'/settings/projects/{made}', content=body, headers=headers)

    assert mistakes(answer) == [says]
    assert project(marcel, made) == before
    assert file(marcel, made)['version'] == 1


def test_the_goal_may_be_as_long_as_a_project_takes_and_a_name_too(marcel: AppDriver) -> None:
    made = new_project(marcel)

    changed(marcel, made, {'goal': 'g' * 2000, 'name': 'n' * 60, 'sidekick.name': 's' * 30})

    assert project(marcel, made)['goal'] == 'g' * 2000


def test_a_goal_may_have_several_lines_and_a_name_an_emoji_made_of_several_signs(marcel: AppDriver) -> None:
    made = new_project(marcel)
    family = '\U0001f468\u200d\U0001f469\u200d\U0001f467 Garden'

    changed(marcel, made, {'goal': 'A path.\nA pond.\n\tAnd a shed.', 'name': family})

    assert (project(marcel, made)['name'], project(marcel, made)['goal']) == (family, 'A path.\nA pond.\n\tAnd a shed.')


# MARK: The whole file as typed


def test_the_text_the_server_wrote_can_be_saved_as_it_is(marcel: AppDriver) -> None:
    made = new_project(marcel)
    before = file(marcel, made)

    answer = typed(marcel, made, before['text'])

    assert answer.status_code == 200, answer.text
    assert answer.json() == before | {'version': 2}


def test_what_the_text_leaves_out_goes_back_to_normal_but_a_name_and_the_model_are_mistakes(marcel: AppDriver) -> None:
    made = new_project(marcel)

    assert typed(marcel, made, WHOLE).status_code == 200
    assert values(marcel, made) == {
        'name': 'Terrace',
        'goal': '',
        'sidekick.name': 'Fern',
        'sidekick.tone': 'plain',
        'sidekick.model': 'quick',
    }
    assert project(marcel, made)['sidekick']['avatar'] == 'frog'

    assert mistakes(typed(marcel, made, '{\n  "goal": "Only this",\n  "sidekick": {"tone": "lood"}\n}')) == [
        (0, 'name', '"name" is needed: a project and a sidekick need a name.'),
        (0, 'sidekick.name', '"sidekick.name" is needed: a project and a sidekick need a name.'),
        (
            0,
            'sidekick.model',
            '"sidekick.model" is missing. A setting that can cost money, share or send something is not put back by '
            'leaving it out.',
        ),
        (3, 'sidekick.tone', '"lood" is not a choice for "sidekick.tone".'),
    ]
    assert values(marcel, made)['name'] == 'Terrace'


def test_a_mistake_in_the_text_is_told_in_the_members_language(marcel: AppDriver) -> None:
    made = new_project(marcel)

    answer = marcel.client.put(
        f'/settings/projects/{made}', json={'version': 1, 'text': '{"name": null}'}, headers=ANN | DUTCH
    )

    assert mistakes(answer)[0] == (
        0,
        'sidekick.name',
        '"sidekick.name" is nodig: een project en een sidekick hebben een naam nodig.',
    )
    assert mistakes(answer)[-1] == (1, 'name', '"name" is nodig: een project en een sidekick hebben een naam nodig.')


# MARK: The version, by every door


def test_the_version_goes_up_with_every_save_and_with_every_change_of_a_value_by_another_door(
    marcel: AppDriver,
) -> None:
    mac, _ = a_mac(marcel)
    made = new_project(marcel, mac)
    versions = [file(marcel, made)['version']]

    def after(body: dict[str, object]) -> None:
        assert marcel.client.patch(f'/projects/{made}', json=body, headers=ANN).status_code == 200
        versions.append(file(marcel, made)['version'])

    after({'name': 'Terrace'})
    after({'goal': 'Stones'})
    after({'sidekick': {'name': 'Fern', 'avatar': 'frog', 'tone': 'warm', 'model': 'auto'}})
    assert versions == [1, 2, 3, 4]

    # None of these changes a value of the file.
    after({'name': 'Terrace', 'goal': 'Stones'})
    after({'sidekick': {'name': 'Fern', 'avatar': 'duck', 'tone': 'warm', 'model': 'auto'}})
    after({'folders': []})
    assert versions[4:] == [4, 4, 4]

    changed(marcel, made, {})
    assert file(marcel, made)['version'] == 5


def test_a_name_changed_by_the_other_door_is_not_undone_by_a_text_read_before(marcel: AppDriver) -> None:
    made = new_project(marcel)
    read = file(marcel, made)

    marcel.client.patch(f'/projects/{made}', json={'name': 'Terrace'}, headers=ANN)

    refused = typed(marcel, made, read['text'], version=read['version'])
    assert refused.status_code == 409
    assert refused.json() == {'detail': 'Somebody saved these settings in between. Read them again.'}
    assert change(marcel, made, {'goal': 'x'}, version=read['version']).status_code == 409
    assert typed(marcel, made, 'no file at all', version=read['version']).status_code == 409
    assert project(marcel, made)['name'] == 'Terrace'


def test_of_two_that_save_at_one_moment_one_reads_again(marcel: AppDriver) -> None:
    made = new_project(marcel)
    settings = marcel.server.state.project_settings
    outcomes: list[str] = []
    together = threading.Barrier(8)

    def save(number: int) -> None:
        together.wait()
        try:
            settings.change('ann', made, 1, {'goal': f'Goal {number}'})
            outcomes.append('saved')
        except Exception as refused:
            outcomes.append(type(refused).__name__)

    threads = [threading.Thread(target=save, args=(number,)) for number in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(outcomes) == ['SavedInBetweenError'] * 7 + ['saved']
    assert file(marcel, made)['version'] == 2


def test_the_version_is_kept_with_the_project_and_one_kept_before_has_the_first(marcel: AppDriver) -> None:
    made = new_project(marcel)
    changed(marcel, made, {'goal': 'Stones'})
    kept = projects(marcel)

    [record] = json.loads(kept._file('ann').read_text())
    assert record['version'] == 2
    assert 'version' not in project(marcel, made)

    del record['version']
    kept._file('ann').write_text(json.dumps([record]))
    kept._known.clear()
    assert file(marcel, made)['version'] == 1


# MARK: Hearing of a change


def test_a_change_of_the_file_is_told_on_the_stream_as_a_change_of_the_project(marcel: AppDriver) -> None:
    made = new_project(marcel)

    with stream_of(marcel, 'ann-app-token') as events:
        until(lambda: len(of_projects(events)) == 1)
        changed(marcel, made, {'sidekick.name': 'Fern'})
        until(lambda: len(of_projects(events)) == 2)

    assert of_projects(events)[-1] == {'event': 'project_changed', 'project': made, 'number': 0}


def test_one_save_is_told_once(marcel: AppDriver) -> None:
    made = new_project(marcel)

    with stream_of(marcel, 'ann-app-token') as events:
        until(lambda: len(of_projects(events)) == 1)
        changed(marcel, made, {'name': 'Terrace', 'goal': 'Stones', 'sidekick.name': 'Fern', 'sidekick.tone': 'plain'})
        until(lambda: len(of_projects(events)) == 2)
        # The stream looks once a second: two more looks find nothing new.
        time.sleep(2.5)

    assert len(of_projects(events)) == 2
    # The member's own file did not change.
    told = [(event['file'], event['version']) for event in events if event['event'] == 'settings_changed']
    assert told == [('mine', 1), ('family', 1)]


# MARK: What else a project allows


def test_two_projects_may_have_one_name_as_they_may_by_the_other_door(marcel: AppDriver) -> None:
    first, second = new_project(marcel), new_project(marcel, name='Kitchen')

    changed(marcel, second, {'name': 'Garden', 'sidekick.name': 'Moss'})

    assert (project(marcel, first)['name'], project(marcel, second)['name']) == ('Garden', 'Garden')


def test_a_sidekick_renamed_while_it_answers_ends_its_answer_and_is_the_new_one_from_the_next(
    marcel: AppDriver,
) -> None:
    made = new_project(marcel)
    say_and_hang_up(marcel, made, 'What is the plan?')

    changed(marcel, made, {'sidekick.name': 'Fern', 'sidekick.tone': 'playful'})

    assert conversation(marcel, made)['running'] is True
    marcel.let_marcel_finish()
    until(lambda: not conversation(marcel, made)['running'])
    assert len(conversation(marcel, made)['messages']) == 2
    assert project(marcel, made)['sidekick'] == {'name': 'Fern', 'avatar': 'frog', 'tone': 'playful', 'model': 'auto'}

    say(marcel, made, 'And the cost?')
    # Told who it is now, in what the sidekick is given with the turn.
    _, messages = marcel.model.sent[-1]
    assert 'Fern' in str(messages[-1])


def test_a_file_open_on_one_device_while_the_project_is_deleted_on_another_is_gone(marcel: AppDriver) -> None:
    made = new_project(marcel)
    read = file(marcel, made)

    marcel.client.delete(f'/projects/{made}', headers=ANN)

    gone = typed(marcel, made, read['text'], version=read['version'])
    never_there = typed(marcel, 'prj_none', read['text'], version=read['version'])
    somebody_elses = typed(marcel, new_project(marcel, who=BEN), read['text'], version=read['version'])
    assert (gone.status_code, gone.json()) == (404, {'detail': 'There is no file of settings with that name.'})
    assert (never_there.status_code, never_there.json()) == (gone.status_code, gone.json())
    assert (somebody_elses.status_code, somebody_elses.json()) == (gone.status_code, gone.json())


def test_no_setting_of_this_file_is_about_somebody_else(marcel: AppDriver) -> None:
    # `about` is for the family's file, where a setting is of one member or one account.
    assert [setting['about'] for setting in file(marcel, new_project(marcel))['settings']] == [None] * len(SETTINGS)


def test_whether_an_exact_model_may_be_chosen_is_looked_at_for_the_member_who_chooses(marcel: AppDriver) -> None:
    made = new_project(marcel)
    asked = marcel.models.now = WhoIsAskedFor(marcel.models.now)

    changed(marcel, made, {'sidekick.model': 'anthropic:claude-opus-5-6'})

    # By the account this member has: another member's account may be free, or may count another model.
    assert asked.took == [('ann', 'anthropic:claude-opus-5-6')]
