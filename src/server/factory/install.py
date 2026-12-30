"""Install Marcel's server on this computer as a service of your own user, or take it away. From the repo root:

    make install-server EDITION=test [OWNER="Ann"]
    make uninstall-server EDITION=test

Every value comes from the edition's file (src/editions/): the service's name, its port, where the data, the
copies and the secrets are. Two editions beside each other share nothing.

What is installed is the last commit of the branch you are on, copied out of the checkout: switching branches
later changes nothing of what runs. Each install is a version of its own in ~/.local/share/<service>/versions;
`current` points at the one that runs. When the new one does not start, the one before comes back.

On Linux the service is a systemd user service, on a Mac a launchd agent. The rest is the same on both.
Installing again keeps the data. Taking the server away leaves the data, the copies and the secrets file.
"""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

type System = Literal['linux', 'mac']

SECRETS_SAY = (
    '# The secrets of this computer for Marcel, one NAME=value on a line, such as ANTHROPIC_API_KEY=... '
    'After a change: {command} again.\n'
)
STARTS_WITHIN = 90.0
"""Seconds a new version may take until it answers."""
GONE_WITHIN = 20
"""Seconds a launchd agent may take to be gone once it is taken out."""
BACKUP_AT = (3, 30)
"""When the nightly copy of the data is made: the hour and the minute."""
# What a version is made of, in src/server.
_PARTS = ('marcel_server', 'pyproject.toml', 'uv.lock', '.python-version', 'data-form')
_SERVE = (
    'exec .venv/bin/uvicorn marcel_server.main:build --factory --host "${MARCEL_HOST:-127.0.0.1}" '
    '--port {port} --timeout-graceful-shutdown 5 --ws-ping-interval 20 --ws-ping-timeout 20 --ws-max-size 2097152 '
    '--no-server-header'
)
_PROGRAMS = {
    'serve': _SERVE,
    'backup': 'exec .venv/bin/python -m marcel_server.backup',
    'members': 'exec .venv/bin/python -m marcel_server.members "$@"',
}


class InstallError(Exception):
    """The install stops with this one sentence. Nothing that ran before is taken away by it."""


@dataclass(frozen=True)
class Edition:
    """One file of src/editions/, with `~` as the home folder of whoever installs."""

    service: str
    port: int
    data: Path
    backups: Path
    secrets: Path
    address: str
    app_id: str
    asks: bool
    """Whether installing over it asks first and copies the data: yes, unless the file says MARCEL_INSTALL_ASKS=no."""
    command: str
    """What installs this edition, for the advice given: without its EDITION the command installs the real Marcel."""

    @classmethod
    def read(cls, file: Path, home: Path) -> 'Edition':
        values: dict[str, str] = {}
        for line in file.read_text().splitlines():
            name, found, value = line.partition('=')
            if found and not line.startswith('#'):
                values[name.strip()] = value.strip()

        def folder(name: str) -> Path:
            value = values[name]
            return home / value[2:] if value.startswith('~/') else Path(value)

        try:
            return cls(
                service=values['MARCEL_SERVICE'],
                port=int(values['MARCEL_PORT']),
                data=folder('MARCEL_DATA_FOLDER'),
                backups=folder('MARCEL_BACKUP_FOLDER'),
                secrets=folder('MARCEL_SECRETS_FILE'),
                address=values['MARCEL_SERVER_ADDRESS'],
                app_id=values['MARCEL_APP_ID'],
                asks=values.get('MARCEL_INSTALL_ASKS', 'yes') != 'no',
                command='make install-server' + ('' if file.stem == 'family' else f' EDITION={file.stem}'),
            )
        except KeyError as missing:
            raise InstallError(f'{file} cannot be used: {missing.args[0]} is missing.') from None
        except ValueError:
            raise InstallError(f'{file} cannot be used: MARCEL_PORT is not a number.') from None


@dataclass
class Computer:
    """The computer the server is installed on, and whoever installs it. The tests give a stand-in.

    `checkout`: the top of the repository. `run`: runs a command and gives its exit code and what it printed.
    `show`: runs a command that prints for whoever installs, straight to their terminal. `answers`: the version of
    the server that answers on this port, empty when it does not say; None when nothing answers. `ask`: a question
    for whoever installs; None when nobody can answer. `say`: one line for them. `owner`: the first member's name,
    when it was given with the command."""

    system: System
    home: Path
    checkout: Path
    run: Callable[[Sequence[str], Path | None], tuple[int, str]]
    show: Callable[[Sequence[str]], int]
    answers: Callable[[int], str | None]
    ask: Callable[[str], str] | None
    say: Callable[[str], None]
    owner: str = ''
    user: str = ''
    uid: int = 0
    wait: Callable[[float], None] = time.sleep
    patience: float = STARTS_WITHIN

    def do(self, *command: str, at: Path | None = None) -> str:
        """Runs a command that must work. What it printed, or the install stops with it."""
        code, printed = self.run(command, at)
        if code != 0:
            raise InstallError(f'`{" ".join(command)}` failed:\n{printed.strip()}')
        return printed

    def try_to(self, *command: str) -> tuple[int, str]:
        return self.run(command, None)


