"""What the app talks to."""

import asyncio
import json
import logging
import os
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Annotated, Any, NotRequired, TypedDict
from urllib.parse import parse_qs

from ag_ui.core import AssistantMessage, RunAgentInput, TextInputContent, ToolMessage, UserMessage
from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StrictInt, StringConstraints
from pydantic_ai import CancellationToken, UsageLimits
from pydantic_ai.conversation_store import ConversationEntry, ConversationRecord, ConversationStore
from pydantic_ai.exceptions import RunCancelled
from pydantic_ai.messages import ToolCallPart
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocket

from marcel_server import attachments, avatar_drawings, history, pairing_page
from marcel_server.agent import MarcelAgent, MemberDeps
from marcel_server.ai_file import UnreadableError
from marcel_server.at_the_limit import WorkClock
from marcel_server.avatar_drawings import AvatarDrawings, Drawing
from marcel_server.backup_watch import BackupWatch, watching
from marcel_server.connections import (
    NO_SUCH_CONNECTION,
    NO_SUCH_ENTRY,
    KitService,
    Relayed,
    a_connection_id,
    a_list_and_entry,
    asked_card,
    says_not_known,
)
from marcel_server.conversations import MemberConversations
from marcel_server.conversations import page_of as conversations_page
from marcel_server.cut_off import LOOK_EVERY as CUT_OFFS_EVERY
from marcel_server.cut_off import SHOWN_WITHIN, CutOffTurns
from marcel_server.cut_off import Said as Typed
from marcel_server.devices import INTERVAL, LASTS, Approved, Seen, SignInRequests, TooManyWaitError, WrongCodes
from marcel_server.errors import PlainAdapter, TookTooLongError, questions_answered, questions_said_yes
from marcel_server.family import FamilyFile, Kind, Member, Phone, avatar_shown, device_named, hash_token
from marcel_server.family_settings import NAME as OF_THE_FAMILY
from marcel_server.family_settings import FamilySettings, may_change
from marcel_server.files import folder_of
from marcel_server.introduction import introduce, words
from marcel_server.job_runs import JobRuns, owes_an_answer, running_every
from marcel_server.jobs import Jobs, Outcome, UnreadableJobsError
from marcel_server.link import Device, Links
from marcel_server.live import Live
from marcel_server.own_settings import NAME as MINE
from marcel_server.own_settings import OwnSettings
from marcel_server.project_runs import ProjectRuns, ProjectStates
from marcel_server.project_settings import FILES as PROJECT_FILES
from marcel_server.project_settings import GoneError, ProjectSettings
from marcel_server.projects import Project, ProjectRefusedError, macs_of
from marcel_server.projects import shown as project_shown
from marcel_server.proofs import Proofs
from marcel_server.push import ANSWERED, GO_ON, Push, PushAddress, PushAddresses
from marcel_server.questions import Card, asked_in
from marcel_server.sent_before import CannotKeepError, SentBefore
from marcel_server.settings_text import MistakesError, SavedInBetweenError
from marcel_server.side_chats import LONGEST_NOTE, SideChats, WaitingForAnAnswerError
from marcel_server.sidekick import Met, Sidekicks, deps_for
from marcel_server.stopped import keep_what_was_written
from marcel_server.summaries import named
from marcel_server.task_watch import LOOK_EVERY, TaskWatch
from marcel_server.turns import SEEN_WITHIN, Turns, Unheard, cannot_be_stopped
from marcel_server.view_changes import Change
from marcel_server.which_model import WhichModel
from marcel_server.words import Language, Said, language_of

LARGEST_BODY = 40 * 1024 * 1024
"""The most bytes one request may bring (MAR-203): the words, and the photos and files a message may carry (MAR-242),
which come written as text, a third larger than they are. Together about 37 MB. Each has its own limit as well:
`attachments.LARGEST_WORDS` for the words (MAR-343), `attachments.LARGEST_FILE` for each file."""

_LARGEST_FORM = 4096
"""The most bytes a device that is not signed in yet may send: its pairing code, or a new device's form. Anyone on
the internet can send one."""

_bearer = HTTPBearer(auto_error=False)
_Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def _language(request: Request) -> Language:
    """The language the app or browser asked for (MAR-250): what the member reads is in it."""
    # Header names are the same in any case (RFC 9110), so a planted change of case changes nothing.
    return language_of(request.headers.get('accept-language'))  # pragma: no mutate


_InTheirLanguage = Annotated[Language, Depends(_language)]


_log = logging.getLogger(__name__)


async def _accounts_unreadable(request: Request, error: Exception) -> Response:
    """The file of the family's AI accounts cannot be read: nothing is answered until it can. One line for the
    owner, with the file and the place, and no traceback. Never another account in its stead: that would be another
    key and another bill."""
    _log.error('%s. No message is answered until it can be read.', error)
    return JSONResponse({'detail': _NO_ACCOUNTS.in_(_language(request))}, status_code=503)


_NO_ACCOUNTS = Said(
    "Marcel cannot answer now: the family's AI accounts cannot be read on the server.",
    'Marcel kan nu niet antwoorden: de AI-accounts van de familie kunnen op de server niet gelezen worden.',
)


async def _in_their_language(request: Request, error: Exception) -> Response:
    """A refusal whose sentence is given in both languages is sent in the one the request asked for. Otherwise as
    FastAPI's own answer to a refusal: the sentence as `detail`, with the refusal's headers (a 405 says `Allow`)."""
    assert isinstance(error, StarletteHTTPException)
    detail = error.detail.in_(_language(request)) if isinstance(error.detail, Said) else error.detail
    return JSONResponse({'detail': detail}, status_code=error.status_code, headers=error.headers)


class _DeviceNamed(BaseModel):
    """What a device says of itself when it signs in. Checked by `device_named`."""

    name: str = Field(max_length=200)
    kind: str = Field(max_length=20)


class _PairingRequest(BaseModel):
    # Anyone on the internet can send this. A real code is 43 characters.
    code: str = Field(max_length=200)
    device: _DeviceNamed


class _SignInAnswer(BaseModel):
    approve: bool


class _AssistantShown(TypedDict):
    name: str
    tone: str
    # The avatar's name, or the recipe of one of the member's own; None until the member has picked one.
    avatar: str | dict[str, Any] | None


class _AssistantChange(BaseModel):
    """What the member changes about their assistant. What is left out stays as it was."""

    name: str | None = None
    tone: str | None = None
    avatar: str | dict[str, Any] | None = None


class _Latest(TypedDict):
    # The number of the newest change to the conversation the app is shown, and the entry it put in (MAR-161).
    # Number 0 and no entry when there has been no change yet.
    number: int
    entry: str | None


class _ConversationSoFar(history.SoFar):
    # The member's own assistant as it is now, which the app shows wherever it speaks of it.
    assistant: _AssistantShown
    # The cards of Marcel's questions among these messages, each with what was answered (MAR-10).
    questions: list[Card]
    # Where the next older part begins (its `before`), or None when this is the very first message (MAR-107).
    older: str | None
    # The newest page says it (MAR-161); the older pages leave it out.
    latest: NotRequired[_Latest]


def _assistant(member: Member) -> _AssistantShown:
    assistant = member.assistant
    return {'name': assistant.name, 'tone': assistant.tone, 'avatar': avatar_shown(assistant.avatar)}


@dataclass(frozen=True)
class Answering:
    """What answers the member: the one agent, how long a turn may take, which model each member's work runs with,
    and what the server does on its own while it runs.

    `jobs`: the members' jobs (JOB-1), run every
    `run_jobs_every` seconds while the server runs; None: not on their own. `backups`: looks at the
    nightly backups from the start and every hour after, and tells the owner of one that stopped
    (OPS-8); None: nobody looks. `tasks_told`: the file that keeps what the owner was told of the connection
    services' background tasks (KIT-13b), looked at from the start and every `look_at_tasks_every` seconds
    after; None: not on its own.
    """

    agent: MarcelAgent
    max_seconds_per_turn: float
    models: WhichModel = field(kw_only=True)
    jobs: Jobs = field(kw_only=True)
    run_jobs_every: float | None = 60.0
    backups: BackupWatch | None = field(default=None, kw_only=True)
    tasks_told: Path = field(kw_only=True)
    look_at_tasks_every: float | None = field(default=LOOK_EVERY, kw_only=True)
    # How long after a reply's end the app has to say it showed it, before the phone is told (PUSH-3).
    seen_within: float = field(default=SEEN_WITHIN, kw_only=True)
    # The one line the pairing page shows on how to get the app (MARCEL_GET_THE_APP). Empty: no line.
    get_the_app: str = field(default='', kw_only=True)
    # How long after a restart the app has to load the line about a turn that was cut off, before the phone is
    # told, and how often what could not be told is tried again; None: not on its own (BE-7).
    cut_off_shown_within: float = field(default=SHOWN_WITHIN, kw_only=True)
    look_at_cut_offs_every: float | None = field(default=CUT_OFFS_EVERY, kw_only=True)
    # The address the server is reached at from outside (MARCEL_PUBLIC_URL): what a new device's code to scan
    # holds. Empty: the address the new device itself asked at.
    public_url: str = field(default='', kw_only=True)
    # The files that keep when each device last asked something (None: not kept past a restart), and what it
    # offered over its link.
    devices_seen: Path | None = field(default=None, kw_only=True)
    devices_offers: Path = field(kw_only=True)
    # The members' projects and their sidekick, and how often the work that waits for a device is looked at; None:
    # not on its own.
    sidekicks: Sidekicks = field(kw_only=True)
    # What makes an avatar of the member's own from their words.
    drawings: AvatarDrawings = field(kw_only=True)
    look_at_projects_every: float | None = field(default=60.0, kw_only=True)
    # What each member keeps for themselves: look, language, quiet hours, and their assistant's name, tone and model.
    own: OwnSettings = field(kw_only=True)
    # The family's file of settings, for the owner and parents. None: this server has none, and nobody is shown one.
    of_the_family: FamilySettings | None = field(default=None, kw_only=True)


def _version_of_the_familys_file(
    family: FamilyFile, of_the_family: FamilySettings | None
) -> Callable[[str], int | None]:
    """Says the version of the family's file of settings for a member who may read it now. None for anybody else,
    and while the accounts cannot be read: a request for the file says that."""

    def version(member_id: str) -> int | None:
        member = next((member for member in family.members() if member.id == member_id), None)
        if of_the_family is None or member is None or not may_change(member):
            return None
        try:
            return of_the_family.version()
        except UnreadableError:
            return None

    return version


def _say_what_went_wrong(app: FastAPI) -> None:
    """How a request is answered that could not be done."""
    app.add_exception_handler(StarletteHTTPException, _in_their_language)
    app.add_exception_handler(_OAuthError, _in_oauths_words)
    app.add_exception_handler(UnreadableError, _accounts_unreadable)


