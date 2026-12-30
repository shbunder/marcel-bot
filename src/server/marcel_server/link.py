"""The link to a member's device: what the device can do, asked over a WebSocket it keeps open (docs/contract.md).

Over the link the device is an MCP server and Marcel's server is the client. The device names its tools itself; of
those the server uses only the ones the contract names for that kind of device. What a device says, the names of
its tools and what they give, is text from outside: whoever hands it to the model marks it so.
"""

import json
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import mcp.types as mcp_types
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from mcp import ClientSession, MCPError
from mcp.shared.message import SessionMessage
from pydantic import BaseModel, ValidationError
from starlette.websockets import WebSocket, WebSocketDisconnect

from marcel_server.devices import keep_closed
from marcel_server.family import Kind
from marcel_server.words import Said

_log = logging.getLogger(__name__)

TOOLS_OF: dict[Kind, frozenset[str]] = {
    'mac': frozenset({'list_folders', 'list_files', 'read_file', 'search_files'}),
    'iphone': frozenset({'where_am_i'}),
}
"""The tools the contract names for each kind of device. Any other tool a device lists is ignored, so an app that
was tampered with cannot bring in a tool of its own."""

SIGNED_OUT = 4401
"""The code a link closes with when its device is signed in no longer: the app does not try again."""

TAKEN_OVER = 4409
"""The code a link closes with when the same device opened a newer one: the app does not open this one again."""

_NOT_MCP = 1002
_TOO_LARGE = 1009

LARGEST_MESSAGE = 2 * 1024 * 1024
"""The most bytes one message of a device may be."""

ANSWER_WITHIN = 60.0
"""The seconds a device has to answer a call."""

START_WITHIN = 30.0
"""The seconds a device has to answer the first two questions: which MCP it speaks, and which tools it has."""

AT_ONE_TIME = 4
"""How many calls a device gets at one time. A fifth waits for one of them."""

LONGEST_REFUSAL = 300
"""The most characters of a device's own words about why it refused."""

_TEXT, _NUMBER, _WHOLE, _YES_NO = (str,), (int, float), (int,), (bool,)
FORMS: dict[str, dict[str, Any]] = {
    'list_folders': {'folders': [{'id': _TEXT, 'name': _TEXT}]},
    'list_files': {
        'entries': [{'name': _TEXT, 'kind': _TEXT, 'size': (int, type(None)), 'changed_at': _TEXT}],
        'more': _YES_NO,
    },
    'read_file': {'text': _TEXT, 'from_line': _WHOLE, 'lines': _WHOLE, 'more': _YES_NO},
    'search_files': {'found': [{'path': _TEXT, 'line': _WHOLE, 'text': _TEXT}], 'more': _YES_NO},
    'where_am_i': {'latitude': _NUMBER, 'longitude': _NUMBER, 'accuracy_m': _NUMBER, 'at': _TEXT},
}
"""The form of each tool's result, as the contract gives it: the fields, and what kind of value each holds. The
server checks a result against these itself. What a device says of its own tools, their schemas too, is never
used: a device could put anything there."""

MOST_IN_A_LIST = 500
"""The most entries a result's list may have: the contract's largest."""


def in_the_form(value: object, form: object) -> Any:
    """This value with only what the form names, or NotTheFormError when it does not fit."""
    if isinstance(form, dict):
        return _fields(value, form)
    if isinstance(form, list):
        return _each(value, form[0])
    # True and False are whole numbers to Python, and not to the contract.
    if not isinstance(value, form) or (isinstance(value, bool) and form != _YES_NO):  # type: ignore[arg-type]
        raise NotTheFormError
    return value


def _fields(value: object, form: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict) or not form.keys() <= value.keys():
        raise NotTheFormError
    return {name: in_the_form(value[name], inner) for name, inner in form.items()}


def _each(value: object, form: object) -> list[Any]:
    if not isinstance(value, list) or len(value) > MOST_IN_A_LIST:
        raise NotTheFormError
    return [in_the_form(one, form) for one in value]


LOOK_EVERY = 5.0
"""How often the server looks whether a device with an open link is still signed in: the owner's command, another
program, can sign it out."""


class LinkError(Exception):
    """A device could not be asked, or did not answer. `said`: one plain sentence, for the model to go on from.
    `from_outside`: the sentence holds words of the device itself, which are text from outside, never an order."""

    def __init__(self, said: Said, *, from_outside: bool = False) -> None:
        super().__init__(said.en)
        self.said = said
        self.from_outside = from_outside


class DeviceOffError(LinkError):
    """The device has no open link now, or it closed before the answer came."""

    def __init__(self) -> None:
        super().__init__(
            Said(
                'That device is off or out of reach right now, so this could not be done.',
                'Dat apparaat staat uit of is nu niet bereikbaar, dus dit kon niet.',
            )
        )


