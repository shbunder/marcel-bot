"""`make install-server` and `make uninstall-server`, in a home folder of the test's own.

The computer is a stand-in: it writes down every command, and does what git, tar, uv and Marcel's own programs
would do to the folders. The files the installer writes are real, and so are both editions' files in src/editions.
"""

import os
import plistlib
import stat
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from factory.install import SECRETS_SAY, Computer, Edition, Places, System, install, main, this_computer, uninstall
from tests.support.held_port import refusing

# Searched for, not counted: mutation testing runs the tests from a copy one folder deeper.
REPO = next(folder for folder in Path(__file__).resolve().parents if (folder / 'src' / 'editions').is_dir())
SYSTEMS: list[System] = ['linux', 'mac']
LINK = 'http://127.0.0.1:1/pair#made-up-code'


@dataclass
class StandIn:
    """A computer in `home`. `starts`: whether a version answers once it is started, by its commit.
    `answers`: what whoever installs types, in order; None: nobody is there."""

    home: Path
    system: System = 'linux'
    commit: str = '1a2b3c4d'
    branch: str = 'main'
    data_form: str = '1'
    starts: dict[str, bool] = field(default_factory=dict[str, bool])
    answers: list[str] | None = None
    lingers: bool = True
    fails: list[str] = field(default_factory=list[str])
    """Commands that fail, each once: the beginning of the command."""
    closes_after: int = 0
    """How many times launchd still finds an agent after it was taken out."""
    has_uv: bool = True
    changed: str = ''
    ran: list[str] = field(default_factory=list[str])
    asked: list[str] = field(default_factory=list[str])
    said: list[str] = field(default_factory=list[str])
    shown: list[list[str]] = field(default_factory=list[list[str]])
    running: dict[int, str] = field(default_factory=dict[int, str])
    """What answers on each port: the name of the version."""
    ports: dict[str, int] = field(default_factory=dict[str, int])
    """The port each service that runs has."""
    closing: int = 0
    stuck: str | None = None
    """What goes on answering on a port after a stop, as a program that is slow to close; None: nothing."""

    def computer(self, owner: str = '') -> Computer:
        return Computer(
            system=self.system,
            home=self.home,
            checkout=self.home / 'checkout',
            run=self._run,
            show=self._show,
            answers=self.running.get,
            ask=None if self.answers is None else self._ask,
            say=self.said.append,
            owner=owner,
            user='ann',
            uid=501,
            wait=lambda seconds: None,
            patience=3,
        )

    def _ask(self, question: str) -> str:
        self.asked.append(question)
        assert self.answers, f'nothing left to answer {question!r} with'
        return self.answers.pop(0)

    def _show(self, command: Sequence[str]) -> int:
        self.shown.append(list(command))
        return 0

    def _run(self, command: Sequence[str], at: Path | None) -> tuple[int, str]:
        self.ran.append(' '.join(command))
        for failing in self.fails:
            if self.ran[-1].startswith(failing):
                self.fails.remove(failing)
                return 5, 'Input/output error\n'
        program, rest = Path(command[0]).name, list(command[1:])
        if command[0].endswith('/bin/members'):
            return 0, self._members(Path(command[0]), rest)
        if command[0].endswith('/bin/backup'):
            return 0, 'Backed up to the copies, files: 3\n'
        return getattr(self, f'_{program}')(rest, at)

    def _git(self, rest: list[str], at: Path | None) -> tuple[int, str]:
        assert at == self.home / 'checkout'
        if rest[0] == 'status':
            return 0, self.changed
        if rest[0] == 'archive':
            Path(rest[2]).write_text('the code')
            return 0, ''
        return 0, (self.branch if '--abbrev-ref' in rest else self.commit) + '\n'

    def _tar(self, rest: list[str], at: Path | None) -> tuple[int, str]:
        version = Path(rest[-1])
        (version / 'marcel_server').mkdir()
        (version / 'data-form').write_text(self.data_form + '\n')
        return 0, ''

    def _uv(self, rest: list[str], at: Path | None) -> tuple[int, str]:
        if not self.has_uv:
            return 127, 'uv is not on this computer'
        if rest[0] == 'sync':
            assert at is not None
            (at / '.venv').mkdir()
        return 0, ''

    def _members(self, program: Path, rest: list[str]) -> str:
        data = self._data_of(program)
        if rest[0] == 'add':
            (data / 'family.json').write_text(rest[1])
            return f'Added {rest[1]} as the owner.\n  {LINK}\n'
        return f'{(data / "family.json").read_text().lower()}: the owner\n'

    def _data_of(self, program: Path) -> Path:
        """Where the program's settings say the data is, read as the shell would."""
        settings = next(line.split('"')[1] for line in program.read_text().splitlines() if line.startswith('. '))
        line = next(line for line in Path(settings).read_text().splitlines() if line.startswith('MARCEL_DATA_DIR='))
        return Path(line.split('"')[1])

    def _systemctl(self, rest: list[str], at: Path | None) -> tuple[int, str]:
        if 'restart' in rest:
            self._started(rest[-1].removesuffix('.service'))
        if 'disable' in rest:
            self._stopped(rest[3].removesuffix('.service'))
        return 0, ''

    def _launchctl(self, rest: list[str], at: Path | None) -> tuple[int, str]:
        if rest[0] == 'bootstrap' and not rest[-1].endswith('-backup.plist'):
            self._started(Path(rest[-1]).stem)
        if rest[0] == 'bootout':
            name = rest[1].rpartition('/')[2]
            self.closing = self.closes_after
            if not name.endswith('-backup'):
                self._stopped(name)
        if rest[0] == 'print':
            self.closing -= 1
            return (0, 'still there') if self.closing >= 0 else (113, 'Could not find service')
        return 0, ''

    def _loginctl(self, rest: list[str], at: Path | None) -> tuple[int, str]:
        return 0, f'Linger={"yes" if self.lingers else "no"}\n'

    def _started(self, service: str) -> None:
        """What the system does: runs what the service's file names, which is whatever `current` points at now."""
        self._stopped(service)
        program = self.home / '.local' / 'share' / service / 'current' / 'bin' / 'serve'
        version = program.resolve().parents[1].name
        port = int(program.read_text().split('--port ')[1].split()[0])
        if self.starts.get(version.split('-')[0], True):
            self.running[port] = version
            self.ports[service] = port

    def _stopped(self, service: str) -> None:
        if service in self.ports:
            port = self.ports.pop(service)
            del self.running[port]
            if self.stuck is not None:
                self.running[port] = self.stuck


