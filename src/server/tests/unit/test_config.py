from decimal import Decimal
from pathlib import Path

import pytest

from marcel_server.config import ConnectionService, NoSpendingAllowedError, Settings


@pytest.fixture(autouse=True)
def _the_default_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about Marcel's defaults: not the model a test run or the shell names."""
    monkeypatch.delenv('MARCEL_MODEL', raising=False)
    monkeypatch.delenv('MARCEL_CONNECTIONS_SERVICE', raising=False)


def test_defaults_point_at_claude_and_the_local_service() -> None:
    settings = Settings()

    assert settings.model == 'anthropic:claude-opus-5-5'
    assert settings.fallback_model == 'anthropic:claude-opus-4-8'
    assert settings.data_dir == Path('data')
    assert settings.connections_url == 'http://localhost:7430/mcp'
    # Empty until the family names its service: connection_service() refuses that.
    assert settings.connections_service == ''
    assert settings.compaction_token_threshold == 150_000
    assert settings.max_usd_per_turn == Decimal('5')
    assert settings.job_model == 'anthropic:claude-sonnet-5-5'
    assert settings.max_usd_per_job == Decimal('0.50')
    assert settings.backup_dir == Path('backups')
    assert settings.backups_to_keep == 14
    assert settings.public_url == ''
    assert settings.max_seconds_per_turn == 900
    assert settings.timezone == 'UTC'


def test_settings_come_from_marcel_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MARCEL_MODEL', 'anthropic:claude-sonnet-5-5')
    monkeypatch.setenv('MARCEL_DATA_DIR', '/var/lib/marcel')
    monkeypatch.setenv('MARCEL_SOMETHING_UNKNOWN', 'ignored')

    settings = Settings()

    assert settings.model == 'anthropic:claude-sonnet-5-5'
    assert settings.data_dir == Path('/var/lib/marcel')


def test_variables_without_the_marcel_prefix_are_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MODEL', 'something-else')

    assert Settings().model == 'anthropic:claude-opus-5-5'


def test_at_least_one_day_of_backups_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MARCEL_BACKUPS_TO_KEEP', '0')

    with pytest.raises(ValueError, match='backups_to_keep'):
        Settings()


@pytest.mark.parametrize('seconds', ['0', '-5'])
def test_a_turn_must_be_given_some_time(monkeypatch: pytest.MonkeyPatch, seconds: str) -> None:
    monkeypatch.setenv('MARCEL_MAX_SECONDS_PER_TURN', seconds)

    with pytest.raises(ValueError, match='max_seconds_per_turn'):
        Settings()


@pytest.mark.parametrize('amount', ['0', '-1'])
@pytest.mark.parametrize('setting', ['MARCEL_MAX_USD_PER_TURN', 'MARCEL_MAX_USD_PER_JOB', 'MARCEL_MAX_USD_PER_TASK'])
def test_a_message_and_a_job_must_be_allowed_to_cost_something(
    monkeypatch: pytest.MonkeyPatch, setting: str, amount: str
) -> None:
    monkeypatch.setenv(setting, amount)

    with pytest.raises(NoSpendingAllowedError) as refused:
        Settings()

    assert str(refused.value) == (
        f'{setting} is {amount}, but it must be more than 0 dollars: change it in the secrets file and '
        'start Marcel again.'
    )


def test_the_fallback_model_follows_the_main_models_provider_unless_told(monkeypatch: pytest.MonkeyPatch) -> None:
    # MODEL-1: a family on another provider needs no Anthropic key for the fallback either.
    assert Settings().fallback_model == 'anthropic:claude-opus-4-8'
    assert Settings(model='anthropic:claude-sonnet-5-5').fallback_model == 'anthropic:claude-opus-4-8'
    assert Settings(model='openai:gpt-5').fallback_model == ''
    assert Settings(model='test').fallback_model == ''
    # Docker passes a setting that was left out as an empty value: the default for the provider.
    monkeypatch.setenv('MARCEL_FALLBACK_MODEL', '')
    assert Settings().fallback_model == 'anthropic:claude-opus-4-8'
    assert Settings(model='google:gemini-2.5-pro').fallback_model == ''

    monkeypatch.setenv('MARCEL_FALLBACK_MODEL', 'none')
    assert Settings().fallback_model == ''
    monkeypatch.setenv('MARCEL_FALLBACK_MODEL', 'openai:gpt-5-mini')
    assert Settings().fallback_model == 'openai:gpt-5-mini'