def create_app(
    *,
    answering: Answering,
    family: FamilyFile,
    proofs: Proofs,
    conversations: MemberConversations,
    push: Push,
    services: Sequence[KitService] = (),
) -> FastAPI:
    """`services`: the family's connection service built with the kit, if it has one. Its tools are read once
    when the server starts, before the first request is answered. The app's connection screens are relayed to it.

    `push`: tells a member's phone when a reply ends with no app following it (PUSH-1). Without Apple's
    key it keeps the phones' addresses and sends nothing."""
    main_turns = Turns(seen_within=answering.seen_within)
    runs = JobRuns(
        jobs=answering.jobs,
        agent=answering.agent,
        family=family,
        conversations=conversations,
        turns=main_turns,
        push=push,
        max_seconds=answering.max_seconds_per_turn,
        models=answering.models,
    )
    tasks = TaskWatch(
        services=services,
        told=answering.tasks_told,
        family=family,
        conversations=conversations,
        turns=main_turns,
        push=push,
    )

    cut_off = CutOffTurns(
        conversations=conversations,
        family=family,
        turns=main_turns,
        # One turn at a time per side chat, by side chat id.
        side_turns=Turns(),
        push=push,
        zone=answering.jobs.zone,
        shown_within=answering.cut_off_shown_within,
    )

    # The phones' open connections (MAR-164). Ended when the server stops, so the stop does not wait for them.
    links = Links(answering.devices_offers)
    project_runs = _project_runs(answering, family, conversations, cut_off, links)
    states = ProjectStates(project_runs.projects, conversations, links.on)
    live = Live(
        conversations,
        family,
        projects=states,
        settings={
            MINE: answering.own.version,
            OF_THE_FAMILY: _version_of_the_familys_file(family, answering.of_the_family),
        },
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        for service in services:
            await service.refresh()
        await cut_off.start()

        async def turns_kept() -> None:
            await asyncio.gather(main_turns.all_recorded(), cut_off.side_turns.all_recorded())

        with live.closed_at_the_stop_signal(after=turns_kept):
            async with (
                running_every(runs, answering.run_jobs_every),
                watching(answering.backups),
                watching(tasks, answering.look_at_tasks_every, at="the connection services' tasks"),
                watching(cut_off, answering.look_at_cut_offs_every, at='the turns that were cut off'),
                watching(project_runs, answering.look_at_projects_every, at='what waits in the projects'),
            ):
                yield
        live.close()

    # No generated API pages: this address is reachable from the internet through the tunnel.
    app = FastAPI(openapi_url=None, lifespan=lifespan, max_body_size=LARGEST_BODY)
    _say_what_went_wrong(app)
    app.add_middleware(_SignInBeforeBody, family=family)
    app.include_router(_without_a_token(family, proofs, answering.get_the_app))
    _know_the_devices(app, family, answering, cut_off.push.addresses, (links, project_runs.look_soon))
    _know_what_is_their_own(app, family, answering)
    app.include_router(_introduction(family, conversations, main_turns, services[0] if services else None))
    # Reachable from outside, so a test can wait for a turn the app no longer follows, run due jobs, or
    # look at the connection services' tasks.
    app.state.turns = main_turns
    app.state.jobs = runs
    app.state.tasks = tasks
    app.state.live = live
    app.state.cut_off = cut_off
    app.include_router(_conversation(answering, family, conversations, main_turns, cut_off, services))
    app.include_router(_stopping(family, main_turns))
    app.include_router(_changes_stream(family, live))
    side = _SideChatDoor(family, conversations, cut_off)
    app.include_router(_side_chats(conversations, side))
    app.include_router(_side_chat_turns(answering, conversations, side, main_turns))
    _know_the_projects(app, _ProjectDoor(answering, family, conversations, cut_off, links, project_runs))
    app.include_router(_connection_screens(family, services[0] if services else None))
    app.include_router(_inbox(family, conversations))
    return app


def _project_runs(
    answering: Answering, family: FamilyFile, conversations: MemberConversations, cut_off: CutOffTurns, links: Links
) -> ProjectRuns:
    """What does the work that waited for a device, started whenever a device can be asked."""
    sidekicks = answering.sidekicks
    sidekicks.reach.links = links
    runs = ProjectRuns(
        projects=sidekicks.projects,
        agent=sidekicks.agent,
        family=family,
        conversations=conversations,
        # A project's turns are kept beside the side chats', each by its own id.
        turns=cut_off.side_turns,
        push=cut_off.push,
        ready=links.ready,
        max_seconds=answering.max_seconds_per_turn,
        seen_within=answering.seen_within,
        models=answering.models,
    )
    links.when_on = lambda device: runs.device_on(device.member_id)
    sidekicks.reach.device_names = lambda member_id: {
        phone.device: phone.name for member in family.members() if member.id == member_id for phone in member.phones
    }
    # A project's turn that a restart cut off is told of in the project's conversation, also when it was its first.
    cut_off.is_project = lambda member_id, project_id: sidekicks.projects.find(member_id, project_id) is not None
    return runs


def _know_the_projects(app: FastAPI, door: '_ProjectDoor') -> None:
    # Reachable from outside, so a test can look at what waits itself.
    app.state.project_runs = door.runs
    for part in (_projects, _project_parts, _project_turns, _project_turn_again):
        app.include_router(part(door))


def _know_the_devices(
    app: FastAPI,
    family: FamilyFile,
    answering: Answering,
    addresses: PushAddresses,
    reached: tuple[Links, Callable[[], None]],
) -> None:
    """Signing a next device in, the list of a member's devices, and signing one out (docs/contract.md). `reached`:
    the devices' links, and what takes a device that is gone out of the members' projects."""
    links, look_at_projects = reached
    seen = Seen(answering.devices_seen, family.now)
    app.add_middleware(_NotesWhoAsked, seen=seen, family=family)
    requests = SignInRequests(family.now)
    app.include_router(_new_device(family, requests, answering))
    app.include_router(_signing_in(family, requests, WrongCodes(family.now)))
    # Reachable from outside: what asks a device something goes through it.
    app.state.links = links
    known = _Known(family, addresses, seen, links, look_at_projects)
    app.include_router(_devices(known))


_NO_SERVICE = Said(
    'This family has no connection service set up, so there is nothing to sign in to or switch off.',
    'Dit gezin heeft geen verbindingsdienst, dus er is niets om je bij aan te melden of uit te zetten.',
)


def _member_for(family: FamilyFile, credentials: HTTPAuthorizationCredentials | None) -> Member:
    member = family.authenticate(credentials.credentials) if credentials else None
    if member is None:
        raise HTTPException(status_code=401, detail='unknown or missing app token')
    return member


_NO_TOKEN_NEEDED = frozenset(
    {'/pair', '/health', '/.well-known/jwks.json', '/sign-in', '/device_authorization', '/token'}
)
"""The addresses of `_without_a_token` and `_new_device`."""


class _NotesWhoAsked:
    """Notes when each device last asked something, for the list of devices: a request with an app token that was
    answered, so the token was a known one. Not a redirect: that is given to anyone."""

    def __init__(self, app: ASGIApp, seen: Seen, family: FamilyFile) -> None:
        self._app = app
        self._seen = seen
        self._family = family

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http' or scope['path'] in _NO_TOKEN_NEEDED:
            await self._app(scope, receive, send)
            return

        async def noting(message: Message) -> None:
            if message['type'] == 'http.response.start' and message['status'] < 300:
                credentials = await _bearer(Request(scope))
                # Still known: a device that just signed itself out was answered too, and is to be forgotten.
                if credentials is not None and self._family.phone(credentials.credentials) is not None:
                    self._seen.now(hash_token(credentials.credentials))
            await send(message)

        await self._app(scope, receive, noting)


class _InTheLanguageTheyChose:
    """A member who chose a language in their settings is answered in it, whatever their device asks for
    (docs/contract.md, "Settings"): the request goes on as if the device had asked for that language."""

    def __init__(self, app: ASGIApp, family: FamilyFile, own: OwnSettings) -> None:
        self._app = app
        self._family = family
        self._own = own

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http':
            credentials = await _bearer(Request(scope))
            member = self._family.authenticate(credentials.credentials) if credentials else None
            chosen = self._own.language(member.id) if member else None
            if chosen is not None:
                others = [(name, value) for name, value in scope['headers'] if name != b'accept-language']
                scope = {**scope, 'headers': [*others, (b'accept-language', chosen.encode())]}
        await self._app(scope, receive, send)


class _SignInBeforeBody:
    """Refuses a request that brings a body and no known app token before any of the body is read (MAR-203).

    FastAPI reads a body before it calls the endpoint, which is where the token is otherwise checked.
    """

    def __init__(self, app: ASGIApp, family: FamilyFile) -> None:
        self._app = app
        self._family = family

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http' and scope['path'] not in _NO_TOKEN_NEEDED:
            request = Request(scope)
            if _brings_a_body(request):
                try:
                    _member_for(self._family, await _bearer(request))
                except HTTPException as refused:
                    answer = JSONResponse({'detail': refused.detail}, status_code=refused.status_code)
                    await answer(
                        scope,
                        # Equivalent without it: the refusal is sent without reading the body. MAR-312.
                        receive,  # pragma: no mutate
                        send,
                    )
                    return
        await self._app(scope, receive, send)


def _brings_a_body(request: Request) -> bool:
    # Equivalent in capitals: header names are looked up in any letter case. MAR-312.
    chunked = 'transfer-encoding' in request.headers  # pragma: no mutate
    length = request.headers.get(
        # Equivalent in capitals here too. MAR-312.
        'content-length',  # pragma: no mutate
        '0',
    )
    return chunked or length != '0'


@dataclass(frozen=True)
class _Relay:
    """Sends the app's connection screens on to the family's connection service, for the member asking."""

    family: FamilyFile
    service: KitService | None

    async def listed(self, request: Request, credentials: _Credentials) -> Response:
        member = _member_for(self.family, credentials)
        if self.service is None:
            return JSONResponse({'connections': []})
        said = await self.service.screens(
            '/connections', member=member.id, role=member.role, language=_language(request)
        )
        return _sent(said)

    async def change(
        self, connection: str, action: str, request: Request, credentials: _Credentials, *, names_fit: bool = True
    ) -> Response:
        """Send one change on. `names_fit`: whether the list and entry ids in `action` could be the kit's."""
        member = _member_for(self.family, credentials)
        language = _language(request)
        if self.service is None:
            return JSONResponse({'error': _NO_SERVICE.in_(language)}, status_code=404)
        if not a_connection_id(connection):
            return JSONResponse({'error': NO_SUCH_CONNECTION.in_(language)}, status_code=404)
        if not names_fit:
            return JSONResponse({'error': NO_SUCH_ENTRY.in_(language)}, status_code=404)
        body = await request.body()
        path = f'/connections/{connection}/{action}'
        return _sent(await self.service.screens(path, member=member.id, role=member.role, body=body, language=language))


def _sent(relayed: Relayed) -> Response:
    return Response(relayed.content, status_code=relayed.status, media_type='application/json')


def _connection_screens(family: FamilyFile, service: KitService | None) -> APIRouter:
    """The app's connection screens, relayed to the family's connection services for the member.

    Plain web requests, not tools: nothing of them reaches the model, the conversation or memory.
    """
    door = APIRouter()
    relay = _Relay(family, service)

    @door.get('/connections')
    async def connections(request: Request, credentials: _Credentials) -> Response:
        """The member's connections, with the state of each, as the services list them."""
        return await relay.listed(request, credentials)

    @door.post('/connections/{connection}/sign-in')
    async def sign_in(connection: str, request: Request, credentials: _Credentials) -> Response:
        return await relay.change(connection, 'sign-in', request, credentials)

    @door.post('/connections/{connection}/switch-off')
    async def switch_off(connection: str, request: Request, credentials: _Credentials) -> Response:
        return await relay.change(connection, 'switch-off', request, credentials)

    # A connection's lists (KIT-12): the member's own entries, such as calendar links.

    @door.post('/connections/{connection}/lists/{listed}/entries')
    async def add_entry(connection: str, listed: str, request: Request, credentials: _Credentials) -> Response:
        action, fits = f'lists/{listed}/entries', a_list_and_entry(listed)
        return await relay.change(connection, action, request, credentials, names_fit=fits)

    @door.post('/connections/{connection}/lists/{listed}/entries/{entry}/rename')
    async def rename_entry(
        connection: str, listed: str, entry: str, request: Request, credentials: _Credentials
    ) -> Response:
        action, fits = f'lists/{listed}/entries/{entry}/rename', a_list_and_entry(listed, entry)
        return await relay.change(connection, action, request, credentials, names_fit=fits)

    @door.post('/connections/{connection}/lists/{listed}/entries/{entry}/remove')
    async def remove_entry(
        connection: str, listed: str, entry: str, request: Request, credentials: _Credentials
    ) -> Response:
        action, fits = f'lists/{listed}/entries/{entry}/remove', a_list_and_entry(listed, entry)
        return await relay.change(connection, action, request, credentials, names_fit=fits)

    return door


def _stopped_or_took_too_long(
    store: ConversationStore, member_id: str, clock: WorkClock, *, project: str | None = None
) -> Callable[[RunCancelled], Coroutine[Any, Any, None]]:
    """What ends a turn of the member's conversation that was cut short: by the member (MAR-259), or by its time limit
    (MAR-226). Either keeps what was done and written so far."""

    async def cut_short(cancelled: RunCancelled) -> None:
        hung = await keep_what_was_written(store, member_id, cancelled, hung=clock.ran_out, project=project)
        if clock.ran_out:
            raise TookTooLongError(_took_too_long_and_kept(hung))

    return cut_short


_KEPT_AFTER_TOO_LONG = Said(
    'Marcel took too long to answer and was stopped. What it did and wrote so far is kept.',
    'Marcel deed er te lang over en is gestopt. Wat hij tot nu toe deed en schreef, is bewaard.',
)
_ONE_BROKEN_OFF = Said(
    ' This step did not finish, so it is not known whether they were done: {names}.',
    ' Deze stap is niet afgemaakt, dus het is niet bekend of hij gedaan is: {names}.',
)
_SOME_BROKEN_OFF = Said(
    ' These steps did not finish, so it is not known whether they were done: {names}.',
    ' Deze stappen zijn niet afgemaakt, dus het is niet bekend of ze gedaan zijn: {names}.',
)


def _took_too_long_and_kept(hung: Sequence[ToolCallPart]) -> Said:
    """What the member reads of a turn that ran out of time, with the steps that hung named as not finished."""
    if not hung:
        return _KEPT_AFTER_TOO_LONG
    names = list(dict.fromkeys(step.tool_name.replace('_', ' ') for step in hung))
    broken_off = (_ONE_BROKEN_OFF if len(names) == 1 else _SOME_BROKEN_OFF).format(names=', '.join(names))
    return Said(_KEPT_AFTER_TOO_LONG.en + broken_off.en, _KEPT_AFTER_TOO_LONG.nl + broken_off.nl)


def _side_chat_stopped_or_took_too_long(
    store: ConversationStore, member_id: str, side_chat_id: str, clock: WorkClock
) -> Callable[[RunCancelled], Coroutine[Any, Any, None]]:
    """What ends a side chat's turn that was cut short. Stopped by the member, what was written so far is kept in the
    side chat, as in the main conversation. Out of time, nothing of it is kept and the app is told so.

    Raising is how the model library is asked to end the reply with an error. Left alone, it
    ends a stopped turn exactly as it ends a finished one, and the app could not tell.
    """

    async def cut_short(cancelled: RunCancelled) -> None:
        if clock.ran_out:
            raise TookTooLongError(_SIDE_CHAT_TOOK_TOO_LONG)
        # Kept by the side chat's id, beside the member's own conversation, as a project's is.
        await keep_what_was_written(store, member_id, cancelled, project=side_chat_id)

    return cut_short


_SIDE_CHAT_TOOK_TOO_LONG = Said(
    'Marcel took too long to answer and was stopped. Its words were not kept, and what it did may have been done.',
    'Marcel deed er te lang over en is gestopt. Zijn woorden zijn niet bewaard, en wat hij deed kan gedaan zijn.',
)


def _without_a_token(family: FamilyFile, proofs: Proofs, get_the_app: str) -> APIRouter:
    """What answers a caller with no app token: the health check, pairing, and the public key."""
    door = APIRouter()

    @door.get('/.well-known/jwks.json')
    async def public_keys() -> dict[str, object]:
        """The key connection services check marcel-server's proofs with. Public by design."""
        return proofs.public_keys()

    @door.get('/health')
    async def health() -> dict[str, str]:
        """That it runs, and for an installed server which version of it: the installer waits for the one it put
        there (docs/contract.md)."""
        version = os.environ.get('MARCEL_VERSION')
        return {'status': 'ok', 'version': version} if version else {'status': 'ok'}

    @door.get('/pair')
    async def pairing_link_in_a_browser(language: _InTheirLanguage) -> HTMLResponse:
        """What a member sees who taps the pairing link instead of pasting it in the app, in the browser's language."""
        return HTMLResponse(pairing_page.page(get_the_app, language), headers=pairing_page.HEADERS)

    @door.post('/pair', max_body_size=_LARGEST_FORM)
    async def pair(request: _PairingRequest) -> dict[str, object]:
        """A new phone hands in its one-time code and gets the app token it will use from then on. Anyone on the
        internet can send this, so no more of it is read than a new device's form may be."""
        name, kind = _device_named(request.device.name, request.device.kind, status=422)
        paired = family.pair(request.code, name=name, kind=kind)
        if paired is None:
            raise HTTPException(status_code=404, detail='unknown, used or expired pairing code')
        member, app_token = paired
        return {'token': app_token, **_signed_in(member)}

    return door


def _device_named(name: object, kind: object, *, status: int) -> tuple[str, Kind]:
    try:
        return device_named(name, kind)
    except ValueError as wrong:
        raise HTTPException(status_code=status, detail=str(wrong)) from None


def _signed_in(member: Member) -> dict[str, object]:
    """What a device is told when it is let in: whose it is, their assistant, and what it is known by itself. It
    is the member's newest device."""
    return {
        'member': {'id': member.id, 'name': member.name, 'role': member.role},
        'assistant': _assistant(member),
        'device': _device(member.phones[-1]),
    }


def _device(phone: Phone) -> dict[str, object]:
    return {'id': phone.device, 'name': phone.name, 'kind': phone.kind}


_DEVICE_GRANT = 'urn:ietf:params:oauth:grant-type:device_code'
_CLIENT = 'marcel-app'


async def _form(request: Request) -> dict[str, str]:
    """A form as a new device sends it, its fields by name. One larger than any real one is refused, unread when it
    says its size; one that names another app than Marcel's is refused in OAuth's words."""
    length = request.headers.get('content-length', '0')
    body = b''
    if not length.isdigit() or int(length) <= _LARGEST_FORM:
        async for piece in request.stream():
            body += piece
            if len(body) > _LARGEST_FORM:
                break
        else:
            fields = {name: values[0] for name, values in parse_qs(body.decode(errors='replace')).items()}
            if fields.get('client_id') != _CLIENT:
                raise _OAuthError('invalid_client')
            return fields
    raise HTTPException(status_code=413, detail='a form for signing in is at most 4096 bytes')


class _OAuthError(Exception):
    """A refusal to a new device, which reads OAuth's form: `{"error": "<code>"}` with 400 (RFC 6749, 5.2)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def _in_oauths_words(_: Request, error: Exception) -> Response:
    assert isinstance(error, _OAuthError)
    return JSONResponse({'error': error.code}, status_code=400, headers={'Cache-Control': 'no-store'})


def _new_device(family: FamilyFile, requests: SignInRequests, answering: Answering) -> APIRouter:
    """What a device that is not signed in yet asks, to be let in by one of the member's that is (docs/contract.md,
    "Signing in"): OAuth's device flow, RFC 8628."""
    door = APIRouter()

    @door.post('/device_authorization')
    async def ask_to_sign_in(request: Request) -> Response:
        """A new device asks for a code to show."""
        fields = await _form(request)
        try:
            name, kind = device_named(fields.get('device_name'), fields.get('device_kind'))
            device_code, user_code = requests.ask(name, kind)
        except ValueError:
            raise _OAuthError('invalid_request') from None
        except TooManyWaitError:
            raise _OAuthError('slow_down') from None
        address = (answering.public_url or str(request.base_url)).removesuffix('/') + '/sign-in'
        return JSONResponse(
            {
                'device_code': device_code,
                'user_code': user_code,
                'verification_uri': address,
                'verification_uri_complete': f'{address}?user_code={user_code}',
                'expires_in': int(LASTS.total_seconds()),
                'interval': INTERVAL,
            },
            headers={'Cache-Control': 'no-store'},
        )

    @door.get('/sign-in')
    async def code_scanned_outside_the_app(language: _InTheirLanguage) -> HTMLResponse:
        """What a member sees who scans a new device's code with the camera: it is to be scanned inside the app."""
        return HTMLResponse(pairing_page.sign_in_page(answering.get_the_app, language), headers=pairing_page.HEADERS)

    @door.post('/token')
    async def collect_the_token(request: Request) -> Response:
        """The new device asks whether a member let it in yet. The yes brings its app token, once."""
        fields = await _form(request)
        if fields.get('grant_type') != _DEVICE_GRANT:
            raise _OAuthError('unsupported_grant_type')
        answer = requests.collect(fields.get('device_code', ''))
        signed_in = (
            family.sign_in(answer.member_id, name=answer.name, kind=answer.kind, let_in_by=answer.let_in_by)
            if isinstance(answer, Approved)
            else None
        )
        if signed_in is None:
            # The device the yes was given on was signed out before the new one came back: it was let in by nobody.
            raise _OAuthError(answer if isinstance(answer, str) else 'access_denied')
        member, app_token = signed_in
        return JSONResponse(
            {'access_token': app_token, 'token_type': 'Bearer', **_signed_in(member)},
            headers={'Cache-Control': 'no-store'},
        )

    return door


