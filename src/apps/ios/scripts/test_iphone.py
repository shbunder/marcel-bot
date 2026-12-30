"""`make install-iphone-app` (scripts/iphone.py): which iPhone it uses, what it says when it cannot, that it installs
nothing but the app of the edition it was asked for, and when it asks first. Nothing here reaches a phone, Apple or
Xcode: the commands it runs are stand-ins.
"""

from __future__ import annotations

import json
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

import iphone
from iphone import IPhone, Stop


def device(name='iPhone van Ann', reality='physical', state='connected', developer='enabled', paired='paired'):
    """One entry of `devicectl list devices --json-output`, in the shape Xcode 27 writes it."""
    return {
        'identifier': f'id-{name}',
        'deviceProperties': {'name': name, 'developerModeStatus': developer},
        'properties': {
            'connection': {'pairingState': paired, 'state': state},
            'hardware': {'reality': reality, 'deviceType': 'iPhone', 'marketingName': 'iPhone 17 Pro'},
        },
    }


def listing(*devices):
    return {'result': {'devices': list(devices)}}


def done(code=0, out='', err=''):
    return subprocess.CompletedProcess([], code, out, err)


class WhichIPhone(unittest.TestCase):
    def test_simulators_and_unpaired_phones_do_not_count(self):
        found = iphone.iphones(listing(device('Sim', reality='simulated'), device('Other', paired='unpaired')))
        self.assertEqual(found, [])

    def test_without_an_iphone_it_says_how_to_connect_one(self):
        with self.assertRaises(Stop) as stop:
            iphone.choose(iphone.iphones(listing(device('Sim', reality='simulated'))))
        self.assertEqual(str(stop.exception), iphone.NO_IPHONE)
        self.assertIn('Connect your iPhone to this Mac with a cable', iphone.NO_IPHONE)
        self.assertIn('make install-iphone-app', iphone.NO_IPHONE)

    def test_a_known_iphone_out_of_reach_is_named(self):
        with self.assertRaises(Stop) as stop:
            iphone.choose(iphone.iphones(listing(device(state='unavailable'))))
        self.assertIn('iPhone van Ann is known to this Mac but cannot be reached now', str(stop.exception))

    def test_developer_mode_off_says_where_to_turn_it_on(self):
        with self.assertRaises(Stop) as stop:
            iphone.choose(iphone.iphones(listing(device(developer='disabled'))))
        self.assertIn('Settings, Privacy & Security, Developer Mode', str(stop.exception))

    def test_the_reachable_iphone_with_developer_mode_is_chosen(self):
        found = iphone.iphones(listing(device('Far', state='unavailable'), device('Near')))
        self.assertEqual(iphone.choose(found), IPhone('id-Near', 'Near', reachable=True, developer_mode=True))

    def test_the_older_shape_of_the_listing_is_read_too(self):
        old = {
            'identifier': 'x',
            'deviceProperties': {'name': 'Old', 'developerModeStatus': 'enabled'},
            'hardwareProperties': {'reality': 'physical', 'deviceType': 'iPhone'},
            'connectionProperties': {'pairingState': 'paired', 'tunnelState': 'connected'},
        }
        self.assertEqual(iphone.iphones(listing(old)), [IPhone('x', 'Old', reachable=True, developer_mode=True)])

    def test_when_devicectl_fails_it_says_no_iphone(self):
        with self.assertRaises(Stop) as stop:
            iphone.find_iphone(lambda command: done(1))
        self.assertEqual(str(stop.exception), iphone.NO_IPHONE)

    def test_find_reads_what_devicectl_wrote(self):
        def devicectl(command):
            Path(command[-1]).write_text(json.dumps(listing(device('Mine'))))
            return done()

        self.assertEqual(iphone.find_iphone(devicectl).name, 'Mine')


    def test_an_iphone_on_the_home_network_with_its_connection_asleep_is_woken_and_used(self):
        """Over Wi-Fi devicectl lists a paired iPhone as "disconnected" until something asks for it; asking for its
        details brings the connection up (seen on the owner's iPhone, 29 December 2026)."""
        asked = []

        def devicectl(command):
            asked.append(list(command[:4]))
            woken = ['xcrun', 'devicectl', 'device', 'info'] in asked
            Path(command[-1]).write_text(json.dumps(listing(device('Mine', state='connected' if woken else
                                                                    'disconnected'))))
            return done()

        def runner(command):
            if command[2:4] == ['device', 'info']:
                asked.append(list(command[:4]))
                self.assertIn('id-Mine', command)
                self.assertIn('--timeout', command)
                return done()
            return devicectl(command)

        self.assertEqual(iphone.find_iphone(runner).name, 'Mine')

    def test_an_iphone_that_does_not_wake_is_named_as_out_of_reach(self):
        def runner(command):
            if command[2:4] == ['device', 'info']:
                return done(1, err='timed out')
            Path(command[-1]).write_text(json.dumps(listing(device('Mine', state='disconnected'))))
            return done()

        with self.assertRaises(Stop) as stop:
            iphone.find_iphone(runner)
        self.assertIn('Mine is known to this Mac but cannot be reached now', str(stop.exception))

