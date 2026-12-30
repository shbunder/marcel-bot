"""A long conversation is summarised by the provider of the model that answers the message, and goes on when its
member moves to another provider and back: what each provider is sent, as it goes over the wire."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from pydantic_ai import Conversation, models
from pydantic_ai.messages import (
    CompactionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import RequestUsage
from pydantic_ai_harness.memory import InMemoryMemoryStore

from marcel_server.agent import MarcelAgent, MemberDeps, build_agent
from marcel_server.config import Settings
from marcel_server.conversations import MemberConversations, as_marcels_own
from marcel_server.family import Member
from marcel_server.summaries import SUMMARY_INSTRUCTIONS, named, writes_its_own
from marcel_server.which_model import Answers, What, when_it_cannot_answer
from tests.support.app_driver import AppDriver, start_marcel
from tests.unit.test_projects import a_mac, conversation, lent, new_project, notes, runs, until, waits
from tests.unit.test_projects import say as say_in_project
from tests.unit.test_summaries import asks_for_a_summary

ANN = MemberDeps.of(Member('ann', 'Ann', 'owner', ()))

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return 'asyncio'


class Anthropic:
    """Anthropic's address, standing in: keeps each request with its headers, and answers the next of `says`. An
    answer is its words, or a summary Anthropic made and then its words."""

    def __init__(self, *says: str | tuple[str | None, str], notes: str = '', sent: int = 10) -> None:
        """`notes`: what it answers when asked to write Marcel's own summary. `sent`: how many tokens it says each
        request was."""
        self.says, self.notes, self.sent = list(says), notes, sent
        self.requests: list[dict[str, Any]] = []
        self.summarised: list[dict[str, Any]] = []
        self.betas: list[str] = []
        # Set to answer every request with this instead, as when Anthropic cannot answer now.
        self.answer: httpx2.Response | None = None

    def model(self, name: str = 'claude-sonnet-5-6') -> Model:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))
        client = AsyncAnthropic(api_key='not-a-real-key', max_retries=0, http_client=http)
        return AnthropicModel(name, provider=AnthropicProvider(anthropic_client=client))

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        asked = json.loads(request.content)
        self.betas.append(request.headers.get('anthropic-beta', ''))
        if self.answer is not None:
            self.requests.append(asked)
            return self.answer
        if SUMMARY_INSTRUCTIONS in json.dumps(asked.get('system')):
            self.summarised.append(asked)
            said: str | tuple[str | None, str] = self.notes
        else:
            self.requests.append(asked)
            said = self.says.pop(0)
        summary, words = (None, said) if isinstance(said, str) else said
        content: list[dict[str, object]] = [{'type': 'text', 'text': words}]
        if not isinstance(said, str):
            content.insert(0, {'type': 'compaction', 'content': summary})
        message = {
            'id': 'msg_1',
            'type': 'message',
            'role': 'assistant',
            'model': asked['model'],
            'content': [],
            'stop_reason': None,
            'stop_sequence': None,
            'usage': {'input_tokens': self.sent, 'output_tokens': 3},
        }
        # As the stream of events in which Claude is always asked here.
        events: list[dict[str, object]] = [{'type': 'message_start', 'message': message}]
        for index, block in enumerate(content):
            events.append({'type': 'content_block_start', 'index': index, 'content_block': block})
            events.append({'type': 'content_block_stop', 'index': index})
        ended = {'stop_reason': 'end_turn', 'stop_sequence': None}
        events.append({'type': 'message_delta', 'delta': ended, 'usage': message['usage']})
        events.append({'type': 'message_stop'})
        stream = ''.join(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n' for event in events)
        return httpx2.Response(200, text=stream, headers={'content-type': 'text/event-stream'})


class OpenAI:
    """OpenAI's address, standing in: keeps each request, and answers the next of `says`, or `notes` when it is
    asked to write Marcel's own summary. `sent`: how many tokens it says each request was."""

    def __init__(self, *says: str, notes: str = '', sent: int = 10) -> None:
        self.says, self.notes, self.sent = list(says), notes, sent
        self.requests: list[dict[str, Any]] = []
        self.summarised: list[dict[str, Any]] = []

    def model(self, name: str = 'gpt-6.1-sol') -> Model:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))
        client = AsyncOpenAI(api_key='not-a-real-key', max_retries=0, http_client=http)
        return OpenAIResponsesModel(name, provider=OpenAIProvider(openai_client=client))

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        asked = json.loads(request.content)
        if SUMMARY_INSTRUCTIONS in json.dumps(asked):
            self.summarised.append(asked)
            words = self.notes
        else:
            self.requests.append(asked)
            words = self.says.pop(0)
        text = {'type': 'output_text', 'text': words, 'annotations': []}
        said = {'type': 'message', 'id': 'said-1', 'role': 'assistant', 'status': 'completed', 'content': [text]}
        reply = {
            'id': 'answer-1',
            'object': 'response',
            'created_at': 1797500000,
            'model': asked['model'],
            'status': 'completed',
            'output': [said],
            'parallel_tool_calls': True,
            'tool_choice': 'auto',
            'tools': [],
            'usage': {
                'input_tokens': self.sent,
                'input_tokens_details': {'cached_tokens': 0},
                'output_tokens': 3,
                'output_tokens_details': {'reasoning_tokens': 0},
                'total_tokens': self.sent + 3,
            },
        }
        return httpx2.Response(200, json=reply)