_TOO_MANY_WRONG_CODES = Said(
    'Too many wrong codes from this device. Try again in ten minutes.',
    'Te veel verkeerde codes vanaf dit apparaat. Probeer het over tien minuten opnieuw.',
)
_NO_SUCH_CODE = Said(
    'No device is waiting with that code. Look at the code on the new device again; it works for ten minutes.',
    'Er wacht geen apparaat met die code. Kijk nog eens naar de code op het nieuwe apparaat; ze werkt tien minuten.',
)


def _signing_in(family: FamilyFile, requests: SignInRequests, wrong: WrongCodes) -> APIRouter:
    """What a signed-in device asks to let a new device of the same member in: steps 3 and 4 of signing in."""
    door = APIRouter()

    def asking(credentials: HTTPAuthorizationCredentials | None) -> tuple[Member, str]:
        member = _member_for(family, credentials)
        device = _phone(credentials)
        if wrong.closed_to(device):
            raise HTTPException(status_code=429, detail=_TOO_MANY_WRONG_CODES)
        return member, device

    def no_such_code(device: str) -> HTTPException:
        wrong.one_more(device)
        return HTTPException(status_code=404, detail=_NO_SUCH_CODE)

    @door.get('/sign-in-requests/{user_code}')
    async def who_asks(user_code: str, credentials: _Credentials) -> dict[str, object]:
        """The device that shows this code, for the member to recognise before they say yes."""
        _, device = asking(credentials)
        waiting = requests.waiting(user_code)
        if waiting is None:
            raise no_such_code(device)
        return {
            'device': {'name': waiting.name, 'kind': waiting.kind},
            'asked_at': waiting.asked_at.isoformat(),
        }

    @door.post('/sign-in-requests/{user_code}', status_code=204)
    async def answer(user_code: str, said: _SignInAnswer, credentials: _Credentials) -> Response:
        """The member says yes or no. After a yes the new device is theirs, as soon as it asks again."""
        member, device = asking(credentials)
        if not requests.answer(user_code, member.id, device, approve=said.approve):
            raise no_such_code(device)
        return Response(status_code=204)

    return door