class NotOfferedError(LinkError):
    """The device does not offer this tool."""

    def __init__(self, tool: str) -> None:
        super().__init__(
            Said(f'That device does not offer {tool} right now.', f'Dat apparaat biedt {tool} nu niet aan.')
        )


class RefusedError(LinkError):
    """The device refused, in its own words: one line of them, cut to `LONGEST_REFUSAL` characters."""

    def __init__(self, words: str) -> None:
        line = ' '.join(words.split())[:LONGEST_REFUSAL]
        super().__init__(Said(f'The device refused: {line}', f'Het apparaat weigerde: {line}'), from_outside=True)


class NotTheFormError(LinkError):
    """The device answered, but not in the form the contract gives for this tool."""

    def __init__(self) -> None:
        super().__init__(
            Said(
                'The device answered in a form Marcel does not know, so its answer was not used.',
                'Het apparaat antwoordde in een vorm die Marcel niet kent, dus het antwoord is niet gebruikt.',
            )
        )


class NoAnswerError(LinkError):
    """The device did not answer in time, or answered with an error of the link itself."""

    def __init__(self) -> None:
        super().__init__(
            Said(
                f'The device did not answer within {ANSWER_WITHIN:.0f} seconds, so this was stopped. '
                'Ask for less at one time.',
                f'Het apparaat antwoordde niet binnen {ANSWER_WITHIN:.0f} seconden, dus dit is gestopt. '
                'Vraag minder in één keer.',
            )
        )


class _Named(BaseModel):
    name: str


class _Listed(BaseModel):
    """A device's list of tools, of which the server reads the names and nothing else."""

    tools: list[_Named]


@dataclass(frozen=True)
class Device:
    """A member's device, as the link knows it. `signed_in`: whether it still is, asked of the family each time."""

    id: str
    kind: Kind
    member_id: str
    signed_in: Callable[[], bool]


@dataclass
class _Link:
    device: Device
    websocket: WebSocket
    # The conversation in MCP. None until the device answered which MCP it speaks.
    session: ClientSession | None = None
    closed: anyio.Event = field(default_factory=anyio.Event)
    # What the WebSocket is closed with.
    code: int = 1000
    tools_changed: anyio.Event = field(default_factory=anyio.Event)
    at_one_time: anyio.Semaphore = field(default_factory=lambda: anyio.Semaphore(AT_ONE_TIME))

    def end(self, code: int) -> None:
        if not self.closed.is_set():
            self.code = code
            self.closed.set()


@dataclass
class Timing:
    """How long the link waits. A test shortens it."""

    answer_within: float = ANSWER_WITHIN
    start_within: float = START_WITHIN
    look_every: float = LOOK_EVERY