def edition(name: str, home: Path) -> Edition:
    return Edition.read(REPO / 'src' / 'editions' / f'{name}.env', home)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / 'checkout').mkdir()
    return tmp_path


def files_in(folder: Path) -> dict[str, str]:
    """Every file under it, with what is in it; a link with where it points."""
    found: dict[str, str] = {}
    for path in sorted(folder.rglob('*')):
        if path.is_symlink():
            found[str(path.relative_to(folder))] = f'-> {path.readlink()}'
        elif path.is_file():
            found[str(path.relative_to(folder))] = path.read_text()
    return found


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# A first install.


def test_the_test_edition_reads_its_own_values_and_asks_nothing(home: Path) -> None:
    test = edition('test', home)

    assert (test.service, test.port, test.address) == ('marcel-bot-test', 7521, 'http://127.0.0.1:7521')
    assert test.data == home / '.marcel-bot-test'
    assert test.backups == home / 'marcel-bot-test-backups'
    assert test.secrets == home / '.config' / 'marcel-bot-test' / 'secrets.env'
    assert test.asks is False
    assert test.command == 'make install-server EDITION=test'
    assert edition('family', home).command == 'make install-server'
    assert edition('family', home).asks is True


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_first_install_runs_the_last_commit_from_a_folder_of_its_own(home: Path, system: System) -> None:
    box = StandIn(home, system)
    test = edition('test', home)

    install(box.computer(owner='Ann'), test)

    program = home / '.local' / 'share' / 'marcel-bot-test'
    version = program / 'versions' / '1a2b3c4d-1'
    assert (program / 'current').resolve() == version
    assert box.running == {7521: '1a2b3c4d-1'}
    parts = 'marcel_server pyproject.toml uv.lock .python-version data-form'
    assert f'git archive -o {version}/code.tar HEAD:src/server {parts}' in box.ran
    assert 'uv sync --frozen --no-dev --quiet' in box.ran
    assert not (version / 'code.tar').exists()
    # Nothing that runs names the checkout: switching branches there changes nothing of what runs.
    written = files_in(home / '.local') | files_in(home / '.config') | files_in(home / 'Library')
    assert written
    assert not [name for name, content in written.items() if str(home / 'checkout') in content]


@pytest.mark.parametrize('system', SYSTEMS)
def test_the_program_reads_the_editions_settings_and_then_this_computers_secrets(home: Path, system: System) -> None:
    install(StandIn(home, system).computer(owner='Ann'), edition('test', home))

    program = home / '.local' / 'share' / 'marcel-bot-test'
    secrets = home / '.config' / 'marcel-bot-test' / 'secrets.env'
    assert (program / 'settings.env').read_text() == (
        f'MARCEL_DATA_DIR="{home}/.marcel-bot-test"\n'
        f'MARCEL_BACKUP_DIR="{home}/marcel-bot-test-backups"\n'
        f'MARCEL_SECRETS_FILE="{secrets}"\n'
        'MARCEL_PUBLIC_URL="http://127.0.0.1:7521"\n'
        'MARCEL_PUSH_TOPIC="com.shbunder.marcelbot.test"\n'
    )
    serve = program / 'current' / 'bin' / 'serve'
    assert serve.read_text() == (
        '#!/bin/sh\n'
        'set -a\n'
        f'. "{program}/settings.env"\n'
        'MARCEL_COMMIT=1a2b3c4d\n'
        'MARCEL_VERSION=1a2b3c4d-1\n'
        f'[ -f "{secrets}" ] && . "{secrets}"\n'
        'set +a\n'
        f'cd "{program}/versions/1a2b3c4d-1" || exit 1\n'
        'exec .venv/bin/uvicorn marcel_server.main:build --factory --host "${MARCEL_HOST:-127.0.0.1}" '
        '--port 7521 --timeout-graceful-shutdown 5 --ws-ping-interval 20 --ws-ping-timeout 20 --ws-max-size 2097152 '
        '--no-server-header\n'
    )
    assert mode(serve) == 0o755
    assert (
        (program / 'current' / 'bin' / 'backup').read_text().endswith('exec .venv/bin/python -m marcel_server.backup\n')
    )
    command = home / '.local' / 'bin' / 'marcel-bot-test'
    assert f'exec "{program}/current/bin/$program" "$@"' in command.read_text()
    assert mode(command) == 0o755


