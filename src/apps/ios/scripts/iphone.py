"""Puts the iPhone app on an iPhone this Mac can reach: `make install-iphone-app`, from the top folder.

    1. asks first, for the real Marcel from another branch than main;
    2. finds the iPhone, by cable or over the home network, and stops with what to do when there is none, when it
       cannot be reached, or when Developer Mode is off;
    3. builds the edition's app from the branch you are on, signed by Xcode with the edition's Apple team
       (MARCEL_APPLE_TEAM in src/editions/);
    4. checks that what was built is that edition's app and nothing else, and installs it. Installing again updates
       it; the sign-in stays.

    python3 iphone.py <edition>          IPHONE="<its name>" in the environment says which iPhone, when more
                                         than one is in reach

It only ever installs the app of the edition it was asked for: a build with another identity is refused before it
reaches the phone, so the two Marcels never touch each other. See src/apps/ios/README.md, "On an iPhone".
"""

from __future__ import annotations

import json
import plistlib
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

IOS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(IOS.parent / 'scripts'))
import edition as editions  # noqa: E402  (src/apps/scripts/edition.py)

WORK = IOS / '.build' / 'iphone'
THE_REAL_ONE = 'family'
MAIN = 'main'

Run = Callable[[Sequence[str]], 'subprocess.CompletedProcess[str]']


def run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True)


class Stop(Exception):
    """Stops the command with one plain message."""


# What to do, in plain words. Each ends with what to run then.
COMMAND = 'make install-iphone-app'
AGAIN = 'Then run `make install-iphone-app` again.'
NO_IPHONE = (
    'No iPhone found. Connect your iPhone to this Mac with a cable, unlock it, and tap "Trust" if it asks. '
    'After that first time it also works over the home network, as long as the iPhone is unlocked and on the same '
    'Wi-Fi as this Mac. ' + AGAIN
)
CANNOT_REACH = (
    '{name} is known to this Mac but cannot be reached now. Unlock it and connect it with a cable, or put it on the '
    'same Wi-Fi as this Mac and keep it unlocked. ' + AGAIN
)
DEVELOPER_MODE = (
    'Developer Mode is off on {name}, so it takes no app from this Mac. On the iPhone: Settings, Privacy & Security, '
    'Developer Mode, turn it on, restart the iPhone and confirm with "Turn On" after it starts. ' + AGAIN
)
SEVERAL = (
    'More than one iPhone is in reach of this Mac: {names}. Nothing was installed. Say which one: '
    'make install-iphone-app IPHONE="{first}"'
)
NO_SUCH_IPHONE = (
    'This Mac knows no iPhone called "{named}". It knows: {names}. Nothing was installed. Give the name as it is '
    'written there.'
)
SAME_NAME = (
    'More than one iPhone is called "{named}". Nothing was installed. Give its id instead: {ids}.'
)
LOCKED = 'Your iPhone is locked. Unlock it and keep it unlocked until the command is done. ' + AGAIN
NOT_SIGNED_IN = (
    'Xcode cannot sign the app for the iPhone: it is not signed in to the Apple account of the team in '
    'MARCEL_APPLE_TEAM (src/editions/), or Apple asks for something first. Open Xcode, Settings, Accounts, and sign '
    'in with that Apple account; then open the Apple Developer website and accept any new agreement it shows. ' + AGAIN
)


@dataclass(frozen=True)
class IPhone:
    id: str
    name: str
    reachable: bool
    developer_mode: bool


def iphones(devices_json: dict) -> list[IPhone]:
    """The real iPhones paired with this Mac, from `devicectl list devices --json-output`. Simulators do not count."""
    found = []
    for device in devices_json.get('result', {}).get('devices', []):
        properties = device.get('properties', {})
        hardware = properties.get('hardware') or device.get('hardwareProperties', {})
        if hardware.get('reality') != 'physical' or hardware.get('deviceType') != 'iPhone':
            continue
        connection = properties.get('connection') or device.get('connectionProperties', {})
        if connection.get('pairingState') != 'paired':
            continue
        state = connection.get('state') or connection.get('tunnelState', '')
        details = device.get('deviceProperties', {})
        found.append(
            IPhone(
                id=device.get('identifier', ''),
                name=details.get('name') or hardware.get('marketingName', 'Your iPhone'),
                reachable=state not in ('unavailable', 'disconnected', ''),
                developer_mode=details.get('developerModeStatus', 'enabled') != 'disabled',
            )
        )
    return found


