"""Which model answers a member: their account, their levels, what they chose, and the key of the account."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from anthropic import AsyncAnthropic
from pydantic_ai import Agent
from pydantic_ai.capabilities import ModelFallback
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel

from marcel_server import which_model
from marcel_server.ai_accounts import Account
from marcel_server.ai_file import FILE, FamilyAI, UnreadableError, home, usual
from marcel_server.backup import back_up
from marcel_server.config import Settings
from marcel_server.no_key import KeyMissingError
from marcel_server.which_model import Models, key_of, with_keys

HOME = usual('home', 'anthropic')
WORK = Account('work', 'openai', quick='gpt-5-mini', normal='gpt-5', deep='gpt-5-pro')
GIFT = Account('gift', 'groq', quick='web', normal='middle', deep='large', free=True)

A_KEY = 'sk-not-a-real-key-0123456789'


def _says_nothing(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return ModelResponse(parts=[])


def named(account: Account, model: str) -> Model:
    """A scripted model that says which account and which model it stands for."""
    return FunctionModel(_says_nothing, model_name=f'{account.name}/{model}')


def _key(model: Model) -> str | None:
    """The key a Claude at Anthropic is asked with."""
    assert isinstance(model, AnthropicModel)
    assert isinstance(model.client, AsyncAnthropic)
    return model.client.api_key


def the_family(folder: Path, *accounts: Account, **people: tuple[str, tuple[Any, ...]]) -> FamilyAI:
    ai = FamilyAI(folder / FILE, HOME)
    if accounts:
        ai.keep(accounts, people)
    return ai


def name(answers: which_model.Answers) -> str:
    assert answers.model is not None
    return answers.model.model_name


def then(answers: which_model.Answers) -> list[str]:
    """The models that answer when the first cannot, in their order."""
    models = [model for each in answers.then if isinstance(each, ModelFallback) for model in each.models]
    return [model if isinstance(model, str) else model.model_name for model in models]


def test_a_family_that_saved_nothing_answers_with_the_account_of_the_servers_settings(tmp_path: Path) -> None:
    models = Models(the_family(tmp_path), named)

    answers = models.answers('ann', 'conversation')

    assert name(answers) == 'home/anthropic:claude-sonnet-5-6'
    assert then(answers) == ['home/anthropic:claude-haiku-5-5']
    assert not answers.free
    assert not (tmp_path / FILE).exists(), 'reading writes nothing'


def test_each_member_is_answered_by_their_own_account(tmp_path: Path) -> None:
    models = Models(the_family(tmp_path, HOME, WORK, ben=('work', ('quick', 'normal', 'deep'))), named)

    assert name(models.answers('ann', 'conversation')) == 'home/anthropic:claude-sonnet-5-6'
    assert name(models.answers('ben', 'conversation')) == 'work/openai:gpt-5'


def test_what_the_member_chose_for_marcel_holds_and_a_sidekicks_choice_goes_before_it(tmp_path: Path) -> None:
    models = Models(the_family(tmp_path), named, chosen=lambda member: 'deep')

    assert name(models.answers('ann', 'conversation')) == 'home/anthropic:claude-opus-5-6'
    assert name(models.answers('ann', 'conversation', 'quick')) == 'home/anthropic:claude-haiku-5-5'
    # Work in the background is never above normal, and what nobody reads is quick.
    assert name(models.answers('ann', 'job')) == 'home/anthropic:claude-sonnet-5-6'
    assert name(models.answers('ann', 'web')) == 'home/anthropic:claude-haiku-5-5'


def test_a_member_with_quick_only_gets_quick_whatever_was_chosen_before(tmp_path: Path) -> None:
    ai = the_family(tmp_path, HOME, ben=('home', ('quick',)))
    models = Models(ai, named, chosen=lambda _: 'anthropic:claude-opus-5-6')

    for work in ('conversation', 'side chat', 'project', 'drawing', 'job', 'helper', 'web'):
        answers = models.answers('ben', work)
        assert name(answers) == 'home/anthropic:claude-haiku-5-5'
        assert then(answers) == [], 'nothing below quick, and never another account'


def test_the_model_that_answers_when_the_first_cannot_is_the_next_level_down_of_the_same_account(
    tmp_path: Path,
) -> None:
    models = Models(the_family(tmp_path, WORK, HOME), named, chosen=lambda _: 'deep')

    answers = models.answers('ann', 'conversation')

    assert name(answers) == 'work/openai:gpt-5-pro'
    assert then(answers) == ['work/openai:gpt-5']


NO_PRICE = 'openai:gpt-of-next-year'


@pytest.mark.parametrize('what', ['conversation', 'side chat', 'project', 'drawing', 'job', 'helper', 'web'])
def test_an_exact_model_the_price_list_does_not_know_counts_as_auto_for_every_kind_of_work(
    tmp_path: Path, what: which_model.What
) -> None:
    models = Models(the_family(tmp_path, WORK), named, chosen=lambda _: NO_PRICE)

    as_with_auto = Models(the_family(tmp_path, WORK), named)
    assert name(models.answers('ann', what)) == name(as_with_auto.answers('ann', what))
    # A sidekick's takes the same road.
    assert name(as_with_auto.answers('ann', what, NO_PRICE)) == name(as_with_auto.answers('ann', what))


def test_on_a_free_account_an_exact_model_needs_no_price(tmp_path: Path) -> None:
    free_work = Account('work', 'openai', quick='gpt-5-mini', normal='gpt-5', deep='gpt-5-pro', free=True)
    models = Models(the_family(tmp_path, free_work), named, chosen=lambda _: NO_PRICE)

    assert name(models.answers('ann', 'conversation')) == 'work/openai:gpt-of-next-year'
    assert models.takes('ann', NO_PRICE)


def test_a_member_may_choose_an_exact_model_only_when_their_own_account_can_count_it(tmp_path: Path) -> None:
    free_gift = Account('gift', 'openai', quick='gpt-5-mini', normal='gpt-5', deep='gpt-5-pro', free=True)
    models = Models(the_family(tmp_path, WORK, free_gift, ben=('gift', ('quick', 'normal', 'deep'))), named)

    assert [models.takes('ann', NO_PRICE), models.takes('ben', NO_PRICE)] == [False, True]
    assert models.takes('ann', 'openai:gpt-5-pro')
    # What is no name of a model at all has no price either.
    assert not models.takes('ann', 'nothing')


def test_a_model_is_made_once_and_serves_again_until_its_key_changes() -> None:
    keys = {'MARCEL_KEY_HOME': A_KEY}
    make = with_keys('', keys)

    first = make(HOME, 'anthropic:claude-sonnet-5-6')
    assert make(HOME, 'anthropic:claude-sonnet-5-6') is first
    assert make(HOME, 'anthropic:claude-haiku-5-5') is not first
    # Another account's is another key and another bill, also for the same model.
    assert make(Account('second', 'anthropic', 'a', 'b', 'c'), 'anthropic:claude-sonnet-5-6') is not first

    keys['MARCEL_KEY_HOME'] = 'sk-another-not-real-key-9876543210'
    with_the_new_key = make(HOME, 'anthropic:claude-sonnet-5-6')
    assert with_the_new_key is not first
    assert _key(with_the_new_key) == 'sk-another-not-real-key-9876543210'
    assert make(HOME, 'anthropic:claude-sonnet-5-6') is with_the_new_key


def test_what_is_kept_of_the_models_made_shows_no_key() -> None:
    make = with_keys('', {'MARCEL_KEY_HOME': A_KEY})
    make(HOME, 'anthropic:claude-sonnet-5-6')

    # The secrets themselves are the server's own variables; what is new here is what is kept of the models made.
    cells = [cell.cell_contents for cell in make.__closure__ or ()]
    (kept,) = [each for each in cells if isinstance(each, dict) and all(isinstance(key, tuple) for key in each)]
    assert len(kept) == 1
    assert A_KEY not in repr(make) + repr(list(kept))


def test_a_free_account_says_so(tmp_path: Path) -> None:
    models = Models(the_family(tmp_path, HOME, GIFT, ben=('gift', ('normal',))), named)

    assert models.answers('ben', 'conversation').free
    assert not models.answers('ann', 'conversation').free


def test_a_change_of_the_accounts_holds_from_the_next_piece_of_work(tmp_path: Path) -> None:
    ai = the_family(tmp_path)
    models = Models(ai, named)
    before = models.answers('ann', 'conversation')

    ai.keep([WORK], {})

    assert name(before) == 'home/anthropic:claude-sonnet-5-6'
    assert name(models.answers('ann', 'conversation')) == 'work/openai:gpt-5'


# The key of an account


def test_an_accounts_key_is_named_after_it() -> None:
    assert key_of('work') == 'MARCEL_KEY_WORK'
    assert key_of('home') == 'MARCEL_KEY_HOME'


def test_a_model_is_made_with_the_key_of_its_account() -> None:
    make = with_keys('', {'MARCEL_KEY_WORK': A_KEY, 'MARCEL_KEY_HOME': 'another'})

    model = make(Account('work', 'anthropic', 'a', 'claude-sonnet-5-6', 'c'), 'anthropic:claude-sonnet-5-6')

    assert isinstance(model, AnthropicModel)
    assert _key(model) == A_KEY
    # The library knows the model by its name: a thought of an earlier answer is bound to what stood before it.
    assert model.profile.get('anthropic_binds_thinking_blocks') is True


@pytest.mark.parametrize('provider', ['anthropic', 'openai', 'google', 'groq', 'mistral', 'cohere', 'xai', 'bedrock'])
def test_every_provider_an_account_can_have_takes_the_accounts_key(provider: str) -> None:
    make = with_keys('', {'MARCEL_KEY_WORK': A_KEY})

    model = make(Account('work', provider, 'a', 'b', 'c'), f'{provider}:some-model')

    assert model.system == provider
    assert model.model_name == 'some-model'
    assert A_KEY not in repr(model), 'a model that is printed shows no key'


def test_without_its_key_an_account_answers_with_one_sentence_that_names_the_variable() -> None:
    model = with_keys('/etc/marcel/secrets', {'OPENAI_API_KEY': A_KEY})(WORK, 'openai:gpt-5')

    assert isinstance(model, FunctionModel)
    with pytest.raises(KeyMissingError) as refused:
        Agent(model).run_sync('Hello')
    assert 'put MARCEL_KEY_WORK in' in refused.value.said.en
    assert 'Zet op de server MARCEL_KEY_WORK in' in refused.value.said.nl


def test_the_providers_own_variable_counts_for_home_and_for_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('ANTHROPIC_API_KEY', A_KEY)
    make = with_keys('', {})

    at_home = make(HOME, 'anthropic:claude-sonnet-5-6')
    elsewhere = make(Account('work', 'anthropic', 'a', 'b', 'c'), 'anthropic:claude-sonnet-5-6')

    assert isinstance(at_home, AnthropicModel)
    assert _key(at_home) == A_KEY
    assert isinstance(elsewhere, FunctionModel), 'it answers that its own key is missing'


def test_marcel_key_home_goes_before_the_providers_own_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'the-providers-own')

    model = with_keys('', {'MARCEL_KEY_HOME': A_KEY})(HOME, 'anthropic:claude-haiku-5-5')

    assert isinstance(model, AnthropicModel)
    assert _key(model) == A_KEY


def test_home_without_any_key_answers_with_the_sentence_of_the_providers_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)

    model = with_keys('', {'MARCEL_KEY_HOME': '  '})(HOME, 'anthropic:claude-haiku-5-5')

    assert isinstance(model, FunctionModel)
    with pytest.raises(KeyMissingError) as refused:
        Agent(model).run_sync('Hello')
    assert 'ANTHROPIC_API_KEY' in refused.value.said.en


def test_the_model_librarys_stand_in_is_a_model_of_home() -> None:
    account = home(Settings(model='test'))

    assert account.model('normal') == 'test'
    assert isinstance(with_keys('', {})(account, 'test'), TestModel)


# The account of the server's own settings


def test_home_has_anthropics_usual_three_when_no_model_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    # `make other-provider` sets one for the whole run of the tests.
    monkeypatch.delenv('MARCEL_MODEL', raising=False)
    assert home(Settings()) == Account(
        'home', 'anthropic', quick='claude-haiku-5-5', normal='claude-sonnet-5-6', deep='claude-opus-5-6'
    )


def test_the_servers_model_is_homes_normal_and_deep_one_and_quick_is_the_providers_usual() -> None:
    assert home(Settings(model='anthropic:claude-opus-5-6')) == Account(
        'home', 'anthropic', quick='claude-haiku-5-5', normal='claude-opus-5-6', deep='claude-opus-5-6'
    )


def test_a_provider_whose_usual_models_are_not_known_has_one_model_for_all_three() -> None:
    assert home(Settings(model='openai:gpt-5')) == Account(
        'home', 'openai', quick='gpt-5', normal='gpt-5', deep='gpt-5'
    )


def test_the_job_model_is_homes_quick_one_when_somebody_set_it() -> None:
    settings = Settings(model='openai:gpt-5', job_model='openai:gpt-5-mini')

    assert home(settings).quick == 'gpt-5-mini'


def test_a_job_model_of_another_provider_is_no_level_of_home() -> None:
    settings = Settings(model='anthropic:claude-opus-5-6', job_model='openai:gpt-5-mini')

    assert home(settings).quick == 'claude-haiku-5-5'


def test_a_model_of_bedrock_keeps_the_colon_in_its_name() -> None:
    account = home(Settings(model='bedrock:anthropic.claude-v9:0'))

    assert (account.provider, account.normal) == ('bedrock', 'anthropic.claude-v9:0')
    assert account.model('deep') == 'bedrock:anthropic.claude-v9:0'


# What is kept


def test_what_is_kept_comes_back_in_its_order_and_holds_no_key(tmp_path: Path) -> None:
    ai = the_family(tmp_path, WORK, HOME, GIFT, ben=('gift', ('deep', 'quick')))

    assert ai.accounts() == (WORK, HOME, GIFT)
    assert ai.of('ben') == (GIFT, ('quick', 'deep'))
    assert ai.of('ann') == (WORK, ('quick', 'normal', 'deep'))
    assert ai.people() == {'ben': ('gift', ('quick', 'deep'))}
    assert ai.saves() == 1
    assert 'key' not in (tmp_path / FILE).read_text().lower()


def test_every_save_is_counted(tmp_path: Path) -> None:
    ai = the_family(tmp_path)
    assert ai.saves() == 0

    ai.keep([HOME], {})
    ai.keep([HOME, WORK], {})

    assert ai.saves() == 2


def test_a_member_whose_account_is_not_there_has_the_first_one(tmp_path: Path) -> None:
    ai = the_family(tmp_path, HOME, WORK, ben=('gone', ('normal',)))

    assert ai.of('ben') == (HOME, ('normal',))


def test_the_file_is_closed_to_everyone_else(tmp_path: Path) -> None:
    the_family(tmp_path, HOME)

    assert (tmp_path / FILE).stat().st_mode & 0o777 == 0o600


def test_a_line_kept_for_somebody_who_is_no_member_does_no_harm(tmp_path: Path) -> None:
    ai = the_family(tmp_path, HOME, WORK, gone=('work', ('deep',)))

    assert ai.of('ann') == (HOME, ('quick', 'normal', 'deep'))
    assert Models(ai, named).answers('ann', 'conversation').model is not None


def test_a_member_who_leaves_the_family_leaves_the_file_too_and_that_is_no_save(tmp_path: Path) -> None:
    ai = the_family(tmp_path, HOME, WORK, ann=('work', ('deep',)), ben=('work', ('quick',)))

    ai.forget('ben')

    assert ai.people() == {'ann': ('work', ('deep',))}
    assert ai.of('ben') == (HOME, ('quick', 'normal', 'deep')), 'a later member with this id starts as any new one'
    assert ai.accounts() == (HOME, WORK)
    assert ai.saves() == 1


def test_forgetting_somebody_nothing_is_kept_for_writes_nothing(tmp_path: Path) -> None:
    ai = the_family(tmp_path)
    ai.forget('ben')
    assert not (tmp_path / FILE).exists()

    ai.keep([HOME], {})
    written = (tmp_path / FILE).stat().st_mtime_ns
    ai.forget('ben')

    assert (tmp_path / FILE).stat().st_mtime_ns == written


def test_the_nightly_copy_of_the_data_holds_the_accounts(tmp_path: Path) -> None:
    data = tmp_path / 'data'
    data.mkdir()
    the_family(data, HOME, WORK)

    copies = back_up(data, tmp_path / 'backups', day=date(2026, 12, 13), keep=14)

    assert FILE in {copy.name for copy in copies}
    # Not what only says that somebody is changing the file.
    assert {copy.name for copy in copies} == {FILE}


def test_the_accounts_are_kept_in_the_data_folder_of_the_settings(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, model='openai:gpt-5')

    FamilyAI.with_settings(settings).keep([WORK], {})

    assert (tmp_path / FILE).exists()
    assert FamilyAI.with_settings(settings).accounts() == (WORK,)
    assert FamilyAI.with_settings(Settings(data_dir=tmp_path / 'elsewhere', model='openai:gpt-5')).accounts() == (
        home(settings),
    )


# A file that cannot be read


@pytest.mark.parametrize(
    ('text', 'said'),
    [
        ('', 'ai.json is not JSON: Expecting value, line 1, column 1'),
        ('{"saves": 1,\n "accou', 'ai.json is not JSON: Unterminated string starting at, line 2, column 2'),
        ('[]', 'ai.json: the file is not a record with saves, accounts, people'),
        ('{"saves": 1, "accounts": {}}', "ai.json: the file misses 'people'"),
        ('{"saves": true, "accounts": {}, "people": {}}', "ai.json: 'saves' of the file is not a count"),
        (
            '{"saves": 1, "accounts": {"work": {"provider": "openai", "quick": "a", "normal": "b", "deep": "c", '
            '"key": "x"}}, "people": {}}',
            "ai.json: account 'work' has an unknown field 'key'",
        ),
        (
            '{"saves": 1, "accounts": {"work": {"provider": "openai", "quick": "a", "normal": "b"}}, "people": {}}',
            "ai.json: account 'work' misses 'deep'",
        ),
        (
            '{"saves": 1, "accounts": {"work": {"provider": "openai", "quick": "a", "normal": "b", "deep": 5}}, '
            '"people": {}}',
            "ai.json: 'deep' of account 'work' is not a text",
        ),
        ('{"saves": 1, "accounts": {"work": "openai"}, "people": {}}', "ai.json: account 'work' is not a record"),
        # Saved, so the file alone says which AI is used: with no account in it, nobody does, and not `home`.
        ('{"saves": 1, "accounts": {}, "people": {}}', 'ai.json: the file was saved and holds no account'),
        ('{"saves": 3, "accounts": {}, "people": {"ann": {"account": "work", "levels": []}}}', 'ai.json: the file was'),
        (
            '{"saves": 1, "accounts": {}, "people": {"ann": {"account": "work"}}}',
            "ai.json: member 'ann' misses 'levels'",
        ),
        (
            '{"saves": 1, "accounts": {}, "people": {"ann": {"account": "work", "levels": "deep"}}}',
            "ai.json: 'levels' of member 'ann' is not a list",
        ),
    ],
)
def test_a_file_that_cannot_be_read_is_said_in_one_sentence_and_nobody_is_answered_by_home_instead(
    tmp_path: Path, text: str, said: str
) -> None:
    ai = the_family(tmp_path, WORK)
    (tmp_path / FILE).write_text(text)
    models = Models(ai, named)

    for asks in (ai.saves, ai.accounts, ai.people, lambda: ai.of('ann'), lambda: models.answers('ann', 'job')):
        with pytest.raises(UnreadableError) as refused:
            asks()
        assert str(refused.value).startswith(said)


def test_a_file_that_is_no_text_is_said_in_the_same_one_sentence(tmp_path: Path) -> None:
    ai = the_family(tmp_path, WORK)
    (tmp_path / FILE).write_bytes(b'\xff\xfe\x00')

    for asks in (
        ai.saves,
        ai.accounts,
        ai.people,
        lambda: ai.of('ann'),
        lambda: Models(ai, named).answers('ann', 'job'),
    ):
        with pytest.raises(UnreadableError) as refused:
            asks()
        assert str(refused.value) == 'ai.json is not text: it holds bytes that are no UTF-8'


def test_a_file_that_was_never_saved_may_hold_no_account(tmp_path: Path) -> None:
    # As after a member left before the first save: `home` is the family's account still.
    (tmp_path / FILE).write_text('{"saves": 0, "accounts": {}, "people": {}}')

    assert FamilyAI(tmp_path / FILE, HOME).accounts() == (HOME,)


def test_an_account_kept_without_free_is_not_free(tmp_path: Path) -> None:
    kept = '{"saves": 1, "accounts": {"work": {"provider": "openai", "quick": "a", "normal": "b", "deep": "c"}}'
    (tmp_path / FILE).write_text(kept + ', "people": {}}')

    assert FamilyAI(tmp_path / FILE, HOME).accounts() == (Account('work', 'openai', 'a', 'b', 'c'),)


# The levels a member may use, as the file holds them


def test_the_file_names_the_levels_a_member_may_use_and_no_other(tmp_path: Path) -> None:
    """The owner reads this file, and a copy of it is put back after a loss. What the server writes is what it
    means: written and read wrong the same way, the server would go on as if nothing were the matter."""
    the_family(tmp_path, WORK, ann=('work', ('deep', 'quick')))

    assert json.loads((tmp_path / FILE).read_text())['people'] == {
        'ann': {'account': 'work', 'levels': ['quick', 'deep']}
    }


def test_a_file_that_gives_a_member_quick_alone_gives_them_no_dearer_level(tmp_path: Path) -> None:
    kept = '{"saves": 1, "accounts": {"work": {"provider": "openai", "quick": "a", "normal": "b", "deep": "c"}}'
    (tmp_path / FILE).write_text(kept + ', "people": {"ann": {"account": "work", "levels": ["quick"]}}}')

    assert FamilyAI(tmp_path / FILE, HOME).of('ann')[1] == ('quick',)
