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
from pydantic import ValidationError
from starlette.websockets import WebSocket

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

LOOK_EVERY = 5.0
"""How often the server looks whether a device with an open link is still signed in: the owner's command, another
program, can sign it out."""


class LinkError(Exception):
    """A device could not be asked, or did not answer. `said`: one plain sentence, for the model to go on from."""

    def __init__(self, said: Said) -> None:
        super().__init__(said.en)
        self.said = said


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
        self._open: dict[str, _Link] = {}
        self._offers: dict[str, list[str]] = json.loads(kept.read_text()) if kept.exists() else {}

    def on(self, device: str) -> bool:
        return device in self._open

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
            # The device may have closed it itself.
            with suppress(RuntimeError):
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
            said = ' '.join(part.text for part in result.content if isinstance(part, mcp_types.TextContent))
            raise LinkError(Said(f'The device refused: {said}', f'Het apparaat weigerde: {said}'))
        return result.structured_content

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
            try:
                answer = await session.call_tool(tool, arguments, read_timeout_seconds=self.timing.answer_within)
            except MCPError as wrong:
                _log.warning('The device %s did not answer %s: %s', link.device.id, tool, wrong)
                came.append(NoAnswerError())
            else:
                # Anything but a result is not asked for, so it is no answer.
                came.append(answer if isinstance(answer, mcp_types.CallToolResult) else NoAnswerError())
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
                    self._offered(link.device, await session.list_tools())
                    link.session = session
                    await link.tools_changed.wait()
            except (MCPError, ValidationError) as wrong:
                _log.warning('The device %s does not speak MCP: %s', link.device.id, str(wrong)[:200])
                link.end(_NOT_MCP)

    def _offered(self, device: Device, listed: mcp_types.ListToolsResult) -> None:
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
    async for message in from_session:
        await link.websocket.send_text(message.message.model_dump_json(by_alias=True, exclude_unset=True))
