"""What the model library is told of the Claude models it does not know by name yet (claude_names.py)."""

from typing import Any

import pytest
from pydantic_ai import models
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from marcel_server import claude_names, config, no_key

NOT_KNOWN_YET = ['claude-sonnet-5-6', 'claude-opus-5-6']


@pytest.fixture(autouse=True)
def a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'not-a-real-key')


def _as_the_library_knows_it(name: str) -> dict[str, Any]:
    profile = AnthropicProvider(api_key='not-a-real-key').model_profile(name)
    assert profile is not None
    return dict(profile)


@pytest.mark.parametrize('name', NOT_KNOWN_YET)
def test_the_model_library_does_not_know_these_names_yet(name: str) -> None:
    """WHEN THIS FAILS the library was upgraded to a version that knows the name itself. Then take away
    marcel_server/claude_names.py, its use in no_key.py and this file: what the library says goes from then on."""
    assert _as_the_library_knows_it(name).get('anthropic_binds_thinking_blocks') is False


@pytest.mark.parametrize('name', NOT_KNOWN_YET)
def test_a_model_of_such_a_name_is_made_with_what_the_newer_library_says_of_it(name: str) -> None:
    model = claude_names.made(f'anthropic:{name}')

    assert isinstance(model, AnthropicModel)
    assert model.model_name == name
    profile = dict(model.profile)
    assert profile['anthropic_binds_thinking_blocks'] is True
    assert profile['supports_forced_tool_choice'] is False
    assert profile['thinking_always_enabled'] is True
    # Everything else is what the library says of the name: only what is told here differs.
    told = dict(claude_names.NOT_KNOWN_YET[name])
    known = _as_the_library_knows_it(name)
    differs = {
        key: value for key, value in profile.items() if (key in known or key in told) and known.get(key) != value
    }
    # But for how the model's own class writes a tool's form, which it sets for every Claude.
    differs.pop('json_schema_transformer', None)
    assert differs == told


def test_what_is_told_of_the_two_names() -> None:
    assert {name: dict(told) for name, told in claude_names.NOT_KNOWN_YET.items()} == {
        'claude-sonnet-5-6': {
            'anthropic_binds_thinking_blocks': True,
            'supports_forced_tool_choice': False,
            'thinking_always_enabled': True,
            'supports_inline_system_prompts': True,
            'supports_request_scoped_system_prompts': True,
            'supports_mid_conversation_effort': True,
            'tool_addition_mode': 'by_reference',
        },
        'claude-opus-5-6': {
            'anthropic_binds_thinking_blocks': True,
            'supports_forced_tool_choice': False,
            'thinking_always_enabled': True,
            'anthropic_disallows_top_effort_when_thinking_disabled': False,
            'anthropic_supports_fast_speed': False,
        },
    }


def test_a_dated_name_is_such_a_name_too() -> None:
    model = claude_names.made('anthropic:claude-sonnet-5-6-20261101')

    assert isinstance(model, AnthropicModel)
    assert model.profile.get('anthropic_binds_thinking_blocks') is True


@pytest.mark.parametrize(
    'model',
    [
        'anthropic:claude-haiku-5-5',
        'anthropic:claude-sonnet-5-5',
        'anthropic:claude-opus-5-5',
        'anthropic:claude-opus-4-8',
        'openai:gpt-6.1-sol',
        # The same name at another address is another provider's to know.
        'bedrock:claude-sonnet-5-6',
        'test',
    ],
)
def test_every_other_model_is_left_to_the_library(model: str) -> None:
    assert claude_names.made(model) is None


@pytest.mark.parametrize('model', sorted(config.LEVEL_MODELS['anthropic'].values()))
def test_every_claude_model_of_a_level_is_made_as_one_that_binds_its_thinking(model: str) -> None:
    """By what stands last among the capabilities of every agent of the server, and makes its models from their names.
    The whole road, with a request refused and asked again, is in test_stale_thinking.py."""
    made = no_key.made(model, '') or models.infer_model(model)

    assert isinstance(made, AnthropicModel)
    assert made.model_name == model.partition(':')[2]
    assert made.profile.get('anthropic_binds_thinking_blocks') is True


def test_without_its_key_such_a_model_is_still_the_one_that_says_which_key_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv('ANTHROPIC_API_KEY')
    made = no_key.made('anthropic:claude-sonnet-5-6', '')

    assert isinstance(made, FunctionModel)
