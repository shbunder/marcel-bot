"""The real Marcel and the test Marcel share nothing: no identity of the app, the widget or the share extension, no App
Group, no Keychain service, no link scheme or URL name, no name on the home screen or icon. And every one of those
names comes from the edition's settings file (src/editions/), none from the Xcode project or the code.

Reads the names the way Xcode does: the project's own settings, with over them the settings the build is given for an
edition (src/apps/scripts/edition.py), then every `$(...)` in the targets' settings, the entitlements and the
Info.plists filled in. `xcodebuild -showBuildSettings` gives the same, but takes a minute.
"""

from __future__ import annotations

import fnmatch
import json
import plistlib
import re
import sys
import unittest
from pathlib import Path

IOS = Path(__file__).resolve().parents[1]
APPS = IOS.parent
sys.path.insert(0, str(APPS / 'scripts'))
import edition as editions  # noqa: E402  (src/apps/scripts/edition.py)

PROJECT = IOS / 'Marcel.xcodeproj' / 'project.pbxproj'
EDITIONS = ('family', 'test')
TARGETS = ('Marcel', 'MarcelWidgetExtension', 'MarcelShareExtension')
# The folder whose files each target is built from (its synchronized group).
FOLDERS = {'Marcel': 'Marcel/App', 'MarcelWidgetExtension': 'Marcel/WidgetExtension',
           'MarcelShareExtension': 'Marcel/ShareExtension'}
LANGUAGES = ('en', 'nl')
ICON_SIZES = ('20x20@2x', '20x20@3x', '29x29@2x', '29x29@3x', '40x40@2x', '40x40@3x', '60x60@2x', '60x60@3x')


def settings_blocks(text: str) -> dict[str, dict[str, str]]:
    """Each build configuration's settings, by its id."""
    blocks = {}
    block = r'(\w+) /\* \w+ \*/ = \{\s*isa = XCBuildConfiguration;\s*buildSettings = \{(.*?)\n\t\t\t\};'
    for match in re.finditer(block, text, re.S):
        values = {}
        for line in match.group(2).splitlines():
            found = re.match(r'\s*([A-Za-z_]+) = (.*);$', line)
            if found:
                values[found.group(1)] = found.group(2).strip().strip('"')
        blocks[match.group(1)] = values
    return blocks


def configuration_lists(text: str) -> dict[str, list[str]]:
    """The build configurations of the project and of each target, by name ("Marcel" for both the project and the app
    is told apart as "project")."""
    lists = {}
    owner = r'/\* Build configuration list for (PBXProject|PBXNativeTarget) "(\w+)" \*/ = \{\s*'
    configurations = r'isa = XCConfigurationList;\s*buildConfigurations = \((.*?)\);'
    for match in re.finditer(owner + configurations, text, re.S):
        name = 'project' if match.group(1) == 'PBXProject' else match.group(2)
        lists[name] = re.findall(r'(\w+) /\*', match.group(3))
    return lists


def expand(value: str, settings: dict[str, str]) -> str:
    for _ in range(5):
        value = re.sub(r'\$\((\w+)\)', lambda m: settings.get(m.group(1), m.group(0)), value)
    return value


def given(name: str) -> dict[str, str]:
    """The settings the build is given for an edition."""
    return editions.names(editions.read(name))


def edition(name: str, configuration: int = 0) -> dict[str, dict[str, str]]:
    """Each target's settings, as Xcode resolves them for one edition: project, then target, then the settings given
    on the command line. `configuration`: 0 is Debug, 1 Release."""
    text = PROJECT.read_text()
    blocks, lists = settings_blocks(text), configuration_lists(text)
    resolved = {}
    for target in TARGETS:
        settings = {**blocks[lists['project'][configuration]], **blocks[lists[target][configuration]], **given(name)}
        resolved[target] = {key: expand(value, settings) for key, value in settings.items()}
    return resolved


def plist(path: Path, settings: dict[str, str]):
    """A plist from the repository, with its `$(...)` filled in as the build fills them in."""
    return plistlib.loads(expand(path.read_text(), settings).encode())


