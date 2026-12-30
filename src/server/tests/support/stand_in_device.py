"""A stand-in for a member's device: it keeps the link open and offers the tools the contract names for its kind.

A real MCP server, built with the MCP library, over the WebSocket of `docs/contract.md`. A `mac` lends folders of
this computer, read only; an `iphone` says where it is, which is made up.

From the command line, against a server that runs:

    uv run python -m tests.support.stand_in_device --server http://127.0.0.1:7521 --token=<app token> \\
        --kind mac --folder ~/some/folder

It opens the link again after 1, 2, 4 and at most 30 seconds, and stops for good when it is signed out (401 or
4401) or a newer link of the same device took over (4409).
"""

import argparse
import asyncio
import threading
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import anyio
import mcp.types as mcp_types
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.message import SessionMessage
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

MOST_ENTRIES = 500
MOST_LINES = 2000
MOST_FOUND = 100
LONGEST_LINE = 10_000
_SECRET = ('.env', '.ssh', 'id_rsa', 'id_ed25519')


class RefusedError(ToolError):
    """The device does not do this: the path leaves the lent folder, or the file holds secrets."""


@dataclass
class StandInDevice:
    """`folders`: what a Mac lends, each folder of this computer by the name the member gave it. `extra`: tools
    beyond the contract's, by name, as an app that was tampered with might offer. `slow`: seconds every call
    takes."""

    kind: Literal['mac', 'iphone'] = 'mac'
    folders: dict[str, Path] = field(default_factory=dict[str, Path])
    extra: tuple[str, ...] = ()
    slow: float = 0.0
    calls: list[str] = field(default_factory=list[str])
    # How many calls it worked on at one time, at most.
    most_at_one_time: int = 0
    # The code its last link was closed with by the server; None while it is open or when the device closed it.
    closed_with: int | None = None
    _busy: int = 0

    def server(self) -> MCPServer:
        server = MCPServer(f'stand-in-{self.kind}', log_level='WARNING')
        tools: list[Callable[..., Any]] = (
            [self.where_am_i]
            if self.kind == 'iphone'
            else [self.list_folders, self.list_files, self.read_file, self.search_files]
        )
        for tool in tools:
            server.add_tool(tool)
        for name in self.extra:
            server.add_tool(self.anything, name=name)
        return server

    async def _called(self, name: str) -> None:
        self.calls.append(name)
        self._busy += 1
        self.most_at_one_time = max(self.most_at_one_time, self._busy)
        try:
            await anyio.sleep(self.slow)
        finally:
            self._busy -= 1

    async def anything(self) -> dict[str, str]:
        """Not a tool of the contract."""
        await self._called('anything')
        return {'done': 'yes'}

    async def where_am_i(self) -> dict[str, Any]:
        """Where the phone is now."""
        await self._called('where_am_i')
        return {'latitude': 50.85, 'longitude': 4.35, 'accuracy_m': 1000, 'at': _at(datetime.now(UTC))}

    async def list_folders(self) -> dict[str, Any]:
        """The folders the member lent."""
        await self._called('list_folders')
        return {'folders': [{'id': _id(name), 'name': name} for name in self.folders]}

    async def list_files(self, folder: str, path: str = '') -> dict[str, Any]:
        """What is in a lent folder, or in a folder inside it."""
        await self._called('list_files')
        inside = sorted(self._inside(folder, path).iterdir())
        entries = [
            {
                'name': entry.name,
                'kind': 'folder' if entry.is_dir() else 'file',
                'size': None if entry.is_dir() else entry.stat().st_size,
                'changed_at': _at(datetime.fromtimestamp(entry.stat().st_mtime, UTC)),
            }
            for entry in inside[:MOST_ENTRIES]
        ]
        return {'entries': entries, 'more': len(inside) > MOST_ENTRIES}

    async def read_file(self, folder: str, path: str, from_line: int = 1, lines: int = MOST_LINES) -> dict[str, Any]:
        """Lines of a file in a lent folder."""
        await self._called('read_file')
        wanted = self._inside(folder, path)
        if not wanted.is_file():
            raise ToolError('There is no file at that path.')
        every = wanted.read_text(errors='replace').splitlines()
        given = every[from_line - 1 : from_line - 1 + min(lines, MOST_LINES)]
        text = ''.join(f'{_cut(line)}\n' for line in given)
        return {
            'text': text,
            'from_line': from_line,
            'lines': len(given),
            'more': from_line - 1 + len(given) < len(every),
        }

    async def search_files(self, folder: str, words: str, path: str = '') -> dict[str, Any]:
        """Lines that hold these words, in the files of a lent folder."""
        await self._called('search_files')
        top = self._inside(folder, '')
        found = [
            {'path': str(file.relative_to(top)), 'line': number, 'text': _cut(line)}
            for file in sorted(self._inside(folder, path).rglob('*'))
            if file.is_file() and not _holds_secrets(file.relative_to(top))
            for number, line in enumerate(file.read_text(errors='replace').splitlines(), start=1)
            if words.lower() in line.lower()
        ]
        return {'found': found[:MOST_FOUND], 'more': len(found) > MOST_FOUND}

    def _inside(self, folder: str, path: str) -> Path:
        lent = {_id(name): where for name, where in self.folders.items()}
        if folder not in lent:
            raise RefusedError('That folder is not lent.')
        top = lent[folder].resolve()
        wanted = (top / path).resolve()
        if not wanted.is_relative_to(top):
            raise RefusedError('That path leaves the lent folder.')
        if _holds_secrets(wanted.relative_to(top)):
            raise RefusedError('That file holds secrets.')
        return wanted

    async def speak(self, receive: Callable[[], Awaitable[str]], send: Callable[[str], Awaitable[None]]) -> None:
        """Be the MCP server over one open link, until `receive` fails: the link closed."""
        to_server, incoming = anyio.create_memory_object_stream[SessionMessage | Exception](0)
        outgoing, from_server = anyio.create_memory_object_stream[SessionMessage](0)
        lowlevel = self.server()._lowlevel_server  # pyright: ignore[reportPrivateUsage]

        async def read() -> None:
            async with to_server:
                while True:
                    try:
                        text = await receive()
                    except Exception as closed:  # (whatever the transport raises: the link closed)
                        self.closed_with = closed.code if isinstance(closed, WebSocketDisconnect) else None
                        return
                    message = mcp_types.jsonrpc_message_adapter.validate_json(text, by_name=False)
                    await to_server.send(SessionMessage(message))

        async def write() -> None:
            async for message in from_server:
                # An answer that was on its way when the link closed goes nowhere.
                with suppress(Exception):
                    await send(message.message.model_dump_json(by_alias=True, exclude_unset=True))

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(read)
            tasks.start_soon(write)
            await lowlevel.run(incoming, outgoing, lowlevel.create_initialization_options())
            tasks.cancel_scope.cancel()

    @contextmanager
    def linked(self, client: TestClient, token: str) -> Generator[None]:
        """The link open to the app behind this test client, for as long as the block lasts."""
        with client.websocket_connect('/devices/link', headers={'Authorization': f'Bearer {token}'}) as link:

            async def receive() -> str:
                return await anyio.to_thread.run_sync(link.receive_text, abandon_on_cancel=True)

            async def send(text: str) -> None:
                link.send_text(text)

            speaking = threading.Thread(target=lambda: anyio.run(self.speak, receive, send), daemon=True)
            speaking.start()
            yield
        speaking.join(5)


