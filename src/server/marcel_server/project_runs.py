"""The work of a project that waited for a device, done once that device is on (docs/contract.md, "Projects").

When a device's link opens, and at every look after, each thing that waits for a device that is on is done once:
a run of the project's sidekick on its own, with the project's conversation to read and nobody watching. Its answer
is added to the end of that conversation as a note, like a job's, and the member's devices are told, in fixed
words only, but not a device that is showing that conversation.

When the device goes off during the work, it waits again, since when it first did. When the work fails another
way, one line in the conversation says so and it waits no longer. What has waited for longer than seven days is
dropped, and the conversation says so. It is tried three times at most. While the member is at their daily limit
it keeps waiting, and is not tried again for an hour.

A Mac that was signed out, however that happened, never comes back under the same id: its folders are taken out of
the member's projects, and what waited for it is dropped with a line.

Nothing is done while the sidekick is answering the member in that project, or while the member owes it an answer:
it is left for the next look, so a note never comes between a question and its answer. Each member's work is done
one after the other, apart from other members'.

A project deleted meanwhile gets nothing written back and no notification.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelSource
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness.spend_limits import SpendLimitExceeded

from marcel_server.agent import MarcelAgent, spent_its_own_limit
from marcel_server.conversations import MemberConversations
from marcel_server.family import FamilyFile, Member
from marcel_server.job_runs import JOB_DONE, JOB_FAILED, JobNotePart, ignore, job_note_in, on_the_phone
from marcel_server.projects import MOST_TRIES, WAITS_AT_MOST, Project, Projects, Waiting, macs_of, shown
from marcel_server.push import Push
from marcel_server.sidekick import deps_for
from marcel_server.summaries import named
from marcel_server.turns import Turns
from marcel_server.which_model import AsGiven, WhichModel

_log = logging.getLogger(__name__)

_PROMPT = (
    'The Mac that lends a folder to this project is on again. Do now what waited for it: {what}\n\n'
    'You run on your own, and nobody is watching: you cannot ask the person anything. What you answer is added '
    'to this conversation, and their devices are told. Answer in a few lines, as a message to them.'
)
_FAILED = 'This waited for the Mac, and could not be done now that it is on: {what}'
_SIGNED_OUT = 'This waited for a Mac that is signed out since, so it waits no longer: {what}'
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
        projects = self._projects.of(member_id)
        if not projects:
            return {}
        # Where every conversation of the member ends, read at once: this is asked every second for each open
        # stream. The member's own database holds no one else's. The scope is a second lock.
        records = await self._conversations.of(member_id).list_conversations(scope=member_id)  # pragma: no mutate
        heads = {record.conversation_id: record.head_id for record in records}
        return {project.id: json.dumps([shown(project, self._on), heads.get(project.id)]) for project in projects}

    async def number(self, member_id: str, project_id: str) -> int:
        return await number_of(self._conversations, member_id, project_id)


AT_THE_LIMIT_FOR = timedelta(hours=1)
"""How long a member's waiting work is left alone after it met their daily limit."""


@dataclass
class _Page:
    """The end of a project's conversation while the server writes to it: what it holds, and the lines to add."""

    so_far: list[ModelMessage]
    lines: list[JobNotePart] = field(default_factory=list[JobNotePart])
    done: list[str] = field(default_factory=list[str])
    """What waits no longer, by id: taken out once the lines are kept, so a restart in between loses neither."""

    def add(self, line: str, what: str) -> None:
        self.lines.append(JobNotePart(content=line, source=ModelSource('job'), instruction=what))

    def ends(self, waiting: Waiting, line: str) -> None:
        """This line ends what waited. The line names it, so that it is not written a second time."""
        self.lines.append(
            JobNotePart(content=line, source=ModelSource('job'), instruction=waiting.what, run=waiting.id)
        )
        self.done.append(waiting.id)

    def tells_of(self, waiting: Waiting) -> bool:
        """Whether the line that ends this was kept before: the server stopped before it was taken out."""
        return any(note.run == waiting.id for message in self.so_far if (note := job_note_in(message)) is not None)


