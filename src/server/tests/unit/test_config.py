from decimal import Decimal
from pathlib import Path

import pytest

from marcel_server.ai_file import home
from marcel_server.config import ConnectionService, NoSpendingAllowedError, Settings


@pytest.fixture(autouse=True)
def _the_default_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about Marcel's defaults: not the model a test run or the shell names."""
    monkeypatch.delenv('MARCEL_MODEL', raising=False)
    monkeypatch.delenv('MARCEL_CONNECTIONS_SERVICE', raising=False)


def test_defaults_point_at_claude_and_the_local_service() -> None:
    settings = Settings()

    assert settings.model == 'anthropic:claude-sonnet-5-6'
    assert settings.data_dir == Path('data')
    assert settings.connections_url == 'http://localhost:7430/mcp'
    # Empty until the family names its service: connection_service() refuses that.
    assert settings.connections_service == ''
    assert settings.compaction_token_threshold == 150_000
    assert settings.max_usd_per_turn == Decimal('5')
    assert settings.job_model == ''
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

    assert Settings().model == 'anthropic:claude-sonnet-5-6'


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


def test_a_model_left_empty_is_one_that_was_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    # Docker passes a setting that was left out as an empty value.
    monkeypatch.setenv('MARCEL_MODEL', '')
    monkeypatch.setenv('MARCEL_JOB_MODEL', '')

    settings = Settings()

    assert (settings.model, settings.job_model) == ('anthropic:claude-sonnet-5-6', '')
    assert 'model' not in settings.model_fields_set
    assert home(settings) == home(Settings())


def test_the_model_and_the_job_model_are_taken_as_they_are_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MARCEL_MODEL', 'anthropic:claude-opus-5-6')
    monkeypatch.setenv('MARCEL_JOB_MODEL', 'anthropic:claude-haiku-5-5')
    monkeypatch.setenv('MARCEL_MAX_USD_PER_JOB', '0.25')

    settings = Settings()

    assert (settings.model, settings.job_model) == ('anthropic:claude-opus-5-6', 'anthropic:claude-haiku-5-5')
    assert settings.max_usd_per_job == Decimal('0.25')


@pytest.mark.parametrize('gone', ['MARCEL_SIDE_CHAT_MODEL', 'MARCEL_FALLBACK_MODEL', 'MARCEL_HELPER_MODEL'])
def test_a_setting_from_before_the_ai_accounts_is_no_setting_any_more(
    monkeypatch: pytest.MonkeyPatch, gone: str
) -> None:
    # The start warns of one that is still set (test_main.py).
    monkeypatch.setenv(gone, 'anthropic:claude-opus-4-8')

    assert not hasattr(Settings(), gone.removeprefix('MARCEL_').lower())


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
    told = Settings()

    assert (unset.max_usd_per_task, unset.max_seconds_per_task) == (Decimal('5'), 1200)
    assert (told.max_usd_per_task, told.max_seconds_per_task) == (Decimal('2'), 60)