class Marcel:
    """Marcel and a member's conversations, with a turn done the way the server does one (api.py): the store by the
    model that answers, the run with that model, and what it went on with saved."""

    def __init__(self, folder: Path, settings: Settings | None = None) -> None:
        self.conversations = MemberConversations(folder)
        self.agent: MarcelAgent = build_agent(settings or Settings(), memory_store=InMemoryMemoryStore(), toolsets=[])

    async def hears(self, text: str, model: Model, conversation: str = 'ann') -> str:
        store = self.conversations.for_the_model('ann', named(model))
        kept = await store.load(conversation, scope='ann') or Conversation(conversation_id=conversation)
        # The real model class, with a stand-in for the provider behind it: nothing leaves this computer.
        with models.override_allow_model_requests(True):
            result = await self.agent.run(text, deps=ANN, conversation=kept, model=model)
        await store.save(result, scope='ann')
        return str(result.output)

    async def whole(self, conversation: str = 'ann') -> list[ModelMessage]:
        """Every message of the conversation, as the app is shown them."""
        kept = await self.conversations.of('ann').load(conversation, scope='ann')
        assert kept is not None
        return kept.messages


def said(messages: list[ModelMessage]) -> list[str]:
    """What the member and Marcel said, in order."""
    texts: list[str] = []
    for message in messages:
        texts += [str(part.content) for part in message.parts if isinstance(part, UserPromptPart | TextPart)]
    return texts


LONG = ', and so on' * 4_000
"""Makes a message longer than what is kept word for word after a summary, so there is something to summarise."""


def text_of(request: dict[str, Any]) -> str:
    """Everything a provider was sent of the conversation in one request, as it went over the wire."""
    return json.dumps(request.get('messages') or request.get('input'), ensure_ascii=False)


def compaction_asked(request: dict[str, Any]) -> list[dict[str, Any]]:
    """What a request asks Anthropic to do with a long conversation."""
    return (request.get('context_management') or {}).get('edits', [])


# Each provider's run gets its own way


async def test_a_claude_that_anthropic_summarises_for_is_asked_for_anthropics_own_summary(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path, Settings(model='openai:gpt-6.1-sol', compaction_token_threshold=77_000))
    claude = Anthropic('Heard.', sent=990_000)

    await marcel.hears('First: apples', claude.model())
    await marcel.hears('Second: pears', Anthropic('Heard.').model())

    [request] = claude.requests
    assert compaction_asked(request) == [
        {'type': 'compact_20260112', 'trigger': {'type': 'input_tokens', 'value': 77_000}}
    ]
    # And Marcel writes none of its own, however long the conversation is.
    assert claude.summarised == []
    # One copy, as ever: nothing is kept beside the conversation.
    assert await marcel.conversations.of('ann').read_record('ann/for-the-model') is None


