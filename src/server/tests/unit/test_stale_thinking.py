"""Marcel or a connection service is updated in the middle of a conversation that holds Claude's thinking.

Claude binds each thinking block to everything that stood before it: the instructions and the tools. After an update
that changes either, the block of an earlier answer no longer fits, and Claude refuses the request with a 400. The
model library then asks once more, telling Claude to drop the block. The member sees one answer and no error.

A new name for the assistant changes neither: the instructions stay as they were first sent, and the name comes
later in the conversation. For Claude Haiku 5.5 the library adds one sentence to the instructions that says how such
a later word is framed; Marcel has it added from the first request on, so it changes nothing later.

The real road: the model given by its name, as the settings give it, the model library, and HTTP to a stand-in for
Claude's address on this computer. Nothing leaves this computer, and the key is made up.
"""

import json
import threading
import warnings
import zlib
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import models
from pydantic_ai.capabilities import Toolset
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicStaleThinkingBlockWarning
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.toolsets import FunctionToolset

from marcel_server import config
from marcel_server.agent import INSTRUCTIONS, MemberDeps
from marcel_server.config import Settings
from tests.support import app_driver
from tests.support.app_driver import AppDriver, events_in, start_marcel

ANN = {'Authorization': 'Bearer ann-app-token'}

STALE = (
    'messages.1.content.0: The block is bound to a different conversation prefix than the one in this request, '
    'so it cannot be replayed.'
)
"""What Claude says of a thinking block that no longer fits what stands before it."""


class Claude:
    """Claude's address, standing in, on this computer. It signs each thought with what stood before it, and refuses a
    thought that comes back after other instructions or tools, unless the request says to drop such a thought."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.answers: list[int] = []
        self.keys: set[str | None] = set()

    def answer(self, asked: dict[str, Any]) -> tuple[int, str, bytes]:
        """The status, the kind and the body of the answer to one request."""
        self.requests.append(asked)
        if refused := _not_taken(asked):
            self.answers.append(400)
            error = {'type': 'invalid_request_error', 'message': refused}
            return 400, 'application/json', json.dumps({'type': 'error', 'error': error}).encode()
        before = _signature(asked)
        stale = [thought for thought in _thoughts(asked) if thought['signature'] != before]
        if stale and not _drops_what_is_stale(asked):
            self.answers.append(400)
            error = {'type': 'invalid_request_error', 'message': STALE}
            return 400, 'application/json', json.dumps({'type': 'error', 'error': error}).encode()
        self.answers.append(200)
        said = f'Answer {self.answers.count(200)}.'
        return 200, 'text/event-stream', _streamed(asked['model'], before, said, dropped=len(stale)).encode()

    @contextmanager
    def listening(self) -> Generator[str]:
        """Listens on a port of this computer that was free. Gives its address."""
        claude = self

        class Asked(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                claude.keys.add(self.headers.get('x-api-key') or self.headers.get('authorization'))
                asked = json.loads(self.rfile.read(int(self.headers['content-length'])))
                status, kind, body = claude.answer(asked)
                self.send_response(status)
                self.send_header('content-type', kind)
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002  (the name the library gives it)
                """Nothing: the test reads `requests`."""

        server = ThreadingHTTPServer(('127.0.0.1', 0), Asked)
        answering = threading.Thread(target=server.serve_forever, daemon=True)
        answering.start()
        try:
            yield f'http://127.0.0.1:{server.server_address[1]}'
        finally:
            server.shutdown()
            server.server_close()
            answering.join()


def _not_taken(asked: dict[str, Any]) -> str | None:
    """What Claude refuses of a request whatever stands in the conversation, by Anthropic's reference of 10 December
    2026: a tool that is forced, a way of choosing words, and thinking turned off. None: it takes the request. Claude
    Haiku 5.5 takes thinking turned off; Marcel never asks for it, so the stand-in refuses it for every model."""
    if (asked.get('tool_choice') or {'type': 'auto'})['type'] not in ('auto', 'none'):
        return 'tool_choice: a tool cannot be forced on this model.'
    if chosen := sorted({'temperature', 'top_p', 'top_k'} & set(asked)):
        return f'{chosen[0]}: not supported on this model.'
    if (asked.get('thinking') or {}).get('type') in ('disabled', 'enabled'):
        return 'thinking: only adaptive thinking is supported on this model.'
    return None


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


def _streamed(model: str, signature: str, said: str, *, dropped: int) -> str:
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
    return ''.join(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n' for event in events)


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


@contextmanager
def _marcel_on(name: str, connection: FunctionToolset[MemberDeps]) -> Generator[AppDriver]:
    """Marcel on this Claude model, given by its name as the settings give it, with the tools of a connection."""
    with (
        start_marcel(Settings(model=name), connections=[Toolset(connection)]) as marcel,
        marcel.agent.override(model=name),
        models.override_allow_model_requests(True),
        warnings.catch_warnings(),
    ):
        # The library says aloud that it asked again. That is what is wanted here.
        warnings.simplefilter('ignore', AnthropicStaleThinkingBlockWarning)
        yield marcel


@pytest.fixture(params=sorted(config.LEVEL_MODELS['anthropic'].values()))
def claude_by_name(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[tuple[str, Claude]]:
    """One of the Claude models a family gets when it names none, and the stand-in address the model library asks it
    at. Every Marcel of the test has the same members' folders: starting a second one is a restart."""
    claude = Claude()
    monkeypatch.setattr(app_driver, 'members_folder', lambda: tmp_path)
    with claude.listening() as address:
        # Where the model library asks Claude, and with which key: a made-up one, which the stand-in gets.
        monkeypatch.setenv('ANTHROPIC_BASE_URL', address)
        monkeypatch.setenv('ANTHROPIC_API_KEY', 'not-a-real-key')
        yield str(request.param), claude
    # The made-up key, however the library sends it along.
    assert {str(key).removeprefix('Bearer ') for key in claude.keys} == {'not-a-real-key'}
    # Nothing Claude refuses on its own was ever asked: the only refusals are thoughts that no longer fitted.
    assert [_not_taken(asked) for asked in claude.requests] == [None] * len(claude.requests)
    for asked in claude.requests:
        assert asked.get('tool_choice') in (None, {'type': 'auto'})
        assert not {'temperature', 'top_p', 'top_k'} & set(asked)
        assert asked.get('thinking', {'type': 'adaptive'})['type'] == 'adaptive'