def test_on_linux_it_is_a_systemd_service_of_the_user_with_a_nightly_copy(home: Path) -> None:
    box = StandIn(home, 'linux')

    install(box.computer(owner='Ann'), edition('test', home))

    units = home / '.config' / 'systemd' / 'user'
    current = home / '.local' / 'share' / 'marcel-bot-test' / 'current'
    assert sorted(path.name for path in units.iterdir()) == [
        'marcel-bot-test-backup.service',
        'marcel-bot-test-backup.timer',
        'marcel-bot-test.service',
    ]
    service = (units / 'marcel-bot-test.service').read_text()
    assert f'ExecStart={current}/bin/serve\n' in service
    assert 'Restart=on-failure\n' in service
    assert 'WantedBy=default.target\n' in service
    assert f'ExecStart={current}/bin/backup\n' in (units / 'marcel-bot-test-backup.service').read_text()
    assert 'OnCalendar=*-*-* 03:30:00\nPersistent=true\n' in (units / 'marcel-bot-test-backup.timer').read_text()
    assert [command for command in box.ran if command.startswith('systemctl')] == [
        'systemctl --user daemon-reload',
        'systemctl --user enable marcel-bot-test.service marcel-bot-test-backup.timer',
        'systemctl --user restart marcel-bot-test.service',
        'systemctl --user start marcel-bot-test-backup.timer',
    ]


def test_on_a_mac_it_is_a_launchd_agent_of_the_user_with_a_nightly_copy(home: Path) -> None:
    box = StandIn(home, 'mac')

    install(box.computer(owner='Ann'), edition('test', home))

    agents = home / 'Library' / 'LaunchAgents'
    program = home / '.local' / 'share' / 'marcel-bot-test'
    assert sorted(path.name for path in agents.iterdir()) == ['marcel-bot-test-backup.plist', 'marcel-bot-test.plist']
    assert plistlib.loads((agents / 'marcel-bot-test.plist').read_bytes()) == {
        'Label': 'marcel-bot-test',
        'ProgramArguments': [f'{program}/current/bin/serve'],
        'RunAtLoad': True,
        'KeepAlive': True,
        'StandardOutPath': f'{program}/server.log',
        'StandardErrorPath': f'{program}/server.log',
    }
    backup = plistlib.loads((agents / 'marcel-bot-test-backup.plist').read_bytes())
    assert backup['ProgramArguments'] == [f'{program}/current/bin/backup']
    assert backup['StartCalendarInterval'] == {'Hour': 3, 'Minute': 30}
    assert 'RunAtLoad' not in backup
    assert [command for command in box.ran if command.startswith('launchctl')] == [
        'launchctl bootout gui/501/marcel-bot-test',
        'launchctl print gui/501/marcel-bot-test',
        f'launchctl bootstrap gui/501 {agents}/marcel-bot-test.plist',
        'launchctl bootout gui/501/marcel-bot-test-backup',
        'launchctl print gui/501/marcel-bot-test-backup',
        f'launchctl bootstrap gui/501 {agents}/marcel-bot-test-backup.plist',
    ]
    assert not (home / '.config' / 'systemd').exists()


@pytest.mark.parametrize('system', SYSTEMS)
def test_the_data_the_copies_and_an_empty_secrets_file_are_made_for_the_user_alone(home: Path, system: System) -> None:
    box = StandIn(home, system)

    install(box.computer(owner='Ann'), edition('test', home))

    secrets = home / '.config' / 'marcel-bot-test' / 'secrets.env'
    # The advice names the edition: followed without it, it would install the real Marcel.
    assert secrets.read_text() == SECRETS_SAY.format(command='make install-server EDITION=test')
    assert SECRETS_SAY.count('\n') == 1 and SECRETS_SAY.startswith('# ')
    assert mode(secrets) == 0o600
    assert mode(home / '.marcel-bot-test') == 0o700
    assert mode(home / 'marcel-bot-test-backups') == 0o700


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_secrets_file_that_is_there_is_left_as_it_is_and_never_shown(home: Path, system: System) -> None:
    secrets = home / '.config' / 'marcel-bot-test' / 'secrets.env'
    secrets.parent.mkdir(parents=True)
    secrets.write_text('ANTHROPIC_API_KEY=made-up-secret\n')
    box = StandIn(home, system)

    install(box.computer(owner='Ann'), edition('test', home))
    uninstall(box.computer(), edition('test', home))

    assert secrets.read_text() == 'ANTHROPIC_API_KEY=made-up-secret\n'
    assert 'made-up-secret' not in '\n'.join([*box.said, *box.ran, *map(str, box.shown)])
    assert 'made-up-secret' not in '\n'.join(files_in(home / '.local').values())


