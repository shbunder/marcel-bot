"""A member renames their assistant in the middle of a conversation that holds Claude's thinking.

Claude binds each thinking block to everything that stood before it: the instructions too. With another name in the
instructions, the block of an earlier answer no longer fits, and Claude refuses the request with a 400. The model
library then asks once more, telling Claude to drop the block. The member sees one answer and no error.

The real model class and the real road through the server, with a stand-in for Claude's address behind it: nothing
leaves this computer, and there is no key.
"""

import json
import warnings
import zlib
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic
from pydantic_ai import models
from pydantic_ai.capabilities import Toolset
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicStaleThinkingBlockWarning
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.toolsets import FunctionToolset

from marcel_server import config
from marcel_server.agent import MemberDeps
from marcel_server.config import Settings
from tests.support.app_driver import AppDriver, events_in, start_marcel

ANN = {'Authorization': 'Bearer ann-app-token'}

STALE = (
    'messages.1.content.0: The block is bound to a different conversation prefix than the one in this request, '
    'so it cannot be replayed.'
)
"""What Claude says of a thinking block that no longer fits what stands before it."""


class Claude:
    """Claude's address, standing in. It signs each thought with what stood before it, and refuses a thought that
    comes back after other instructions, unless the request says to drop such a thought."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.answers: list[int] = []

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        asked = json.loads(request.content)
        self.requests.append(asked)
        before = _signature(asked)
        stale = [thought for thought in _thoughts(asked) if thought['signature'] != before]
        drops = _drops_what_is_stale(asked)
        if stale and not drops:
            self.answers.append(400)
            error = {'type': 'invalid_request_error', 'message': STALE}
            return httpx2.Response(400, json={'type': 'error', 'error': error})
        self.answers.append(200)
        said = f'Answer {self.answers.count(200)}.'
        return _streamed(asked['model'], before, said, dropped=len(stale))


def _signature(asked: dict[str, Any]) -> str:
    """What a thought of this request is bound to: the instructions and the tools it was made under. Not what was said
    before it: the server never changes that."""
    before = json.dumps([asked.get('system'), asked.get('tools')], sort_keys=True)
    return f'bound-to-{zlib.crc32(before.encode()):08x}'


def _thoughts(asked: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = [
        block
        for message in asked['messages']
        if message['role'] == 'assistant' and isinstance(message['content'], list)
        for block in message['content']
    ]
    return [block for block in blocks if block['type'] == 'thinking']


def _drops_what_is_stale(asked: dict[str, Any]) -> bool:
    binding = (asked.get('thinking') or {}).get('block_binding') or {}
    return binding.get('prefix_mismatch_behavior') == 'drop_block'


def _streamed(model: str, signature: str, said: str, *, dropped: int) -> httpx2.Response:
    """Claude's answer, streamed as it comes over the wire: a thought, signed, and then the words."""
    message: dict[str, object] = {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': model, 'content': []}
    if dropped:
        message['input_transformations'] = [
            {'type': 'thinking_dropped', 'reason': 'prefix_binding_mismatch', 'message_index': 1, 'content_index': 0}
        ]
    events: list[dict[str, object]] = [
        {'type': 'message_start', 'message': {**message, 'usage': {'input_tokens': 10, 'output_tokens': 1}}},
        {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'thinking', 'thinking': ''}},
        {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'thinking_delta', 'thinking': 'Let me see.'}},
        {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'signature_delta', 'signature': signature}},
        {'type': 'content_block_stop', 'index': 0},
        {'type': 'content_block_start', 'index': 1, 'content_block': {'type': 'text', 'text': ''}},
        {'type': 'content_block_delta', 'index': 1, 'delta': {'type': 'text_delta', 'text': said}},
        {'type': 'content_block_stop', 'index': 1},
        {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 3}},
        {'type': 'message_stop'},
    ]
    stream = ''.join(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n' for event in events)
    return httpx2.Response(200, text=stream, headers={'content-type': 'text/event-stream'})


def _said(marcel: AppDriver, text: str) -> tuple[str, list[str]]:
    """What Ann's app gets for one message: the words, and the kinds of the events around them."""
    answer = marcel.post_turn(text, token='ann-app-token')
    assert answer.status_code == 200, answer.text
    events = events_in(answer.text)
    words = ''.join(str(event['delta']) for event in events if event['type'] == 'TEXT_MESSAGE_CONTENT')
    return words, [str(event['type']) for event in events]


def _renamed(marcel: AppDriver) -> None:
    changed = marcel.client.patch(
        '/settings/mine', json={'version': 1, 'changes': {'marcel.name': 'Otto'}}, headers=ANN
    )
    assert changed.status_code == 200, changed.text


@pytest.fixture(params=sorted(config.LEVEL_MODELS['anthropic'].values()))
def with_claude(request: pytest.FixtureRequest) -> Iterator[tuple[AppDriver, Claude, FunctionToolset[MemberDeps]]]:
    """Marcel on one of the Claude models a family gets when it names none, with the stand-in address behind it, and
    the tools of a connection, to which a test adds one."""
    claude = Claude()
    client = AsyncAnthropic(api_key='not-a-real-key', http_client=claude.client(), max_retries=0)
    name = str(request.param).partition(':')[2]
    model = AnthropicModel(name, provider=AnthropicProvider(anthropic_client=client))
    connection = FunctionToolset[MemberDeps]()
    with (
        start_marcel(Settings(), connections=[Toolset(connection)]) as marcel,
        marcel.agent.override(model=model),
        models.override_allow_model_requests(True),
        warnings.catch_warnings(),
    ):
        # The library says aloud that it asked again. That is what is wanted here.
        warnings.simplefilter('ignore', AnthropicStaleThinkingBlockWarning)
        yield marcel, claude, connection


def _gets_a_tool_more(connection: FunctionToolset[MemberDeps]) -> None:
    """As after a restart with a newer Marcel, or a connection service that can do one thing more: the tools Claude is
    offered are no longer those its earlier thought was made under."""

    @connection.tool_plain
    def water_the_plants() -> str:
        """Water the plants."""
        return 'watered'


def test_a_thought_that_no_longer_fits_is_dropped_and_the_member_gets_one_answer_and_no_error(
    with_claude: tuple[AppDriver, Claude, FunctionToolset[MemberDeps]],
) -> None:
    marcel, claude, connection = with_claude
    assert _said(marcel, 'What is for dinner?')[0] == 'Answer 1.'
    assert claude.answers == [200]

    _gets_a_tool_more(connection)
    words, kinds = _said(marcel, 'And dessert?')

    # Claude refused the thought of the first answer, and was asked once more, to drop it.
    assert claude.answers == [200, 400, 200]
    _, refused, again = claude.requests
    assert 'water_the_plants' in [tool['name'] for tool in refused['tools']]
    assert len(_thoughts(refused)) == 1
    assert not _drops_what_is_stale(refused)
    assert again['thinking']['block_binding'] == {'prefix_mismatch_behavior': 'drop_block'}
    assert (again['messages'], again['system'], again['tools']) == (
        refused['messages'],
        refused['system'],
        refused['tools'],
    )
    # Ann saw nothing of it: one answer, ended as any other.
    assert words == 'Answer 2.'
    assert 'RUN_ERROR' not in kinds
    assert kinds[-1] == 'RUN_FINISHED'
    assert kinds.count('TEXT_MESSAGE_START') == 1
    shown = marcel.client.get('/conversation', headers=ANN).json()
    said = [(message['role'], message['content']) for message in shown['messages'] if message['role'] != 'reasoning']
    assert said == [
        ('user', 'What is for dinner?'),
        ('assistant', 'Answer 1.'),
        ('user', 'And dessert?'),
        ('assistant', 'Answer 2.'),
    ]


def test_every_message_after_it_is_answered_at_the_first_try(
    with_claude: tuple[AppDriver, Claude, FunctionToolset[MemberDeps]],
) -> None:
    marcel, claude, connection = with_claude
    _said(marcel, 'What is for dinner?')
    _gets_a_tool_more(connection)
    _said(marcel, 'And dessert?')

    words, kinds = _said(marcel, 'And to drink?')

    # The conversation remembers that a thought was dropped, so the next request says so at once.
    assert claude.answers == [200, 400, 200, 200]
    assert _drops_what_is_stale(claude.requests[-1])
    assert words == 'Answer 3.'
    assert 'RUN_ERROR' not in kinds


def test_a_member_who_renames_their_assistant_gets_one_answer_and_no_error(
    with_claude: tuple[AppDriver, Claude, FunctionToolset[MemberDeps]],
) -> None:
    marcel, claude, _ = with_claude
    _said(marcel, 'What is for dinner?')

    _renamed(marcel)
    words, kinds = _said(marcel, 'And dessert?')

    assert words == 'Answer 2.'
    assert 'RUN_ERROR' not in kinds
    assert kinds.count('TEXT_MESSAGE_START') == 1
    first, second, *again = claude.requests
    assert 'Your name is Otto.' in json.dumps(second['messages'][-1])
    assert len(_thoughts(second)) == 1
    if 'haiku' in first['model']:
        # Haiku is told a newer word in a frame of the server's own, and what that frame means is said once in the
        # instructions, from the first newer word on. That is a change before the thought, so it is dropped once.
        assert claude.answers == [200, 400, 200]
        assert second['system'] != first['system']
        assert _drops_what_is_stale(again[0])
    else:
        # The new name is told after the thought, as a newer word on the same thing: what stood before the thought
        # is byte for byte what it was, so Claude has nothing to refuse, and reads from its cache as before.
        assert claude.answers == [200, 200]
        assert (second['system'], second['tools']) == (first['system'], first['tools'])
        assert not _drops_what_is_stale(second)