async def test_another_provider_is_asked_for_nothing_and_writes_marcels_own_summary_itself(tmp_path: Path) -> None:
    # The server's own model is a Claude: it is the model that answers that counts.
    marcel = Marcel(tmp_path, Settings(model='anthropic:claude-sonnet-5-6'))
    # Past 65% of this model's window, as it says with its first answer.
    gpt = OpenAI('Heard.', 'Heard.', 'Heard again.', notes="Marcel's notes: apples.", sent=700_000)

    await marcel.hears('First: apples' + LONG, gpt.model())
    assert gpt.summarised == []
    await marcel.hears('Second: pears' + LONG, gpt.model())
    await marcel.hears('Third: plums', gpt.model())

    assert 'context_management' not in gpt.requests[-1]
    # The summary is written by the provider that answers, with the model that answers.
    # Once before each further message here: the stand-in says of every request that it was that long.
    assert [asked['model'] for asked in gpt.summarised] == ['gpt-6.1-sol', 'gpt-6.1-sol']
    assert "Marcel's notes: apples." in text_of(gpt.requests[-1])


async def test_a_claude_that_anthropic_does_not_summarise_for_gets_marcels_own_summary(tmp_path: Path) -> None:
    name = 'claude-haiku-4-5'
    marcel = Marcel(tmp_path)
    # Past 65% of the smallest window a Claude has, and of the one assumed for a model nothing is known of.
    claude = Anthropic('Heard.', 'Heard.', 'Heard again.', notes="Marcel's notes: apples.", sent=190_000)

    assert await marcel.hears('First: apples' + LONG, claude.model(name)) == 'Heard.'
    assert await marcel.hears('Second: pears' + LONG, claude.model(name)) == 'Heard.'
    assert await marcel.hears('Third: plums', claude.model(name)) == 'Heard again.'

    # Asked for it, Anthropic would refuse the message: neither the request nor a header names it.
    assert [compaction_asked(request) for request in claude.requests] == [[], [], []]
    assert not any('compact' in betas for betas in claude.betas)
    assert [asked['model'] for asked in claude.summarised] == [name, name]
    assert "Marcel's notes: apples." in text_of(claude.requests[-1])


@pytest.mark.parametrize(
    ('model', 'marcels_own'),
    [
        ('anthropic:claude-sonnet-5-6', False),
        ('anthropic:claude-opus-5-6', False),
        ('anthropic:claude-haiku-5-5', False),
        ('anthropic:claude-opus-4-6', False),
        ('anthropic:claude-fable-5-2', False),
        ('anthropic:claude-haiku-4-5', True),
        ('anthropic:claude-sonnet-4-5', True),
        ('anthropic:claude-3-7-sonnet', True),
        ('openai:gpt-6.1-sol', True),
        ('bedrock:us.anthropic.claude-sonnet-5-6', True),
        ('openrouter:anthropic/claude-sonnet-5-6', True),
        ('test', True),
    ],
)
def test_marcel_summarises_itself_for_every_model_but_a_claude_that_anthropic_does_it_for(
    model: str, marcels_own: bool
) -> None:
    assert writes_its_own(model) is marcels_own


def test_a_model_is_named_with_its_provider_and_a_scripted_stand_in_has_no_name() -> None:
    assert named(Anthropic().model('claude-haiku-4-5')) == 'anthropic:claude-haiku-4-5'
    assert named(OpenAI().model()) == 'openai:gpt-6.1-sol'
    assert named(TestModel()) is None
    assert named(FunctionModel(lambda messages, info: ModelResponse(parts=[]))) is None
    assert named(None) is None