# The first member, and how to pair.


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_new_family_gets_its_owner_and_the_link_to_pair_is_shown_last(home: Path, system: System) -> None:
    box = StandIn(home, system)

    install(box.computer(owner='Ann'), edition('test', home))

    members = f'{home}/.local/share/marcel-bot-test/versions/1a2b3c4d-1/bin/members'
    assert f'{members} add Ann --role owner' in box.ran
    assert (home / '.marcel-bot-test' / 'family.json').read_text() == 'Ann'
    # Added before the server starts, which needs a member; shown once it runs, straight to the terminal, where the
    # link is also a code to scan.
    assert box.ran.index(f'{members} add Ann --role owner') < box.ran.index(
        'systemctl --user restart marcel-bot-test.service'
        if system == 'linux'
        else f'launchctl bootstrap gui/501 {home}/Library/LaunchAgents/marcel-bot-test.plist'
    )
    assert box.shown == [[f'{home}/.local/share/marcel-bot-test/current/bin/members', 'another-phone', 'ann']]
    assert LINK not in '\n'.join(box.said)
    assert box.said[:2] == [
        'marcel-bot-test runs version 1a2b3c4d-1 at http://127.0.0.1:7521.',
        f'Its data is in {home}/.marcel-bot-test, the copies in {home}/marcel-bot-test-backups, '
        f'its secrets in {home}/.config/marcel-bot-test/secrets.env.',
    ]


def test_without_a_name_given_the_installer_asks_who_the_owner_is(home: Path) -> None:
    box = StandIn(home, answers=['  Ann '])

    install(box.computer(), edition('test', home))

    assert box.asked == ['Your name, as Marcel will call you: ']
    assert (home / '.marcel-bot-test' / 'family.json').read_text() == 'Ann'


@pytest.mark.parametrize('answers', [None, ['']])
def test_with_no_name_and_nobody_to_ask_nothing_is_installed_and_it_says_how(
    home: Path, answers: list[str] | None
) -> None:
    box = StandIn(home, answers=answers)

    done = main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer())

    assert done == 1
    assert box.said == ['Not done: Say who the first member is: make install-server EDITION=test OWNER="<your name>"']
    assert box.running == {}
    assert not (home / '.local' / 'share' / 'marcel-bot-test' / 'current').exists()
    assert list((home / '.local' / 'share' / 'marcel-bot-test' / 'versions').iterdir()) == []
    assert not [command for command in box.ran if command.startswith(('systemctl', 'launchctl'))]


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_family_that_is_there_is_not_added_to_and_it_says_how_to_pair(home: Path, system: System) -> None:
    box = StandIn(home, system)
    install(box.computer(owner='Ann'), edition('test', home))
    box.said.clear(), box.shown.clear(), box.ran.clear()

    install(box.computer(owner='Somebody else'), edition('test', home))

    assert not [command for command in box.ran if ' add ' in command]
    assert (home / '.marcel-bot-test' / 'family.json').read_text() == 'Ann'
    assert box.shown == []
    assert box.said[-2:] == [
        f'To pair a device: {home}/.local/bin/marcel-bot-test members another-phone <member>',
        f'Who the members are: {home}/.local/bin/marcel-bot-test members list',
    ]


# Installing again.


@pytest.mark.parametrize('system', SYSTEMS)
def test_installing_again_runs_the_new_version_keeps_the_data_and_the_one_before(home: Path, system: System) -> None:
    box = StandIn(home, system)
    install(box.computer(owner='Ann'), edition('test', home))
    (home / '.marcel-bot-test' / 'members').mkdir()
    (home / '.marcel-bot-test' / 'members' / 'kept').write_text('a conversation')

    for commit in ('2b2b2b2b', '3c3c3c3c'):
        box.commit = commit
        install(box.computer(), edition('test', home))

    program = home / '.local' / 'share' / 'marcel-bot-test'
    assert box.running == {7521: '3c3c3c3c-1'}
    assert (program / 'current').resolve() == program / 'versions' / '3c3c3c3c-1'
    assert sorted(path.name for path in (program / 'versions').iterdir()) == ['2b2b2b2b-1', '3c3c3c3c-1']
    assert (home / '.marcel-bot-test' / 'members' / 'kept').read_text() == 'a conversation'
    assert box.said[-4] == 'marcel-bot-test runs version 3c3c3c3c-1 at http://127.0.0.1:7521.'