@pytest.fixture
def with_claude(claude_by_name: tuple[str, Claude]) -> Iterator[tuple[AppDriver, Claude, FunctionToolset[MemberDeps]]]:
    """Marcel on that model, the stand-in address behind it, and the tools of a connection, to which a test adds
    one."""
    name, claude = claude_by_name
    connection = FunctionToolset[MemberDeps]()
    with _marcel_on(name, connection) as marcel:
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
    # The new name is told after the thought, as a newer word on the same thing: what stood before the thought
    # is byte for byte what it was, so Claude has nothing to refuse, and reads from its cache as before. Also for
    # Claude Haiku 5.5, which is told a newer word in a frame of the server's own: what that frame means stands in
    # the instructions from the first request on (agent.py: the announcement is always sent).
    assert again == []
    assert claude.answers == [200, 200]
    assert (second['system'], second['tools']) == (first['system'], first['tools'])
    assert not _drops_what_is_stale(second)


def test_after_an_update_of_marcels_own_instructions_the_thought_is_dropped_and_the_member_gets_one_answer(
    claude_by_name: tuple[str, Claude], monkeypatch: pytest.MonkeyPatch
) -> None:
    name, claude = claude_by_name
    with _marcel_on(name, FunctionToolset[MemberDeps]()) as before:
        assert _said(before, 'What is for dinner?')[0] == 'Answer 1.'

    # A newer Marcel, with one rule more in its fixed text, started on the same data.
    monkeypatch.setattr('marcel_server.agent.INSTRUCTIONS', f'{INSTRUCTIONS}\nNever say the word "moist".')
    with _marcel_on(name, FunctionToolset[MemberDeps]()) as updated:
        words, kinds = _said(updated, 'And dessert?')
        again_words, again_kinds = _said(updated, 'And to drink?')

    assert claude.answers == [200, 400, 200, 200]
    first, refused, again, later = claude.requests
    assert 'Never say the word' in json.dumps(refused['system'])
    assert 'Never say the word' not in json.dumps(first['system'])
    assert (refused['tools'], len(_thoughts(refused))) == (first['tools'], 1)
    assert not _drops_what_is_stale(refused)
    assert _drops_what_is_stale(again)
    assert _drops_what_is_stale(later)
    assert (words, again_words) == ('Answer 2.', 'Answer 3.')
    for seen in (kinds, again_kinds):
        assert 'RUN_ERROR' not in seen
        assert seen.count('TEXT_MESSAGE_START') == 1


@pytest.mark.parametrize('model', sorted(config.LEVEL_MODELS['anthropic'].values()))
def test_every_claude_model_of_a_level_is_known_to_the_library_by_its_name(model: str) -> None:
    """Marcel tells the library nothing of a model: what it says of the name is what goes. A name it does not know
    it takes for an older Claude, and then a thought that no longer fits ends every message in an error."""
    made = models.infer_model(model, provider_factory=lambda name: AnthropicProvider(api_key='not-a-real-key'))

    assert isinstance(made, AnthropicModel)
    assert made.model_name == model.partition(':')[2]
    profile = dict(made.profile)
    assert profile.get('anthropic_binds_thinking_blocks') is True
    if 'haiku' not in model:
        assert profile.get('supports_forced_tool_choice') is False
        assert profile.get('thinking_always_enabled') is True
