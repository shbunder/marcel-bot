"""`make install-mac-app` and `make uninstall-mac-app`: where the app goes, what is never touched, and when it asks.

Everything happens in folders made for the test. No real Applications folder, no real app and no real process."""

from __future__ import annotations

import plistlib
import tempfile
import unittest
from pathlib import Path

import install

TEST_ID = install.editions.names(install.editions.read('test'))['MARCEL_BUNDLE_ID']
TEST_NAME = install.editions.read('test')['MARCEL_APP_NAME'] + '.app'
FAMILY_ID = install.editions.names(install.editions.read('family'))['MARCEL_BUNDLE_ID']
FAMILY_NAME = install.editions.read('family')['MARCEL_APP_NAME'] + '.app'


def app(folder: Path, name: str, bundle_id: str, mark: str = 'new') -> Path:
    """A made-up app: an Info.plist, a program and a file that tells one copy from another."""
    made = folder / name
    (made / 'Contents' / 'MacOS').mkdir(parents=True)
    with open(made / 'Contents' / 'Info.plist', 'wb') as info:
        plistlib.dump({'CFBundleIdentifier': bundle_id, 'CFBundleExecutable': 'Program'}, info)
    (made / 'Contents' / 'MacOS' / 'Program').write_text(mark)
    return made


class Folders(unittest.TestCase):
    def setUp(self):
        top = Path(tempfile.mkdtemp())
        self.built = top / 'built'
        self.shared = top / 'Applications'
        self.own = top / 'home' / 'Applications'
        self.shared.mkdir()
        self.where = [self.shared, self.own]
        self.said: list[str] = []
        self.stopped: list[Path] = []

    def stop(self, target: Path) -> bool:
        self.stopped.append(target)
        return False

    def install(self, edition: str = 'test', *, built: Path | None = None, writable: bool = True,
                on_branch: str = 'apps/some-branch', ask=None) -> Path:
        name, own_id = (TEST_NAME, TEST_ID) if edition == 'test' else (FAMILY_NAME, FAMILY_ID)
        built = built or app(self.built, name, own_id)
        return install.install(built, edition, where=self.where, may_write=lambda _: writable, on_branch=on_branch,
                               ask=ask, stop_app=self.stop, say=self.said.append)

    def mark(self, target: Path) -> str:
        return (target / 'Contents' / 'MacOS' / 'Program').read_text()


class WhereItGoes(Folders):
    def test_to_the_shared_applications_when_this_user_may_write_there(self):
        self.assertEqual(self.install(), self.shared / TEST_NAME)
        self.assertEqual(self.mark(self.shared / TEST_NAME), 'new')
        self.assertEqual(self.said, [f'Marcel Bot Test is in {self.shared}.'])

    def test_to_your_own_applications_when_not_and_that_folder_is_made(self):
        self.assertEqual(self.install(writable=False), self.own / TEST_NAME)
        self.assertFalse((self.shared / TEST_NAME).exists())

    def test_installing_again_replaces_it_where_it_is(self):
        app(self.own, TEST_NAME, TEST_ID, mark='old')
        self.assertEqual(self.install(), self.own / TEST_NAME)
        self.assertEqual(self.mark(self.own / TEST_NAME), 'new')
        self.assertFalse((self.shared / TEST_NAME).exists())
        self.assertEqual(self.stopped, [self.own / TEST_NAME])

    def test_an_app_that_was_open_is_closed_and_the_member_is_told(self):
        app(self.shared, TEST_NAME, TEST_ID, mark='old')
        self.stop = lambda target: True
        self.install()
        self.assertIn('It was open, so it was closed: open it again.', self.said[0])

    def test_nothing_half_copied_is_left_behind(self):
        self.install()
        self.assertEqual([entry.name for entry in self.shared.iterdir()], [TEST_NAME])


class WhatIsNeverTouched(Folders):
    def test_another_app_with_the_same_name_stays(self):
        other = app(self.shared, TEST_NAME, 'org.example.other', mark='theirs')
        with self.assertRaises(install.Stop) as stopped:
            self.install()
        self.assertIn('It is not this Marcel, so it stays.', str(stopped.exception))
        self.assertEqual(self.mark(other), 'theirs')
        self.assertEqual(self.stopped, [])

    def test_the_other_edition_stays_when_one_is_installed(self):
        family = app(self.shared, FAMILY_NAME, FAMILY_ID, mark='family')
        self.install()
        self.assertEqual(self.mark(family), 'family')

    def test_an_app_built_for_another_edition_is_refused(self):
        wrong = app(self.built, FAMILY_NAME, FAMILY_ID)
        with self.assertRaises(install.Stop) as stopped:
            self.install('test', built=wrong)
        self.assertIn('is not the app of the edition "test"', str(stopped.exception))
        self.assertEqual(list(self.shared.iterdir()), [])

    def test_the_two_editions_have_different_names_and_ids(self):
        self.assertNotEqual(TEST_NAME, FAMILY_NAME)
        self.assertNotEqual(TEST_ID, FAMILY_ID)