@pytest.mark.parametrize('system', SYSTEMS)
def test_the_same_commit_installed_again_and_again_is_each_time_a_version_of_its_own(
    home: Path, system: System
) -> None:
    """As after each change of a key in the secrets file. Older versions go, so the number is not how many are left."""
    box = StandIn(home, system)
    install(box.computer(owner='Ann'), edition('test', home))

    for _ in range(4):
        install(box.computer(), edition('test', home))

    versions = home / '.local' / 'share' / 'marcel-bot-test' / 'versions'
    assert box.running == {7521: '1a2b3c4d-5'}
    assert sorted(path.name for path in versions.iterdir()) == ['1a2b3c4d-4', '1a2b3c4d-5']


@pytest.mark.parametrize(
    ('system', 'failing'),
    [
        ('linux', 'systemctl --user restart'),
        ('linux', 'systemctl --user daemon-reload'),
        ('mac', 'launchctl bootstrap'),
    ],
)
def test_a_new_version_that_cannot_even_be_started_gives_way_to_the_one_before(
    home: Path, system: System, failing: str
) -> None:
    box = StandIn(home, system)
    install(box.computer(owner='Ann'), edition('test', home))
    box.commit = '2b2b2b2b'
    box.fails = [failing]
    box.said.clear()

    done = main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer())

    program = home / '.local' / 'share' / 'marcel-bot-test'
    assert done == 1
    assert box.running == {7521: '1a2b3c4d-1'}
    assert (program / 'current').resolve() == program / 'versions' / '1a2b3c4d-1'
    [said] = box.said
    assert said.startswith(f'Not done: Version 2b2b2b2b-1 could not be started: `{failing}')
    assert 'Input/output error. The version before it, 1a2b3c4d-1, runs again. Why: ' in said


def test_a_first_version_that_cannot_be_started_says_so_and_is_stopped(home: Path) -> None:
    box = StandIn(home, fails=['systemctl --user restart'])

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer(owner='Ann')) == 1

    assert box.said == [
        'Not done: Version 1a2b3c4d-1 could not be started: `systemctl --user restart marcel-bot-test.service` '
        'failed:\nInput/output error, and there is none before it, so marcel-bot-test is stopped. '
        'Why: journalctl --user -u marcel-bot-test -n 30'
    ]
    assert box.running == {}


def test_on_a_mac_an_agent_is_put_in_again_only_once_the_one_before_is_gone(home: Path) -> None:
    """`launchctl bootout` comes back before the program has closed; putting it in again at once fails."""
    box = StandIn(home, 'mac', closes_after=3)
    install(box.computer(owner='Ann'), edition('test', home))
    box.ran.clear()

    install(box.computer(), edition('test', home))

    agent = [command for command in box.ran if command.startswith('launchctl') and 'backup' not in command]
    assert agent == [
        'launchctl bootout gui/501/marcel-bot-test',
        *['launchctl print gui/501/marcel-bot-test'] * 4,
        f'launchctl bootstrap gui/501 {home}/Library/LaunchAgents/marcel-bot-test.plist',
    ]


def test_on_a_mac_an_agent_that_never_goes_is_not_waited_for_forever(home: Path) -> None:
    box = StandIn(home, 'mac', closes_after=1000)

    install(box.computer(owner='Ann'), edition('test', home))

    assert box.ran.count('launchctl print gui/501/marcel-bot-test') == 20


@pytest.mark.parametrize('answering', ['1a2b3c4d-1', '', 'something else'])
def test_only_the_new_version_answering_counts_as_started(home: Path, answering: str) -> None:
    """Not the version before that is still closing, nor another program on the port: /health names the version."""
    box = StandIn(home)
    install(box.computer(owner='Ann'), edition('test', home))
    box.commit = '2b2b2b2b'
    box.starts['2b2b2b2b'] = False
    box.stuck = answering
    box.said.clear()

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer()) == 1

    assert box.said[0].startswith('Not done: Version 2b2b2b2b-1 did not answer within 3 seconds.')


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_new_version_that_does_not_start_gives_way_to_the_one_before(home: Path, system: System) -> None:
    box = StandIn(home, system, starts={'bad0bad0': False})
    install(box.computer(owner='Ann'), edition('test', home))
    box.commit = 'bad0bad0'
    box.said.clear()

    done = main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer())

    program = home / '.local' / 'share' / 'marcel-bot-test'
    why = 'journalctl --user -u marcel-bot-test -n 30' if system == 'linux' else f'{program}/server.log'
    assert done == 1
    assert box.running == {7521: '1a2b3c4d-1'}
    assert (program / 'current').resolve() == program / 'versions' / '1a2b3c4d-1'
    assert box.said == [
        'Not done: Version bad0bad0-1 did not answer within 3 seconds. The version before it, 1a2b3c4d-1, '
        f'runs again. Why: {why}'
    ]