_NO_SUCH_DEVICE = Said('You have no such device.', 'Zo een apparaat heb je niet.')


@dataclass(frozen=True)
class _Known:
    """What the server knows of the members' devices: who they are, where Apple reaches them, when they last asked
    something, and their links."""

    family: FamilyFile
    addresses: PushAddresses
    seen: Seen
    links: Links
    # Takes a device that is gone out of the members' projects.
    look_at_projects: Callable[[], None]

    def signed_out(self, phone: Phone) -> None:
        """Nothing is told to it or asked of it any more, its link closes at once, and no project names it."""
        self.addresses.forget_phone(phone.token_sha256)
        self.seen.forget(phone.token_sha256)
        self.links.forget(phone.device)
        self.look_at_projects()


def _devices(known: _Known) -> APIRouter:
    """A member's own devices: the list, signing one of them out, and the link each keeps open (docs/contract.md,
    "Devices" and "The link")."""
    door = APIRouter()
    family, seen, links = known.family, known.seen, known.links

    @door.get('/devices')
    async def listed(credentials: _Credentials) -> dict[str, list[dict[str, object]]]:
        member = _member_for(family, credentials)
        asks = _phone(credentials)
        # The device that asks is seen now, in its own list too.
        seen.now(asks)
        for phone in member.phones:
            if links.on(phone.device):
                seen.now(phone.token_sha256)
        return {
            'devices': [
                {
                    **_device(phone),
                    'on': links.on(phone.device),
                    'seen_at': _seen_at(seen, phone),
                    'this_one': phone.token_sha256 == asks,
                    'offers': links.offers(phone.device),
                }
                for phone in member.phones
            ]
        }

    @door.delete('/devices/{device}', status_code=204)
    async def sign_out(device: str, credentials: _Credentials) -> Response:
        """Its app token stops, its link closes, and it is told nothing any more. The member's other devices stay."""
        member = _member_for(family, credentials)
        gone = family.sign_out(member.id, device)
        if gone is None:
            raise HTTPException(status_code=404, detail=_NO_SUCH_DEVICE)
        known.signed_out(gone)
        return Response(status_code=204)

    @door.websocket('/devices/link')
    async def link(websocket: WebSocket) -> None:
        """The link a signed-in device keeps open. A token the server does not know gets no WebSocket: 401."""
        scheme, _, token = websocket.headers.get('authorization', '').partition(' ')
        found = family.phone(token) if scheme.lower() == 'bearer' else None
        if found is None:
            refusal = JSONResponse({'detail': 'unknown or missing app token'}, status_code=401)
            await websocket.send_denial_response(refusal)
            return
        member, phone = found
        device = Device(phone.device, phone.kind, member.id, lambda: family.phone(token) is not None)
        try:
            await links.serve(websocket, device)
        finally:
            if device.signed_in():
                seen.now(phone.token_sha256)

    return door


def _seen_at(seen: Seen, phone: Phone) -> str | None:
    """When the device last asked something; before it asked anything, when it signed in."""
    at = seen.at(phone.token_sha256) or phone.paired
    return None if at is None else at.replace(microsecond=0).isoformat()


def _own_assistant(family: FamilyFile) -> APIRouter:
    """What the member makes their own: their assistant's name, tone and avatar."""
    door = APIRouter()

    @door.patch('/assistant')
    async def change_assistant(change: _AssistantChange, credentials: _Credentials) -> _AssistantShown:
        """Change the member's own assistant. Answers with it as it is now."""
        member = _member_for(family, credentials)
        try:
            changed = family.change_assistant(member.id, name=change.name, tone=change.tone, avatar=change.avatar)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        return _assistant(changed)

    return door


class _DrawingAsked(BaseModel):
    """What an app sends for a new drawing. Checked by `avatar_drawings`, in sentences of its own."""

    request: Any = None
    words: Any = None
    changed_from: Any = Field(default=None, alias='from')


class _DrawnAgain(BaseModel):
    tries: Any = Field(default=None, alias='try')
    faults: Any = None
    picture: Any = None


async def _drawn(making: Callable[[], Awaitable[tuple[Drawing, bool]]]) -> JSONResponse:
    """The drawing: 201 when it was made for this request, 200 when it was there already. What stood in the way
    is answered as the contract says, a sentence for the member in their language."""
    try:
        drawing, made_now = await making()
    except HTTPException:
        raise
    except Exception as error:
        status, said = avatar_drawings.why_not(error)
        raise HTTPException(status_code=status, detail=said) from None
    return JSONResponse(drawing.shown(), status_code=201 if made_now else 200)


def _avatar_drawings(family: FamilyFile, drawings: AvatarDrawings) -> APIRouter:
    """An avatar of the member's own, drawn by the AI from their words (docs/contract.md, "Avatars")."""
    door = APIRouter()

    def found(member: Member, drawing_id: str) -> Drawing:
        drawing = drawings.kept.find(member.id, drawing_id)
        if drawing is None:
            raise HTTPException(status_code=404, detail='no such drawing')
        return drawing

    @door.post('/avatar-drawings', status_code=201)
    async def draw(asked: _DrawingAsked, credentials: _Credentials, language: _InTheirLanguage) -> JSONResponse:
        member = _member_for(family, credentials)

        async def making() -> tuple[Drawing, bool]:
            request = avatar_drawings.request_from(asked.request)
            words = avatar_drawings.words_from(asked.words)
            changed_from = avatar_drawings.recipe_from(asked.changed_from)
            return await drawings.new(member, request, words, changed_from, language)

        return await _drawn(making)

    @door.post('/avatar-drawings/{drawing_id}/again', status_code=201)
    async def draw_again(
        drawing_id: str, found_wrong: _DrawnAgain, credentials: _Credentials, language: _InTheirLanguage
    ) -> JSONResponse:
        member = _member_for(family, credentials)

        async def making() -> tuple[Drawing, bool]:
            tries = avatar_drawings.try_from(found_wrong.tries)
            faults = avatar_drawings.faults_from(found_wrong.faults)
            picture = avatar_drawings.picture_from(found_wrong.picture)
            return await drawings.again(member, found(member, drawing_id), tries, faults, picture, language)

        return await _drawn(making)

    @door.get('/avatar-drawings/{drawing_id}')
    async def drawing_as_it_stands(drawing_id: str, credentials: _Credentials) -> dict[str, object]:
        return found(_member_for(family, credentials), drawing_id).shown()

    return door


def _know_what_is_their_own(app: FastAPI, family: FamilyFile, answering: Answering) -> None:
    """What a member makes their own: their assistant, an avatar drawn for them, and their settings."""
    app.include_router(_own_assistant(family))
    app.include_router(_avatar_drawings(family, answering.drawings))
    app.add_middleware(_InTheLanguageTheyChose, family=family, own=answering.own)
    of_projects = ProjectSettings(answering.sidekicks.projects, answering.models.takes)
    # Reachable from outside, so a test can save from two threads at one moment.
    app.state.project_settings = of_projects
    app.include_router(_settings(_SettingsDoor(family, answering.own, of_projects, answering.of_the_family)))


class _Changes(BaseModel):
    """Some settings of a file changed. `null` puts one back to normal."""

    version: StrictInt
    changes: dict[str, Any] = Field(max_length=100)


class _Typed(BaseModel):
    """A whole file of settings as the member typed it."""

    version: StrictInt
    text: str


@dataclass(frozen=True)
class _Opened:
    """One file of settings of one member: how it is shown, changed and typed."""

    shown: Callable[[Language], dict[str, object]]
    change: Callable[[int, dict[str, Any]], None]
    typed: Callable[[int, str], None]


_NO_FILE = Said('There is no file of settings with that name.', 'Er is geen bestand met instellingen met die naam.')


@dataclass(frozen=True)
class _SettingsDoor:
    """What the settings requests share: who asks, and the files a member has."""

    family: FamilyFile
    own: OwnSettings
    of_projects: ProjectSettings
    of_the_family: FamilySettings | None = None

    def files(self, member: Member) -> list[str]:
        """The files this member may change, in the order an app shows them."""
        family = [OF_THE_FAMILY] if self.of_the_family is not None and may_change(member) else []
        return [MINE, *family, *self.of_projects.files(member.id)]

    def opened(self, file: str, credentials: HTTPAuthorizationCredentials | None) -> _Opened:
        member = _member_for(self.family, credentials)
        who = member.id
        own, of_projects, of_the_family = self.own, self.of_projects, self.of_the_family
        if file == MINE:
            return _Opened(partial(own.shown, who), partial(own.change, who), partial(own.typed, who))
        if file == OF_THE_FAMILY and of_the_family is not None and may_change(member):
            # Who may is looked at with every request: somebody who was a parent a moment ago is one no longer.
            return _Opened(of_the_family.shown, of_the_family.change, of_the_family.typed)
        if file in of_projects.files(who):
            project = file.removeprefix(PROJECT_FILES)
            return _Opened(
                partial(of_projects.shown, who, project),
                partial(of_projects.change, who, project),
                partial(of_projects.typed, who, project),
            )
        # The same answer for another member's project as for no file at all: nothing is given away.
        raise HTTPException(status_code=404, detail=_NO_FILE)


def _settings_answered(language: Language, answer: Callable[[], dict[str, object]]) -> Response:
    try:
        return JSONResponse(answer())
    except SavedInBetweenError:
        raise HTTPException(status_code=409, detail=_SAVED_IN_BETWEEN) from None
    except GoneError:
        # Deleted since the file was found.
        raise HTTPException(status_code=404, detail=_NO_FILE) from None
    except MistakesError as wrong:
        mistakes = [mistake.shown(language) for mistake in wrong.mistakes]
        return JSONResponse({'mistakes': mistakes}, status_code=422)


def _settings(settings: _SettingsDoor) -> APIRouter:
    """The settings a member may change, as a list and as a file they can type in (docs/contract.md, "Settings")."""
    door = APIRouter()
    opened, answered = settings.opened, _settings_answered

    @door.get('/settings')
    async def files(credentials: _Credentials) -> dict[str, list[str]]:
        member = _member_for(settings.family, credentials)
        return {'files': settings.files(member)}

    @door.get('/settings/{file:path}')
    async def read(file: str, credentials: _Credentials, language: _InTheirLanguage) -> Response:
        file_ = opened(file, credentials)
        return answered(language, lambda: file_.shown(language))

    @door.patch('/settings/{file:path}')
    async def change(file: str, sent: _Changes, credentials: _Credentials, language: _InTheirLanguage) -> Response:
        file_ = opened(file, credentials)
        return answered(language, lambda: (file_.change(sent.version, sent.changes), file_.shown(language))[1])

    @door.put('/settings/{file:path}')
    async def typed(file: str, sent: _Typed, credentials: _Credentials, language: _InTheirLanguage) -> Response:
        file_ = opened(file, credentials)
        return answered(language, lambda: (file_.typed(sent.version, sent.text), file_.shown(language))[1])

    return door


