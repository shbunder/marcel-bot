"""Puts the Mac app in Applications, or takes it away: `make install-mac-app` and `make uninstall-mac-app`.

    python3 install.py ask <edition>                      asks what must be asked, before anything is built
    python3 install.py install <the built app> <edition>  after `ask`; by itself it asks too
    python3 install.py uninstall <edition>

It goes to /Applications, or to Applications in your own folder when this user may not write there. Installing again
replaces the app where it already is and keeps its data. Only an app with this edition's own id is ever replaced or
removed: another app that happens to have the same name stays where it is. Taking the app away leaves its data.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import edition as editions  # noqa: E402  (src/apps/scripts/edition.py)

THE_REAL_ONE = 'family'
MAIN = 'main'


class Stop(Exception):
    """Why nothing was done, in plain words."""


def places(home: Path | None = None) -> list[Path]:
    """Where an app may be installed, the shared place first."""
    return [Path('/Applications'), (home or Path.home()) / 'Applications']


def app_id(app: Path) -> str | None:
    """The id an app says it has; None for a folder that is no app."""
    try:
        with open(app / 'Contents' / 'Info.plist', 'rb') as info:
            return plistlib.load(info).get('CFBundleIdentifier')
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None


def program(app: Path) -> Path | None:
    """The program inside an app."""
    try:
        with open(app / 'Contents' / 'Info.plist', 'rb') as info:
            name = plistlib.load(info).get('CFBundleExecutable')
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None
    return app / 'Contents' / 'MacOS' / name if name else None


def installed(name: str, own_id: str, where: list[Path]) -> list[Path]:
    """The copies of this edition's app that are installed."""
    return [folder / name for folder in where if app_id(folder / name) == own_id]


def choose(name: str, own_id: str, where: list[Path], may_write: Callable[[Path], bool]) -> Path:
    """Where the app goes: where it already is, else the first place this user may write to."""
    already = installed(name, own_id, where)
    if already:
        return already[0]
    for folder in where[:-1]:
        if folder.is_dir() and may_write(folder):
            return folder / name
    return where[-1] / name


def running(app: Path, list_programs: Callable[[], str]) -> list[int]:
    """The process ids of this app, started from exactly this place."""
    inside = program(app)
    if inside is None:
        return []
    found = []
    for line in list_programs().splitlines():
        pid, _, command = line.strip().partition(' ')
        if pid.isdigit() and (command == str(inside) or command.startswith(str(inside) + ' ')):
            found.append(int(pid))
    return found


def list_programs() -> str:
    return subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True, check=True).stdout


def stop(app: Path, programs: Callable[[], str] = list_programs, kill: Callable[[int, int], None] = os.kill,
         wait: Callable[[float], None] = time.sleep) -> bool:
    """Asks the running app to close, and waits until it has. True when it was running."""
    pids = running(app, programs)
    for pid in pids:
        try:
            kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(50):
        if not running(app, programs):
            break
        wait(0.1)
    else:
        raise Stop(f'{app.name} is open and did not close. Close it, then run this again.')
    return bool(pids)


def branch() -> str:
    result = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ''


def may_install(edition: str, on_branch: str, ask: Callable[[str], str] | None) -> None:
    """The real Marcel from another branch than main: asks first. No one to ask: it stops."""
    if edition != THE_REAL_ONE or on_branch == MAIN:
        return
    question = (f'You are on the branch "{on_branch}", not on main. Install the real Marcel from it? '
                'Type yes to go on: ')
    if ask is None or ask(question).strip().lower() != 'yes':
        raise Stop('Nothing was installed. For the test Marcel, add EDITION=test.')


def install(built: Path, edition: str, where: list[Path] | None = None, may_write: Callable[[Path], bool] | None = None,
            on_branch: str | None = None, ask: Callable[[str], str] | None = None, asked: bool = False,
            stop_app: Callable[[Path], bool] = stop, say: Callable[[str], None] = print) -> Path:
    own_id = editions.names(editions.read(edition))['MARCEL_BUNDLE_ID']
    if app_id(built) != own_id:
        raise Stop(f'{built} is not the app of the edition "{edition}" ({own_id}). Nothing was installed.')
    if not asked:
        may_install(edition, branch() if on_branch is None else on_branch, ask)
    where = where or places()
    target = choose(built.name, own_id, where, may_write or (lambda folder: os.access(folder, os.W_OK)))
    if target.exists() and app_id(target) != own_id:
        raise Stop(f'There is already another app called {target.name} in {target.parent}. It is not this Marcel, '
                   'so it stays. Nothing was installed.')
    target.parent.mkdir(parents=True, exist_ok=True)
    fresh = target.with_name('.' + target.name + '.new')
    if fresh.exists():
        shutil.rmtree(fresh)
    shutil.copytree(built, fresh, symlinks=True)
    was_open = target.exists() and stop_app(target)
    if target.exists():
        shutil.rmtree(target)
    fresh.rename(target)
    say(f'{target.stem} is in {target.parent}.' + (' It was open, so it was closed: open it again.' if was_open else ''))
    return target


def uninstall(edition: str, where: list[Path] | None = None, stop_app: Callable[[Path], bool] = stop,
              say: Callable[[str], None] = print) -> list[Path]:
    settings = editions.read(edition)
    own_id, name = editions.names(settings)['MARCEL_BUNDLE_ID'], settings['MARCEL_APP_NAME'] + '.app'
    found = installed(name, own_id, where or places())
    for app in found:
        stop_app(app)
        shutil.rmtree(app)
        say(f'{app.stem} is gone from {app.parent}. Its data stays on this Mac.')
    if not found:
        say(f'{settings["MARCEL_APP_NAME"]} is not installed.')
    return found


def main(arguments: list[str]) -> int:
    ask = input if sys.stdin.isatty() else None
    asked = '--asked' in arguments
    arguments = [argument for argument in arguments if argument != '--asked']
    try:
        if len(arguments) == 2 and arguments[0] == 'ask':
            editions.read(arguments[1])
            may_install(arguments[1], branch(), ask)
            return 0
        if len(arguments) == 3 and arguments[0] == 'install':
            install(Path(arguments[1]), arguments[2], ask=ask, asked=asked)
            return 0
        if len(arguments) == 2 and arguments[0] == 'uninstall':
            uninstall(arguments[1])
            return 0
    except (Stop, editions.Refused) as why:
        print(why, file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