def test_it_says_so_when_the_version_before_does_not_answer_either(home: Path) -> None:
    box = StandIn(home, starts={'bad0bad0': False})
    install(box.computer(owner='Ann'), edition('test', home))
    box.commit = 'bad0bad0'
    box.starts['1a2b3c4d'] = False
    box.said.clear()

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer()) == 1

    assert box.said == [
        'Not done: Version bad0bad0-1 did not answer within 3 seconds. The version before it, 1a2b3c4d-1, '
        'was started again but does not answer. Why: journalctl --user -u marcel-bot-test -n 30'
    ]


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_first_version_that_does_not_start_is_stopped_and_says_where_to_look(home: Path, system: System) -> None:
    box = StandIn(home, system, starts={'1a2b3c4d': False})

    done = main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer(owner='Ann'))

    why = (
        'journalctl --user -u marcel-bot-test -n 30'
        if system == 'linux'
        else f'{home}/.local/share/marcel-bot-test/server.log'
    )
    assert done == 1
    assert box.said == [
        'Not done: Version 1a2b3c4d-1 did not answer within 3 seconds, and there is none before it, so '
        f'marcel-bot-test is stopped. Why: {why}'
    ]
    stopped = 'systemctl --user disable --now marcel-bot-test.service marcel-bot-test-backup.timer'
    assert box.ran[-1] == (stopped if system == 'linux' else 'launchctl print gui/501/marcel-bot-test-backup')


# What is checked first.


def test_without_uv_nothing_is_installed(home: Path) -> None:
    box = StandIn(home, has_uv=False)

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer(owner='Ann')) == 1

    assert box.said == [
        'Not done: uv is not installed, and Marcel needs it: see https://docs.astral.sh/uv/ and install again.'
    ]
    assert not (home / '.local').exists()


def test_a_port_that_something_else_answers_on_is_not_taken(home: Path) -> None:
    box = StandIn(home)
    box.running[7521] = 'something else'

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer(owner='Ann')) == 1

    assert box.said == [
        'Not done: Something else answers on port 7521 already, so marcel-bot-test cannot have it. '
        'Stop that first, or give this edition another port.'
    ]
    assert box.running == {7521: 'something else'}


def test_changes_that_are_not_committed_are_said_not_to_be_installed(home: Path) -> None:
    box = StandIn(home, changed=' M src/server/marcel_server/api.py\n')

    install(box.computer(owner='Ann'), edition('test', home))

    assert box.said[0] == 'Changes in src/server that are not committed are not installed: the last commit is.'
    assert 'git status --porcelain -- src/server' in box.ran


def test_a_command_that_fails_stops_the_install_with_what_it_printed(home: Path) -> None:
    box = StandIn(home)
    computer = box.computer(owner='Ann')
    plain = computer.run

    def run(command: Sequence[str], at: Path | None) -> tuple[int, str]:
        return (1, 'no space left\n') if tuple(command[:2]) == ('uv', 'sync') else plain(command, at)

    computer.run = run

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], computer) == 1

    assert box.said == ['Not done: `uv sync --frozen --no-dev --quiet` failed:\nno space left']
    assert box.running == {}


@pytest.mark.parametrize(
    ('lingers', 'system', 'said'), [(False, 'linux', True), (True, 'linux', False), (False, 'mac', False)]
)
def test_on_linux_without_lingering_it_says_the_one_command_and_does_not_run_it(
    home: Path, lingers: bool, system: System, said: bool
) -> None:
    box = StandIn(home, system, lingers=lingers)

    install(box.computer(owner='Ann'), edition('test', home))

    line = (
        'Marcel stops when you log out of this computer, and does not start with it. To keep it running: '
        'sudo loginctl enable-linger ann'
    )
    assert (line in box.said) is said
    assert not [command for command in box.ran if 'sudo' in command or 'enable-linger' in command]
    assert ('loginctl show-user ann --property=Linger' in box.ran) is (system == 'linux')


# Two editions beside each other.


@pytest.mark.parametrize('system', SYSTEMS)
def test_two_editions_beside_each_other_share_no_file_and_no_command(home: Path, system: System) -> None:
    box = StandIn(home, system, answers=['yes'] * 10)
    family, test = edition('family', home), edition('test', home)

    install(box.computer(owner='Ann'), family)
    of_the_family = files_in(home)
    box.ran.clear(), box.said.clear(), box.shown.clear()
    install(box.computer(owner='Tess'), test)

    assert box.running == {7520: '1a2b3c4d-1', 7521: '1a2b3c4d-1'}
    # Nothing of the family's changed, and nothing the test edition ran or said names it.
    assert {name: content for name, content in files_in(home).items() if name in of_the_family} == of_the_family
    new = [name for name in files_in(home) if name not in of_the_family]
    assert new and all('marcel-bot-test' in name for name in new)
    for line in [*box.ran, *box.said, *map(str, box.shown)]:
        assert 'marcel-bot-test' in line or line.startswith(
            ('git ', 'uv ', 'tar ', 'loginctl ', 'systemctl --user daemon-reload')
        )
        assert (
            'marcel-bot/' not in line
            and 'marcel-bot.' not in line
            and '7520' not in line
            and not line.endswith('marcel-bot')
        )