class Links:
    """The open links, each by its device's id, and what each device last offered.

    `kept`: the file that keeps what each device offered, so the list of devices says it while a device is off and
    after a restart.
    """

    def __init__(self, kept: Path) -> None:
        self._kept = kept
        self.timing = Timing()
        # Told when a device's link is ready to be asked: after its tools were read.
        self.when_on: Callable[[Device], None] = lambda device: None
        self._open: dict[str, _Link] = {}
        self._offers: dict[str, list[str]] = json.loads(kept.read_text()) if kept.exists() else {}

    def on(self, device: str) -> bool:
        return device in self._open

    def ready(self, device: str) -> bool:
        """Whether the device can be asked now: its link is open and its tools were read."""
        link = self._open.get(device)
        return link is not None and link.session is not None

    def offers(self, device: str) -> list[str]:
        """The names of the tools of the device's last list, sorted: only those the contract names for its kind."""
        return list(self._offers.get(device, []))

    def forget(self, device: str) -> None:
        """The device was signed out: its link closes at once, and what it offered is forgotten."""
        link = self._open.get(device)
        if link is not None:
            link.end(SIGNED_OUT)
        if self._offers.pop(device, None) is not None:
            self._keep()

    async def serve(self, websocket: WebSocket, device: Device) -> None:
        """Open the link of this device and keep it until either side closes it. A link the same device had open
        is closed: the newer one takes over."""
        await websocket.accept()
        link = _Link(device, websocket)
        older = self._open.get(device.id)
        self._open[device.id] = link
        if older is not None:
            older.end(TAKEN_OVER)
        try:
            await self._keep_open(link)
        finally:
            if self._open.get(device.id) is link:
                del self._open[device.id]
            # The device may have closed it itself, or be gone without a goodbye.
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close(link.code)

    async def call(self, member_id: str, device: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Ask this member's device to do something, and give the result's `structuredContent`.

        Only a device of that same member, that is signed in when the call is sent and still when its answer
        came. What it gives is text from outside.
        """
        link = self._open.get(device)
        if link is None or link.session is None or link.device.member_id != member_id:
            raise DeviceOffError
        if tool not in self._offers.get(device, []):
            raise NotOfferedError(tool)
        async with link.at_one_time:
            result = await self._ask(link, link.session, tool, arguments)
        if not link.device.signed_in():
            link.end(SIGNED_OUT)
            raise DeviceOffError
        if result.is_error or result.structured_content is None:
            raise RefusedError(
                ' '.join(part.text for part in result.content if isinstance(part, mcp_types.TextContent))
            )
        return in_the_form(result.structured_content, FORMS[tool])

    async def _ask(
        self, link: _Link, session: ClientSession, tool: str, arguments: dict[str, Any]
    ) -> mcp_types.CallToolResult:
        if link.closed.is_set() or not link.device.signed_in():
            link.end(SIGNED_OUT)
            raise DeviceOffError
        # What came of it: the answer, or why there is none. Nothing: the link closed first.
        came: list[mcp_types.CallToolResult | LinkError] = []
        async with anyio.create_task_group() as tasks:

            async def until_closed() -> None:
                await link.closed.wait()
                tasks.cancel_scope.cancel()

            tasks.start_soon(until_closed)
            asked = mcp_types.CallToolRequest(params=mcp_types.CallToolRequestParams(name=tool, arguments=arguments))
            try:
                # Not the library's `call_tool`: that checks the result against the schema the device itself
                # sent, and such a schema can keep the whole server busy.
                came.append(await session.send_request(asked, mcp_types.CallToolResult, self.timing.answer_within))
            except MCPError as wrong:
                _log.warning('The device %s did not answer %s: %s', link.device.id, tool, str(wrong)[:200])
                came.append(NoAnswerError())
            except Exception as wrong:  # whatever a device sends ends as a sentence
                _log.warning('The device %s answered %s with what is not MCP: %s', link.device.id, tool, type(wrong))
                came.append(NotTheFormError())
            tasks.cancel_scope.cancel()
        if not came:
            raise DeviceOffError
        if isinstance(came[0], LinkError):
            raise came[0]
        return came[0]

    async def _keep_open(self, link: _Link) -> None:
        to_session, incoming = anyio.create_memory_object_stream[SessionMessage | Exception](0)
        outgoing, from_session = anyio.create_memory_object_stream[SessionMessage](0)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_read, link, to_session)
            tasks.start_soon(_write, link, from_session)
            tasks.start_soon(self._look, link)
            tasks.start_soon(self._converse, link, incoming, outgoing)
            await link.closed.wait()
            tasks.cancel_scope.cancel()

    async def _look(self, link: _Link) -> None:
        while link.device.signed_in():
            await anyio.sleep(self.timing.look_every)
        link.end(SIGNED_OUT)

    async def _converse(
        self,
        link: _Link,
        incoming: MemoryObjectReceiveStream[SessionMessage | Exception],
        outgoing: MemoryObjectSendStream[SessionMessage],
    ) -> None:
        async def told(message: object) -> None:
            if isinstance(message, mcp_types.ToolListChangedNotification):
                link.tools_changed.set()

        async with ClientSession(
            incoming,
            outgoing,
            read_timeout_seconds=self.timing.start_within,
            message_handler=told,
            client_info=mcp_types.Implementation(name='marcel', version='1'),
        ) as session:
            try:
                await session.initialize()
                while True:
                    link.tools_changed = anyio.Event()
                    # Only the names: not the library's `list_tools`, which keeps the device's schemas to check
                    # results against.
                    self._offered(link.device, await session.send_request(mcp_types.ListToolsRequest(), _Listed))
                    link.session = session
                    self.when_on(link.device)
                    await link.tools_changed.wait()
            except Exception as wrong:  # whatever a device sends closes its link
                _log.warning('The device %s does not speak MCP: %s', link.device.id, str(wrong)[:200])
                link.end(_NOT_MCP)

    def _offered(self, device: Device, listed: '_Listed') -> None:
        offers = sorted({tool.name for tool in listed.tools} & TOOLS_OF[device.kind])
        if self._offers.get(device.id) != offers:
            self._offers[device.id] = offers
            self._keep()

    def _keep(self) -> None:
        keep_closed(self._kept, self._offers)


async def _read(link: _Link, to_session: MemoryObjectSendStream[SessionMessage | Exception]) -> None:
    """What the device sends, one MCP message a text frame, until it closes the link."""
    try:
        async for text in link.websocket.iter_text():
            if len(text) > LARGEST_MESSAGE:
                link.end(_TOO_LARGE)
                return
            try:
                message = mcp_types.jsonrpc_message_adapter.validate_json(text, by_name=False)
            except ValidationError:
                link.end(_NOT_MCP)
                return
            await to_session.send(SessionMessage(message))
    except KeyError:
        # A frame of bytes: MCP over this link is text.
        link.end(_NOT_MCP)
    finally:
        link.end(1000)


async def _write(link: _Link, from_session: MemoryObjectReceiveStream[SessionMessage]) -> None:
    try:
        async for message in from_session:
            await link.websocket.send_text(message.message.model_dump_json(by_alias=True, exclude_unset=True))
    except WebSocketDisconnect:
        # The device is gone without a goodbye: nothing more can be sent.
        link.end(1000)
