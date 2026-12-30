"""The names an app is built with, from the edition's settings file (src/editions/<edition>.env).

Nothing about an edition is written in the code or in an Xcode project: the build is given a small file of settings
made here, and the app reads its names from its own Info.plist.

    python3 edition.py xcconfig <edition> <file>    write the settings file Xcode is given (-xcconfig)
    python3 edition.py value <edition> <setting>    print one setting, such as MARCEL_APP_ID
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

EDITIONS = Path(__file__).resolve().parents[2] / 'editions'
# What Xcode reads in its own way in a settings file: a comment, another setting, the end of a line, quotes.
NOT_AS_WRITTEN = ('//', '$(', '${', ';', '"', '\\')
SHAPES = {
    'MARCEL_APP_NAME': r'[^\s].*',
    'MARCEL_APP_ID': r'[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+',
    'MARCEL_LINK_SCHEME': r'[a-z][a-z0-9+.-]*',
    'MARCEL_APP_ICON': r'[a-z0-9-]+',
    'MARCEL_APPLE_TEAM': r'[A-Z0-9]{10}',
}
# An address may hold `//`, once, after its scheme: xcconfig() writes it the way Xcode's settings files need.
ADDRESS = r'https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9._~/-]*)?'


class Refused(Exception):
    """Why no names can be given, in one sentence."""


def read(edition: str, folder: Path = EDITIONS) -> dict[str, str]:
    """Every setting of an edition, as written in its file."""
    file = folder / f'{edition}.env'
    if not re.fullmatch(r'[A-Za-z0-9_-]+', edition) or not file.is_file():
        raise Refused(f'EDITION is "{edition}": there is no {folder.name}/{edition}.env')
    settings = {}
    for line in file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            settings[key.strip()] = value.strip()
    return settings


def names(settings: dict[str, str]) -> dict[str, str]:
    """What tells one edition's app from another's, under the names the Xcode projects use."""
    for key, shape in SHAPES.items():
        value = settings.get(key, '')
        if not value:
            raise Refused(f'The edition has no {key}.')
        if not re.fullmatch(shape, value) or any(sign in value for sign in NOT_AS_WRITTEN):
            raise Refused(f'{key} is "{value}", which an app cannot be built with.')
    address = settings.get('MARCEL_SERVER_ADDRESS', '')
    if not address:
        raise Refused('The edition has no MARCEL_SERVER_ADDRESS.')
    if not re.fullmatch(ADDRESS, address) or address.count('//') != 1:
        raise Refused(f'MARCEL_SERVER_ADDRESS is "{address}", which is not the address of a server.')
    app_id = settings['MARCEL_APP_ID']
    return {
        'MARCEL_BUNDLE_ID': app_id,
        'MARCEL_APP_GROUP': f'group.{app_id}',
        'MARCEL_KEYCHAIN_SERVICE': f'{app_id}.app-token',
        'MARCEL_URL_SCHEME': settings['MARCEL_LINK_SCHEME'],
        'MARCEL_DISPLAY_NAME': settings['MARCEL_APP_NAME'],
        'MARCEL_ICON': f'Icon-{settings["MARCEL_APP_ICON"]}',
        'MARCEL_SERVER_ADDRESS': address,
        'DEVELOPMENT_TEAM': settings['MARCEL_APPLE_TEAM'],
    }


def xcconfig(names: dict[str, str]) -> str:
    lines = ['// Made by src/apps/scripts/edition.py from src/editions/. Do not change it here.']
    # `//` starts a comment in such a file; `/$()/` is two slashes with an empty setting between them.
    return '\n'.join(lines + [f'{key} = {value.replace("//", "/$()/")}' for key, value in names.items()]) + '\n'


def main(arguments: list[str], folder: Path = EDITIONS) -> int:
    try:
        if len(arguments) == 3 and arguments[0] == 'xcconfig':
            text, out = xcconfig(names(read(arguments[1], folder))), Path(arguments[2])
            if not out.exists() or out.read_text() != text:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(text)
            return 0
        if len(arguments) == 3 and arguments[0] == 'value':
            settings = read(arguments[1], folder)
            both = {**settings, **names(settings)}
            if arguments[2] not in both:
                raise Refused(f'The edition has no {arguments[2]}.')
            print(both[arguments[2]])
            return 0
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
