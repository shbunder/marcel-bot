"""DATA-2: each member's conversation and side chats in their own database, in their own folder.

members/<member id>/conversation.sqlite, through the model library's store, which replays Claude's
messages exactly as they were kept and refuses a save made from a stale copy. What is a member's
lives in their folder (Kairos, design/data): taking a member along or removing them is their
folder, and a key can lock one folder (PRIV-1).
"""

import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic_ai import AgentRunResult, Conversation
from pydantic_ai.conversation_store import (
    ConversationConflict,
    ConversationDetails,
    ConversationEntry,
    ConversationRecord,
    ConversationStore,
)
from pydantic_ai.messages import CompactionPart, ModelMessage, ModelRequest, ModelResponse, ToolReturnPart
from pydantic_ai_harness.conversation_store import SqliteConversationStore

from marcel_server.files import folder_of
from marcel_server.summaries import writes_its_own
from marcel_server.view_changes import ViewChanges

logger = logging.getLogger(__name__)

CONVERSATION = 'conversation.sqlite'
"""A member's own database, in their folder."""


PAGE_WINDOW = 4
"""MAR-107: how much more of the conversation a page is read from, each time the page is not yet in what was read."""


def _starts_a_row(entry: ConversationEntry) -> bool:
    """Whether a page may begin with this entry: a request from the member or a note, never a tool's answer
    (a reply's words and tool calls are one row with its answers, so a page cut between them would split it)."""
    message = entry.message
    return isinstance(message, ModelRequest) and not any(isinstance(part, ToolReturnPart) for part in message.parts)


def _end_of_page(entries: list[ConversationEntry], before: str | None) -> int | None:
    """Where a page ends: the newest entry's place past it when `before` is None, else the place of `before`. None when
    `before` is not among the entries read."""
    if before is None:
        return len(entries)
    return next((at for at, entry in enumerate(entries) if entry.id == before), None)


def _start_of_page(entries: list[ConversationEntry], end: int, limit: int) -> int:
    """Where a page starts: `limit` entries before its end, moved back to where a row begins."""
    # A bounded search: it can never loop for ever, so a broken step fails at once (MAR-107).
    for at in range(max(0, end - limit), 0, -1):
        if _starts_a_row(entries[at]):
            return at
    return 0


async def page_of(
    store: ConversationStore, conversation_id: str, *, scope: str, limit: int, before: str | None
) -> tuple[list[ConversationEntry], str | None]:
    """MAR-107: up to about `limit` entries that end just before the entry `before` (the newest when None), and the
    id of the entry the page begins with, when there are older ones. A page begins where a row begins, so it can
    hold a little more than `limit`. An unknown `before` in a whole conversation gives nothing."""
    # MAR-107, exempt by the owner (2026-12-19): the numbers of the first window are a choice, not a rule.
    # Another number reads more or less of the conversation at once, never a different page.
    window = max(4 * limit, 100)  # pragma: no mutate
    while True:
        entries = await store.load_entries(conversation_id, limit=window, scope=scope) or []
        whole = len(entries) < window
        end = _end_of_page(entries, before)
        if end is None:
            if whole:
                return [], None
            window *= PAGE_WINDOW
            continue
        start = _start_of_page(entries, end, limit)
        if start == 0 and not whole:
            # The page may start further back than what was read: read more.
            # MAR-107, exempt by the owner (2026-12-19): the growth factor is a choice, not a rule.
            # No test tells another factor from this one. A factor of 1 stops the growth: the same entries again.
            window *= PAGE_WINDOW  # pragma: no mutate
            continue
        return entries[start:end], (entries[start].id if start > 0 else None)


MODELS_COPY = '/for-the-model'
"""Added to a conversation's id and scope for the copy the model continues from, so it is listed nowhere."""


