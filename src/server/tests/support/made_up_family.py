"""The made-up family's mail: a small connection service for the stand-in backend, with one tool that sends a mail
and asks first (MAR-10).

A real MCP server in this process, on a free port held for it. It says about itself what a family's connection
service says: one group, `mail`, and under `marcel/` in the tool's `_meta` the question Marcel asks before the call.
It answers at any path, so it is the service and its one group. Nothing leaves this computer: a mail that is sent is
only counted.
"""

import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.types import Receive, Scope, Send

from marcel_server.connections import KIT
from tests.support.held_port import address_of, hold_a_port

NAME = 'made-up-family'
"""The name of the service, which Marcel's proofs name as their audience."""

GROUP = {'id': 'mail', 'description': 'Your mail: send one', 'for': 'everyone'}
SENDS = {
    'marcel/summary': 'I send a mail from your address',
    'marcel/group': 'mail',
    'marcel/for': 'everyone',
    'marcel/startsLoaded': False,
    'marcel/asks': 'Send "{subject}" to {to}?',
    'marcel/button': 'Send',
}


class MadeUpFamily:
    """The service, running. `address`: where Marcel reaches it. `sent`: each mail it sent, oldest first."""

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        server = MCPServer(NAME, log_level='WARNING')

        def mail_send(to: str, subject: str, text: str) -> dict[str, str]:
            """Send a mail from the member's own address. It goes at once and cannot be taken back.

            `to`: the address, as name@example.com.
            """
            mail = {'id': f'm{len(self.sent) + 1}', 'to': to, 'subject': subject, 'text': text}
            self.sent.append(mail)
            return mail

        server.add_tool(mail_send, name='mail_send', meta=SENDS)
        _describe(server)
        self._server = server.streamable_http_app()
        held = hold_a_port()
        self.address = f'{address_of(held)}/mcp'
        self._web = uvicorn.Server(
            uvicorn.Config(self._answer, interface='asgi3', log_level='warning', timeout_graceful_shutdown=1)
        )
        # The web server closes the socket when it stops.
        self._running = threading.Thread(target=self._web.run, kwargs={'sockets': [held]}, daemon=True)
        self._running.start()
        deadline = time.monotonic() + 10
        while not self._web.started:
            assert time.monotonic() < deadline, 'the made-up family did not start'
            time.sleep(0.02)

    def stop(self) -> None:
        self._web.should_exit = True
        self._running.join(timeout=10)

    async def _answer(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http':
            # The service and its group are one MCP server here.
            scope = {**scope, 'path': '/mcp', 'raw_path': b'/mcp'}
        await self._server(scope, receive, send)


def _describe(server: MCPServer) -> None:
    """Has the server say its group where a family's service says it: in MCP's `experimental` capability. The
    library's server takes that only where it is started, which is not where this one is."""
    plain = server._lowlevel_server
    capabilities = plain.get_capabilities

    def described(*args: Any, **more: Any) -> Any:
        said = capabilities(*args, **more)
        return said.model_copy(update={'experimental': {KIT: {'kit': 1, 'groups': [GROUP]}}})

    setattr(plain, 'get_capabilities', described)  # noqa: B010  (the type checker refuses a plain assignment)


@contextmanager
def made_up_family() -> Generator[MadeUpFamily]:
    """The made-up family's service, from start to stop."""
    family = MadeUpFamily()
    try:
        yield family
    finally:
        family.stop()