@dataclass(frozen=True)
class Places:
    """Where one edition's program is on a computer. Nothing here is shared with another edition."""

    edition: Edition
    home: Path

    @property
    def program(self) -> Path:
        return self.home / '.local' / 'share' / self.edition.service

    @property
    def versions(self) -> Path:
        return self.program / 'versions'

    @property
    def current(self) -> Path:
        return self.program / 'current'

    @property
    def settings(self) -> Path:
        return self.program / 'settings.env'

    @property
    def command(self) -> Path:
        """The owner's own command, such as `marcel-bot-test members list`."""
        return self.home / '.local' / 'bin' / self.edition.service

    @property
    def log(self) -> Path:
        return self.program / 'server.log'

    def service_files(self, system: System) -> dict[Path, str]:
        """The files that make it a service, with what is in them."""
        if system == 'linux':
            return _systemd(self)
        return _launchd(self)

    def running_version(self) -> Path | None:
        return self.current.resolve() if self.current.is_symlink() else None


def _systemd(places: Places) -> dict[Path, str]:
    service, folder = places.edition.service, places.home / '.config' / 'systemd' / 'user'
    hour, minute = BACKUP_AT
    return {
        folder / f'{service}.service': (
            f'[Unit]\nDescription=Marcel ({service})\nAfter=network-online.target\n\n'
            f'[Service]\nExecStart={places.current}/bin/serve\nRestart=on-failure\nRestartSec=5\n\n'
            '[Install]\nWantedBy=default.target\n'
        ),
        folder / f'{service}-backup.service': (
            f'[Unit]\nDescription=The nightly copy of the data of Marcel ({service})\n\n'
            f'[Service]\nType=oneshot\nExecStart={places.current}/bin/backup\n'
        ),
        folder / f'{service}-backup.timer': (
            f'[Unit]\nDescription=Every night: the copy of the data of Marcel ({service})\n\n'
            f'[Timer]\nOnCalendar=*-*-* {hour:02d}:{minute:02d}:00\nPersistent=true\n\n'
            '[Install]\nWantedBy=timers.target\n'
        ),
    }


def _launchd(places: Places) -> dict[Path, str]:
    service, folder = places.edition.service, places.home / 'Library' / 'LaunchAgents'
    hour, minute = BACKUP_AT
    serve = {
        'Label': service,
        'ProgramArguments': [f'{places.current}/bin/serve'],
        'RunAtLoad': True,
        'KeepAlive': True,
        'StandardOutPath': str(places.log),
        'StandardErrorPath': str(places.log),
    }
    backup = {
        'Label': f'{service}-backup',
        'ProgramArguments': [f'{places.current}/bin/backup'],
        'StartCalendarInterval': {'Hour': hour, 'Minute': minute},
        'StandardOutPath': str(places.log),
        'StandardErrorPath': str(places.log),
    }
    return {
        folder / f'{service}.plist': plistlib.dumps(serve).decode(),
        folder / f'{service}-backup.plist': plistlib.dumps(backup).decode(),
    }


# Starting and stopping, on each system.


def _start(computer: Computer, places: Places) -> None:
    """Starts the service, or starts it again with what `current` now points at, and has it start with the computer."""
    service = places.edition.service
    if computer.system == 'linux':
        computer.do('systemctl', '--user', 'daemon-reload')
        computer.do('systemctl', '--user', 'enable', f'{service}.service', f'{service}-backup.timer')
        computer.do('systemctl', '--user', 'restart', f'{service}.service')
        computer.do('systemctl', '--user', 'start', f'{service}-backup.timer')
        return
    for file in places.service_files('mac'):
        _take_out(computer, file.stem)
        computer.do('launchctl', 'bootstrap', f'gui/{computer.uid}', str(file))


def _take_out(computer: Computer, label: str) -> None:
    """Takes a launchd agent out and waits until it is gone: the command comes back before the program has closed,
    and putting it in again too early fails. One that is not there, as the first time, is no failure."""
    computer.try_to('launchctl', 'bootout', f'gui/{computer.uid}/{label}')
    for _ in range(GONE_WITHIN):
        if computer.try_to('launchctl', 'print', f'gui/{computer.uid}/{label}')[0] != 0:
            return
        computer.wait(1.0)