def app(folder: Path, app_id: str, *extensions: str) -> Path:
    """A built app with its Info.plist, and one extension for each id."""
    bundle = folder / 'Marcel.app'
    (bundle / 'PlugIns').mkdir(parents=True)
    (bundle / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': app_id}))
    for number, extension in enumerate(extensions):
        appex = bundle / 'PlugIns' / f'E{number}.appex'
        appex.mkdir()
        (appex / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': extension}))
    return bundle


TEST_ID = iphone.editions.names(iphone.editions.read('test'))['MARCEL_BUNDLE_ID']
FAMILY_ID = iphone.editions.names(iphone.editions.read('family'))['MARCEL_BUNDLE_ID']


class OnlyTheEditionAskedFor(unittest.TestCase):
    phone = IPhone('id', 'Mine', reachable=True, developer_mode=True)

    def test_the_editions_app_is_installed_on_the_chosen_iphone(self):
        asked = []
        with tempfile.TemporaryDirectory() as folder:
            bundle = app(Path(folder), TEST_ID, TEST_ID + '.widget', TEST_ID + '.share')
            iphone.install(self.phone, bundle, TEST_ID, lambda command: asked.append(command) or done())
        self.assertEqual(asked, [['xcrun', 'devicectl', 'device', 'install', 'app', '--device', 'id', str(bundle)]])

    def test_another_app_is_never_installed_in_its_place(self):
        for ids in (
            (FAMILY_ID, FAMILY_ID + '.widget'),
            (TEST_ID, FAMILY_ID + '.share'),
            (TEST_ID + 'x',),
            ('org.example.other',),
            (TEST_ID, TEST_ID + '.widget.more'),
        ):
            asked = []
            with self.subTest(ids=ids), tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(Stop) as stop:
                    iphone.install(self.phone, app(Path(folder), *ids), TEST_ID,
                                   lambda command: asked.append(command) or done())
                self.assertIn("is not this edition's app", str(stop.exception))
                self.assertEqual(asked, [])

    def test_the_real_marcels_app_is_not_taken_for_the_test_marcels_or_the_other_way(self):
        """The test Marcel's id begins with the real one's: a build of the test Marcel is no build of the real one."""
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(Stop):
            iphone.install(self.phone, app(Path(folder), TEST_ID), FAMILY_ID, lambda command: done())
        # The real Marcel's app with an extension of the test Marcel's in it: its id begins with the real one's.
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(Stop):
            iphone.install(self.phone, app(Path(folder), FAMILY_ID, TEST_ID + '.widget'), FAMILY_ID,
                           lambda command: done())

    def test_a_locked_iphone_says_unlock_it(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(Stop) as stop:
            bundle = app(Path(folder), TEST_ID)
            iphone.install(self.phone, bundle, TEST_ID, lambda command: done(1, err='ERROR: The device is locked.'))
        self.assertEqual(str(stop.exception), iphone.LOCKED)

    def test_other_install_failures_show_what_the_iphone_said(self):
        self.assertIn('Something odd', iphone.install_failure('Something odd'))
        self.assertIn('Developer Mode is off', iphone.install_failure('Developer Mode is disabled'))
        self.assertIn('cannot be reached', iphone.install_failure('The device is unavailable'))

    def test_signing_without_an_account_says_how_to_sign_in(self):
        self.assertEqual(iphone.build_failure('error: No Accounts: Add a new account'), iphone.NOT_SIGNED_IN)
        self.assertIn('MARCEL_APPLE_TEAM', iphone.NOT_SIGNED_IN)
        self.assertIn('did not build', iphone.build_failure('error: something else'))


class WhatIsBuilt(unittest.TestCase):
    def test_the_build_is_the_editions_app_for_the_iphone_from_this_copy_of_the_code(self):
        asked = []
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(Stop):
            iphone.build('test', Path(folder), lambda command: asked.append(command) or done(1, out='boom'))
            self.fail('a build that failed gave an app')
        command = asked[0]
        self.assertIn('iphoneos', command)
        self.assertEqual(command[command.index('-project') + 1], str(iphone.IOS / 'Marcel.xcodeproj'))
        # Xcode signs it, and may register the app's identity with Apple the first time.
        self.assertIn('-allowProvisioningUpdates', command)
        self.assertTrue(command[command.index('-xcconfig') + 1].endswith('edition-test.xcconfig'))

    def test_it_is_given_the_names_and_the_apple_team_of_its_edition(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(Stop):
                iphone.build('test', Path(folder), lambda command: done(1))
            settings = (Path(folder) / 'edition-test.xcconfig').read_text()
        self.assertIn(f'MARCEL_BUNDLE_ID = {TEST_ID}\n', settings)
        team = iphone.editions.read('test')['MARCEL_APPLE_TEAM']
        self.assertIn(f'DEVELOPMENT_TEAM = {team}\n', settings)

    def test_each_edition_is_built_in_a_folder_of_its_own(self):
        seen = {}
        for edition in ('family', 'test'):
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(Stop):
                iphone.build(edition, Path(folder), lambda command: seen.setdefault(edition, command) and done(1))
        products = {edition: next(part for part in command if part.startswith('SYMROOT=')).rsplit('/', 1)[1]
                    for edition, command in seen.items()}
        self.assertEqual(products, {'family': 'products-family', 'test': 'products-test'})


class FromStartToEnd(unittest.TestCase):
    """The whole command with stand-ins for git, devicectl and Xcode."""

    def setUp(self):
        self.asked: list[list[str]] = []
        self.said: list[str] = []
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.branch = 'apps/some-branch'
        self.builds = True
        self.work = Path(self.folder.name)
        self._build = iphone.build
        iphone.build = lambda edition, out=None, runner=iphone.run: self._build(edition, self.work, runner)
        self.addCleanup(setattr, iphone, 'build', self._build)

    def runner(self, command):
        command = list(command)
        self.asked.append(command)
        if command[:2] == ['git', 'rev-parse']:
            return done(out=self.branch + '\n')
        if 'list' in command and 'devices' in command:
            Path(command[-1]).write_text(json.dumps(listing(device('Mine'))))
            return done()
        if command[0] == 'xcodebuild':
            if not self.builds:
                return done(1, out='error: boom')
            edition = 'test' if 'edition-test.xcconfig' in command[command.index('-xcconfig') + 1] else 'family'
            own = TEST_ID if edition == 'test' else FAMILY_ID
            symroot = next(part for part in command if part.startswith('SYMROOT=')).removeprefix('SYMROOT=')
            built = app(Path(symroot) / 'Debug-iphoneos', own, own + '.widget', own + '.share')
            built.rename(built.with_name('Marcel.app'))
            return done()
        return done()

    def go(self, edition='test', ask=None) -> int:
        return iphone.main([edition], runner=self.runner, ask=ask, say=self.said.append)

    def installs(self) -> list[list[str]]:
        return [command for command in self.asked if 'install' in command]

    def test_the_test_marcel_is_built_and_put_on_the_iphone_without_a_question(self):
        self.assertEqual(self.go('test', ask=self.fail), 0)
        self.assertEqual(len(self.installs()), 1)
        self.assertEqual(self.said[0], 'iPhone: Mine')
        self.assertEqual(self.said[-1], 'Marcel Bot Test is on Mine.')

    def test_the_real_marcel_from_another_branch_asks_first_and_before_anything_else(self):
        asked_about = []
        self.assertEqual(self.go('family', ask=lambda question: asked_about.append(question) or 'no'), 1)
        self.assertIn('"apps/some-branch", not on main', asked_about[0])
        self.assertEqual([command[0] for command in self.asked], ['git'], 'no iPhone looked for, nothing built')

    def test_a_yes_goes_on(self):
        self.assertEqual(self.go('family', ask=lambda _: 'yes'), 0)
        self.assertEqual(self.said[-1], 'Marcel Bot is on Mine.')

    def test_with_nobody_to_ask_the_real_marcel_is_not_installed(self):
        self.assertEqual(self.go('family', ask=None), 1)
        self.assertEqual(self.installs(), [])

    def test_from_main_the_real_marcel_does_not_ask(self):
        self.branch = 'main'
        self.assertEqual(self.go('family', ask=self.fail), 0)

    def test_a_build_that_fails_installs_nothing(self):
        self.builds = False
        self.assertEqual(self.go('test'), 1)
        self.assertEqual(self.installs(), [])

    def test_an_edition_that_does_not_exist_is_refused(self):
        self.assertEqual(self.go('nobody'), 1)
        self.assertEqual(self.asked, [])


if __name__ == '__main__':
    unittest.main()