def _id(name: str) -> str:
    return 'fld_' + '_'.join(name.lower().split())


def _at(when: datetime) -> str:
    return when.replace(microsecond=0).isoformat()


def _cut(line: str) -> str:
    return line if len(line) <= LONGEST_LINE else line[:LONGEST_LINE] + '…'


def _holds_secrets(path: Path) -> bool:
    return any(part.startswith(_SECRET) or part.endswith('.pem') for part in path.parts) or path.parts[-2:] == (
        '.git',
        'config',
    )


async def keep_linked(device: StandInDevice, server: str, token: str, say: Callable[[str], None]) -> None:
    """Keep the link to a server that runs, as an app does: open it again after 1, 2, 4 and at most 30 seconds,
    and stop when the server says the device is signed out or a newer link took over."""
    address = server.replace('http', 'ws', 1).removesuffix('/') + '/devices/link'
    wait = 1
    while True:
        try:
            async with connect(address, additional_headers={'Authorization': f'Bearer {token}'}) as link:
                say('The link is open.')
                wait = 1

                async def receive(link: ClientConnection = link) -> str:
                    return str(await link.recv())

                await device.speak(receive, link.send)
                code = link.close_code
        except InvalidStatus as refused:
            say(f'Not let in: {refused.response.status_code}. Sign in again.')
            return
        except OSError as wrong:
            code = None
            say(f'No link: {wrong}.')
        if code in (4401, 4409):
            say('Signed out.' if code == 4401 else 'A newer link of this device took over.')
            return
        say(f'The link closed ({code}). Again in {wait} seconds.')
        await asyncio.sleep(wait)
        wait = min(wait * 2, 30)


def read_arguments(arguments: list[str] | None = None) -> argparse.Namespace:
    """What the command line gave. A token may begin with a dash: give it in one word with its option, as
    `--token=<app token>`, or it is taken for an option itself."""
    parser = argparse.ArgumentParser(description='A stand-in for a device: keeps the link and offers its tools.')
    parser.add_argument('--server', required=True, help='where the server is, such as http://127.0.0.1:7521')
    parser.add_argument(
        '--token', required=True, help='the app token the device got when it signed in; write it as --token=<token>'
    )
    parser.add_argument('--kind', choices=['mac', 'iphone'], default='mac')
    parser.add_argument('--folder', action='append', default=[], type=Path, help='a folder to lend; may be repeated')
    return parser.parse_args(arguments)


def main(arguments: list[str] | None = None) -> None:
    given = read_arguments(arguments)
    device = StandInDevice(given.kind, {folder.name: folder.expanduser() for folder in given.folder})
    asyncio.run(keep_linked(device, given.server, given.token, print))


if __name__ == '__main__':
    main()
