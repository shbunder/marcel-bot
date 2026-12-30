"""Which model a piece of work gets (ai_accounts.py): the levels, what a member may use, and what was chosen."""

import pytest

from marcel_server.ai_accounts import LEVELS, Account, Level, Work, allowed, fallback_for, model_for

HOME = Account('home', 'anthropic', quick='claude-haiku-5-5', normal='claude-sonnet-5-6', deep='claude-opus-5-6')
QUICK, NORMAL, DEEP = (f'anthropic:{name}' for name in (HOME.quick, HOME.normal, HOME.deep))
ALL: tuple[Level, ...] = LEVELS


@pytest.mark.parametrize(
    ('wanted', 'levels', 'gets'),
    [
        ('normal', ('quick', 'normal', 'deep'), 'normal'),
        ('deep', ('quick', 'normal'), 'normal'),
        ('deep', ('quick',), 'quick'),
        ('normal', ('quick',), 'quick'),
        # Not the highest: with quick and deep, who asks for normal gets quick.
        ('normal', ('quick', 'deep'), 'quick'),
        # Only when there is none below, the nearest above.
        ('quick', ('normal', 'deep'), 'normal'),
        ('quick', ('deep',), 'deep'),
        ('normal', ('deep',), 'deep'),
    ],
)
def test_a_level_a_member_may_not_use_is_the_nearest_below_and_only_then_the_nearest_above(
    wanted: Level, levels: tuple[Level, ...], gets: Level
) -> None:
    assert allowed(wanted, levels) == gets


@pytest.mark.parametrize(('work', 'model'), [('talk', NORMAL), ('task', NORMAL), ('small', QUICK)])
def test_with_auto_what_the_member_reads_is_normal_and_what_nobody_reads_is_quick(work: Work, model: str) -> None:
    assert model_for(HOME, ALL, work) == model
    assert model_for(HOME, ALL, work, 'auto') == model


@pytest.mark.parametrize(
    ('chosen', 'talk', 'task'),
    [('quick', QUICK, QUICK), ('normal', NORMAL, NORMAL), ('deep', DEEP, NORMAL)],
)
def test_a_level_chosen_for_marcel_is_that_of_the_talk_and_a_job_is_never_above_it(
    chosen: str, talk: str, task: str
) -> None:
    assert model_for(HOME, ALL, 'talk', chosen) == talk
    # With deep chosen a job stays normal.
    assert model_for(HOME, ALL, 'task', chosen) == task
    assert model_for(HOME, ALL, 'small', chosen) == QUICK


def test_an_exact_model_is_that_of_the_talk_and_changes_nothing_for_the_background() -> None:
    exact = 'anthropic:claude-fable-5-2'

    assert model_for(HOME, ALL, 'talk', exact) == exact
    assert model_for(HOME, ALL, 'task', exact) == NORMAL
    assert model_for(HOME, ALL, 'small', exact) == QUICK


def test_an_exact_model_counts_as_the_level_it_stands_behind() -> None:
    # Ben may use quick and normal: the model behind normal, by its name, is his to use.
    assert model_for(HOME, ('quick', 'normal'), 'talk', NORMAL) == NORMAL
    # The one behind deep is not, and falls as deep does.
    assert model_for(HOME, ('quick', 'normal'), 'talk', DEEP) == NORMAL


def test_an_exact_model_behind_no_level_is_only_for_who_may_use_deep() -> None:
    exact = 'anthropic:claude-fable-5-2'

    assert model_for(HOME, ('quick', 'normal'), 'talk', exact) == NORMAL
    assert model_for(HOME, ('deep',), 'talk', exact) == exact


def test_a_member_with_quick_only_who_chose_an_exact_model_before_gets_quick_for_everything() -> None:
    for chosen in (DEEP, NORMAL, 'anthropic:claude-fable-5-2', 'deep', 'normal', 'auto', 'quick'):
        for work in ('talk', 'task', 'small'):
            assert model_for(HOME, ('quick',), work, chosen) == QUICK, (chosen, work)


def test_an_exact_model_of_another_provider_than_the_accounts_counts_as_auto() -> None:
    """As after the family moved the account to another provider: the member chose a model that is not there."""
    assert model_for(HOME, ALL, 'talk', 'openai:gpt-6.1-sol') == NORMAL
    assert model_for(HOME, ('quick',), 'talk', 'openai:gpt-6.1-sol') == QUICK
    assert model_for(HOME, ALL, 'talk', 'anthropic:') == NORMAL


def test_a_level_never_gives_a_model_of_a_level_the_member_may_not_use() -> None:
    models = {'quick': QUICK, 'normal': NORMAL, 'deep': DEEP}
    some = [levels for levels in _every_choice_of_levels()]
    for levels in some:
        mine = {models[level] for level in levels}
        for chosen in ('auto', *LEVELS, QUICK, NORMAL, DEEP):
            for work in ('talk', 'task', 'small'):
                assert model_for(HOME, levels, work, chosen) in mine, (levels, chosen, work)


def _every_choice_of_levels() -> list[tuple[Level, ...]]:
    return [
        tuple(level for level, used in zip(LEVELS, (number & 1, number & 2, number & 4), strict=True) if used)
        for number in range(1, 8)
    ]


def test_the_model_behind_two_levels_counts_as_the_dearest_of_them() -> None:
    same = Account('work', 'openai', quick='gpt-small', normal='gpt-big', deep='gpt-big')

    assert same.level_of('openai:gpt-big') == 'deep'
    assert same.level_of('openai:gpt-small') == 'quick'
    assert same.level_of('openai:gpt-other') is None
    assert same.level_of('anthropic:gpt-big') is None


@pytest.mark.parametrize(
    ('levels', 'model', 'falls_to'),
    [
        (ALL, DEEP, NORMAL),
        (ALL, NORMAL, QUICK),
        (ALL, QUICK, None),
        # Not a level the member may not use.
        (('quick', 'deep'), DEEP, QUICK),
        (('normal', 'deep'), NORMAL, None),
        (('deep',), DEEP, None),
        # An exact model behind no level falls as deep does.
        (ALL, 'anthropic:claude-fable-5-2', NORMAL),
    ],
)
def test_when_a_model_cannot_answer_the_next_level_down_of_the_same_account_does(
    levels: tuple[Level, ...], model: str, falls_to: str | None
) -> None:
    assert fallback_for(HOME, levels, model) == falls_to


def test_a_fallback_is_never_the_model_that_could_not_answer() -> None:
    same = Account('work', 'openai', quick='gpt-small', normal='gpt-big', deep='gpt-big')

    # Deep and normal are one model here: the one below both answers.
    assert fallback_for(same, ALL, 'openai:gpt-big') == 'openai:gpt-small'


def test_a_free_account_is_an_account_like_any_other_here() -> None:
    free = Account('own', 'openai', quick='a', normal='b', deep='c', free=True)

    assert model_for(free, ALL, 'talk') == 'openai:b'