class MemberConversations:
    """Each member's own conversation store. The member is named by the server, never by the app or the model."""

    def __init__(self, members_dir: Path, *, two_copies: bool = False) -> None:
        self.members_dir = members_dir
        self._two_copies = two_copies
        self._stores: dict[str, SqliteConversationStore] = {}
        # MAR-161: the number of each change to what the app is shown, in the same database.
        self.changes = ViewChanges(lambda member_id: folder_of(members_dir, member_id) / CONVERSATION)

    def of(self, member_id: str) -> SqliteConversationStore:
        """The member's store. Their folder is made, closed to everyone else, if it is not there yet."""
        store = self._stores.get(member_id)
        if store is None:
            folder = folder_of(self.members_dir, member_id)
            folder.mkdir(mode=0o700, exist_ok=True)
            store = self._stores[member_id] = SqliteConversationStore(database=folder / CONVERSATION)
        return store

    def for_the_model(self, member_id: str, answered_by: str | None = None) -> ConversationStore:
        """The member's store for what continues a conversation of theirs: a turn, a job's outcome, a side
        chat's note, a side chat's turn. What only reads, such as the app's history, the search and the export,
        uses `of`.

        `answered_by`: the model that answers the turn this is for, as the model library names it. With a model
        Marcel summarises for itself, the store keeps two copies (MODEL-1b), and a summary Anthropic made before
        is handed on as Marcel's own. With a Claude that Anthropic summarises for, it keeps a copy only where one
        is kept already: after a time at another provider. None, for what no model answers and for a scripted
        stand-in: as the server's own model."""
        own = self._marcel_summarises_for(answered_by)
        return TwoCopies(self.of(member_id), always=own, as_marcels_own=own)

    def to_add_a_line(self, member_id: str) -> ConversationStore:
        """The member's store for a line no model wrote, where the model that reads the conversation is known only
        later, as with work that waited in a project. It gives the conversation as it is kept, from the model's
        copy where there is one, and keeps that copy up; it starts none and turns no summary into another.
        `as_read_by` then makes of it what the model is handed."""
        return TwoCopies(self.of(member_id), always=False)

    def as_read_by(self, messages: list[ModelMessage], answered_by: str | None) -> list[ModelMessage]:
        """These messages as the model that answers is handed them: a summary Anthropic made as Marcel's own, for
        a model Marcel summarises for. `answered_by` as in `for_the_model`."""
        return as_marcels_own(messages) if self._marcel_summarises_for(answered_by) else messages

    def _marcel_summarises_for(self, answered_by: str | None) -> bool:
        return self._two_copies if answered_by is None else writes_its_own(answered_by)

    def members(self) -> list[str]:
        """The members who have a conversation kept."""
        return sorted(database.parent.name for database in self.members_dir.glob(f'*/{CONVERSATION}'))


