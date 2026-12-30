"""When the model one level down answers in the place of the one asked, and what it is sent (AUDIT-4). It is always
a model of the same AI account: never another key or another bill. Both models are stand-ins."""

import json
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from anthropic import AsyncAnthropic
from pydantic_ai import DeferredToolRequests, models
from pydantic_ai.exceptions import (
    FallbackExceptionGroup,
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelContextWindowExceededError,
    ModelEmptyResponseError,
    ModelHTTPError,
    ModelNotFoundError,
    ModelOverloadedError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestRejectedError,
    ModelRequestTimeout,
    ModelSchemaTooComplexError,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from pydantic_ai.messages import (
    FinishReason,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.run import AgentRunResult
from pydantic_ai_harness.memory import InMemoryMemoryStore

from marcel_server.agent import MarcelAgent, MemberDeps, build_agent
from marcel_server.ai_file import FILE, FamilyAI, usual
from marcel_server.config import Settings
from marcel_server.family import Assistant
from marcel_server.which_model import Models, What
from tests.support.app_driver import events_in, start_marcel

pytestmark = pytest.mark.anyio

ANN = MemberDeps(member_id='ann', role='owner', daily_budget_usd=None, assistant=Assistant())

ACCOUNT = usual('home', 'anthropic')
MAIN = ACCOUNT.model('normal')
"""What answers a member who chose nothing."""
BELOW = ACCOUNT.model('quick')
"""The next level down of the same account."""


@pytest.fixture
def anyio_backend() -> str:
    return 'asyncio'


def _name(model: str) -> str:
    return model.partition(':')[2]


def _http(category: type[ModelAPIError], status: int, model: str = MAIN) -> ModelHTTPError:
    return ModelHTTPError.for_category(category, status_code=status, model_name=_name(model))  # pyrefly: ignore[bad-argument-type]  (every category used here is one it takes)


CANNOT_ANSWER_NOW: dict[str, ModelAPIError] = {
    'overloaded': _http(ModelOverloadedError, 529),
    'unavailable': _http(ModelUnavailableError, 503),
    'rate limited': _http(ModelRateLimitError, 429),
    'server error': _http(ModelServerError, 500),
    'timeout': ModelTimeoutError(_name(MAIN), 'timed out'),
    'our own deadline': ModelRequestTimeout(_name(MAIN), 30),
    'no connection': ModelConnectionError(_name(MAIN), 'no route to host'),
    'model gone': _http(ModelNotFoundError, 404),
    'empty reply': ModelEmptyResponseError(_name(MAIN), 'nothing came'),
    'unknown error': ModelAPIError(_name(MAIN), 'something else'),
}
REQUEST_REFUSED: dict[str, ModelAPIError] = {
    'wrong': _http(ModelRequestRejectedError, 400),
    'too long': _http(ModelContextWindowExceededError, 400),
    'too large': _http(ModelRequestRejectedError, 413),
    'tools too complex': _http(ModelSchemaTooComplexError, 400),
}
ACCOUNT_REFUSED: dict[str, ModelAPIError] = {
    'refused key': _http(ModelAuthenticationError, 401),
    'not allowed': _http(ModelAuthenticationError, 403),
    'empty account': _http(ModelQuotaExceededError, 402),
}


def _cases(errors: dict[str, ModelAPIError]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize('error', list(errors.values()), ids=list(errors))


class StandIn:
    """A model that fails with this error, or answers with its own name. Keeps what it was sent. `model`: another
    model to stand behind this name."""

    def __init__(
        self,
        model_id: str,
        error: Exception | None = None,
        finish: FinishReason = 'stop',
        model: Model | None = None,
    ) -> None:
        self.model_id = model_id
        self.error = error
        self.finish: FinishReason = finish
        self.sent: list[list[ModelMessage]] = []
        self.model = model or FunctionModel(self._answer, stream_function=self._stream, model_name=_name(model_id))

    def _answer(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.sent.append(list(messages))
        if self.error is not None:
            raise self.error
        return ModelResponse(parts=[TextPart(f'{self.model_id} answers')], finish_reason=self.finish)

    async def _stream(self, messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
        self.sent.append(list(messages))
        if self.error is not None:
            raise self.error
        yield f'{self.model_id} answers'


def _models(*stand_ins: StandIn) -> Models:
    """The family's one account, with these stand-ins behind its models."""
    by_name = {each.model_id: each.model for each in stand_ins}
    return Models(FamilyAI(Path(tempfile.mkdtemp()) / FILE, ACCOUNT), lambda account, model: by_name[model])


def _agent() -> MarcelAgent:
    return build_agent(Settings(), memory_store=InMemoryMemoryStore(), toolsets=[])


async def _ask(
    *stand_ins: StandIn, what: What = 'conversation', history: list[ModelMessage] | None = None
) -> AgentRunResult[str | DeferredToolRequests]:
    """Ann's work of this kind, run as the server runs it: with the model, and what answers when it cannot."""
    answers = _models(*stand_ins).answers('ann', what)
    return await _agent().run('Hi', deps=ANN, model=answers.model, capabilities=answers.then, message_history=history)


@_cases(CANNOT_ANSWER_NOW)
async def test_the_next_level_down_answers_when_the_model_asked_cannot_answer_now(error: ModelAPIError) -> None:
    main, second = StandIn(MAIN, error), StandIn(BELOW)

    result = await _ask(main, second)

    assert result.output == f'{BELOW} answers'
    assert (len(main.sent), len(second.sent)) == (1, 1)


@_cases(REQUEST_REFUSED)
async def test_no_other_model_is_tried_when_the_request_itself_is_refused(error: ModelAPIError) -> None:
    main, second = StandIn(MAIN, error), StandIn(BELOW)

    with pytest.raises(ModelRequestRejectedError) as raised:
        await _ask(main, second)

    assert raised.value is error
    assert second.sent == []


@_cases(ACCOUNT_REFUSED)
async def test_a_refused_key_or_empty_account_is_not_tried_again_with_the_same_key(error: ModelAPIError) -> None:
    main, second = StandIn(MAIN, error), StandIn(BELOW)

    with pytest.raises(type(error)) as raised:
        await _ask(main, second)

    assert raised.value is error
    assert second.sent == []


@pytest.mark.parametrize('what', ['side chat', 'project', 'drawing', 'job', 'helper'])
async def test_every_kind_of_work_above_quick_has_the_next_level_down(what: What) -> None:
    main, second = StandIn(MAIN, CANNOT_ANSWER_NOW['overloaded']), StandIn(BELOW)

    result = await _ask(main, second, what=what)

    assert result.output == f'{BELOW} answers'


async def test_what_runs_on_quick_has_nothing_below_it() -> None:
    quick = StandIn(BELOW, _http(ModelOverloadedError, 529, BELOW))

    with pytest.raises(ModelHTTPError) as raised:
        await _ask(quick, what='web')

    assert raised.value is quick.error


async def test_a_mistake_in_marcel_itself_is_not_hidden_by_another_model() -> None:
    main, second = StandIn(MAIN, RuntimeError('a bug')), StandIn(BELOW)

    with pytest.raises(RuntimeError, match='a bug'):
        await _ask(main, second)

    assert second.sent == []


@pytest.mark.parametrize('finish', ['content_filter', 'length'])
async def test_a_safety_refusal_or_a_reply_cut_off_still_goes_to_the_next_model_when_not_streamed(
    finish: FinishReason,
) -> None:
    """As before AUDIT-4. Whether another model may answer after a refusal is the owner's to decide (ARCH-2)."""
    main, second = StandIn(MAIN, finish=finish), StandIn(BELOW)

    result = await _ask(main, second)

    assert result.output == f'{BELOW} answers'


async def test_an_empty_reply_that_ended_in_an_error_still_goes_to_the_next_model_when_not_streamed() -> None:
    main = FunctionModel(lambda messages, info: ModelResponse(parts=[], finish_reason='error'))
    second = StandIn(BELOW)

    assert (await _ask(StandIn(MAIN, model=main), second)).output == f'{BELOW} answers'


# What the member's app sees. Its turns are streamed.


def _say_hello(*stand_ins: StandIn) -> list[dict[str, object]]:
    """Ann says hello in the app, to a Marcel with these models. Returns the events her app receives."""
    with start_marcel() as marcel:
        marcel.models.now = _models(*stand_ins)
        return events_in(marcel.post_turn('Hello', token='ann-app-token').text)


def test_in_the_app_the_next_models_answer_arrives_when_the_one_asked_is_overloaded() -> None:
    main, second = StandIn(MAIN, CANNOT_ANSWER_NOW['overloaded']), StandIn(BELOW)

    events = _say_hello(main, second)

    said = ''.join(str(event['delta']) for event in events if event['type'] == 'TEXT_MESSAGE_CONTENT')
    assert said == f'{BELOW} answers'
    assert events[-1]['type'] == 'RUN_FINISHED'


@pytest.mark.parametrize(
    ('error', 'asked_of_the_next'),
    [(CANNOT_ANSWER_NOW['overloaded'], 1), (REQUEST_REFUSED['too long'], 0), (ACCOUNT_REFUSED['refused key'], 0)],
    ids=['both overloaded', 'too long', 'refused key'],
)
def test_in_the_app_the_member_gets_the_plain_error_when_nothing_can_answer(
    error: ModelAPIError, asked_of_the_next: int
) -> None:
    main, second = StandIn(MAIN, error), StandIn(BELOW, _http(ModelOverloadedError, 529, BELOW))

    told = _say_hello(main, second)[-1]

    assert (told['type'], told['code']) == ('RUN_ERROR', 'failed')
    assert (
        told['message']
        == "Something went wrong on Marcel's side, so this message was not answered. Try again in a moment."
    )
    assert len(second.sent) == asked_of_the_next


async def test_when_both_fail_the_error_holds_what_each_said() -> None:
    main = StandIn(MAIN, CANNOT_ANSWER_NOW['overloaded'])
    second = StandIn(BELOW, _http(ModelServerError, 500, BELOW))

    with pytest.raises(FallbackExceptionGroup) as raised:
        await _ask(main, second)

    assert raised.value.exceptions == (main.error, second.error)


# A conversation in which the model asked has thought.


def _thought_before() -> list[ModelMessage]:
    return [
        ModelRequest(parts=[UserPromptPart('What is for dinner?')]),
        ModelResponse(
            parts=[
                ThinkingPart('They like soup.', signature='signed-by-the-normal-one', provider_name='anthropic'),
                ThinkingPart('', id='redacted_thinking', signature='hidden-thought', provider_name='anthropic'),
                TextPart('Soup.'),
            ],
            model_name=_name(MAIN),
            provider_name='anthropic',
        ),
    ]


class Provider:
    """A provider's address, standing in: keeps the request it got, and answers it."""

    def __init__(self, answer: httpx2.Response) -> None:
        self.requests: list[dict[str, object]] = []
        self._answer = answer

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        return self._answer

    def sent(self, field: str) -> list[dict[str, object]]:
        """The conversation in the one request it got."""
        [request] = self.requests
        conversation = request[field]
        assert isinstance(conversation, list)
        return conversation


def openai_says(words: str) -> httpx2.Response:
    """OpenAI's answer to one request, as it comes over the wire. Other tests use it."""
    text = {'type': 'output_text', 'text': words, 'annotations': []}
    said = {'type': 'message', 'id': 'said-1', 'role': 'assistant', 'status': 'completed', 'content': [text]}
    reply = {
        'id': 'answer-1',
        'object': 'response',
        'created_at': 1797500000,
        'model': 'gpt-6.1-sol',
        'status': 'completed',
        'output': [said],
        'parallel_tool_calls': True,
        'tool_choice': 'auto',
        'tools': [],
        'usage': {
            'input_tokens': 10,
            'input_tokens_details': {'cached_tokens': 0},
            'output_tokens': 3,
            'output_tokens_details': {'reasoning_tokens': 0},
            'total_tokens': 13,
        },
    }
    return httpx2.Response(200, json=reply)


def anthropic_says(words: str) -> httpx2.Response:
    """Claude's answer to one request, streamed, as it comes over the wire."""
    message = {'id': '1', 'type': 'message', 'role': 'assistant', 'model': _name(BELOW), 'content': []}
    events: list[dict[str, object]] = [
        {'type': 'message_start', 'message': {**message, 'usage': {'input_tokens': 10, 'output_tokens': 1}}},
        {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
        {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': words}},
        {'type': 'content_block_stop', 'index': 0},
        {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 3}},
        {'type': 'message_stop'},
    ]
    stream = ''.join(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n' for event in events)
    return httpx2.Response(200, text=stream, headers={'content-type': 'text/event-stream'})


async def _answer_after_thinking(model: Model) -> str:
    """The next model's answer to a message after the stored thinking, which must stay stored as it was."""
    stored = _thought_before()
    before = ModelMessagesTypeAdapter.dump_json(stored)
    # The real model class, with a stand-in for the provider behind it: nothing leaves this computer.
    with models.override_allow_model_requests(True):
        result = await _ask(StandIn(MAIN, CANNOT_ANSWER_NOW['overloaded']), StandIn(BELOW, model=model), history=stored)
    assert ModelMessagesTypeAdapter.dump_json(stored) == before
    assert ModelMessagesTypeAdapter.dump_json(result.all_messages()[:2]) == before
    return str(result.output)


async def test_the_next_claude_is_sent_the_stored_thinking_as_it_was_signed() -> None:
    """Anthropic drops a thinking block the model it is sent to cannot read, and never refuses it
    (platform.claude.com, Troubleshooting thinking). So it goes along unchanged, as the API asks."""
    anthropic = Provider(anthropic_says('Ice cream.'))
    client = AsyncAnthropic(api_key='not-a-real-key', http_client=anthropic.client())

    answer = await _answer_after_thinking(
        AnthropicModel(_name(BELOW), provider=AnthropicProvider(anthropic_client=client))
    )

    assert answer == 'Ice cream.'
    [thought] = [message for message in anthropic.sent('messages') if message['role'] == 'assistant']
    assert thought['content'] == [
        {'type': 'thinking', 'thinking': 'They like soup.', 'signature': 'signed-by-the-normal-one'},
        {'type': 'redacted_thinking', 'data': 'hidden-thought'},
        {'type': 'text', 'text': 'Soup.'},
    ]