def is_called(phone: IPhone, named: str) -> bool:
    """By its name or its id. iOS writes the apostrophe in "Ann’s iPhone" curled, and a keyboard types it straight."""
    return named.replace('’', "'") in (phone.name.replace('’', "'"), phone.id)


def named_one(found: list[IPhone], named: str) -> IPhone:
    """The iPhone the person named, by its name or its id. Never another one in its place."""
    mine = [phone for phone in found if is_called(phone, named)]
    if not mine:
        raise Stop(NO_SUCH_IPHONE.format(named=named, names=', '.join(phone.name for phone in found)))
    if len(mine) > 1:
        raise Stop(SAME_NAME.format(named=named, ids=', '.join(phone.id for phone in mine)))
    return mine[0]


def choose(found: list[IPhone], named: str = '') -> IPhone:
    """The iPhone to install on, or the reason there is none. In a family more than one iPhone can be in reach of one
    Mac: the app goes to the one the person named, and without a name only when exactly one is ready. It never
    lands on a phone by being the first in a list."""
    if not found:
        raise Stop(NO_IPHONE)
    if named:
        phone = named_one(found, named)
        if not phone.reachable:
            raise Stop(CANNOT_REACH.format(name=phone.name))
        if not phone.developer_mode:
            raise Stop(DEVELOPER_MODE.format(name=phone.name))
        return phone
    reachable = [phone for phone in found if phone.reachable]
    if not reachable:
        raise Stop(CANNOT_REACH.format(name=found[0].name))
    ready = [phone for phone in reachable if phone.developer_mode]
    if not ready:
        raise Stop(DEVELOPER_MODE.format(name=reachable[0].name))
    if len(ready) > 1:
        raise Stop(SEVERAL.format(names=', '.join(phone.name for phone in ready), first=ready[0].name))
    return ready[0]


WAKE_SECONDS = 30
"""How long an iPhone on the home network gets to bring its connection up."""


def listed(runner: Run) -> list[IPhone]:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / 'devices.json'
        result = runner(['xcrun', 'devicectl', 'list', 'devices', '--json-output', str(out)])
        if result.returncode != 0 or not out.exists():
            raise Stop(NO_IPHONE)
        return iphones(json.loads(out.read_text()))


def find_iphone(runner: Run = run, named: str = '') -> IPhone:
    """The iPhone to install on. Over Wi-Fi devicectl lists a paired iPhone as disconnected until something asks for
    it, so each one that is not connected is asked for its details first, which brings its connection up. With a
    name, only that one is asked."""
    found = listed(runner)
    meant = [phone for phone in found if not named or is_called(phone, named)]
    asleep = [phone for phone in meant if not phone.reachable]
    if asleep and len(asleep) == len(meant):
        woken = [
            runner(['xcrun', 'devicectl', 'device', 'info', 'details', '--device', phone.id, '--quiet', '--timeout',
                    str(WAKE_SECONDS)]).returncode == 0
            for phone in asleep
        ]
        if any(woken):
            found = listed(runner)
    return choose(found, named)


def identities(app: Path) -> list[str]:
    """The bundle ids of a built app and of every extension in it."""
    ids = [plistlib.loads((app / 'Info.plist').read_bytes())['CFBundleIdentifier']]
    for extension in sorted((app / 'PlugIns').glob('*.appex')):
        ids.append(plistlib.loads((extension / 'Info.plist').read_bytes())['CFBundleIdentifier'])
    return ids


def only_this_edition(app: Path, own_id: str) -> None:
    """Refuses a build that is not this edition's app through and through: the other Marcel is never touched."""
    ids = identities(app)
    # An extension's id is the app's with one more word, as in `<id>.widget`. The test Marcel's own id is the real
    # one's with more words too, so "begins with" alone would take one edition's extension for the other's.
    def of_this_app(extension: str) -> bool:
        return extension.startswith(own_id + '.') and '.' not in extension[len(own_id) + 1:]

    wrong = [i for i in ids[1:] if not of_this_app(i)]
    if wrong or ids[0] != own_id:
        raise Stop(f'What was built is not this edition\'s app ({", ".join(ids)}), so it is not installed. '
                   'Nothing changed.')


def install_failure(output: str) -> str:
    """The plain sentence for what `devicectl device install app` said."""
    lowered = output.lower()
    if 'locked' in lowered:
        return LOCKED
    if 'developer mode' in lowered:
        return DEVELOPER_MODE.format(name='your iPhone')
    if 'unavailable' in lowered or 'not connected' in lowered or 'timed out' in lowered:
        return CANNOT_REACH.format(name='Your iPhone')
    return 'The iPhone did not take the app. What it said:\n' + output.strip() + '\n' + AGAIN