class TwoCopies(ConversationStore):
    """MODEL-1b: a member's whole conversation, and beside it the copy the model continues from.

    The model library writes Marcel's own summary into the conversation after the messages it kept,
    and a stored conversation read back is sent whole again: only before a provider's own summary
    are older messages left out. So the whole conversation is kept as before, for the app, the
    search and the export, and beside it the messages the run itself went on with
    (`AgentRunResult.all_messages()`: the summary, the messages it kept, then what came after). A
    turn is handed that copy. The store keeps each message once, whichever copy holds it.

    Everything but `load` and `save` is the member's own store.
    """

    def __init__(self, store: ConversationStore, *, always: bool = True, as_marcels_own: bool = False) -> None:
        """`always`: keep the copy for every conversation. Without it only where one is kept already, and every
        other conversation is read and saved by the member's own store, as if this were not there.
        `as_marcels_own`: hand a summary Anthropic made on as Marcel's own (`as_marcels_own`)."""
        self._store = store
        self._always = always
        self._as_marcels_own = as_marcels_own

    async def _has_a_copy(self, conversation_id: str) -> bool:
        return await self.read_record(conversation_id + MODELS_COPY) is not None

    async def load(
        self, conversation_id: str, *, limit: int | None = None, scope: str | None = None
    ) -> Conversation | None:
        """The whole conversation, its messages those of the model's copy, caught up with what was added
        past it. The whole conversation's when there is no copy, or a copy not of this conversation."""
        if not self._always and not await self._has_a_copy(conversation_id):
            return await self._store.load(conversation_id, limit=limit, scope=scope)
        whole = await super().load(conversation_id, limit=limit, scope=scope)
        if whole is None or limit is not None:
            # A window is of the whole conversation, as the member's own store gives it.
            return whole
        messages = await self._handed_to_a_turn(whole, scope)
        if messages is whole.messages:
            return whole
        return replace(whole, messages=messages, new_message_index=len(messages))

    async def _handed_to_a_turn(self, whole: Conversation, scope: str | None) -> list[ModelMessage]:
        """The messages a turn is handed of the whole conversation: those of the model's copy, caught up."""
        copy = await super().load(whole.conversation_id + MODELS_COPY, scope=_copy_scope(scope))
        caught_up = None if copy is None else _caught_up(copy.messages, whole.messages)
        messages = whole.messages if caught_up is None else caught_up
        return as_marcels_own(messages) if self._as_marcels_own else messages

    async def save(
        self, conversation: Conversation | AgentRunResult[Any], *, scope: str | None = None
    ) -> list[ConversationEntry]:
        """What was added after the model's copy, added to the whole conversation; then the copy replaced."""
        kept = conversation.conversation if isinstance(conversation, AgentRunResult) else conversation
        if not self._always and not await self._has_a_copy(kept.conversation_id):
            return await self._store.save(conversation, scope=scope)
        if isinstance(conversation, AgentRunResult):
            went_on_with, conversation = conversation.all_messages(), conversation.conversation
        else:
            went_on_with = conversation.messages
        # The saves below check the scope as well, so this one cannot change what is kept. Kept as a
        # second lock. MODEL-1b.
        whole = await super().load(conversation.conversation_id, scope=scope)  # pragma: no mutate
        if whole is None:
            # Nothing kept yet: all of it is new.
            entries = await super().save(conversation, scope=scope)
        else:
            # `whole` was loaded in this scope, so the save's own check of it cannot fail. MODEL-1b.
            entries = await self._add_to(whole, conversation, scope)  # pragma: no mutate
        await self._replace_the_copy(conversation.conversation_id, went_on_with, scope)
        return entries

    async def _add_to(
        self, whole: Conversation, conversation: Conversation, scope: str | None
    ) -> list[ConversationEntry]:
        """The messages after where `conversation` was loaded, added to the end of the whole conversation."""
        start = conversation.new_message_index
        if start is None:
            start = await self._where_the_new_ones_start(whole, conversation, scope)
        added = replace(
            conversation,
            messages=[*whole.messages, *_not_kept_yet(whole.messages, conversation.messages[start:])],
            # Without it the store compares every stored message instead, and adds the same ones. MODEL-1b.
            new_message_index=len(whole.messages),  # pragma: no mutate
        )
        # `whole` was loaded in this scope, so the save's own check of it cannot fail. MODEL-1b.
        entries = await super().save(added, scope=scope)  # pragma: no mutate
        # As the library's own save leaves it: saved up to here, so saving it again adds only what follows.
        conversation.revision = added.revision
        conversation.new_message_index = len(conversation.messages)
        return entries

    async def _where_the_new_ones_start(
        self, whole: Conversation, conversation: Conversation, scope: str | None
    ) -> int:
        """Where the messages that are not kept yet start, for a conversation that does not say so itself.

        The model library leaves it out once the run changed a message it was handed that was not kept yet. It
        does so itself in a turn in which a summary is written: it notes the size of what is left on the
        member's message. What a turn is handed of what is kept now has to stand at the start of the
        conversation, part for part: the library hands two kept requests in a row back as one, as after a job's
        note. Where it does not, the conversation was changed meanwhile or a turn was sent again, which the app
        never does: where it starts is then not known, and guessing could cut messages from the whole
        conversation."""
        handed = _parts_of(await self._handed_to_a_turn(whole, scope))
        start = held = 0
        while held < len(handed) and start < len(conversation.messages):
            held += len(conversation.messages[start].parts)
            start += 1
        if _parts_of(conversation.messages[:start]) != handed:
            raise ConversationConflict(conversation.conversation_id, message=_SENT_AGAIN)
        return start

    async def _replace_the_copy(self, conversation_id: str, messages: list[ModelMessage], scope: str | None) -> None:
        copy_id = conversation_id + MODELS_COPY
        try:
            # The save below refuses a copy kept in another scope either way. Kept as a second lock. MODEL-1b.
            copy = await super().load(copy_id, scope=_copy_scope(scope))  # pragma: no mutate
            replaced = Conversation(
                conversation_id=copy_id, messages=list(messages), revision=None if copy is None else copy.revision
            )
            await super().save(replaced, scope=_copy_scope(scope))
        except ConversationConflict:
            # The whole conversation is saved. The next turn finds the copy behind it and catches up.
            logger.warning('The copy of conversation %s for the model was not replaced', conversation_id)

    async def delete(self, conversation_id: str, *, scope: str | None = None) -> None:
        """The conversation, and its copy for the model if it has one, by the member's own store."""
        await self._store.delete(conversation_id, scope=scope)
        if await self.read_record(conversation_id + MODELS_COPY) is not None:
            await self._store.delete(conversation_id + MODELS_COPY, scope=_copy_scope(scope))

    async def read_record(self, conversation_id: str) -> ConversationRecord | None:
        return await self._store.read_record(conversation_id)

    async def read_records(self, *, scope: str | None = None, limit: int | None = None) -> Sequence[ConversationRecord]:
        return await self._store.read_records(scope=scope, limit=limit)

    async def write_record(
        self,
        record: ConversationRecord,
        *,
        new_entries: Sequence[ConversationEntry] = (),
        expected_revision: str | None,
    ) -> None:
        await self._store.write_record(record, new_entries=new_entries, expected_revision=expected_revision)

    async def write_details(
        self,
        conversation_id: str,
        details: ConversationDetails,
        *,
        expected_revision: str,
        expected: ConversationDetails | None = None,
    ) -> ConversationRecord:
        return await self._store.write_details(
            conversation_id, details, expected_revision=expected_revision, expected=expected
        )

    async def delete_record(self, conversation_id: str, *, expected_revision: str) -> None:
        await self._store.delete_record(conversation_id, expected_revision=expected_revision)

    async def read_entry(self, entry_id: str) -> ConversationEntry:
        return await self._store.read_entry(entry_id)

    async def read_history(self, head_id: str | None, *, limit: int | None = None) -> list[ConversationEntry]:
        return await self._store.read_history(head_id, limit=limit)