@pytest.mark.parametrize('system', SYSTEMS)
def test_taking_one_edition_away_leaves_the_other_and_its_own_data(home: Path, system: System) -> None:
    box = StandIn(home, system, answers=['yes'] * 10)
    install(box.computer(owner='Ann'), edition('family', home))
    of_the_family = files_in(home)
    install(box.computer(owner='Tess'), edition('test', home))
    box.ran.clear(), box.said.clear()

    assert main(['uninstall', str(REPO / 'src' / 'editions' / 'test.env')], box.computer()) == 0

    left = files_in(home)
    assert box.running == {7520: '1a2b3c4d-1'}
    assert {name: content for name, content in left.items() if name in of_the_family} == of_the_family
    assert sorted(name for name in left if name not in of_the_family) == [
        '.config/marcel-bot-test/secrets.env',
        '.marcel-bot-test/family.json',
    ]
    assert (home / 'marcel-bot-test-backups').is_dir()
    assert not (home / '.local' / 'share' / 'marcel-bot-test').exists()
    assert not (home / '.local' / 'bin' / 'marcel-bot-test').exists()
    assert box.said == [
        'marcel-bot-test is taken away.',
        f'Still there: its data in {home}/.marcel-bot-test, the copies in {home}/marcel-bot-test-backups, '
        f'{home}/.config/marcel-bot-test/secrets.env.',
    ]
    for line in box.ran:
        assert 'marcel-bot-test' in line or line == 'systemctl --user daemon-reload'


def test_taking_away_what_was_never_installed_is_no_failure(home: Path) -> None:
    box = StandIn(home)

    assert main(['uninstall', str(REPO / 'src' / 'editions' / 'test.env')], box.computer()) == 0

    assert box.said[0] == 'marcel-bot-test is taken away.'


# The real edition asks first.


def test_the_real_edition_from_another_branch_asks_first_and_a_no_installs_nothing(home: Path) -> None:
    box = StandIn(home, branch='server/install', answers=['no'])

    assert main(['install', str(REPO / 'src' / 'editions' / 'family.env')], box.computer(owner='Ann')) == 1

    assert box.asked == ['This installs the branch server/install, not main. Type yes to go on: ']
    assert box.said == ['Not done: Nothing was installed.']
    assert box.running == {}
    assert list((home / '.local' / 'share' / 'marcel-bot' / 'versions').iterdir()) == []


def test_the_real_edition_from_main_asks_nothing_and_copies_the_data_before_a_new_version(home: Path) -> None:
    box = StandIn(home, answers=[])
    install(box.computer(owner='Ann'), edition('family', home))
    assert not [command for command in box.ran if command.endswith('/bin/backup')]
    box.commit = '2b2b2b2b'

    install(box.computer(), edition('family', home))

    backup = f'{home}/.local/share/marcel-bot/versions/2b2b2b2b-1/bin/backup'
    assert box.asked == []
    assert box.ran.index(backup) < box.ran.index('systemctl --user restart marcel-bot.service', box.ran.index(backup))
    assert 'Backed up to the copies, files: 3' in box.said
    assert box.running == {7520: '2b2b2b2b-1'}


@pytest.mark.parametrize(('answer', 'runs'), [('yes', '2b2b2b2b-1'), ('n', '1a2b3c4d-1')])
def test_the_real_edition_asks_again_when_the_way_the_data_is_kept_changed(home: Path, answer: str, runs: str) -> None:
    box = StandIn(home, answers=[answer])
    install(box.computer(owner='Ann'), edition('family', home))
    box.commit, box.data_form = '2b2b2b2b', '2'

    done = main(['install', str(REPO / 'src' / 'editions' / 'family.env')], box.computer())

    assert box.asked == [
        'The way the data is kept changes (from 1 to 2): going back needs the copy. Type yes to go on: '
    ]
    assert done == (0 if answer == 'yes' else 1)
    assert box.running == {7520: runs}


@pytest.mark.parametrize('system', SYSTEMS)
def test_a_version_that_keeps_the_data_in_another_way_and_does_not_start_leaves_nothing_running(
    home: Path, system: System
) -> None:
    """The version before it is not started on data that the new one may have changed: whoever installs puts the
    copy back first."""
    box = StandIn(home, system, answers=['yes'])
    install(box.computer(owner='Ann'), edition('family', home))
    box.commit, box.data_form, box.starts = '2b2b2b2b', '2', {'2b2b2b2b': False}
    box.said.clear()

    done = main(['install', str(REPO / 'src' / 'editions' / 'family.env')], box.computer())

    program = home / '.local' / 'share' / 'marcel-bot'
    why = 'journalctl --user -u marcel-bot -n 30' if system == 'linux' else f'{program}/server.log'
    assert done == 1
    assert box.running == {}
    assert (program / 'current').resolve() == program / 'versions' / '1a2b3c4d-1'
    assert box.said == [
        'Backed up to the copies, files: 3',
        'Not done: Version 2b2b2b2b-1 did not answer within 3 seconds. It keeps the data in another way (from 1 to '
        '2) and may have changed it, so the version before it, 1a2b3c4d-1, was not started and marcel-bot is '
        f'stopped. To go back: put the copy in the copies back in {home}/.marcel-bot, then install the commit '
        f'1a2b3c4d again. Why: {why}',
    ]