def _stop(computer: Computer, places: Places) -> None:
    """Stops the service and no longer starts it with the computer. One that is not there is no failure."""
    service = places.edition.service
    if computer.system == 'linux':
        computer.try_to('systemctl', '--user', 'disable', '--now', f'{service}.service', f'{service}-backup.timer')
        return
    for file in places.service_files('mac'):
        _take_out(computer, file.stem)


def _runs(computer: Computer, places: Places, version: Path) -> str | None:
    """Starts the service with what `current` points at and waits until that very version answers. None when it
    does, or why not. Something else that answers on the port, or the version before still closing, is not it."""
    try:
        _start(computer, places)
    except InstallError as failed:
        return f'could not be started: {failed}'
    waited = 0.0
    while waited < computer.patience:
        if computer.answers(places.edition.port) == version.name:
            return None
        computer.wait(1.0)
        waited += 1.0
    return f'did not answer within {computer.patience:.0f} seconds'


# One version: the code of the last commit, its libraries, and the three programs that start it.


def _commit(computer: Computer) -> str:
    return computer.do('git', 'rev-parse', '--short=8', 'HEAD', at=computer.checkout).strip()


def _make_version(computer: Computer, places: Places) -> Path:
    """A new folder with the last commit's server, its libraries, and its programs. Nothing runs from it yet."""
    commit = _commit(computer)
    # One more than the highest there is of this commit: older ones are taken away, so counting them would not do.
    taken = [int(path.name.rpartition('-')[2]) for path in places.versions.glob(f'{commit}-*')]
    version = places.versions / f'{commit}-{max(taken, default=0) + 1}'
    version.mkdir(parents=True)
    archive = version / 'code.tar'
    computer.do('git', 'archive', '-o', str(archive), 'HEAD:src/server', *_PARTS, at=computer.checkout)
    computer.do('tar', '-xf', str(archive), '-C', str(version))
    archive.unlink()
    computer.do('uv', 'sync', '--frozen', '--no-dev', '--quiet', at=version)
    (version / 'bin').mkdir()
    for name, program in _PROGRAMS.items():
        _write_program(version / 'bin' / name, places, commit, program.replace('{port}', str(places.edition.port)))
    return version


def _write_program(file: Path, places: Places, commit: str, program: str) -> None:
    """A small shell program that reads the edition's settings, then this computer's secrets, and becomes `program`
    in its own version's folder. The secrets come last, so what the owner sets there wins."""
    file.write_text(
        '#!/bin/sh\n'
        'set -a\n'
        f'. "{places.settings}"\n'
        f'MARCEL_COMMIT={commit}\n'
        f'MARCEL_VERSION={file.parent.parent.name}\n'
        f'[ -f "{places.edition.secrets}" ] && . "{places.edition.secrets}"\n'
        'set +a\n'
        f'cd "{file.parent.parent}" || exit 1\n'
        f'{program}\n'
    )
    file.chmod(0o755)


def _write_settings(places: Places) -> None:
    edition = places.edition
    places.settings.write_text(
        f'MARCEL_DATA_DIR="{edition.data}"\n'
        f'MARCEL_BACKUP_DIR="{edition.backups}"\n'
        f'MARCEL_SECRETS_FILE="{edition.secrets}"\n'
        f'MARCEL_PUBLIC_URL="{edition.address}"\n'
        f'MARCEL_PUSH_TOPIC="{edition.app_id}"\n'
    )


def _write_command(places: Places) -> None:
    """The owner's own command: `<service> members ...` and `<service> backup`, with the version that runs."""
    places.command.parent.mkdir(parents=True, exist_ok=True)
    places.command.write_text(
        '#!/bin/sh\n'
        'case "$1" in\n'
        f'  members|backup) program="$1"; shift; exec "{places.current}/bin/$program" "$@" ;;\n'
        f'  *) echo "Use: {places.edition.service} members ... or {places.edition.service} backup" >&2; exit 2 ;;\n'
        'esac\n'
    )
    places.command.chmod(0o755)


def _make_folders(places: Places) -> None:
    """The data, the copies and the secrets file, when they are not there yet. What is there is left as it is."""
    edition = places.edition
    edition.data.mkdir(mode=0o700, parents=True, exist_ok=True)
    edition.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not edition.secrets.exists():
        edition.secrets.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        edition.secrets.touch(mode=0o600)
        edition.secrets.write_text(SECRETS_SAY.format(command=edition.command))


