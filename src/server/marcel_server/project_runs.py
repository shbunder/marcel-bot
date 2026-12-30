"""The work of a project that waited for a device, done once that device is on (docs/contract.md, "Projects").

When a device's link opens, and at every look after, each thing that waits for a device that is on is done once:
a run of the project's sidekick on its own, with the project's conversation to read and nobody watching. Its answer
is added to the end of that conversation as a note, like a job's, and the member's devices are told, in fixed
words only, but not a device that is showing that conversation.

When the device goes off during the work, it waits again, since when it first did. When the work fails another
way, one line in the conversation says so and it waits no longer. What has waited for longer than seven days is
dropped, and the conversation says so.

Nothing is done while the sidekick is answering the member in that project, or while the member owes it an answer:
it is left for the next look, so a note never comes between a question and its answer. Each member's work is done
one after the other, apart from other members'.

A project deleted meanwhile gets nothing written back and no notification.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelSource
from pydantic_ai.usage import UsageLimits

from marcel_server.agent import MarcelAgent
from marcel_server.conversations import MemberConversations
from marcel_server.family import FamilyFile, Member
from marcel_server.job_runs import JOB_DONE, JOB_FAILED, JobNotePart, ignore, on_the_phone
from marcel_server.projects import WAITS_AT_MOST, Project, Projects, Waiting, shown
from marcel_server.push import Push
from marcel_server.sidekick import deps_for
from marcel_server.turns import Turns

_log = logging.getLogger(__name__)

_PROMPT = (
    'The Mac that lends a folder to this project is on again. Do now what waited for it: {what}\n\n'
    'You run on your own, and nobody is watching: you cannot ask the person anything. What you answer is added '
    'to this conversation, and their devices are told. Answer in a few lines, as a message to them.'
)
_FAILED = 'This waited for the Mac, and could not be done now that it is on: {what}'
_TOO_OLD = f'This waited for the Mac for longer than {WAITS_AT_MOST.days} days, so it waits no longer: {{what}}'


async def number_of(conversations: MemberConversations, member_id: str, project_id: str) -> int:
    """The newest number of a project's conversation: how many entries it holds. 0 before anything was said."""
    # The member's own database holds no one else's conversation. The scope is a second lock.
    entries = await conversations.of(member_id).load_entries(project_id, scope=member_id)  # pragma: no mutate
    return len(entries or [])


class Shown:
    """Up to which number each device was given each project's conversation: a device that asked for it after an
    answer was added is showing it, and is not told of that answer."""

    def __init__(self) -> None:
        self._given: dict[tuple[str, str], dict[str, int]] = {}

    def note(self, member_id: str, project_id: str, device: str, number: int) -> None:
        self._given.setdefault((member_id, project_id), {})[device] = number

    def on(self, member_id: str, project_id: str, number: int) -> set[str]:
        """The devices that were given the conversation up to this number or further."""
        given = self._given.get((member_id, project_id), {})
        return {device for device, up_to in given.items() if up_to >= number}

    def forget(self, member_id: str, project_id: str) -> None:
        self._given.pop((member_id, project_id), None)


class ProjectStates:
    """What the change stream tells of: for each project of a member, everything an app shows of it."""

    def __init__(self, projects: Projects, conversations: MemberConversations, on: Callable[[str], bool]) -> None:
        self._projects = projects
        self._conversations = conversations
        self._on = on

    async def of(self, member_id: str) -> dict[str, str]:
        """By project id: the project as an app gets it, and where its conversation ends. It differs whenever
        an app has something new to ask for."""
        states: dict[str, str] = {}
        for project in self._projects.of(member_id):
            record = await self._conversations.of(member_id).read_record(project.id)
            head = None if record is None else record.head_id
            states[project.id] = json.dumps([shown(project, self._on), head])
        return states

    async def number(self, member_id: str, project_id: str) -> int:
        return await number_of(self._conversations, member_id, project_id)