_SAVED_IN_BETWEEN = Said(
    'Somebody saved these settings in between. Read them again.',
    'Iemand heeft deze instellingen intussen opgeslagen. Lees ze opnieuw.',
)


def _introduction(
    family: FamilyFile, conversations: MemberConversations, turns: Turns, service: KitService | None
) -> APIRouter:
    """The first win (MAR-6): the member's assistant introduces itself when they finish "Create your Marcel"."""
    door = APIRouter()

    @door.post('/assistant/introduction', status_code=201)
    async def introduce_yourself(credentials: _Credentials, language: _InTheirLanguage) -> Response:
        """Start the member's conversation with their assistant's introduction, in fixed words, with no model call.
        Answers 201 with the message as `/conversation` shows it from now on, or 204 when the conversation has begun
        already: then nothing is written, so it is written only once."""
        member = _member_for(family, credentials)
        connected, can_connect = await _connections_of(service, member)
        if turns.running(member.id):
            return Response(status_code=204)
        # No wait between the check above and being kept busy, so no turn starts in between.
        with turns.kept_busy(member.id):
            entry = await introduce(
                conversations, member.id, words(member.assistant.name, connected, language, can_connect=can_connect)
            )
        if entry is None:
            return Response(status_code=204)
        [shown] = history.for_the_app([entry])['messages']
        return JSONResponse(shown, status_code=201)

    return door


async def _connections_of(service: KitService | None, member: Member) -> tuple[str | None, bool]:
    """What the introduction can offer this member, as the connection service lists their connections: the name of
    the first that is on, and whether there is one at all to put on. Neither when there is no service, it does not
    answer, or its answer cannot be read: then nothing is promised."""
    if service is None:
        return None, False
    named = _named_connections(await service.screens('/connections', member=member.id, role=member.role))
    return next((name for name, state in named if state == 'on'), None), bool(named)


def _named_connections(relayed: Relayed) -> list[tuple[str, object]]:
    """The connections in the connection service's answer that have a name, each with its state. None of them from
    a refusal or from an answer that cannot be read."""
    try:
        listed = json.loads(relayed.content)['connections'] if relayed.status == 200 else []
    except (ValueError, TypeError, KeyError):
        return []
    return [
        (name, connection.get('state'))
        for connection in (listed if isinstance(listed, list) else [])
        if isinstance(connection, dict) and isinstance(name := connection.get('name'), str) and name
    ]


def _deps(
    member: Member, sent_before: SentBefore, conversation_id: str, clock: WorkClock, language: Language
) -> MemberDeps:
    """What a turn of this conversation knows of the member, where it looks whether a yes to a question began, and
    the language the member reads (MAR-250)."""
    return replace(
        MemberDeps.of(member, language=language),
        yes_began=lambda question: sent_before.begun(member.id, conversation_id, {question}),
        clock=clock,
    )


_HAD_BEFORE = Said(
    'Marcel already has this message. Load the conversation to see it, or send it as a new message.',
    'Marcel heeft dit bericht al. Laad het gesprek om het te zien, of stuur het als een nieuw bericht.',
)
_ANSWER_HAD_BEFORE = Said(
    'Marcel already acted on a yes to this, and what it was for may have been done. This answer was not carried out.',
    'Marcel heeft al gedaan wat je hier ja op zei, en dat kan gebeurd zijn. Dit antwoord is niet uitgevoerd.',
)
# For an answer that comes again where no yes ever began, as after a no: it says nothing of a yes.
_ANSWERED_BEFORE = Said(
    'Marcel already has an answer to this, and this one was not carried out. '
    'Load the conversation to see what was answered.',
    'Marcel heeft hier al een antwoord op, en dit antwoord is niet uitgevoerd. '
    'Laad het gesprek om te zien wat er geantwoord is.',
)
_NOT_WAITED_FOR = Said(
    'Marcel no longer waits for this answer. Load the conversation to see what was answered.',
    'Marcel wacht niet meer op dit antwoord. Laad het gesprek om te zien wat er geantwoord is.',
)
_CANNOT_KEEP = Said(
    'Marcel cannot keep track of messages right now, so this one was not answered. Try again later.',
    'Marcel kan nu geen berichten bijhouden, dus dit bericht kreeg geen antwoord. Probeer het later opnieuw.',
)


@dataclass(frozen=True)
class _Conversation:
    """Where a turn is asked for: the member's one conversation or one of their side chats."""

    id: str
    member_id: str
    turns: Turns
    sent_before: SentBefore
    # What a new message is refused with while the one before it is being answered.
    still_answering: Said
    # Keeps that a turn runs, so the member is told if a restart cuts it off (BE-7).
    cut_off: CutOffTurns

    @property
    def side_chat(self) -> str | None:
        return None if self.id == self.member_id else self.id

    async def answer(
        self,
        request: Request,
        response: StreamingResponse,
        *,
        when_unheard: Unheard | None = None,
        stop: Callable[[], None] = cannot_be_stopped,
        phone: str | None = None,
    ) -> Response:
        """Start the turn that `response` would stream, and listen to it. One that was had before is not started
        again (MAR-110): of the latest turn the reply there already is is given, any other is refused. `stop` ends
        it early (MAR-259). `phone`: the token hash of the phone that asks, which has seen the turn before it."""
        # The adapter has read the request and found it a valid run, so this reads it again as one.
        run = RunAgentInput.model_validate(await request.json())
        new = _new_messages(run)
        new_ids = [message.id for message in new]
        # A yes to a question carries no message: the question's own id stands for it (MAR-200). A yes that was had
        # before is not carried out again, whatever run id the app sends it with. A no carries out nothing, so it is
        # not kept; but a no to a question whose yes already began comes too late, and is refused as a second yes is.
        asked = questions_said_yes(run)
        answers = questions_answered(run)
        ids = {run.run_id, *new_ids, *asked}
        # What says which turn this is. A client may send along an earlier message whose turn failed.
        own = {run.run_id, *new_ids[:1], *asked}
        # Any of them, not only the newest: the library goes back to the first one the conversation holds.
        answered = await self.sent_before.answered(self.member_id, self.id, ids)
        waited_for = await self._waited_for(run)
        # Nothing waits from here to the start below, so two messages cannot both pass these checks.
        latest = self.turns.latest(self.id)
        if latest is not None and not latest.ids.isdisjoint(own):
            return StreamingResponse(latest.follow(), media_type=latest.media_type)
        try:
            if answered or self.sent_before.begun(self.member_id, self.id, {*own, *answers}):
                raise HTTPException(status_code=409, detail=self._had_before(answers))
            if self.turns.running(self.id):
                raise HTTPException(status_code=409, detail=self.still_answering)
            if not waited_for:
                raise HTTPException(status_code=409, detail=_NOT_WAITED_FOR)
            self._begin(run.run_id, ids, new, yes=bool(asked), language=_language(request))
        except CannotKeepError:
            # Not answered rather than perhaps carried out twice.
            raise HTTPException(status_code=503, detail=_CANNOT_KEEP) from None
        reply = self.cut_off.until_ended(self.member_id, run.run_id, response.body_iterator, side_chat=self.side_chat)
        # The turn runs on the server and this connection only listens to it. If the connection
        # drops, the turn still finishes and is saved, and the app can ask for it again.
        turn = self.turns.start(
            self.id,
            reply,
            media_type=response.media_type,
            run_id=run.run_id,
            when_unheard=when_unheard,
            phone=phone,
        )
        turn.ids |= {*new_ids, *asked}
        turn.stopping = stop
        response.body_iterator = turn.follow()
        return response

    def _had_before(self, answers: Sequence[str]) -> Said:
        """What to say of a message or an answer the server had before. `answers`: the questions it answers."""
        if not answers:
            return _HAD_BEFORE
        # A yes is kept by its question when its turn begins, a no is not. The log keeps the last thousand, so an
        # old yes may be out of it: the sentence for the rest does not say that nothing was done.
        yes_began = self.sent_before.begun(self.member_id, self.id, set(answers))
        return _ANSWER_HAD_BEFORE if yes_began else _ANSWERED_BEFORE

    async def _waited_for(self, run: RunAgentInput) -> bool:
        """False for an answer to a question that is no longer open: a phone's answer when another phone of the
        member answered it first (MAR-162), and a yes or a no to a question that got its answer before. The model
        library drops such an answer, and the turn then fails."""
        answers = _phones_answers(run) or set(questions_answered(run))
        while answers:
            before = self.turns.latest(self.id), self.turns.running(self.id)
            waiting = await self.sent_before.waiting_for(self.member_id, self.id)
            waiting |= await self.sent_before.asked(self.member_id, self.id)
            # A turn that began or ended meanwhile may have answered the question: look again.
            if before == (self.turns.latest(self.id), self.turns.running(self.id)):
                return not answers.isdisjoint(waiting)
        return True

    def _begin(self, run_id: str, ids: set[str], new: Sequence[UserMessage], *, yes: bool, language: Language) -> None:
        """Keep that this turn begins. Raises CannotKeepError, and then nothing of it is kept. `yes`: it carries out
        a yes to a question."""
        # The fingerprints last: once they are kept, the same message is refused.
        # What was typed is kept only for a side chat: the conversation's line stands alone.
        said = [] if self.side_chat is None else _typed(new)
        self.cut_off.begin(self.member_id, run_id, side_chat=self.side_chat, said=said, yes=yes, language=language)
        try:
            self.sent_before.begin(self.member_id, self.id, ids)
        except CannotKeepError:
            self.cut_off.ended(self.member_id, run_id, side_chat=self.side_chat)
            raise


async def _take_in(request: Request, conversations: MemberConversations, member: Member, language: Language) -> None:
    """Checks the photos and files the member's message carries, and keeps them in their inbox/ (MAR-242). Raises the
    refusal, said plainly, of one Marcel does not take: then nothing is kept and no turn begins."""
    try:
        taken = attachments.taken_from(await request.body())
    except attachments.RefusedError as refused:
        raise HTTPException(status_code=refused.status, detail=refused.said.in_(language)) from None
    await asyncio.to_thread(attachments.keep, folder_of(conversations.members_dir, member.id), taken)


_NO_SUCH_FILE = Said('There is no such photo or file.', 'Die foto of dat bestand bestaat niet.')


def _inbox(family: FamilyFile, conversations: MemberConversations) -> APIRouter:
    """The photos and files the member sent with their messages, for the app to show them again (MAR-242)."""
    door = APIRouter()

    @door.get(attachments.ADDRESS + '{name}')
    async def sent_file(name: str, credentials: _Credentials) -> Response:
        """One photo or file of the member's own inbox, by the address `GET /conversation` gives it. Another member's
        is not there: the same answer as for none at all."""
        member = _member_for(family, credentials)
        found = attachments.kept(folder_of(conversations.members_dir, member.id), name)
        if found is None:
            raise HTTPException(status_code=404, detail=_NO_SUCH_FILE)
        path, media_type = found
        # Named by its checksum, so it never changes; kept by the phone, and by nobody between.
        return FileResponse(
            path, media_type=media_type, headers={'Cache-Control': 'private, max-age=31536000, immutable'}
        )

    return door