def _point_at(places: Places, version: Path) -> None:
    """`current` is this version from now on, at once: there is no moment without one."""
    new = places.program / 'current.new'
    new.unlink(missing_ok=True)
    new.symlink_to(version)
    new.replace(places.current)


# Before anything changes.


def _check(computer: Computer, places: Places) -> None:
    if computer.try_to('uv', '--version')[0] != 0:
        raise InstallError(
            'uv is not installed, and Marcel needs it: see https://docs.astral.sh/uv/ and install again.'
        )
    if places.running_version() is None and computer.answers(places.edition.port) is not None:
        raise InstallError(
            f'Something else answers on port {places.edition.port} already, so {places.edition.service} cannot '
            'have it. Stop that first, or give this edition another port.'
        )
    changed = computer.do('git', 'status', '--porcelain', '--', 'src/server', at=computer.checkout).strip()
    if changed:
        computer.say('Changes in src/server that are not committed are not installed: the last commit is.')


def _yes(computer: Computer, question: str) -> bool:
    if computer.ask is None:
        raise InstallError(f'{question} Nobody is there to answer, so nothing was installed.')
    return computer.ask(f'{question} Type yes to go on: ').strip().lower() == 'yes'


def _ask_first(computer: Computer, places: Places, version: Path) -> str:
    """For an edition that holds something real: asks before it installs another branch than main, and again when
    the way the data is kept has changed; and always makes a copy of the data first. Gives where that copy is,
    empty when there was nothing to copy yet."""
    branch = computer.do('git', 'rev-parse', '--abbrev-ref', 'HEAD', at=computer.checkout).strip()
    if branch != 'main' and not _yes(computer, f'This installs the branch {branch}, not main.'):
        raise InstallError('Nothing was installed.')
    running = places.running_version()
    if running is None:
        return ''
    before, after = _data_form(running), _data_form(version)
    if before != after and not _yes(
        computer, f'The way the data is kept changes (from {before} to {after}): going back needs the copy.'
    ):
        raise InstallError('Nothing was installed.')
    made = computer.do(str(version / 'bin' / 'backup')).strip()
    computer.say(made)
    # The backup's one line: "Backed up to <folder>, files: <how many>".
    return made.removeprefix('Backed up to ').rpartition(', files')[0]


def _data_form(version: Path) -> str:
    file = version / 'data-form'
    return file.read_text().strip() if file.exists() else 'not known'


# The first member.


def _first_member(computer: Computer, places: Places, version: Path) -> bool:
    """Adds the owner when the family is still empty: the server does not start without a member. Whether it did."""
    if (places.edition.data / 'family.json').exists():
        return False
    name = computer.owner.strip()
    if not name and computer.ask is not None:
        name = computer.ask('Your name, as Marcel will call you: ').strip()
    if not name:
        raise InstallError(f'Say who the first member is: {places.edition.command} OWNER="<your name>"')
    # What this prints is not shown: the link to pair with comes at the end, with its code to scan.
    computer.do(str(version / 'bin' / 'members'), 'add', name, '--role', 'owner')
    return True


def _how_to_pair(computer: Computer, places: Places, added: bool) -> None:
    """Last of all. For a new family: the link that pairs the owner's first device, in a terminal also as a code
    to scan. For a family that was there: the command that gives such a link."""
    members = str(places.current / 'bin' / 'members')
    if not added:
        computer.say(f'To pair a device: {places.command} members another-phone <member>')
        computer.say(f'Who the members are: {places.command} members list')
        return
    owner = computer.do(members, 'list').partition(':')[0].strip()
    computer.show([members, 'another-phone', owner])


def _lingering(computer: Computer) -> None:
    """On Linux a user's services stop when they log out, unless lingering is on. Only said: turning it on is
    the owner's to do."""
    if computer.system != 'linux':
        return
    code, shown = computer.try_to('loginctl', 'show-user', computer.user, '--property=Linger')
    if code != 0 or 'Linger=yes' not in shown:
        computer.say(
            'Marcel stops when you log out of this computer, and does not start with it. To keep it running: '
            f'sudo loginctl enable-linger {computer.user}'
        )


# The two commands.