@dataclass(kw_only=True)
class ProjectRuns:
    projects: Projects
    agent: MarcelAgent
    family: FamilyFile
    conversations: MemberConversations
    turns: Turns
    """The projects' turns, by project id."""
    push: Push
    on: Callable[[str], bool]
    """Whether a device's link is open."""
    max_seconds: float
    """The time limit of one run, as of a member's turn."""
    seen_within: float
    """How long a device has to ask for the conversation after an answer was added, before it is told."""
    shown: Shown = field(default_factory=Shown)

    _working: dict[str, asyncio.Task[None]] = field(default_factory=dict, init=False)
    _again: set[str] = field(default_factory=set, init=False)

    def device_on(self, member_id: str) -> None:
        """A device of this member opened its link: what waited for it is done now."""
        self._start(member_id)

    async def look(self) -> None:
        """Every member's waiting work, for the devices that are on, and what waited too long."""
        await asyncio.gather(*(self._start(member.id) for member in self.family.members()))

    def _start(self, member_id: str) -> asyncio.Task[None]:
        working = self._working.get(member_id)
        if working is None or working.done():
            working = self._working[member_id] = asyncio.create_task(self._all_of(member_id))
        else:
            # A device came on while this member's work is being done: it is looked at once more after.
            self._again.add(member_id)
        return working

    async def _all_of(self, member_id: str) -> None:
        await self._once(member_id)
        while member_id in self._again:
            self._again.discard(member_id)
            await self._once(member_id)

    async def _once(self, member_id: str) -> None:
        member = next((one for one in self.family.members() if one.id == member_id), None)
        if member is None:
            return
        try:
            for project, waiting in self.projects.old(member_id):
                await self._write(member, project, waiting, too_old=True)
            told = await self._what_is_on(member)
            if told:
                await self._tell(member, told)
        except Exception:
            _log.exception('The waiting work of a project could not be done')

    async def _what_is_on(self, member: Member) -> list[tuple[str, str]]:
        """Do what waits for a device that is on. Gives each project something was done in, with what the member's
        devices are to be told of it."""
        return [
            (project.id, done)
            for project in self.projects.of(member.id)
            for waiting in project.waiting
            if self.on(waiting.device) and (done := await self._write(member, project, waiting)) is not None
        ]

    async def _write(self, member: Member, project: Project, waiting: Waiting, *, too_old: bool = False) -> str | None:
        """Do what waited, or drop it as too old, and add the line of it to the project's conversation. Gives what
        the member's devices are to be told, None when nothing: not now, it waits again, or the project is gone."""
        if self.turns.running(project.id):
            return None
        # No wait between the check above and being kept busy, so no turn starts in between.
        with self.turns.kept_busy(project.id):
            store = self.conversations.for_the_model(member.id)
            # Stored under the member's scope only. The scope is a second lock.
            kept = await store.load(project.id, scope=member.id)  # pragma: no mutate
            if kept is not None and kept.deferred_tool_requests is not None:
                return None
            kept = kept or Conversation(conversation_id=project.id)
            # Taken before it is done: it is done once, whatever happens after.
            if self.projects.no_longer_waits(member.id, project.id, waiting.id) is None:
                return None
            if too_old:
                line, told = _TOO_OLD.format(what=waiting.what), None
            else:
                line, told = await self._do(member, project, waiting, kept.messages)
            if line is None or self.projects.find(member.id, project.id) is None:
                return None
            note = JobNotePart(content=line, source=ModelSource('job'), instruction=waiting.what)
            kept.messages.append(ModelRequest(parts=[note], timestamp=datetime.now(UTC)))
            await store.save(kept, scope=member.id)
            if self.projects.find(member.id, project.id) is None:
                # Deleted while this was written: nothing of it stays.
                await store.delete(project.id, scope=member.id)
                return None
        return told

    async def _do(
        self, member: Member, project: Project, waiting: Waiting, so_far: list[ModelMessage]
    ) -> tuple[str | None, str | None]:
        """What the sidekick answered and what the devices are told. No answer: it waits again."""
        deps = deps_for(member, project, unattended=True)
        try:
            async with asyncio.timeout(self.max_seconds):
                result = await self.agent.run(
                    _PROMPT.format(what=waiting.what),
                    deps=deps,
                    # The conversation to read. The run itself is not kept: only its answer is, as a note.
                    message_history=list(so_far),
                    output_type=str,
                    usage_limits=UsageLimits(request_limit=None),
                    event_stream_handler=ignore,
                )
        except Exception:
            _log.exception('What waited in a project could not be done')
            result = None
        if deps.met.off:
            # The device went off during the work: it waits again, since when it first did.
            self.projects.wait(member.id, project.id, waiting.device, waiting.what, since=waiting.since)
            return None, None
        if result is None:
            return _FAILED.format(what=waiting.what), JOB_FAILED
        return result.output, JOB_DONE

    async def _tell(self, member: Member, told: list[tuple[str, str]]) -> None:
        """One notification for everything done now, to the devices that are not showing all of it."""
        numbers = {project: await number_of(self.conversations, member.id, project) for project, _ in told}
        await asyncio.sleep(self.seen_within)
        still = [project for project in numbers if self.projects.find(member.id, project) is not None]
        if not still:
            return
        showing = [self.shown.on(member.id, project, numbers[project]) for project in still]
        failed = any(done == JOB_FAILED for _, done in told)
        await self.push.answered(
            member, body=on_the_phone(JOB_FAILED if failed else JOB_DONE), not_to=set.intersection(*showing)
        )
