"""Claude models the model library does not know by name yet.

The library decides by the start of a model's name how to talk to it. Version 2.81.0 knows `claude-sonnet-5-6` and
`claude-opus-5-6` only as "a Claude Sonnet 5" and "a Claude Opus 5", and so misses what sets them apart. The one that
matters most: both refuse a thinking block of an earlier answer once the instructions or the tools before it changed,
as after an update of Marcel or of a connection service. The library asks again without that block only for a model
of which it knows this. Without it, every message in such a conversation would end in an error.

Here the library is told, for these names, what its version 2.85.0 says of them. Every Claude model of the server is
made by name, and every name passes `no_key.say_which_key_is_missing`, which asks here.

THIS FILE GOES AWAY WITH THE UPGRADE of the model library to a version that knows the names (2.84.0 or newer).
`test_claude_names.py` fails from then on, so that it is not forgotten.
"""

from typing import Any

from pydantic_ai.models import Model, parse_model_id
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.profiles.anthropic import AnthropicModelProfile
from pydantic_ai.providers import Provider

_BOTH = AnthropicModelProfile(
    # A thinking block is bound to what stood before it. The library then asks again, to have a stale one dropped.
    anthropic_binds_thinking_blocks=True,
    # Neither takes a request that forces a tool, and neither lets thinking be turned off.
    supports_forced_tool_choice=False,
    thinking_always_enabled=True,
)

NOT_KNOWN_YET: dict[str, ModelProfile] = {
    'claude-sonnet-5-6': AnthropicModelProfile(
        **_BOTH,
        # A newer word of the server in the middle of a conversation is sent in the system's own voice.
        supports_inline_system_prompts=True,
        supports_request_scoped_system_prompts=True,
        supports_mid_conversation_effort=True,
        tool_addition_mode='by_reference',
    ),
    'claude-opus-5-6': AnthropicModelProfile(
        **_BOTH,
        anthropic_disallows_top_effort_when_thinking_disabled=False,
        anthropic_supports_fast_speed=False,
    ),
}
"""By the start of a model's name: where version 2.85.0 of the library says something else of it than 2.81.0, in
what 2.81.0 has a word for."""


def made(model: str, provider: Provider[Any] | None = None) -> Model | None:
    """The model of this name, told what the library does not know of it. None: the library knows it, or it is no
    Claude at Anthropic's own address, and the library makes it itself. `provider`: with a key of its own; None is
    Anthropic with the key the library finds itself."""
    family, name = parse_model_id(model)
    told = next((profile for start, profile in NOT_KNOWN_YET.items() if name.startswith(start)), None)
    if family != 'anthropic' or told is None:
        return None
    return AnthropicModel(name, provider=provider or 'anthropic', profile=told)