def _new_messages(run: RunAgentInput) -> list[UserMessage]:
    """The member's messages a turn answers, the newest first: those after Marcel's last words. An answer without
    words does not count: the model library passes over it too."""
    new: list[UserMessage] = []
    for message in reversed(run.messages):
        if isinstance(message, AssistantMessage) and (message.content or message.tool_calls):
            break
        if isinstance(message, UserMessage):
            new.append(message)
    return new


def _phones_answers(run: RunAgentInput) -> set[str]:
    """The calls a turn answers for the phone, when that is all it brings: no message and no yes or no."""
    if run.resume or _new_messages(run):
        return set()
    return {message.tool_call_id for message in run.messages if isinstance(message, ToolMessage)}


def _typed(newest_first: Sequence[UserMessage]) -> list[Typed]:
    """The words of these messages, oldest first. One without words is left out."""
    said = [Typed(id=message.id, text=_words_of(message)) for message in reversed(newest_first)]
    return [one for one in said if one.text.strip()]


class _Seen(BaseModel):
    # The id the app gave the turn when it sent the message.
    run_id: str = Field(alias='runId')


class _PushAddressGiven(BaseModel):
    # Apple's device token, as hex. Today's are 64 characters; Apple says they may grow.
    address: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{32,400}$')]
    # True for an app built from Xcode, which Apple reaches at its test address.
    sandbox: bool


@dataclass(frozen=True)
class _Questions:
    """Marcel's questions in a member's conversation, as the app draws them (MAR-10)."""

    services: Sequence[KitService]
    sent_before: SentBefore

    def on_an_older_page(self, member: Member, entries: Sequence[ConversationEntry]) -> list[Card]:
        """The cards of the questions on a page that is not the newest. Nothing there is still open, or being carried
        out: the member said something after it."""
        return [{**card, 'answer': card.get('answer') or 'no'} for card in self.among(member, entries)]

    def among(self, member: Member, entries: Sequence[ConversationEntry], *, running: bool = False) -> list[Card]:
        """The cards of the questions among these stored messages. `running`: a turn runs now."""

        def said_yes(question: str) -> bool:
            try:
                return self.sent_before.begun(member.id, member.id, {question})
            except CannotKeepError:
                # Shown as open; a yes is refused there all the same.
                return False

        return asked_in(
            [entry.message for entry in entries],
            card_of=lambda call, after_outside: asked_card(self.services, call, after_outside),
            said_yes=said_yes,
            not_known=says_not_known,
            running=running,
        )


@dataclass(frozen=True)
class _Pages:
    """Where the pages of a member's conversation come from, and the questions on them."""

    conversations: MemberConversations
    questions: _Questions


async def _so_far(
    answering: Answering,
    cut_off: CutOffTurns,
    pages: _Pages,
    member: Member,
    *,
    limit: int,
    before: str | None,
) -> _ConversationSoFar:
    """The part of the conversation the app asks for: the newest, or with `before` the part just before it (MAR-107).
    The newest ends with the lines about turns that were cut off, and counts as shown to the member (BE-7)."""
    if before is not None:
        return await _earlier_so_far(pages.conversations, pages.questions, member, limit=limit, before=before)
    # Before the conversation, as with a job's note: a line that moves into it meanwhile is then never in neither.
    waiting = cut_off.waiting(member.id)
    so_far = await _newest_so_far(answering, pages, cut_off.turns, member, limit=limit)
    cut_off.shown(member.id, waiting_too=True)
    return {**so_far, **history.with_waiting_cut_offs(so_far, waiting)}


async def _newest_so_far(
    answering: Answering,
    pages: _Pages,
    turns: Turns,
    member: Member,
    *,
    limit: int,
) -> _ConversationSoFar:
    """The newest part of the conversation, with what is waiting for it and whether Marcel is still answering."""
    conversations = pages.conversations
    # Before the conversation: a job's note that moves into it meanwhile is then in one of the two or in
    # both, never in neither (JOB-2b).
    waiting = _waiting(answering.jobs, member)
    # The newest change is read before the page: what is saved meanwhile is then on the page or after the number,
    # never in neither (MAR-161).
    latest = await asyncio.to_thread(conversations.changes.latest, member.id)
    # Also before it: of a turn that ends meanwhile the app then hears "still answering", never "not there, and not
    # answering", after which it would send the message again (MAR-98).
    running = turns.running(member.id)
    entries, older = await conversations_page(
        conversations.of(member.id), member.id, scope=member.id, limit=limit, before=None
    )
    so_far = history.for_the_app(entries, running=running)
    so_far = history.with_waiting_jobs(so_far, waiting, entries)
    asked = pages.questions.among(member, entries, running=running)
    # Read again on every load, so the app shows a change made by the owner or on another phone.
    return {
        **so_far,
        'older': older,
        'assistant': _assistant(member),
        'questions': asked,
        'latest': _latest_shown(latest),
    }


async def _earlier_so_far(
    conversations: MemberConversations, questions: _Questions, member: Member, *, limit: int, before: str
) -> _ConversationSoFar:
    """The page of messages just before `before`, as `GET /conversation` gives the newest one (MAR-107)."""
    page, older = await conversations_page(
        conversations.of(member.id), member.id, scope=member.id, limit=limit, before=before
    )
    asked = questions.on_an_older_page(member, page)
    return {**history.for_the_app(page), 'older': older, 'assistant': _assistant(member), 'questions': asked}


def _latest_shown(change: Change | None) -> _Latest:
    return {'number': 0, 'entry': None} if change is None else {'number': change.number, 'entry': change.entry}


class _ChangesSince(TypedDict):
    # Whether the app's copy is the server's (MAR-161). When not, `changes` is empty and the app fills its copy again.
    fits: bool
    latest: _Latest
    changes: list[dict[str, object]]


async def _changes_since(
    conversations: MemberConversations, member: Member, *, after: int, after_entry: str | None
) -> _ChangesSince:
    """What came after the number `after` (MAR-161). `fits` is false when the phone's copy is not the server's: it
    then drops the copy and fills it again from the newest page."""
    since = await asyncio.to_thread(conversations.changes.since, member.id, after, after_entry)
    latest = _latest_shown(since.latest)
    if since.changes is None:
        return {'fits': False, 'latest': latest, 'changes': []}
    store = conversations.of(member.id)
    # The conversation is read once, not an entry at a time: a store call per change is slow for a long one. No scope
    # is needed here: a change whose entry is not in this read is read on its own, by id.
    current = {entry.id: entry for entry in await store.load_entries(member.id) or []}
    shown = [await _change_shown(store, change, current) for change in since.changes]
    return {'fits': True, 'latest': latest, 'changes': shown}


async def _change_shown(store: Any, change: Change, current: dict[str, Any]) -> dict[str, object]:
    """One change as the app is given it: an entry that came in with its messages, one that left with the ids of
    the messages it showed. An entry the store no longer holds has no messages to name."""
    entry = current.get(change.entry)
    if entry is None:
        try:
            entry = await store.read_entry(change.entry)
        except KeyError:
            entry = None
    shown = history.for_the_app([] if entry is None else [entry])
    base: dict[str, object] = {'number': change.number, 'op': change.op, 'entry': change.entry}
    if change.op == 'add':
        return {**base, 'messages': shown['messages'], 'times': shown['times']}
    return {**base, 'messages': [message['id'] for message in shown['messages']]}


def _waiting(jobs: Jobs, member: Member) -> list[Outcome]:
    """What the member's jobs did that waits to be added to the conversation. A job file that cannot be read
    leaves the conversation as it is: the job loop logs it."""
    try:
        return jobs.outcomes(member.id)
    except UnreadableJobsError:
        return []


async def _announce(
    push: Push, conversations: MemberConversations, member: Member, shown_on: frozenset[str] = frozenset()
) -> None:
    """A reply that ended while not every phone watched: told on each phone but those it was `shown_on` (MAR-306).
    One that waits for the phone or the member's yes says to open the app (PUSH-2): until then nothing goes on."""
    waits = await owes_an_answer(conversations, member.id)
    await push.answered(member, body=GO_ON if waits else ANSWERED, not_to=shown_on)


def _phone(credentials: HTTPAuthorizationCredentials | None) -> str:
    """Which phone asks: the hash of its app token, as the family file and the push addresses know it (MAR-306).
    Only after `_member_for` let the request in."""
    assert credentials is not None
    return hash_token(credentials.credentials)