def build_failure(output: str) -> str:
    lowered = output.lower()
    if any(words in lowered for words in ('no account', 'not signed in', 'sign in', 'agreement', 'no profiles')):
        return NOT_SIGNED_IN
    return 'The app did not build. The last lines Xcode wrote:\n' + '\n'.join(output.strip().splitlines()[-25:])


def branch(runner: Run = run) -> str:
    result = runner(['git', 'rev-parse', '--abbrev-ref', 'HEAD'])
    return result.stdout.strip() if result.returncode == 0 else ''


def may_install(edition: str, on_branch: str, ask: Callable[[str], str] | None) -> None:
    """The real Marcel from another branch than main: asks first. No one to ask: it stops."""
    if edition != THE_REAL_ONE or on_branch == MAIN:
        return
    question = (f'You are on the branch "{on_branch}", not on main. Install the real Marcel from it? '
                'Type yes to go on: ')
    if ask is None or ask(question).strip().lower() != 'yes':
        raise Stop('Nothing was installed. For the test Marcel, add EDITION=test.')


def build(edition: str, out: Path = WORK, runner: Run = run) -> Path:
    """The edition's app for an iPhone, from this copy of the code, signed by Xcode with the edition's team. Xcode may
    register the app's identity with Apple the first time (`-allowProvisioningUpdates`)."""
    settings = out / f'edition-{edition}.xcconfig'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(editions.xcconfig(editions.names(editions.read(edition))))
    products = out / f'products-{edition}'
    result = runner([
        'xcodebuild', 'build', '-quiet', '-project', str(IOS / 'Marcel.xcodeproj'), '-target', 'Marcel',
        '-sdk', 'iphoneos', '-configuration', 'Debug', '-xcconfig', str(settings),
        # What the link brings from outside, at the versions written beside the project and at no other.
        '-disableAutomaticPackageResolution',
        '-allowProvisioningUpdates', f'SYMROOT={products}', f'OBJROOT={out / f"objects-{edition}"}',
        'SWIFT_ENABLE_EXPLICIT_MODULES=NO', 'COMPILER_INDEX_STORE_ENABLE=NO',
    ])  # fmt: skip
    app = products / 'Debug-iphoneos' / 'Marcel.app'
    if result.returncode != 0 or not app.exists():
        raise Stop(build_failure(result.stdout + result.stderr))
    return app


def install(phone: IPhone, app: Path, own_id: str, runner: Run = run) -> None:
    only_this_edition(app, own_id)
    result = runner(['xcrun', 'devicectl', 'device', 'install', 'app', '--device', phone.id, str(app)])
    if result.returncode != 0:
        raise Stop(install_failure(result.stdout + result.stderr))


def for_the_edition(advice: str, edition: str) -> str:
    """The advice with the edition in every command it names: run without one, the command installs the real Marcel."""
    return advice if edition == THE_REAL_ONE else advice.replace(COMMAND, f'{COMMAND} EDITION={edition}')


THIS_MAC = ('127.0.0.1', 'localhost', '::1')


def cannot_reach_its_server(settings: dict[str, str]) -> str | None:
    """One line for an edition whose server is this Mac itself: a phone cannot reach that address."""
    address = settings.get('MARCEL_SERVER_ADDRESS', '')
    if urlparse(address).hostname not in THIS_MAC:
        return None
    return (f'This edition looks for its server at {address}, which is this Mac itself: the iPhone cannot reach '
            'that. On the phone, sign in with a pairing link or an address of a server it can reach.')


def main(argv: Sequence[str], runner: Run = run, ask: Callable[[str], str] | None = None,
         say: Callable[[str], None] = print, named: str = '') -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    edition = argv[0]
    try:
        settings = editions.read(edition)
        own_id, name = editions.names(settings)['MARCEL_BUNDLE_ID'], settings['MARCEL_APP_NAME']
        may_install(edition, branch(runner), ask)
        phone = find_iphone(runner, named)
        say(f'iPhone: {phone.name}')
        say(f'Building {name} from the branch you are on. The first time takes a few minutes.')
        install(phone, build(edition, runner=runner), own_id, runner)
    except (Stop, editions.Refused) as stop:
        print(for_the_edition(str(stop), edition), file=sys.stderr)
        return 1
    say(f'{name} is on {phone.name}.')
    note = cannot_reach_its_server(settings)
    if note:
        say(note)
    return 0


if __name__ == '__main__':
    import os

    sys.exit(main(sys.argv[1:], ask=input if sys.stdin.isatty() else None, named=os.environ.get('IPHONE', '').strip()))