def test_the_fallback_follows_the_main_model_not_the_side_chat_model() -> None:
    assert Settings(model='openai:gpt-5', side_chat_model='anthropic:claude-haiku-5-5').fallback_model == ''
    assert Settings(side_chat_model='openai:gpt-5-mini').fallback_model == 'anthropic:claude-opus-4-8'


def test_side_chats_use_the_main_model_unless_told_otherwise(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().side_chat_model == 'anthropic:claude-opus-5-5'
    assert Settings(model='anthropic:claude-sonnet-5-5').side_chat_model == 'anthropic:claude-sonnet-5-5'
    # Docker passes a setting that was left out as an empty value.
    monkeypatch.setenv('MARCEL_SIDE_CHAT_MODEL', '')
    assert Settings().side_chat_model == 'anthropic:claude-opus-5-5'

    monkeypatch.setenv('MARCEL_SIDE_CHAT_MODEL', 'anthropic:claude-haiku-5')
    assert Settings().side_chat_model == 'anthropic:claude-haiku-5'
    assert Settings().model == 'anthropic:claude-opus-5-5'


def test_jobs_use_claude_sonnet_for_a_family_on_claude_and_else_the_main_model_unless_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings(model='anthropic:claude-opus-4-8').job_model == 'anthropic:claude-sonnet-5-5'
    # A family on another provider needs no Anthropic key for its jobs either (MODEL-1).
    assert Settings(model='openai:gpt-5').job_model == 'openai:gpt-5'
    # Docker passes a setting that was left out as an empty value.
    monkeypatch.setenv('MARCEL_JOB_MODEL', '')
    assert Settings().job_model == 'anthropic:claude-sonnet-5-5'

    monkeypatch.setenv('MARCEL_JOB_MODEL', 'anthropic:claude-haiku-5-5')
    monkeypatch.setenv('MARCEL_MAX_USD_PER_JOB', '0.25')
    assert Settings().job_model == 'anthropic:claude-haiku-5-5'
    assert Settings().max_usd_per_job == Decimal('0.25')
    assert Settings().model == 'anthropic:claude-opus-5-5'


# The one connection service: its address and its name.


def test_the_one_connection_service_is_the_address_and_the_name_in_the_two_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('MARCEL_CONNECTIONS_URL', 'http://kit:7430/mcp')
    monkeypatch.setenv('MARCEL_CONNECTIONS_SERVICE', 'our-family')

    assert Settings().connection_service() == ConnectionService('http://kit:7430/mcp', 'our-family')


@pytest.mark.parametrize('name', ['', '   '])
def test_without_a_name_there_is_no_connection_service(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv('MARCEL_CONNECTIONS_URL', 'http://kit:7430/mcp')
    monkeypatch.setenv('MARCEL_CONNECTIONS_SERVICE', name)

    assert Settings().connection_service() is None


def test_a_helpers_task_may_take_five_dollars_or_twenty_minutes_unless_told(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner's answers to questions 33 and 34 (MAR-278)."""
    unset = Settings()
    monkeypatch.setenv('MARCEL_MAX_USD_PER_TASK', '2')
    monkeypatch.setenv('MARCEL_MAX_SECONDS_PER_TASK', '60')
    monkeypatch.setenv('MARCEL_HELPER_MODEL', 'anthropic:claude-haiku-5-5')
    told = Settings()

    assert (unset.max_usd_per_task, unset.max_seconds_per_task, unset.helper_model) == (Decimal('5'), 1200, '')
    assert (told.max_usd_per_task, told.max_seconds_per_task) == (Decimal('2'), 60)
    assert told.helper_model == 'anthropic:claude-haiku-5-5'