def _conversation(
    answering: Answering,
    family: FamilyFile,
    conversations: MemberConversations,
    turns: Turns,
    cut_off: CutOffTurns,
    services: Sequence[KitService],
) -> APIRouter:
    door = APIRouter()
    sent_before = SentBefore(conversations)
    pages = _Pages(conversations, _Questions(services, sent_before))

    def member_for(credentials: HTTPAuthorizationCredentials | None) -> Member:
        return _member_for(family, credentials)

    @door.post('/agent')
    async def run_agent(request: Request, credentials: _Credentials) -> Response:
        """One turn of the member's conversation, streamed back as AG-UI events."""
        member = member_for(credentials)
        language = _language(request)
        await _take_in(request, conversations, member, language)
        # What the member's stop fires (MAR-259), and the turn's time limit. A turn belongs to the server and
        # outlives the connection, so nothing else ends one that is stuck. And while it runs, the member cannot
        # send another message. Not the library's own time limit: that would hold a helper's task to it (MAR-278).
        stopping = CancellationToken()
        clock = WorkClock(answering.max_seconds_per_turn, stopping.cancel)
        # Which model answers is asked now: a change of the accounts holds from the next message.
        answers = answering.models.answers(member.id, 'conversation')
        # Kept the way the provider of that model is sent a long conversation (summaries.py).
        store = conversations.for_the_model(member.id, named(answers.model))
        response = await PlainAdapter.where(answering.jobs.zone, language).dispatch_request(
            request,
            agent=answering.agent,
            deps=replace(_deps(member, sent_before, member.id, clock, language), free=answers.free),
            model=answers.model,
            capabilities=answers.then,
            # The history lives here, not in the app. One conversation per member, named by the
            # server, so an app can neither read nor fork someone else's.
            conversation_store=store,
            conversation_scope=member.id,
            conversation_id=member.id,
            # The library's default cap counts requests over the whole conversation, which would
            # end an endless conversation after 50. Spending is capped by the agent's budgets instead.
            usage_limits=UsageLimits(request_limit=None),
            cancellation_token=stopping,
            on_cancel=_stopped_or_took_too_long(store, member.id, clock),
        )
        if not isinstance(response, StreamingResponse):
            # The request was refused before a turn began; the answer says why.
            return response
        here = _Conversation(member.id, member.id, turns, sent_before, _STILL_ANSWERING, cut_off)
        # A reply that ends after the app hung up is announced on the phone, and on each other phone of the member
        # that did not show it (PUSH-1, MAR-306).
        return await here.answer(
            request,
            response,
            when_unheard=Unheard(
                lambda shown_on: _announce(cut_off.push, conversations, member, shown_on),
                lambda: family.phones_of(member.id),
            ),
            stop=stopping.cancel,
            phone=_phone(credentials),
        )

    @door.post('/agent/seen', status_code=204)
    async def saw(seen: _Seen, credentials: _Credentials) -> Response:
        """The app has shown the end of the member's turn by this id, so it is not announced (PUSH-3)."""
        turns.seen(member_for(credentials).id, seen.run_id, _phone(credentials))
        return Response(status_code=204)

    @door.put('/push', status_code=204)
    async def give_push_address(
        given: _PushAddressGiven, credentials: _Credentials, language: _InTheirLanguage
    ) -> Response:
        """Where Apple reaches this phone of the member, kept with the phone it came from (MAR-306) and its language,
        which the notifications are in (MAR-250)."""
        member = member_for(credentials)
        to = PushAddress(given.address, sandbox=given.sandbox, language=language)
        cut_off.push.addresses.keep(member.id, to, token_sha256=_phone(credentials))
        return Response(status_code=204)

    @door.get('/agent')
    async def latest_turn(credentials: _Credentials) -> Response:
        """The member's latest turn again, from its first event to its last.

        For an app that lost its connection. If Marcel is still answering, the rest follows as it comes.
        """
        turn = turns.latest(member_for(credentials).id)
        if turn is None:
            return Response(status_code=204)
        return StreamingResponse(turn.follow(), media_type=turn.media_type)

    @door.get('/conversation')
    async def conversation_so_far(
        credentials: _Credentials,
        response: Response,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before: Annotated[str | None, Query(max_length=64)] = None,
        after: Annotated[int | None, Query(ge=0)] = None,
        after_entry: Annotated[str | None, Query(max_length=64)] = None,
    ) -> _ConversationSoFar | _ChangesSince:
        """The newest part of the member's conversation, for an app that is starting or has been away.

        Nothing is asked of the model. `limit` counts stored messages, newest last. With `before` (an `older` of an
        earlier answer), the part just before it, so the app can scroll back to the very first message (MAR-107).
        `older` is where the next older part begins, or null when there is nothing older. `latest` is the number of
        the newest change and its entry (MAR-161).

        With `after` (a number, and `after_entry`, the entry that number put in the app's copy), only what came
        after it: each change, added (`add`, with its messages) or left (`remove`, with the ids of its messages).
        `fits` is false when the app's copy is not the server's (a restore from an older backup); then the app
        drops its copy and fills it again. `limit` and `before` are not used then.
        """
        # The member's words: no cache on the way, nor the phone's own, may keep them (MAR-205).
        response.headers['Cache-Control'] = 'no-store'
        member = member_for(credentials)
        if after is not None:
            since = await _changes_since(conversations, member, after=after, after_entry=after_entry)
            cut_off.shown(member.id, waiting_too=False)
            return since
        return await _so_far(answering, cut_off, pages, member, limit=limit, before=before)

    return door


def _stopping(family: FamilyFile, turns: Turns) -> APIRouter:
    door = APIRouter()

    @door.post('/agent/stop', status_code=204)
    async def stop(credentials: _Credentials) -> Response:
        """Stops the member's running turn, and answers once it is over (MAR-259). What Marcel wrote so far is kept,
        marked as stopped, and the model is asked for nothing more. When no turn runs, nothing happens."""
        await turns.stop(_member_for(family, credentials).id)
        return Response(status_code=204)

    return door


def _changes_stream(family: FamilyFile, live: Live) -> APIRouter:
    door = APIRouter()

    @door.get('/conversation/changes')
    async def changes_stream(credentials: _Credentials) -> Response:
        """A stream of `changed` events, one whenever the member's conversation has a newer change: the number of
        the newest one. The app then asks `GET /conversation` after its own number (MAR-164, ADR-026 point 8).

        Sent once at the start too. The stream ends when the token is taken back or the server stops.
        """
        member = _member_for(family, credentials)
        assert credentials is not None
        return StreamingResponse(
            live.stream(member, credentials.credentials),
            media_type='text/event-stream',
            headers={'Cache-Control': 'no-cache'},
        )

    return door


_NO_SIDE_CHAT = Said('There is no side chat with that id.', 'Er is geen zijgesprek met die id.')

# One line of plain text or more, without the spaces around it.
_NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST_NOTE)]


class _Note(BaseModel):
    text: _NoteText


class _SideChatShown(TypedDict):
    id: str
    # The first words of its first message; None until one is sent.
    title: str | None
    # When it last changed, as an ISO 8601 time with its time zone.
    updated: str


class _SideChatSoFar(history.SoFar, _SideChatShown):
    pass


def _shown(record: ConversationRecord) -> _SideChatShown:
    return {'id': record.conversation_id, 'title': record.title, 'updated': record.updated_at.isoformat()}


def _first_words_typed(body: bytes) -> str | None:
    """What the member typed in a turn's request the model library has accepted, or None if it holds none."""
    typed = [
        message for message in RunAgentInput.model_validate_json(body).messages if isinstance(message, UserMessage)
    ]
    if not typed:
        return None
    return _words_of(typed[-1])


def _words_of(message: UserMessage) -> str:
    content = message.content
    return content if isinstance(content, str) else ' '.join(_texts_in(content))


def _texts_in(content: Sequence[object]) -> list[str]:
    return [part.text for part in content if isinstance(part, TextInputContent)]


class _SideChatDoor:
    """What the side chat endpoints share: who may see which side chat, and the side chats' turns."""

    def __init__(self, family: FamilyFile, conversations: MemberConversations, cut_off: CutOffTurns) -> None:
        self.family = family
        self.side_chats = SideChats(conversations)
        self.turns = cut_off.side_turns
        self.cut_off = cut_off

    async def found(
        self, credentials: HTTPAuthorizationCredentials | None, side_chat_id: str
    ) -> tuple[Member, ConversationRecord]:
        member = _member_for(self.family, credentials)
        record = await self.side_chats.find(member.id, side_chat_id)
        if record is None:
            # The same answer for another member's side chat as for none at all: nothing is given away.
            raise HTTPException(status_code=404, detail=_NO_SIDE_CHAT)
        return member, record


def _side_chats(conversations: MemberConversations, side: _SideChatDoor) -> APIRouter:
    """A member's side chats (ADR-017), kept until deleted, apart from the one conversation: list,
    start, read and delete."""
    door = APIRouter()
    side_chats, turns, found = side.side_chats, side.turns, side.found

    @door.get('/side-chats')
    async def list_side_chats(credentials: _Credentials) -> dict[str, list[_SideChatShown]]:
        """The member's side chats, the one changed last first."""
        member = _member_for(side.family, credentials)
        return {'side_chats': [_shown(record) for record in await side_chats.of(member.id)]}

    @door.post('/side-chats', status_code=201)
    async def start_side_chat(credentials: _Credentials) -> _SideChatShown:
        """A new side chat, told where the main conversation stands now."""
        member = _member_for(side.family, credentials)
        return _shown(await side_chats.start(member.id))

    @door.get('/side-chats/{side_chat_id}')
    async def side_chat_so_far(
        side_chat_id: str, credentials: _Credentials, limit: Annotated[int, Query(ge=1, le=200)] = 50
    ) -> _SideChatSoFar:
        """The newest part of a side chat, shaped like `/conversation`."""
        member, record = await found(credentials, side_chat_id)
        # Before the side chat, as for the conversation: a line that moves into it meanwhile is never in neither.
        waiting = side.cut_off.waiting(member.id, side_chat=side_chat_id)
        entries = await conversations.of(member.id).load_entries(side_chat_id, scope=member.id, limit=limit)
        so_far = history.for_the_app(entries or [], running=turns.running(side_chat_id))
        return {**history.with_waiting_cut_offs(so_far, waiting), **_shown(record)}

    @door.delete('/side-chats/{side_chat_id}', status_code=204)
    async def delete_side_chat(side_chat_id: str, credentials: _Credentials) -> Response:
        member, _ = await found(credentials, side_chat_id)
        if turns.running(side_chat_id):
            raise HTTPException(status_code=409, detail=_STILL_ANSWERING_ON_THE_SIDE)
        await side_chats.delete(member.id, side_chat_id)
        return Response(status_code=204)

    return door


def _side_chat_turns(
    answering: Answering, conversations: MemberConversations, side: _SideChatDoor, main_turns: Turns
) -> APIRouter:
    """A side chat's turns, and "Send this to the conversation"."""
    door = APIRouter()
    sent_before = SentBefore(conversations)
    side_chats, turns, found = side.side_chats, side.turns, side.found

    @door.post('/side-chats/{side_chat_id}/agent')
    async def run_side_chat(side_chat_id: str, request: Request, credentials: _Credentials) -> Response:
        """One turn of a side chat, streamed back as AG-UI events, handled like a turn of `/agent`."""
        member, record = await found(credentials, side_chat_id)
        language = _language(request)
        await _take_in(request, conversations, member, language)
        stopping = CancellationToken()
        clock = WorkClock(answering.max_seconds_per_turn, stopping.cancel)
        # What the member chose for Marcel holds in a side chat too.
        answers = answering.models.answers(member.id, 'side chat')
        # Kept the way the provider of that model is sent a long conversation (summaries.py).
        store = conversations.for_the_model(member.id, named(answers.model))
        response = await PlainAdapter.where(answering.jobs.zone, language).dispatch_request(
            request,
            agent=answering.agent,
            deps=replace(_deps(member, sent_before, side_chat_id, clock, language), free=answers.free),
            model=answers.model,
            capabilities=answers.then,
            conversation_store=store,
            conversation_scope=member.id,
            conversation_id=side_chat_id,
            usage_limits=UsageLimits(request_limit=None),
            cancellation_token=stopping,
            on_cancel=_side_chat_stopped_or_took_too_long(store, member.id, side_chat_id, clock),
        )
        if not isinstance(response, StreamingResponse):
            return response
        here = _Conversation(side_chat_id, member.id, turns, sent_before, _STILL_ANSWERING_ON_THE_SIDE, side.cut_off)
        answer = await here.answer(request, response, stop=stopping.cancel)
        if record.title is None and (typed := _first_words_typed(await request.body())):
            await side_chats.name_after(member.id, record, typed)
        return answer

    @door.get('/side-chats/{side_chat_id}/agent')
    async def latest_side_turn(side_chat_id: str, credentials: _Credentials) -> Response:
        """The side chat's latest turn again, from its first event to its last, like `GET /agent`."""
        await found(credentials, side_chat_id)
        turn = turns.latest(side_chat_id)
        if turn is None:
            return Response(status_code=204)
        return StreamingResponse(turn.follow(), media_type=turn.media_type)

    @door.post('/side-chats/{side_chat_id}/agent/stop', status_code=204)
    async def stop_side_chat(side_chat_id: str, credentials: _Credentials) -> Response:
        """Stops the running turn of this one side chat, and answers once it is over. What Marcel wrote so far is
        kept, marked as stopped. The main conversation and the other side chats go on."""
        await found(credentials, side_chat_id)
        await turns.stop(side_chat_id)
        return Response(status_code=204)

    @door.post('/side-chats/{side_chat_id}/to-conversation', status_code=201)
    async def send_to_the_conversation(side_chat_id: str, note: _Note, credentials: _Credentials) -> dict[str, object]:
        """ "Send this to the conversation": a note from this side chat, added to the end of the main
        conversation. Answers with the note as `/conversation` shows it from now on."""
        member, record = await found(credentials, side_chat_id)
        if main_turns.running(member.id):
            raise HTTPException(status_code=409, detail=_MAIN_STILL_ANSWERING)
        with main_turns.kept_busy(member.id):
            try:
                entry = await side_chats.send_to_the_conversation(member.id, record, note.text)
            except WaitingForAnAnswerError:
                raise HTTPException(status_code=409, detail=_MAIN_WAITS_FOR_AN_ANSWER) from None
        [shown] = history.for_the_app([entry])['messages']
        return shown

    return door