_SENT_AGAIN = 'A message the conversation already holds was sent again. Send it as a new message.'


def _parts_of(messages: Sequence[ModelMessage]) -> list[tuple[bool, object]]:
    """Every part of these messages in its order, each with whether a request holds it."""
    return [(isinstance(message, ModelRequest), part) for message in messages for part in message.parts]


def _not_kept_yet(kept: list[ModelMessage], added: Sequence[ModelMessage]) -> list[ModelMessage]:
    """`added`, as the whole conversation keeps it, when old tool results were left out of what is sent
    (MODEL-1f). Without the cleared copies of messages already kept, which the model library can hand back
    too: a copy holds a result for the same call at the same time as one already kept, since a server may
    use a call's id again. And without the note that results were left out: in the whole conversation,
    which may be sent whole again, none were."""
    answered = {_answer(part) for message in kept for part in message.parts if isinstance(part, ToolReturnPart)}
    new: list[ModelMessage] = []
    for message in added:
        results = {_answer(part) for part in message.parts if isinstance(part, ToolReturnPart)}
        if results & answered or any(_left_out_note(part) for part in message.parts):
            continue
        answered |= results
        new.append(message)
    return new


def _left_out_note(part: object) -> bool:
    """Whether `part` is the library's note that messages or results were left out, not a summary."""
    return isinstance(part, CompactionPart) and part.kind == 'truncation'


def _answer(result: ToolReturnPart) -> tuple[str, datetime]:
    """Which call a result answers, and when: what a copy of it keeps."""
    return result.tool_call_id, result.timestamp


def _caught_up(copy: list[ModelMessage], whole: list[ModelMessage]) -> list[ModelMessage] | None:
    """The copy, and after it what the whole conversation holds past the copy's last message, as when
    saving the copy failed after a turn. None when the whole conversation does not hold that message."""
    if not copy or copy[-1] not in whole:
        return None
    return [*copy, *whole[whole.index(copy[-1]) + 1 :]]


def as_marcels_own(messages: list[ModelMessage]) -> list[ModelMessage]:
    """What a model that Marcel summarises for is handed of a conversation that Anthropic summarised before: the
    member moved to another provider, or chose a Claude that Anthropic does not summarise for.

    Anthropic's summary is a block of its own in one of Claude's replies. Anthropic leaves out what stands before
    it; another provider is not sent the block at all, and is sent every message before it again. So its text is
    handed on the way Marcel's own summary is, which every provider is sent as words, with only what came after
    it. A block without text that can be read is left out, and every message stays: once they pass the share of
    the model's window, Marcel writes its own summary from them. The same list when there is no such block."""
    at = next((at for at in range(len(messages) - 1, -1, -1) if _anthropics_summaries(messages[at])), None)
    if at is None:
        return messages
    reply = messages[at]
    # Only a reply holds one.
    assert isinstance(reply, ModelResponse)  # pragma: no mutate
    words, kept = _taken_apart(reply)
    if words is None:
        return [*messages[:at], *kept, *messages[at + 1 :]]
    summary = ModelRequest(parts=[CompactionPart(content=words)], timestamp=reply.timestamp)
    return [summary, *kept, *messages[at + 1 :]]


def _taken_apart(reply: ModelResponse) -> tuple[str | None, list[ModelMessage]]:
    """The words of the last summary a provider wrote into this reply, None when it has none that can be read, and
    the reply without its summaries: no message when nothing else was in it."""
    summaries = _anthropics_summaries(reply)
    rest = [part for part in reply.parts if part not in summaries]
    words = [part.content for part in summaries if part.content]
    return (words[-1] if words else None), ([replace(reply, parts=rest)] if rest else [])


def _anthropics_summaries(message: ModelMessage) -> list[CompactionPart]:
    """The summaries a provider wrote into this reply: only a provider's own stand in a reply and name it."""
    if not isinstance(message, ModelResponse):
        return []
    return [part for part in message.parts if isinstance(part, CompactionPart) and part.provider_name is not None]


def _copy_scope(scope: str | None) -> str | None:
    return None if scope is None else scope + MODELS_COPY