class TheRealMarcelAsksFirst(Folders):
    def test_from_main_it_does_not_ask(self):
        self.install('family', on_branch='main', ask=self.fail)
        self.assertTrue((self.shared / FAMILY_NAME).exists())

    def test_from_another_branch_it_asks_and_yes_goes_on(self):
        asked = []
        self.install('family', ask=lambda question: asked.append(question) or 'yes')
        self.assertIn('"apps/some-branch", not on main', asked[0])
        self.assertTrue((self.shared / FAMILY_NAME).exists())

    def test_any_other_answer_installs_nothing(self):
        for answer in ('', 'no', 'y'):
            with self.assertRaises(install.Stop):
                self.install('family', built=self.built / FAMILY_NAME if (self.built / FAMILY_NAME).exists() else None,
                             ask=lambda _: answer)
        self.assertFalse((self.shared / FAMILY_NAME).exists())

    def test_with_nobody_to_ask_it_installs_nothing(self):
        with self.assertRaises(install.Stop):
            self.install('family', ask=None)
        self.assertFalse((self.shared / FAMILY_NAME).exists())

    def test_the_test_marcel_never_asks(self):
        self.install('test', ask=self.fail)

    def test_what_was_asked_before_the_build_is_not_asked_again(self):
        built = app(self.built, FAMILY_NAME, FAMILY_ID)
        install.install(built, 'family', where=self.where, may_write=lambda _: True, on_branch='apps/some-branch',
                        ask=self.fail, asked=True, stop_app=self.stop, say=self.said.append)
        self.assertTrue((self.shared / FAMILY_NAME).exists())

    def test_the_question_comes_before_anything_is_built(self):
        """`make install` runs `ask` first, then builds, then installs."""
        recipe = (install.Path(install.__file__).parents[1] / 'Makefile').read_text().split('\ninstall:\n')[1]
        steps = [line.strip() for line in recipe.split('\n\n')[0].splitlines()]
        self.assertIn('install.py ask', steps[0])
        self.assertIn('app CONFIGURATION=Release', steps[1])
        self.assertIn('--asked', steps[2])


class TakingItAway(Folders):
    def uninstall(self, edition: str = 'test') -> list[Path]:
        return install.uninstall(edition, where=self.where, stop_app=self.stop, say=self.said.append)

    def test_it_is_removed_from_wherever_it_is_and_closed_first(self):
        first, second = app(self.shared, TEST_NAME, TEST_ID), app(self.own, TEST_NAME, TEST_ID)
        self.assertEqual(self.uninstall(), [first, second])
        self.assertFalse(first.exists() or second.exists())
        self.assertEqual(self.stopped, [first, second])
        self.assertEqual(self.said[0], f'Marcel Bot Test is gone from {self.shared}. Its data stays on this Mac.')

    def test_another_app_with_the_same_name_and_the_other_edition_stay(self):
        other = app(self.shared, TEST_NAME, 'org.example.other')
        family = app(self.own, FAMILY_NAME, FAMILY_ID)
        self.assertEqual(self.uninstall(), [])
        self.assertTrue(other.exists() and family.exists())
        self.assertEqual(self.said, ['Marcel Bot Test is not installed.'])


class ClosingTheApp(unittest.TestCase):
    def setUp(self):
        self.app = app(Path(tempfile.mkdtemp()), TEST_NAME, TEST_ID)
        self.program = str(self.app / 'Contents' / 'MacOS' / 'Program')

    def test_only_the_program_started_from_this_place_counts(self):
        programs = (f'  101 {self.program}\n  102 {self.program} -MarcelDemo\n'
                    f'  103 /somewhere/else/{TEST_NAME}/Contents/MacOS/Program\n  104 {self.program}Other\n')
        self.assertEqual(install.running(self.app, lambda: programs), [101, 102])

    def test_it_is_asked_to_close_and_waited_for(self):
        asked, looks = [], iter([f'7 {self.program}\n', f'7 {self.program}\n', ''])
        self.assertTrue(install.stop(self.app, programs=lambda: next(looks), kill=lambda pid, how: asked.append(pid),
                                     wait=lambda _: None))
        self.assertEqual(asked, [7])

    def test_an_app_that_is_not_open_is_left_alone(self):
        self.assertFalse(install.stop(self.app, programs=lambda: '', kill=self.fail, wait=self.fail))

    def test_an_app_that_does_not_close_stops_the_install(self):
        with self.assertRaises(install.Stop) as stopped:
            install.stop(self.app, programs=lambda: f'7 {self.program}\n', kill=lambda *_: None, wait=lambda _: None)
        self.assertIn('did not close', str(stopped.exception))


if __name__ == '__main__':
    unittest.main()
