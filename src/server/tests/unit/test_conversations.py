"""DATA-2: each member's conversation and side chats in their own database, in their own folder.

And the one database all members shared before DATA-2, split into theirs once at start.
"""

import asyncio
from pathlib import Path

import pytest
from pydantic_ai import Conversation
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai_harness.conversation_store import SqliteConversationStore

from marcel_server.conversations import MemberConversations


def exchange(said: str, answered: str) -> list[ModelMessage]:
    return [ModelRequest(parts=[UserPromptPart(content=said)]), ModelResponse(parts=[TextPart(content=answered)])]


def keep(store: SqliteConversationStore, conversation_id: str, messages: list[ModelMessage], scope: str | None) -> None:
    asyncio.run(store.save(Conversation(conversation_id=conversation_id, messages=messages), scope=scope))


def said_in(store: SqliteConversationStore, conversation_id: str, scope: str) -> list[ModelMessage]:
    kept = asyncio.run(store.load(conversation_id, scope=scope))
    assert kept is not None
    return kept.messages


def words_in(database: Path) -> bytes:
    """Everything in the database file, as it lies on disk: what anyone with the file could read."""
    return database.read_bytes() + b''.join(
        path.read_bytes() for path in database.parent.glob(f'{database.name}-*') if path.is_file()
    )


@pytest.fixture
def members_dir(tmp_path: Path) -> Path:
    folder = tmp_path / 'members'
    folder.mkdir()
    return folder


def test_each_members_conversation_is_kept_in_their_own_folder(members_dir: Path) -> None:
    conversations = MemberConversations(members_dir)

    keep(conversations.of('ann'), 'ann', exchange('Chez Lola', 'Noted'), scope='ann')
    keep(conversations.of('ben'), 'ben', exchange('Hello', 'Hi Ben'), scope='ben')

    assert said_in(conversations.of('ann'), 'ann', 'ann') == said_in(
        MemberConversations(members_dir).of('ann'), 'ann', 'ann'
    )
    assert b'Chez Lola' in words_in(members_dir / 'ann' / 'conversation.sqlite')
    assert b'Chez Lola' not in words_in(members_dir / 'ben' / 'conversation.sqlite')
    assert asyncio.run(conversations.of('ben').load('ann')) is None


def test_the_same_member_always_gets_the_same_store(members_dir: Path) -> None:
    conversations = MemberConversations(members_dir)

    assert conversations.of('ann') is conversations.of('ann')
    assert conversations.of('ann') is not conversations.of('ben')


def test_a_members_folder_is_made_closed_to_everyone_else(members_dir: Path) -> None:
    MemberConversations(members_dir).of('ann')

    assert (members_dir / 'ann').stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize('member_id', ['', '.', '..', '../ann', 'ann/memory'])
def test_a_member_id_that_names_no_plain_folder_is_refused(members_dir: Path, member_id: str) -> None:
    with pytest.raises(ValueError, match='cannot name a folder'):
        MemberConversations(members_dir).of(member_id)


def test_a_member_who_never_spoke_has_no_conversation(members_dir: Path) -> None:
    conversations = MemberConversations(members_dir)
    keep(conversations.of('ann'), 'ann', exchange('Hello', 'Hi'), scope='ann')
    conversations.of('ben')

    assert conversations.members() == ['ann']