@dataclass(kw_only=True)
class ProjectRuns:
    projects: Projects
    agent: MarcelAgent
    family: FamilyFile
    conversations: MemberConversations
    turns: Turns
    """The projects' turns, by project id."""
    push: Push
    ready: Callable[[str], bool]
    """Whether a device can be asked now: its link is open and its tools were read."""
    max_seconds: float
    """The time limit of one run, as of a member's turn."""
    seen_within: float
    """How long a device has to ask for the conversation after an answer was added, before it is told."""
    shown: Shown = field(default_factory=Shown)
    models: WhichModel = field(default_factory=AsGiven)
    """Says which model a project's waiting work runs on: the one its talk uses."""

    _working: dict[str, asyncio.Task[None]] = field(default_factory=dict[str, asyncio.Task[None]], init=False)
    _again: set[str] = field(default_factory=set[str], init=False)
    _at_the_limit: dict[str, datetime] = field(default_factory=dict[str, datetime], init=False)
    """By member: until when their work is left alone, after it met their daily limit."""

    def device_on(self, member_id: str) -> None:
        """A device of this member can be asked now: what waited for it is done."""
        self._start(member_id)

    def look_soon(self) -> None:
        """Something changed that a look would find, such as a device that was signed out: look now, without
        waiting for it."""
        for member in self.family.members():
            self._start(member.id)

    async def look(self) -> None:
        """Every member's waiting work, for the devices that can be asked, what waited too long, and the Macs that
        were signed out."""
        await asyncio.gather(*(self._start(member.id) for member in self.family.members()))

    def _start(self, member_id: str) -> asyncio.Task[None]:
        working = self._working.get(member_id)
        if working is None or working.done():
            working = self._working[member_id] = asyncio.create_task(self._all_of(member_id))
        else:
            # Something came up while this member's work is being done: it is looked at once more after.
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
            await self._signed_out(member)
            for project, waiting in self.projects.old(member_id):
                await self._write(member, project, waiting, too_old=True)
            told = await self._what_can_be_done(member)
            if told:
                await self._tell(member, told)
        except Exception:
            _log.exception('The waiting work of a project could not be done')

    async def _signed_out(self, member: Member) -> None:
        """Take the Macs that are no longer the member's out of their projects, with a line for what waited."""
        macs = macs_of(member)
        for project in self.projects.of(member.id):
            named = {folder.device for folder in project.folders} | {one.device for one in project.waiting}
            if named <= set(macs):
                continue
            async with self._writing(member.id, project.id) as page:
                if page is not None:
                    for dropped in self.projects.without_devices(member.id, project.id, macs):
                        page.add(_SIGNED_OUT.format(what=dropped.what), dropped.what)

    async def _what_can_be_done(self, member: Member) -> list[tuple[str, str]]:
        """Do what waits for a device that can be asked. Gives each project something was done in, with what the
        member's devices are to be told of it."""
        return [
            (project.id, done)
            for project in self.projects.of(member.id)
            for waiting in project.waiting
            if self.ready(waiting.device)
            and not self._left_alone(member.id)
            and (done := await self._write(member, project, waiting)) is not None
        ]

    def _left_alone(self, member_id: str) -> bool:
        until = self._at_the_limit.get(member_id)
        return until is not None and self.family.now() < until

    @asynccontextmanager
    async def _writing(self, member_id: str, project_id: str) -> AsyncGenerator[_Page | None]:
        """The end of the project's conversation, to add lines to. None: not now, the sidekick is answering or
        the member owes it an answer. Meanwhile no turn starts there. The lines are kept at the end, unless the
        project is gone by then."""
        if self.turns.running(project_id):
            yield None
            return
        # No wait between the check above and being kept busy, so no turn starts in between.
        with self.turns.kept_busy(project_id):
            # Which model does the work is known only when it is done: `_do` hands it what it reads.
            store = self.conversations.to_add_a_line(member_id)
            # Stored under the member's scope only. The scope is a second lock.
            kept = await store.load(project_id, scope=member_id)  # pragma: no mutate
            if kept is not None and kept.deferred_tool_requests is not None:
                yield None
                return
            kept = kept or Conversation(conversation_id=project_id)
            page = _Page(list(kept.messages))
            yield page
            if page.lines and self.projects.find(member_id, project_id) is not None:
                kept.messages += [ModelRequest(parts=[note], timestamp=datetime.now(UTC)) for note in page.lines]
                await store.save(kept, scope=member_id)
                if self.projects.find(member_id, project_id) is None:
                    # Deleted while this was written: nothing of it stays.
                    await store.delete(project_id, scope=member_id)
            # Only now, with its line kept: a server that stops before this does it again, or finds the line.
            for waiting_id in page.done:
                self.projects.no_longer_waits(member_id, project_id, waiting_id)

    async def _write(self, member: Member, project: Project, waiting: Waiting, *, too_old: bool = False) -> str | None:
        """Do what waited, or drop it as too old, and add the line of it to the project's conversation. Gives what
        the member's devices are to be told, None when nothing: not now, it waits again, or it was only dropped."""
        async with self._writing(member.id, project.id) as page:
            if page is None:
                return None
            if page.tells_of(waiting):
                page.done.append(waiting.id)
            elif too_old:
                page.ends(waiting, _TOO_OLD.format(what=waiting.what))
            elif waiting.tries >= MOST_TRIES:
                # Each try ended the server, or was ended with it.
                page.ends(waiting, _FAILED.format(what=waiting.what))
                return JOB_FAILED
            else:
                return await self._try(member, project, waiting, page)
        return None

    async def _try(self, member: Member, project: Project, waiting: Waiting, page: _Page) -> str | None:
        """Do what waits. It keeps waiting meanwhile, with this try counted before: a server that stops while it is
        done does it again, and not for ever."""
        trying = self.projects.tried(member.id, project.id, waiting.id)
        if trying is None:
            return None
        line, told = await self._do(member, project, trying, page.so_far)
        if line is None or self.projects.still_waits(member.id, project.id, waiting.id) is None:
            # It waits on, or the member took it away meanwhile: then nothing is said of it.
            return None
        page.ends(trying, line)
        return told

    async def _do(
        self, member: Member, project: Project, waiting: Waiting, so_far: list[ModelMessage]
    ) -> tuple[str | None, str | None]:
        """What the sidekick answered and what the devices are told. No answer: it waits again."""
        deps = deps_for(member, project, unattended=True)
        try:
            # Inside, with the run: when the family's accounts cannot be read, the work could not be done, and
            # the member reads that.
            answers = self.models.answers(member.id, 'project', project.sidekick.model)
            # The same devices met, so what follows the run still sees which one went off.
            deps = replace(deps, free=answers.free)
            async with asyncio.timeout(self.max_seconds):
                result = await self.agent.run(
                    _PROMPT.format(what=waiting.what),
                    model=answers.model,
                    capabilities=answers.then,
                    deps=deps,
                    # The conversation to read. The run itself is not kept: only its answer is, as a note.
                    # To a model Marcel summarises for, a summary Anthropic made is handed as Marcel's own: another
                    # provider is not sent Anthropic's, and would be sent every message before it again.
                    message_history=self.conversations.as_read_by(so_far, named(answers.model)),
                    output_type=str,
                    usage_limits=UsageLimits(request_limit=None),
                    event_stream_handler=ignore,
                )
        except Exception as error:
            if isinstance(error, SpendLimitExceeded) and not spent_its_own_limit(error):
                # The member's daily limit: nothing was asked of the model, so that was no try. It keeps waiting,
                # and their work is left alone for a while. The most one piece of work may spend ends it with what
                # it has.
                self._at_the_limit[member.id] = self.family.now() + AT_THE_LIMIT_FOR
                self.projects.waits_as(member.id, project.id, replace(waiting, tries=waiting.tries - 1))
                return None, None
            _log.exception('What waited in a project could not be done')
            result = None
        if deps.met.off and waiting.tries < MOST_TRIES:
            # A device went off during the work: it waits on, for that device, since when it first did.
            self.projects.waits_as(member.id, project.id, replace(waiting, device=deps.met.off[0]))
            return None, None
        if result is None or deps.met.off:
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