async def test_a_scripted_stand_in_stands_in_the_place_of_the_servers_own_model(tmp_path: Path) -> None:
    seen: list[list[ModelMessage]] = []

    def answers(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        words = 'Notes.' if asks_for_a_summary(info.instructions) else 'Heard.'
        return ModelResponse(parts=[TextPart(words)], usage=RequestUsage(input_tokens=700_000, output_tokens=3))

    for model, summaries in (('openai:gpt-6.1-sol', 1), ('anthropic:claude-sonnet-5-6', 0)):
        seen.clear()
        (tmp_path / model.partition(':')[0]).mkdir()
        marcel = Marcel(tmp_path / model.partition(':')[0], Settings(model=model))
        for text in ('First: apples' + LONG, 'Second: pears' + LONG, 'Third: plums'):
            await marcel.hears(text, FunctionModel(answers))

        assert len(seen) == 3 + summaries


# A member who moves to another provider and back


async def test_a_conversation_moves_to_another_provider_and_back_with_a_summary_made_at_each(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path)
    claude = Anthropic('Heard one.', ("Anthropic's notes: apples and pears.", 'Heard two.'), 'Heard three.')
    for text in ('First: apples', 'Second: pears', 'Third: plums'):
        await marcel.hears(text, claude.model())
    # Claude itself is sent its own block, and nothing of before it.
    assert '"type": "compaction"' in text_of(claude.requests[-1])
    assert 'First: apples' not in text_of(claude.requests[-1])

    # The member moves to an account at OpenAI.
    gpt = OpenAI('Heard four.', 'Heard five.', notes="Marcel's notes: up to figs.", sent=700_000)
    assert await marcel.hears('Fourth: figs', gpt.model()) == 'Heard four.'

    after_the_move = text_of(gpt.requests[0])
    # Anthropic's summary in a form every provider takes: its words, as Marcel's own summary is sent.
    assert '<pyai:conversation_summary>' in after_the_move
    assert "Anthropic's notes: apples and pears." in after_the_move
    assert '"compaction"' not in after_the_move
    # With what came after it, and nothing of what it stands for.
    for kept in ('Heard two.', 'Third: plums', 'Heard three.', 'Fourth: figs'):
        assert kept in after_the_move
    for summarised in ('First: apples', 'Heard one.', 'Second: pears'):
        assert summarised not in after_the_move

    # There, the conversation passes the share of the model's window: Marcel writes a summary of its own.
    assert await marcel.hears('Fifth: dates', gpt.model()) == 'Heard five.'
    [written_from] = gpt.summarised
    # From Anthropic's summary and what followed: never from what that one stood for.
    assert "Anthropic's notes: apples and pears." in text_of(written_from)
    assert 'First: apples' not in text_of(written_from)
    assert "Marcel's notes: up to figs." in text_of(gpt.requests[1])

    # And back to Claude.
    back = Anthropic('Heard six.', 'Heard seven.')
    assert await marcel.hears('Sixth: limes', back.model()) == 'Heard six.'

    [request] = back.requests
    sent_back = text_of(request)
    assert '<pyai:conversation_summary>' in sent_back
    assert "Marcel's notes: up to figs." in sent_back
    for kept in ('Fifth: dates', 'Heard five.', 'Sixth: limes'):
        assert kept in sent_back
    for summarised in ('First: apples', 'Second: pears', "Anthropic's notes"):
        assert summarised not in sent_back
    # Anthropic summarises again from here.
    assert [edit['type'] for edit in compaction_asked(request)] == ['compact_20260112']
    # And the next message goes on from there, not from the whole conversation.
    await marcel.hears('Seventh: kiwis', back.model())
    assert 'First: apples' not in text_of(back.requests[1])
    assert 'Sixth: limes' in text_of(back.requests[1])

    # The whole conversation is still there to read, every message once, and no summary among them as a message.
    assert said(await marcel.whole()) == [
        'First: apples',
        'Heard one.',
        'Second: pears',
        'Heard two.',
        'Third: plums',
        'Heard three.',
        'Fourth: figs',
        'Heard four.',
        'Fifth: dates',
        'Heard five.',
        'Sixth: limes',
        'Heard six.',
        'Seventh: kiwis',
        'Heard seven.',
    ]


async def test_a_summary_anthropic_made_after_the_way_back_moves_along_again(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path)
    await marcel.hears('First: apples', OpenAI('Heard one.').model())
    claude = Anthropic(("Anthropic's notes: apples and pears.", 'Heard two.'), 'Heard three.')
    await marcel.hears('Second: pears', claude.model())
    await marcel.hears('Third: plums', claude.model())

    gpt = OpenAI('Heard four.')
    await marcel.hears('Fourth: figs', gpt.model())

    sent = text_of(gpt.requests[0])
    assert "Anthropic's notes: apples and pears." in sent
    assert 'Third: plums' in sent
    assert 'First: apples' not in sent
    assert 'Second: pears' not in sent


async def _kept_before(marcel: Marcel, messages: list[ModelMessage]) -> None:
    """A conversation as an earlier time at Anthropic left it."""
    await marcel.conversations.of('ann').save(Conversation(conversation_id='ann', messages=messages), scope='ann')


def _exchange(asked: str, *parts: Any, sent: int = 10) -> list[ModelMessage]:
    usage = RequestUsage(input_tokens=sent, output_tokens=3)
    return [
        ModelRequest(parts=[UserPromptPart(asked)]),
        ModelResponse(parts=list(parts), usage=usage, model_name='claude-sonnet-5-6', provider_name='anthropic'),
    ]


async def test_a_summary_of_anthropic_without_readable_text_is_left_out_and_marcel_writes_its_own(
    tmp_path: Path,
) -> None:
    marcel = Marcel(tmp_path)
    sealed = CompactionPart(None, encrypted_content='sealed-by-anthropic', provider_name='anthropic')
    await _kept_before(
        marcel,
        [
            *_exchange('First: apples' + LONG, TextPart('Heard one.')),
            *_exchange('Second: pears', sealed, TextPart('Heard two.'), sent=700_000),
        ],
    )
    gpt = OpenAI('Heard three.', notes="Marcel's notes: apples and pears.")

    assert await marcel.hears('Third: plums', gpt.model()) == 'Heard three.'

    # Nothing stands for the first messages, so they are kept, and Marcel's own summary is made from them.
    [written_from] = gpt.summarised
    assert 'First: apples' in text_of(written_from)
    assert 'sealed-by-anthropic' not in text_of(written_from)
    sent = text_of(gpt.requests[0])
    assert "Marcel's notes: apples and pears." in sent
    assert 'sealed-by-anthropic' not in sent


async def test_a_short_conversation_with_such_a_summary_is_sent_whole(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path)
    sealed = CompactionPart(None, encrypted_content='sealed-by-anthropic', provider_name='anthropic')
    await _kept_before(
        marcel,
        [
            *_exchange('First: apples', TextPart('Heard one.')),
            *_exchange('Second: pears', sealed, TextPart('Heard two.')),
        ],
    )
    gpt = OpenAI('Heard three.')

    await marcel.hears('Third: plums', gpt.model())

    assert gpt.summarised == []
    for kept in ('First: apples', 'Heard one.', 'Second: pears', 'Heard two.', 'Third: plums'):
        assert kept in text_of(gpt.requests[0])


# An exact model that Anthropic does not summarise for


async def test_claude_haiku_4_5_is_sent_anthropics_earlier_summary_as_words_and_answers(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path)
    claude = Anthropic('Heard one.', ("Anthropic's notes: apples and pears.", 'Heard two.'))
    await marcel.hears('First: apples', claude.model())
    await marcel.hears('Second: pears', claude.model())

    # The member names Claude Haiku 4.5 as an exact model.
    haiku = Anthropic('Heard three.', 'Heard four.')
    assert await marcel.hears('Third: plums', haiku.model('claude-haiku-4-5')) == 'Heard three.'
    assert await marcel.hears('Fourth: figs', haiku.model('claude-haiku-4-5')) == 'Heard four.'

    for request, betas in zip(haiku.requests, haiku.betas, strict=True):
        sent = text_of(request)
        # No block of the kind it cannot take, nothing that asks for one, and the summary's words all the same.
        assert '"type": "compaction"' not in sent
        assert compaction_asked(request) == []
        assert 'compact' not in betas
        assert "Anthropic's notes: apples and pears." in sent
        assert 'First: apples' not in sent
    # Back on a model Anthropic summarises for, the conversation goes on from the same place.
    sonnet = Anthropic('Heard five.')
    await marcel.hears('Fifth: dates', sonnet.model())
    assert "Anthropic's notes: apples and pears." in text_of(sonnet.requests[0])
    assert 'Fourth: figs' in text_of(sonnet.requests[0])


async def test_the_next_level_down_is_not_asked_for_a_summary_it_does_not_have(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path)
    overloaded = httpx2.Response(529, json={'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'no'}})
    sonnet, haiku = Anthropic(), Anthropic('Heard.')
    sonnet.answer = overloaded
    store = marcel.conversations.for_the_model('ann', 'anthropic:claude-sonnet-5-6')

    with models.override_allow_model_requests(True):
        result = await marcel.agent.run(
            'First: apples',
            deps=ANN,
            conversation=Conversation(conversation_id='ann'),
            model=sonnet.model(),
            capabilities=[when_it_cannot_answer(haiku.model('claude-haiku-4-5'))],
        )
    await store.save(result, scope='ann')

    assert result.output == 'Heard.'
    assert [edit['type'] for edit in compaction_asked(sonnet.requests[0])] == ['compact_20260112']
    assert compaction_asked(haiku.requests[0]) == []


# Stored thinking


async def test_another_provider_is_sent_claudes_stored_thinking_without_its_signatures(tmp_path: Path) -> None:
    marcel = Marcel(tmp_path)
    thought = [
        ThinkingPart('They like soup.', signature='signed-by-claude', provider_name='anthropic'),
        ThinkingPart('', id='redacted_thinking', signature='hidden-thought', provider_name='anthropic'),
        TextPart('Soup.'),
    ]
    await _kept_before(marcel, _exchange('What is for dinner?', *thought))
    gpt = OpenAI('Ice cream.')

    assert await marcel.hears('And after?', gpt.model()) == 'Ice cream.'

    sent = text_of(gpt.requests[0])
    assert 'Soup.' in sent
    assert 'signed-by-claude' not in sent
    assert 'hidden-thought' not in sent
    # What is kept stays as Claude signed it: back at Anthropic it is sent as it was.
    claude = Anthropic('Cake.')
    await marcel.hears('And then?', claude.model())
    assert 'signed-by-claude' in text_of(claude.requests[0])


# The server's own turns: the conversation is kept by the model that answers


class OfAProvider(FunctionModel):
    """A scripted model that says which provider and model it stands for, and keeps what it is handed. A scripted
    model is handed the messages themselves: what it is not handed, no provider is sent."""

    def __init__(self, provider: str, name: str) -> None:
        self.handed: list[list[ModelMessage]] = []
        self._stands_for = provider

        async def reply(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
            self.handed.append(messages)
            yield 'Heard.'

        super().__init__(stream_function=reply, model_name=name)

    @property
    def system(self) -> str:
        return self._stands_for


class Always:
    """Every piece of work runs with this one model."""

    def __init__(self, model: Model) -> None:
        self.model = model

    def answers(self, member_id: str, what: What, chosen: str | None = None) -> Answers:
        return Answers(self.model)

    def takes(self, member_id: str, exact: str) -> bool:
        return True


SUMMARISED_BY_ANTHROPIC = [
    *_exchange('First: apples', TextPart('Heard one.')),
    *_exchange(
        'Second: pears',
        CompactionPart("Anthropic's notes: apples and pears.", provider_name='anthropic'),
        TextPart('Heard two.'),
    ),
]


def _begins_summarised_by_anthropic(marcel: AppDriver, conversation: str) -> None:
    """The conversation begins with what an earlier time at Anthropic left."""

    async def kept() -> None:
        store = marcel.conversations.of('ann')
        before = await store.load(conversation, scope='ann') or Conversation(conversation_id=conversation)
        before.messages[:0] = SUMMARISED_BY_ANTHROPIC
        await store.save(before, scope='ann')

    asyncio.run(kept())


def _say_in(marcel: AppDriver, where: str) -> str:
    """Says something in the member's conversation, in a new side chat or in a new project, each begun as an
    earlier time at Anthropic left it. Gives the id of the conversation."""
    if where == 'conversation':
        _begins_summarised_by_anthropic(marcel, 'ann')
        marcel.say('ann', 'Third: plums')
        return 'ann'
    if where == 'side chat':
        side = marcel.start_side_chat('ann')
        _begins_summarised_by_anthropic(marcel, side)
        marcel.say_on_the_side('ann', side, 'Third: plums')
        return side
    garden = new_project(marcel)
    _begins_summarised_by_anthropic(marcel, garden)
    say_in_project(marcel, garden, 'Third: plums')
    return garden


@pytest.mark.parametrize('where', ['conversation', 'side chat', 'project'])
def test_a_turn_answered_by_another_provider_goes_on_from_anthropics_summary_as_marcels_own(where: str) -> None:
    gpt = OfAProvider('openai', 'gpt-6.1-sol')
    with start_marcel() as marcel:
        marcel.models.now = Always(gpt)
        conversation = _say_in(marcel, where)
        kept = asyncio.run(marcel.conversations.of('ann').read_records())

    handed = gpt.handed[-1]
    assert 'First: apples' not in str(handed)
    assert 'Heard two.' in str(handed)
    assert 'Third: plums' in str(handed)
    summaries = [part for message in handed for part in message.parts if isinstance(part, CompactionPart)]
    # A summary in a request, without a provider's name, is Marcel's own: every provider is sent its words.
    assert [(part.content, part.provider_name) for part in summaries] == [
        ("Anthropic's notes: apples and pears.", None)
    ]
    assert isinstance(handed[0], ModelRequest)
    # The copy the model goes on from is kept beside the conversation.
    assert f'{conversation}/for-the-model' in [record.conversation_id for record in kept]


@pytest.mark.parametrize('where', ['conversation', 'side chat', 'project'])
def test_a_turn_answered_by_claude_keeps_the_conversation_as_it_is(where: str) -> None:
    claude = OfAProvider('anthropic', 'claude-sonnet-5-6')
    # Also when the server's own model is another provider's: it is the model that answers that counts.
    with start_marcel(Settings(model='openai:gpt-6.1-sol')) as marcel:
        marcel.models.now = Always(claude)
        conversation = _say_in(marcel, where)
        kept = asyncio.run(marcel.conversations.of('ann').read_records())

    handed = claude.handed[-1]
    # Anthropic's own block, in Claude's reply, which Anthropic itself leaves out what stands before.
    summaries = [part for message in handed for part in message.parts if isinstance(part, CompactionPart)]
    assert [part.provider_name for part in summaries] == ['anthropic']
    assert 'First: apples' in str(handed)
    assert f'{conversation}/for-the-model' not in [record.conversation_id for record in kept]


def test_the_app_still_shows_the_whole_conversation_after_the_move() -> None:
    with start_marcel() as marcel:
        marcel.models.now = Always(OfAProvider('openai', 'gpt-6.1-sol'))
        _say_in(marcel, 'conversation')
        marcel.models.now = Always(OfAProvider('anthropic', 'claude-sonnet-5-6'))
        marcel.say('ann', 'Fourth: figs')
        shown = marcel.client.get('/conversation', headers={'Authorization': 'Bearer ann-app-token'}).json()

    texts = json.dumps(shown)
    for text in ('First: apples', 'Heard one.', 'Second: pears', 'Heard two.', 'Third: plums', 'Fourth: figs'):
        assert texts.count(text) == 1
    # A summary is for the model, not for the member.
    assert "Anthropic's notes" not in texts


# The copy for the model, kept only where it is needed


async def test_back_at_claude_the_copy_is_kept_up_and_a_note_added_meanwhile_reaches_it(tmp_path: Path) -> None:
    conversations = MemberConversations(tmp_path)
    own = conversations.for_the_model('ann', 'openai:gpt-6.1-sol')
    await conversations.of('ann').save(
        Conversation(conversation_id='ann', messages=SUMMARISED_BY_ANTHROPIC), scope='ann'
    )
    moved = await own.load('ann', scope='ann')
    assert moved is not None
    moved.messages += _exchange('Third: plums', TextPart('Heard three.'))
    await own.save(moved, scope='ann')

    # What no model answers, such as a job's note, is added by the store of the server's own model.
    notes = conversations.for_the_model('ann')
    with_note = await notes.load('ann', scope='ann')
    assert with_note is not None
    assert said(with_note.messages)[0] == 'Heard two.'
    with_note.messages.append(ModelRequest(parts=[UserPromptPart('A note of a job')]))
    await notes.save(with_note, scope='ann')

    back = await conversations.for_the_model('ann', 'anthropic:claude-sonnet-5-6').load('ann', scope='ann')
    assert back is not None
    assert said(back.messages) == ['Heard two.', 'Third: plums', 'Heard three.', 'A note of a job']
    whole = await conversations.of('ann').load('ann', scope='ann')
    assert whole is not None
    assert said(whole.messages)[0] == 'First: apples'
    assert said(whole.messages)[-1] == 'A note of a job'


def test_anthropics_summary_becomes_marcels_own_with_only_what_came_after_it() -> None:
    after = _exchange('Third: plums', TextPart('Heard three.'))

    [summary, reply, *rest] = as_marcels_own([*SUMMARISED_BY_ANTHROPIC, *after])

    assert isinstance(summary, ModelRequest)
    assert summary.parts == [CompactionPart("Anthropic's notes: apples and pears.")]
    assert summary.timestamp == SUMMARISED_BY_ANTHROPIC[-1].timestamp
    # The reply that held it keeps its words, and who said them.
    assert isinstance(reply, ModelResponse)
    assert (reply.parts, reply.model_name) == ([TextPart('Heard two.')], 'claude-sonnet-5-6')
    assert rest == after


def test_of_two_summaries_of_anthropic_the_last_one_counts() -> None:
    older = _exchange('Zeroth', CompactionPart('Older notes.', provider_name='anthropic'), TextPart('Heard zero.'))

    [summary, *_] = as_marcels_own([*older, *SUMMARISED_BY_ANTHROPIC])

    assert summary.parts == [CompactionPart("Anthropic's notes: apples and pears.")]


def test_a_reply_that_was_only_the_summary_is_not_kept_empty() -> None:
    only = _exchange('Second: pears', CompactionPart('Notes.', provider_name='anthropic'))
    after = _exchange('Third: plums', TextPart('Heard three.'))

    assert as_marcels_own([*only, *after]) == [
        ModelRequest(parts=[CompactionPart('Notes.')], timestamp=only[-1].timestamp),
        *after,
    ]


def test_a_conversation_without_a_summary_of_anthropic_is_handed_on_as_it_is() -> None:
    marcels_own = ModelRequest(parts=[CompactionPart('Notes of Marcel.')])
    messages = [marcels_own, *_exchange('Third: plums', TextPart('Heard three.'))]

    assert as_marcels_own(messages) is messages


# Work that waited in a project is read by the model that does it


def _does_what_waited(marcel: AppDriver, tmp_path: Path) -> str:
    """A project that an earlier time at Anthropic left summarised, with work that waited for a Mac, done now.
    Gives the project."""
    mac, token = a_mac(marcel)
    garden = new_project(marcel, mac)
    _begins_summarised_by_anthropic(marcel, garden)
    waits(marcel, garden, mac)
    # It tells the devices at once of work done on its own.
    runs(marcel).seen_within = 0.05
    with lent(tmp_path).linked(marcel.client, token):
        until(lambda: notes(marcel, garden))
        assert [note['text'] for note in notes(marcel, garden)] == ['Heard.']
    return garden


def test_work_that_waited_is_handed_anthropics_summary_as_marcels_own_by_another_provider(tmp_path: Path) -> None:
    # The member moved to another provider and held no turn in the project since: no copy for the model is kept.
    gpt = OfAProvider('openai', 'gpt-6.1-sol')
    with start_marcel() as marcel:
        marcel.models.now = Always(gpt)
        garden = _does_what_waited(marcel, tmp_path)
        kept = asyncio.run(marcel.conversations.of('ann').read_records())
        whole = json.dumps(conversation(marcel, garden))

    handed = gpt.handed[-1]
    assert 'First: apples' not in str(handed)
    assert 'Heard two.' in str(handed)
    assert 'Do now what waited for it' in str(handed)
    summaries = [part for message in handed for part in message.parts if isinstance(part, CompactionPart)]
    assert [(part.content, part.provider_name) for part in summaries] == [
        ("Anthropic's notes: apples and pears.", None)
    ]
    # What is kept stays as it was, with the note of the work added: the member still sees all of it.
    assert whole.count('First: apples') == 1
    assert not any(record.conversation_id.endswith('/for-the-model') for record in kept)


def test_work_that_waited_is_handed_the_conversation_as_it_is_by_claude(tmp_path: Path) -> None:
    claude = OfAProvider('anthropic', 'claude-sonnet-5-6')
    with start_marcel(Settings(model='openai:gpt-6.1-sol')) as marcel:
        marcel.models.now = Always(claude)
        _does_what_waited(marcel, tmp_path)

    handed = claude.handed[-1]
    summaries = [part for message in handed for part in message.parts if isinstance(part, CompactionPart)]
    assert [part.provider_name for part in summaries] == ['anthropic']
    assert 'First: apples' in str(handed)