_NO_PROJECT = Said('There is no project with that id.', 'Er is geen project met die id.')
_STILL_ANSWERING_IN_THE_PROJECT = Said(
    'The sidekick is still answering your last message in this project',
    'De sidekick is nog bezig met je vorige bericht in dit project',
)
_ONLY_WORDS = Said(
    'A message in a project holds only words for now: no photo and no file.',
    'Een bericht in een project bevat voorlopig alleen woorden: geen foto en geen bestand.',
)


@dataclass(frozen=True)
class _ProjectDoor:
    """What the project endpoints share: who may see which project, the devices' links, and the projects' turns."""

    answering: Answering
    family: FamilyFile
    conversations: MemberConversations
    cut_off: CutOffTurns
    links: Links
    runs: ProjectRuns

    @property
    def turns(self) -> Turns:
        return self.cut_off.side_turns

    def found(self, credentials: HTTPAuthorizationCredentials | None, project_id: str) -> tuple[Member, Project]:
        member = _member_for(self.family, credentials)
        project = self.runs.projects.find(member.id, project_id)
        if project is None:
            # The same answer for another member's project as for none at all: nothing is given away.
            raise HTTPException(status_code=404, detail=_NO_PROJECT)
        return member, project

    def shown(self, project: Project) -> dict[str, Any]:
        return project_shown(project, self.links.on)


_ProjectGiven = Annotated[dict[str, Any], Body()]


def _projects(door: _ProjectDoor) -> APIRouter:
    """A member's projects (docs/contract.md, "Projects"): each belongs to the member who made it."""
    router = APIRouter()
    projects, found = door.runs.projects, door.found

    @router.get('/projects')
    async def list_projects(credentials: _Credentials) -> dict[str, list[dict[str, Any]]]:
        member = _member_for(door.family, credentials)
        return {'projects': [door.shown(project) for project in projects.of(member.id)]}

    @router.post('/projects', status_code=201)
    async def add_project(given: _ProjectGiven, credentials: _Credentials, response: Response) -> dict[str, Any]:
        member = _member_for(door.family, credentials)
        try:
            project, made = projects.add(member.id, given, macs_of(member))
        except ProjectRefusedError as refused:
            raise HTTPException(status_code=422, detail=refused.said) from None
        if not made:
            # The same `request` again, as after an answer that got lost: the project it made then.
            response.status_code = 200
        return door.shown(project)

    @router.get('/projects/{project_id}')
    async def one_project(project_id: str, credentials: _Credentials) -> dict[str, Any]:
        return door.shown(found(credentials, project_id)[1])

    @router.patch('/projects/{project_id}')
    async def change_project(project_id: str, given: _ProjectGiven, credentials: _Credentials) -> dict[str, Any]:
        member = _member_for(door.family, credentials)
        try:
            changed = projects.change(member.id, project_id, given, macs_of(member))
        except ProjectRefusedError as refused:
            raise HTTPException(status_code=422, detail=refused.said) from None
        if changed is None:
            raise HTTPException(status_code=404, detail=_NO_PROJECT)
        return door.shown(changed)

    return router


def _project_parts(door: _ProjectDoor) -> APIRouter:
    """Deleting a project, taking away what waits in it, and its conversation."""
    router = APIRouter()
    projects, found = door.runs.projects, door.found

    @router.delete('/projects/{project_id}', status_code=204)
    async def delete_project(project_id: str, credentials: _Credentials) -> Response:
        """The project, what waits in it and its conversation. An answer under way is stopped; work that waited and
        is being done finds the project gone, and writes nothing back."""
        member, _ = found(credentials, project_id)
        projects.remove(member.id, project_id)
        await door.turns.stop(project_id)
        # Stored under this member's scope only. The scope is a second lock.
        await door.conversations.for_the_model(member.id).delete(project_id, scope=member.id)  # pragma: no mutate
        door.runs.shown.forget(member.id, project_id)
        return Response(status_code=204)

    @router.delete('/projects/{project_id}/waiting/{waiting_id}', status_code=204)
    async def wait_no_longer(project_id: str, waiting_id: str, credentials: _Credentials) -> Response:
        member, _ = found(credentials, project_id)
        projects.no_longer_waits(member.id, project_id, waiting_id)
        return Response(status_code=204)

    @router.get('/projects/{project_id}/conversation')
    async def project_conversation(
        project_id: str, credentials: _Credentials, after: Annotated[int | None, Query(ge=0)] = None
    ) -> dict[str, Any]:
        """The project's conversation, shaped like `/conversation`, with the number of its newest entry. With
        `after`: only what came after that number, when the app's copy can be the server's."""
        member, _ = found(credentials, project_id)
        store = door.conversations.of(member.id)
        # The member's own database holds no one else's conversation. The scope is a second lock.
        entries = await store.load_entries(project_id, scope=member.id) or []  # pragma: no mutate
        number = len(entries)
        turn = door.turns.latest(project_id)
        # A count of entries, not the id of one: nothing rewrites the copy an app reads, so a copy that is as long
        # as the server's, or shorter, is its beginning.
        fits = after is None or after <= number
        so_far = history.for_the_app(entries[after or 0 :] if fits else [], running=turn is not None and turn.running)
        # This device has the conversation up to here: it is not told of what it was given (project_runs.py).
        door.runs.shown.note(member.id, project_id, _phone(credentials), number)
        return {**so_far, 'number': number} if after is None else {**so_far, 'number': number, 'fits': fits}

    return router


def _words_alone(body: bytes) -> tuple[bool, str | None]:
    """Whether every message in a turn's request is words alone, and the newest of them. A request that is no turn
    is left to the model library to refuse."""
    try:
        run = RunAgentInput.model_validate_json(body)
    except ValueError:
        return True, None
    typed = [message for message in run.messages if isinstance(message, UserMessage)]
    alone = all(isinstance(message.content, str) for message in typed)
    return alone, _words_of(typed[-1]) if typed else None


async def _then_keep_what_waits(
    reply: AsyncIterable[Any], keep: Callable[[str, str], object], met: Met, typed: Callable[[], str | None]
) -> AsyncGenerator[Any]:
    """The reply, and at its end what waits: when a Mac was off and the sidekick kept nothing itself, the member's
    own message does. `keep` takes the device and the words. `typed`: that message at the end of the turn, None when
    there is none or it is not to wait, as after the member's stop. A turn that fails ends here too: the model
    library tells of the failure in the reply itself. Not when the server stops: that turn is told of as cut off."""
    async for piece in reply:
        yield piece
    words = typed()
    if met.off and not met.waits and words:
        keep(met.off[0], words)


def _project_turns(door: _ProjectDoor) -> APIRouter:
    """The talk with a project's sidekick, in the same form as the main conversation."""
    router = APIRouter()
    answering, conversations, turns = door.answering, door.conversations, door.turns
    sent_before = SentBefore(conversations)

    @router.post('/projects/{project_id}/agent')
    async def run_project(project_id: str, request: Request, credentials: _Credentials) -> Response:
        """One turn of a project's conversation, streamed back as AG-UI events, handled like a turn of `/agent`."""
        _member_for(door.family, credentials)
        only_words, typed = _words_alone(await request.body())
        # After the body was read: a project deleted meanwhile gets no turn, and so no conversation.
        member, project = door.found(credentials, project_id)
        if not only_words:
            raise HTTPException(status_code=422, detail=_ONLY_WORDS)
        language = _language(request)
        stopping = CancellationToken()
        clock = WorkClock(answering.max_seconds_per_turn, stopping.cancel)
        # What the sidekick is set to, within the member's account and levels.
        answers = answering.models.answers(member.id, 'project', project.sidekick.model)
        # Kept the way the provider of that model is sent a long conversation (summaries.py).
        store = conversations.for_the_model(member.id, named(answers.model))
        deps = replace(
            deps_for(member, project, language=language),
            yes_began=lambda question: sent_before.begun(member.id, project_id, {question}),
            clock=clock,
            free=answers.free,
        )
        response = await PlainAdapter.where(answering.jobs.zone, language).dispatch_request(
            request,
            agent=answering.sidekicks.agent,
            deps=deps,
            model=answers.model,
            capabilities=answers.then,
            # Kept beside the member's own conversation, under their scope, by the project's id.
            conversation_store=store,
            conversation_scope=member.id,
            conversation_id=project_id,
            usage_limits=UsageLimits(request_limit=None),
            cancellation_token=stopping,
            on_cancel=_stopped_or_took_too_long(store, member.id, clock, project=project_id),
        )
        if not isinstance(response, StreamingResponse):
            return response
        response.body_iterator = _then_keep_what_waits(
            response.body_iterator,
            lambda device, what: door.runs.projects.wait(member.id, project_id, device, what),
            deps.met,
            # After a stop the server keeps nothing itself.
            lambda: None if stopping.cancelled else typed,
        )
        here = _Conversation(project_id, member.id, turns, sent_before, _STILL_ANSWERING_IN_THE_PROJECT, door.cut_off)
        return await here.answer(request, response, stop=stopping.cancel, phone=_phone(credentials))

    return router


def _project_turn_again(door: _ProjectDoor) -> APIRouter:
    """Following a project's latest turn again, and stopping it."""
    router = APIRouter()
    turns = door.turns

    @router.get('/projects/{project_id}/agent')
    async def latest_project_turn(project_id: str, credentials: _Credentials) -> Response:
        """The project's latest turn again, from its first event to its last, like `GET /agent`."""
        door.found(credentials, project_id)
        turn = turns.latest(project_id)
        if turn is None:
            return Response(status_code=204)
        return StreamingResponse(turn.follow(), media_type=turn.media_type)

    @router.post('/projects/{project_id}/agent/stop', status_code=204)
    async def stop_project(project_id: str, credentials: _Credentials) -> Response:
        """Stops the sidekick's running turn, and answers once it is over. What it wrote so far is kept."""
        door.found(credentials, project_id)
        await turns.stop(project_id)
        return Response(status_code=204)

    return router


_STILL_ANSWERING = Said('Marcel is still answering your last message', 'Marcel is nog bezig met je vorige bericht')
_STILL_ANSWERING_ON_THE_SIDE = Said(
    'Marcel is still answering your last message in this side chat',
    'Marcel is nog bezig met je vorige bericht in dit zijgesprek',
)
_MAIN_STILL_ANSWERING = Said(
    'Marcel is still answering in your conversation. Send it again when the answer is done.',
    'Marcel is nog aan het antwoorden in je gesprek. Stuur het opnieuw als dat antwoord klaar is.',
)
_MAIN_WAITS_FOR_AN_ANSWER = Said(
    'Your conversation is waiting for your answer to a question. Answer it, then send this again.',
    'Je gesprek wacht op je antwoord op een vraag. Beantwoord die, en stuur dit dan opnieuw.',
)