def names(name: str) -> dict[str, set[str]]:
    """Everything that tells one edition apart, from what its build is given."""
    targets = edition(name)
    app = targets['Marcel']
    info = plist(IOS / app['INFOPLIST_FILE'], app)
    groups, ids = set(), set()
    for settings in targets.values():
        ids.add(settings['PRODUCT_BUNDLE_IDENTIFIER'])
        groups |= set(
            plist(IOS / settings['CODE_SIGN_ENTITLEMENTS'], settings)['com.apple.security.application-groups']
        )
        groups.add(plist(IOS / settings['INFOPLIST_FILE'], settings)['MarcelAppGroup'])
    url_types = info['CFBundleURLTypes']
    return {
        'identity': ids,
        'app group': groups,
        'keychain service': {info['MarcelKeychainService']},
        'url name': {t['CFBundleURLName'] for t in url_types}
        | {s for t in url_types for s in t['CFBundleURLSchemes']}
        | {info['MarcelURLScheme']},
        'name': {s['INFOPLIST_KEY_CFBundleDisplayName'] for s in targets.values()},
        'icon': set(info['CFBundleIcons']['CFBundlePrimaryIcon']['CFBundleIconFiles']),
    }


def matches(path: Path, patterns: list[str]) -> bool:
    """Xcode matches a pattern with a `/` in it against the file's whole path, and one without against its name."""
    return any(fnmatch.fnmatch(str(path) if '/' in p else path.name, p) for p in patterns)


def built_from(target: str, settings: dict[str, str], pattern: str) -> list[Path]:
    """The files of a target's folder matching `pattern` that its build takes: not left out by
    EXCLUDED_SOURCE_FILE_NAMES, or taken back in by INCLUDED_SOURCE_FILE_NAMES, which wins."""
    excluded = settings.get('EXCLUDED_SOURCE_FILE_NAMES', '').split()
    included = settings.get('INCLUDED_SOURCE_FILE_NAMES', '').split()
    return [
        path
        for path in sorted((IOS / FOLDERS[target]).glob(f'**/{pattern}'))
        if matches(path, included) or not matches(path, excluded)
    ]


def shown_names(name: str) -> dict[str, dict[str, str]]:
    """The name each target shows on a phone in each language: the one its InfoPlist catalog gives, which iOS takes
    over the Info.plist's, or else the Info.plist's own."""
    shown: dict[str, dict[str, str]] = {}
    for target, settings in edition(name).items():
        catalogs = built_from(target, settings, 'InfoPlist.xcstrings')
        assert len(catalogs) <= 1, (name, target, catalogs)
        entry = json.loads(catalogs[0].read_text())['strings'].get('CFBundleDisplayName', {}) if catalogs else {}
        localized = entry.get('localizations', {})
        if entry.get('shouldTranslate') is False and 'en' in localized:
            localized = {language: localized['en'] for language in LANGUAGES}
        shown[target] = {
            language: localized[language]['stringUnit']['value']
            if language in localized
            else settings['INFOPLIST_KEY_CFBundleDisplayName']
            for language in LANGUAGES
        }
    return shown


class EachEditionHasTheNamesOfItsSettingsFile(unittest.TestCase):
    def test_every_name_follows_from_the_file(self):
        for name in EDITIONS:
            with self.subTest(edition=name):
                file, has = editions.read(name), names(name)
                app_id = file['MARCEL_APP_ID']
                self.assertEqual(has['identity'], {app_id, f'{app_id}.widget', f'{app_id}.share'})
                self.assertEqual(has['app group'], {f'group.{app_id}'})
                self.assertEqual(has['keychain service'], {f'{app_id}.app-token'})
                self.assertEqual(has['url name'], {app_id, file['MARCEL_LINK_SCHEME']})
                self.assertEqual(has['name'], {file['MARCEL_APP_NAME']})
                self.assertEqual(has['icon'], {f'Icon-{file["MARCEL_APP_ICON"]}{size}' for size in
                                               ('20x20', '29x29', '40x40', '60x60')})

    def test_nothing_is_left_unfilled(self):
        """A setting the build is not given would stay `$(MARCEL_…)` and end up in the app as written."""
        for name in EDITIONS:
            for target, settings in edition(name).items():
                for key in ('PRODUCT_BUNDLE_IDENTIFIER', 'INFOPLIST_KEY_CFBundleDisplayName',
                            'INCLUDED_SOURCE_FILE_NAMES'):
                    self.assertNotIn('$(', settings[key], (name, target, key))
                for file in (settings['INFOPLIST_FILE'], settings['CODE_SIGN_ENTITLEMENTS']):
                    self.assertNotIn('$(MARCEL', json.dumps(plist(IOS / file, settings)), (name, target, file))

    def test_they_share_no_identity_app_group_keychain_service_url_name_name_or_icon(self):
        family, test = names('family'), names('test')
        for kind in family:
            with self.subTest(kind=kind):
                self.assertTrue(family[kind] and test[kind], kind)
                self.assertEqual(family[kind] & test[kind], set(), kind)

    def test_on_the_phone_each_shows_its_own_name_in_every_language(self):
        """A String Catalog (InfoPlist.xcstrings) wins over the Info.plist on a phone: none may give a name, on the
        home screen or in the share sheet."""
        for name in EDITIONS:
            own = editions.read(name)['MARCEL_APP_NAME']
            for target, shown in shown_names(name).items():
                self.assertEqual(shown, {language: own for language in LANGUAGES}, (name, target))

    def test_release_builds_are_given_the_same_names(self):
        for name in EDITIONS:
            debug, release = edition(name, 0), edition(name, 1)
            for target in TARGETS:
                for key in ('PRODUCT_BUNDLE_IDENTIFIER', 'CODE_SIGN_ENTITLEMENTS', 'MARCEL_APP_GROUP',
                            'INFOPLIST_KEY_CFBundleDisplayName', 'EXCLUDED_SOURCE_FILE_NAMES',
                            'INCLUDED_SOURCE_FILE_NAMES'):
                    self.assertEqual(debug[target][key], release[target][key], (name, target, key))