def install(computer: Computer, edition: Edition) -> None:
    places = Places(edition, computer.home)
    _check(computer, places)
    before = places.running_version()
    _make_folders(places)
    places.program.mkdir(parents=True, exist_ok=True)
    places.versions.mkdir(exist_ok=True)
    _write_settings(places)
    version = _make_version(computer, places)
    try:
        copy = _ask_first(computer, places, version) if edition.asks else ''
        added = _first_member(computer, places, version)
    except InstallError:
        shutil.rmtree(version)
        raise
    _point_at(places, version)
    for file, content in places.service_files(computer.system).items():
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
    _write_command(places)
    why_not = _runs(computer, places, version)
    if why_not is not None:
        _go_back(computer, places, Failed(version, why_not, before, copy))
    for old in places.versions.iterdir():
        if old not in (version, before):
            shutil.rmtree(old)
    computer.say(f'{edition.service} runs version {version.name} at {edition.address}.')
    computer.say(f'Its data is in {edition.data}, the copies in {edition.backups}, its secrets in {edition.secrets}.')
    _lingering(computer)
    _how_to_pair(computer, places, added)


@dataclass(frozen=True)
class Failed:
    """A new version that does not run. `why`: in words. `before`: the version that ran until now, if any.
    `copy`: where the copy of the data is that was made first, empty when none was."""

    version: Path
    why: str
    before: Path | None
    copy: str


def _go_back(computer: Computer, places: Places, failed: Failed) -> None:
    """The new version does not run: the one before runs again, or without one, nothing runs. And nothing runs when
    the new one changed the way the data is kept: the one before is not started on data it may not know. Always an
    error."""
    service, before = places.edition.service, failed.before
    log = f'journalctl --user -u {service} -n 30' if computer.system == 'linux' else str(places.log)
    said = f'Version {failed.version.name} {failed.why}'
    if before is None or not before.is_dir():
        _stop(computer, places)
        raise InstallError(f'{said}, and there is none before it, so {service} is stopped. Why: {log}')
    _point_at(places, before)
    was, now = _data_form(before), _data_form(failed.version)
    if was != now:
        _stop(computer, places)
        copy = f'the copy in {failed.copy}' if failed.copy else 'a copy from before this install; none was made now'
        raise InstallError(
            f'{said}. It keeps the data in another way (from {was} to {now}) and may have changed it, so the '
            f'version before it, {before.name}, was not started and {service} is stopped. To go back: put {copy} '
            f'back in {places.edition.data}, then install the commit {before.name.rpartition("-")[0]} again. Why: {log}'
        )
    back = 'runs again' if _runs(computer, places, before) is None else 'was started again but does not answer'
    raise InstallError(f'{said}. The version before it, {before.name}, {back}. Why: {log}')


def uninstall(computer: Computer, edition: Edition) -> None:
    places = Places(edition, computer.home)
    _stop(computer, places)
    for file in places.service_files(computer.system):
        file.unlink(missing_ok=True)
    if computer.system == 'linux':
        computer.try_to('systemctl', '--user', 'daemon-reload')
    shutil.rmtree(places.program, ignore_errors=True)
    places.command.unlink(missing_ok=True)
    computer.say(f'{edition.service} is taken away.')
    computer.say(f'Still there: its data in {edition.data}, the copies in {edition.backups}, {edition.secrets}.')


# This computer.


def _run(command: Sequence[str], at: Path | None) -> tuple[int, str]:
    try:
        done = subprocess.run(command, cwd=at, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return 127, f'{command[0]} is not on this computer'
    return done.returncode, done.stdout + done.stderr


def _answers(port: int) -> str | None:
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=2) as answer:
            said = json.loads(answer.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return str(said.get('version', '')) if isinstance(said, dict) else ''


def this_computer(checkout: Path) -> Computer:
    return Computer(
        system='mac' if sys.platform == 'darwin' else 'linux',
        home=Path.home(),
        checkout=checkout,
        run=_run,
        show=lambda command: subprocess.run(command, check=False).returncode,
        answers=_answers,
        ask=input if sys.stdin.isatty() else None,
        say=lambda line: print(line, flush=True),  # noqa: T201  (printing is the point: the owner reads it)
        owner=os.environ.get('OWNER', ''),
        user=os.environ.get('USER', ''),
        uid=os.getuid(),
    )


def main(argv: Sequence[str], computer: Computer | None = None) -> int:
    """`argv`: install or uninstall, then the edition's file."""
    if len(argv) != 2 or argv[0] not in ('install', 'uninstall'):
        sys.stderr.write('Use: python -m factory.install install|uninstall <the edition file>\n')
        return 2
    file = Path(argv[1]).resolve()
    computer = computer or this_computer(file.parents[2])
    try:
        edition = Edition.read(file, computer.home)
        if argv[0] == 'install':
            install(computer, edition)
        else:
            uninstall(computer, edition)
    except InstallError as stopped:
        computer.say(f'Not done: {stopped}')
        return 1
    return 0


if __name__ == '__main__':  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