def test_the_test_edition_made_no_copy_and_says_so_when_such_a_version_does_not_start(home: Path) -> None:
    box = StandIn(home)
    install(box.computer(owner='Ann'), edition('test', home))
    box.commit, box.data_form, box.fails = '2b2b2b2b', '2', ['systemctl --user restart']
    box.said.clear()

    assert main(['install', str(REPO / 'src' / 'editions' / 'test.env')], box.computer()) == 1

    assert box.running == {}
    [said] = box.said
    assert said.startswith('Not done: Version 2b2b2b2b-1 could not be started: `systemctl --user restart')
    assert (
        'It keeps the data in another way (from 1 to 2) and may have changed it, so the version before it, '
        '1a2b3c4d-1, was not started and marcel-bot-test is stopped. To go back: put a copy from before this '
        f'install; none was made now back in {home}/.marcel-bot-test, then install the commit 1a2b3c4d again.'
    ) in said


def test_the_real_edition_with_a_question_and_nobody_to_answer_installs_nothing(home: Path) -> None:
    box = StandIn(home, branch='server/install', answers=None)

    assert main(['install', str(REPO / 'src' / 'editions' / 'family.env')], box.computer(owner='Ann')) == 1

    assert box.said == [
        'Not done: This installs the branch server/install, not main. Nobody is there to answer, so nothing '
        'was installed.'
    ]


def test_the_test_edition_asks_nothing_from_another_branch_and_makes_no_copy(home: Path) -> None:
    box = StandIn(home, branch='server/install', answers=None, data_form='1')
    install(box.computer(owner='Ann'), edition('test', home))
    box.commit, box.data_form = '2b2b2b2b', '2'

    install(box.computer(), edition('test', home))

    assert box.asked == []
    assert not [command for command in box.ran if command.endswith('/bin/backup')]
    assert box.running == {7521: '2b2b2b2b-1'}


# The command and the edition's file.


def test_the_command_says_how_it_is_used(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(['install']) == 2
    assert main(['mend', 'test.env']) == 2

    assert (
        capsys.readouterr().err.splitlines()
        == ['Use: python -m factory.install install|uninstall <the edition file>'] * 2
    )


def test_an_edition_file_without_a_value_it_needs_is_refused_by_name(home: Path) -> None:
    file = home / 'broken.env'
    file.write_text('# no port\nMARCEL_SERVICE=broken\n')
    box = StandIn(home)

    assert main(['install', str(file)], box.computer()) == 1
    file.write_text((REPO / 'src' / 'editions' / 'test.env').read_text().replace('7521', 'many'))
    assert main(['install', str(file)], box.computer()) == 1

    assert box.said == [
        f'Not done: {file} cannot be used: MARCEL_PORT is missing.',
        f'Not done: {file} cannot be used: MARCEL_PORT is not a number.',
    ]
    assert box.ran == []


def test_a_folder_named_whole_in_the_editions_file_is_taken_as_it_is(home: Path) -> None:
    file = home / 'elsewhere.env'
    file.write_text((REPO / 'src' / 'editions' / 'test.env').read_text().replace('~/.marcel-bot-test', '/srv/marcel'))

    assert Edition.read(file, home).data == Path('/srv/marcel')
    assert Places(Edition.read(file, home), home).log == home / '.local/share/marcel-bot-test/server.log'


# This computer itself.


def test_on_this_computer_a_command_gives_its_code_and_all_it_printed(tmp_path: Path) -> None:
    computer = this_computer(tmp_path)

    assert computer.run(['sh', '-c', 'pwd; echo wrong >&2; exit 3'], tmp_path) == (3, f'{tmp_path}\nwrong\n')
    assert computer.run(['no-such-program-here'], None) == (127, 'no-such-program-here is not on this computer')
    assert computer.show(['sh', '-c', 'exit 4']) == 4
    assert (computer.home, computer.checkout, computer.uid) == (Path.home(), tmp_path, os.getuid())
    assert computer.system == ('mac' if sys.platform == 'darwin' else 'linux')
    # Under the tests nobody is at the keyboard.
    assert computer.ask is None


def test_on_this_computer_a_port_answers_with_the_version_its_health_names(capsys: pytest.CaptureFixture[str]) -> None:
    says = [b'{"status": "ok", "version": "1a2b3c4d-1"}', b'{"status": "ok"}', b'["ok"]', b'<p>Another program</p>']

    class Health(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            assert self.path == '/health'
            self.send_response(200)
            self.end_headers()
            self.wfile.write(says.pop(0))

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002  (the library's name)
            pass

    computer = this_computer(Path.cwd())
    server = HTTPServer(('127.0.0.1', 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        answered = [computer.answers(server.server_port) for _ in range(4)]
    finally:
        server.shutdown()
        server.server_close()
    # Its version; none named; not what Marcel answers, twice: nothing of Marcel's answers there.
    assert answered == ['1a2b3c4d-1', '', '', None]
    with refusing() as nobody:
        assert computer.answers(int(nobody.rpartition(':')[2])) is None

    computer.say('One line.')
    assert capsys.readouterr().out == 'One line.\n'