class NoEditionIsWrittenInTheProjectOrTheCode(unittest.TestCase):
    def values(self) -> set[str]:
        """Every value of either edition that could be written somewhere by mistake."""
        found = set()
        for name in EDITIONS:
            file = editions.read(name)
            found |= {file['MARCEL_APP_ID'], file['MARCEL_APP_NAME'], f'{file["MARCEL_LINK_SCHEME"]}://',
                      f'"{file["MARCEL_LINK_SCHEME"]}"'}
        return found

    def test_the_xcode_project_sets_none_of_the_names(self):
        """They are given to each build; a value in the project would be the same for both editions."""
        text = PROJECT.read_text()
        for key in given('test'):
            self.assertNotRegex(text, rf'\b{key} = ', key)
        for value in self.values():
            self.assertNotIn(value, text, value)
        self.assertFalse(list((IOS / 'Config').glob('*.xcconfig')), 'a settings file of an edition in Config/')

    def test_the_code_names_no_edition(self):
        """The Swift code reads the names from the Info.plist (AppEdition); none is written out anywhere."""
        sources = [s for s in APPS.glob('**/*.swift') if '.build' not in s.parts and 'Tests' not in s.parts]
        self.assertGreater(len(sources), 100)
        for source in sources:
            text = source.read_text()
            for value in self.values() | {'com.shbunder', 'MARCEL_TEST'}:
                self.assertNotIn(value, text, source)

    def test_no_file_is_built_for_one_edition_only_but_the_icon(self):
        for name in EDITIONS:
            for target, settings in edition(name).items():
                self.assertEqual(settings['EXCLUDED_SOURCE_FILE_NAMES'], 'Icon-*', (name, target))
                self.assertNotIn('MARCEL_TEST', settings.get('SWIFT_ACTIVE_COMPILATION_CONDITIONS', ''))


class TheIcon(unittest.TestCase):
    def test_each_edition_is_built_with_its_own_icon_and_without_the_others(self):
        built = {}
        for name in EDITIONS:
            icon = editions.read(name)['MARCEL_APP_ICON']
            built[name] = {path.name for path in built_from('Marcel', edition(name)['Marcel'], 'Icon-*')}
            self.assertTrue(built[name] >= {f'Icon-{icon}{size}.png' for size in ICON_SIZES}, name)
            self.assertTrue(all(file.startswith(f'Icon-{icon}') for file in built[name]), (name, built[name]))
        self.assertEqual(built['family'] & built['test'], set())

    def test_the_two_icons_are_different_pictures(self):
        icons = IOS / 'Marcel' / 'App' / 'AppIcon'
        family, test = (editions.read(name)['MARCEL_APP_ICON'] for name in EDITIONS)
        for size in ICON_SIZES:
            self.assertNotEqual(
                (icons / f'Icon-{family}{size}.png').read_bytes(), (icons / f'Icon-{test}{size}.png').read_bytes()
            )


if __name__ == '__main__':
    unittest.main()
