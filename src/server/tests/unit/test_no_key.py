"""A model whose provider's key is missing answers every request with one sentence, streamed or not. Through the
app's own requests it is tested in test_main.py."""

import pytest
from pydantic_ai import Agent

from marcel_server.no_key import KeyMissingError, key_missing_for, say_which_key_is_missing

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return 'asyncio'


async def test_a_request_that_is_not_streamed_gets_the_sentence_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """As a job's run asks, which nobody watches."""
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    agent = Agent(
        'anthropic:claude-haiku-5-5',
        capabilities=[say_which_key_is_missing('/home/ann/secrets.env')],
        defer_model_check=True,
    )

    with pytest.raises(KeyMissingError) as refused:
        await agent.run('Hi')

    assert str(refused.value) == (
        'Marcel has no key for its AI yet, so it cannot answer. On the server, put ANTHROPIC_API_KEY in the file '
        '/home/ann/secrets.env and start Marcel again.'
    )
    assert 'ANTHROPIC_API_KEY in het bestand /home/ann/secrets.env' in refused.value.said.nl


def test_the_librarys_stand_in_and_no_model_need_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)

    assert key_missing_for('test') == (None, None)
    assert key_missing_for('') == (None, None)
    assert key_missing_for('anthropic:claude-haiku-5-5') == ('ANTHROPIC_API_KEY', None)
    assert key_missing_for('nonsense:a-model') == (None, 'Unknown model: nonsense:a-model')
