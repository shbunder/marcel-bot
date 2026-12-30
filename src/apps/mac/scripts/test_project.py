"""The Mac app of each edition has the names of its settings file (src/editions/), and the two share none. The Xcode
project holds no name of an edition, and the app asks macOS for no more than it needs.

Reads the names the way Xcode does, with the helpers of the iPhone app's own test (../../ios/scripts/test_editions.py).
"""

from __future__ import annotations

import plistlib
import sys
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAC.parent / 'ios' / 'scripts'))
import test_editions as ios  # noqa: E402  (its helpers; its tests are run from the iPhone app's own Makefile)

PROJECT = MAC / 'MarcelMac.xcodeproj' / 'project.pbxproj'
EDITIONS = ('family', 'test')
TARGET = 'MarcelMac'


def settings(name: str, configuration: int = 0) -> dict[str, str]:
    """The app's settings as Xcode resolves them for one edition: project, then target, then what the build is given."""
    text = PROJECT.read_text()
    blocks, lists = ios.settings_blocks(text), ios.configuration_lists(text)
    given = {**ios.given(name), 'MARCEL_BUILT_FROM': 'a1b2c3d'}  # the Makefile gives the commit
    merged = {**blocks[lists['project'][configuration]], **blocks[lists[TARGET][configuration]], **given}
    return {key: ios.expand(value, merged) for key, value in merged.items()}


def info(name: str) -> dict:
    resolved = settings(name)
    return ios.plist(MAC / resolved['INFOPLIST_FILE'], resolved)


def names(name: str) -> dict[str, set[str]]:
    resolved, plist = settings(name), info(name)
    url_types = plist['CFBundleURLTypes']
    return {
        'identity': {resolved['PRODUCT_BUNDLE_IDENTIFIER']},
        'name': {resolved['PRODUCT_NAME'], resolved['INFOPLIST_KEY_CFBundleDisplayName']},
        'app group': {plist['MarcelAppGroup']},
        'keychain service': {plist['MarcelKeychainService']},
        'url name': {t['CFBundleURLName'] for t in url_types} | {s for t in url_types for s in t['CFBundleURLSchemes']}
        | {plist['MarcelURLScheme']},
        'icon': {plist['CFBundleIconFile']},
        'server': {plist['MarcelServerAddress']},
    }


class EachEditionHasTheNamesOfItsSettingsFile(unittest.TestCase):
    def test_every_name_follows_from_the_file(self):
        for name in EDITIONS:
            with self.subTest(edition=name):
                file, has = ios.editions.read(name), names(name)
                self.assertEqual(has['identity'], {file['MARCEL_APP_ID']})
                self.assertEqual(has['name'], {file['MARCEL_APP_NAME']})
                self.assertEqual(has['app group'], {f'group.{file["MARCEL_APP_ID"]}'})
                self.assertEqual(has['keychain service'], {f'{file["MARCEL_APP_ID"]}.app-token'})
                self.assertEqual(has['url name'], {file['MARCEL_APP_ID'], file['MARCEL_LINK_SCHEME']})
                self.assertEqual(has['icon'], {f'Icon-{file["MARCEL_APP_ICON"]}'})
                self.assertEqual(has['server'], {file['MARCEL_SERVER_ADDRESS']})

    def test_nothing_is_left_unfilled(self):
        for name in EDITIONS:
            self.assertNotIn('$(', plistlib.dumps(info(name)).decode(), name)
            for key in ('PRODUCT_BUNDLE_IDENTIFIER', 'PRODUCT_NAME', 'INCLUDED_SOURCE_FILE_NAMES'):
                self.assertNotIn('$(', settings(name)[key], (name, key))

    def test_the_two_share_no_identity_name_link_icon_or_server(self):
        family, test = names('family'), names('test')
        for kind in family:
            with self.subTest(kind=kind):
                self.assertTrue(family[kind] and test[kind], kind)
                self.assertEqual(family[kind] & test[kind], set(), kind)

    def test_release_builds_are_given_the_same_names(self):
        for name in EDITIONS:
            debug, release = settings(name, 0), settings(name, 1)
            for key in ('PRODUCT_BUNDLE_IDENTIFIER', 'PRODUCT_NAME', 'CODE_SIGN_ENTITLEMENTS', 'INFOPLIST_FILE',
                        'INFOPLIST_KEY_CFBundleDisplayName', 'EXCLUDED_SOURCE_FILE_NAMES',
                        'INCLUDED_SOURCE_FILE_NAMES', 'ENABLE_HARDENED_RUNTIME', 'CODE_SIGN_IDENTITY'):
                self.assertEqual(debug[key], release[key], (name, key))


class TheIcon(unittest.TestCase):
    def built(self, name: str) -> set[str]:
        resolved = settings(name)
        excluded = resolved['EXCLUDED_SOURCE_FILE_NAMES'].split()
        included = resolved['INCLUDED_SOURCE_FILE_NAMES'].split()
        return {path.name for path in (MAC / 'App').glob('Icon-*')
                if ios.matches(path, included) or not ios.matches(path, excluded)}

    def test_each_edition_is_built_with_its_own_icon_only(self):
        for name in EDITIONS:
            icon = ios.editions.read(name)['MARCEL_APP_ICON']
            self.assertEqual(self.built(name), {f'Icon-{icon}.icns'}, name)

    def test_the_two_icons_are_different_pictures(self):
        family, test = (ios.editions.read(name)['MARCEL_APP_ICON'] for name in EDITIONS)
        self.assertNotEqual((MAC / 'App' / f'Icon-{family}.icns').read_bytes(),
                            (MAC / 'App' / f'Icon-{test}.icns').read_bytes())


class NoEditionIsWrittenInTheProject(unittest.TestCase):
    def test_the_xcode_project_and_the_makefile_set_none_of_the_names(self):
        for file in (PROJECT, MAC / 'Makefile', MAC / 'Config' / 'Mac-Info.plist'):
            text = file.read_text()
            for key in ios.given('test'):
                self.assertNotRegex(text, rf'\b{key} = ', (file.name, key))
            for name in EDITIONS:
                values = ios.editions.read(name)
                for value in (values['MARCEL_APP_ID'], values['MARCEL_APP_NAME'], values['MARCEL_APPLE_TEAM'],
                              values['MARCEL_SERVER_ADDRESS'], f'{values["MARCEL_LINK_SCHEME"]}:'):
                    self.assertNotIn(value, text, (file.name, value))


class WhatTheAppMayDoOnThisMac(unittest.TestCase):
    def test_macos_keeps_it_in_its_own_folder_and_it_may_only_reach_the_network(self):
        """Every further permission is a decision: it is added here when it is built, never by the way."""
        for configuration in (0, 1):
            resolved = settings('test', configuration)
            with open(MAC / resolved['CODE_SIGN_ENTITLEMENTS'], 'rb') as file:
                entitlements = plistlib.load(file)
            self.assertEqual(entitlements, {'com.apple.security.app-sandbox': True,
                                            'com.apple.security.network.client': True})
            self.assertEqual(resolved['ENABLE_HARDENED_RUNTIME'], 'YES')

    def test_the_app_that_is_installed_lets_no_other_program_look_inside_it(self):
        """Xcode adds a permission for its debugger to every build unless told not to. The installed app is the
        Release build: it gets none."""
        self.assertEqual(settings('test', 1).get('CODE_SIGN_INJECT_BASE_ENTITLEMENTS'), 'NO')
        self.assertNotIn('CODE_SIGN_INJECT_BASE_ENTITLEMENTS', settings('test', 0))


if __name__ == '__main__':
    unittest.main()
