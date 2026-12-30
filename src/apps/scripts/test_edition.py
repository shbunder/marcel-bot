"""The names an app is built with come from the edition's settings file, and from nowhere else."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import edition

SETTINGS = """\
# A made-up edition
MARCEL_PORT=1

# The name under the app's icon
MARCEL_APP_NAME=Marcel Sample
MARCEL_APP_ID=org.example.sample
MARCEL_LINK_SCHEME=sample
MARCEL_APP_ICON=sample
MARCEL_APPLE_TEAM=ABCDE12345
MARCEL_SERVER_ADDRESS=http://127.0.0.1:1
"""


def folder_with(text: str = SETTINGS, name: str = 'sample') -> Path:
    folder = Path(tempfile.mkdtemp())
    (folder / f'{name}.env').write_text(text)
    return folder


class ReadingTheSettings(unittest.TestCase):
    def test_every_setting_is_read_and_comments_and_empty_lines_are_not(self):
        settings = edition.read('sample', folder_with())
        self.assertEqual(settings['MARCEL_APP_NAME'], 'Marcel Sample')
        self.assertEqual(settings['MARCEL_PORT'], '1')
        self.assertEqual(len(settings), 7)

    def test_an_edition_without_a_file_is_refused_in_one_sentence(self):
        with self.assertRaises(edition.Refused) as refused:
            edition.read('nobody', folder_with())
        self.assertIn('EDITION is "nobody"', str(refused.exception))

    def test_a_name_that_is_a_path_is_refused(self):
        for name in ('../sample', 'a/b', '', '.'):
            with self.assertRaises(edition.Refused):
                edition.read(name, folder_with())


class TheNamesOfAnApp(unittest.TestCase):
    def names(self, text: str = SETTINGS) -> dict[str, str]:
        return edition.names(edition.read('sample', folder_with(text)))

    def test_the_four_settings_are_taken_as_they_are(self):
        names = self.names()
        self.assertEqual(names['MARCEL_BUNDLE_ID'], 'org.example.sample')
        self.assertEqual(names['MARCEL_DISPLAY_NAME'], 'Marcel Sample')
        self.assertEqual(names['MARCEL_URL_SCHEME'], 'sample')
        self.assertEqual(names['MARCEL_ICON'], 'Icon-sample')

    def test_the_app_group_and_the_keychain_name_follow_from_the_app_id(self):
        names = self.names()
        self.assertEqual(names['MARCEL_APP_GROUP'], 'group.org.example.sample')
        self.assertEqual(names['MARCEL_KEYCHAIN_SERVICE'], 'org.example.sample.app-token')

    def test_the_team_that_signs_and_the_server_to_look_for_come_along(self):
        names = self.names()
        self.assertEqual(names['DEVELOPMENT_TEAM'], 'ABCDE12345')
        self.assertEqual(names['MARCEL_SERVER_ADDRESS'], 'http://127.0.0.1:1')

    def test_a_server_address_that_is_no_address_is_refused(self):
        for bad in ('127.0.0.1:1', 'ftp://example.org', 'http://', 'http://exam ple.org', 'https://example.org/$(HOME)',
                    'https://example.org//twice', 'https://example.org/a;b'):
            with self.assertRaises(edition.Refused, msg=bad):
                self.names(SETTINGS.replace('http://127.0.0.1:1', bad))

    def test_a_team_that_is_no_team_is_refused(self):
        for bad in ('abcde12345', 'ABCDE1234', 'ABCDE 12345'):
            with self.assertRaises(edition.Refused, msg=bad):
                self.names(SETTINGS.replace('ABCDE12345', bad))

    def test_a_missing_setting_is_named(self):
        with self.assertRaises(edition.Refused) as refused:
            self.names(SETTINGS.replace('MARCEL_LINK_SCHEME=sample\n', ''))
        self.assertIn('MARCEL_LINK_SCHEME', str(refused.exception))

    def test_an_empty_setting_is_named(self):
        with self.assertRaises(edition.Refused) as refused:
            self.names(SETTINGS.replace('MARCEL_APP_ICON=sample', 'MARCEL_APP_ICON='))
        self.assertIn('MARCEL_APP_ICON', str(refused.exception))

    def test_a_value_xcode_would_read_differently_is_refused(self):
        """In an xcconfig `//` starts a comment and `$(` a setting: such a value would not arrive as written."""
        for value in ('Marcel // Sample', 'Marcel $(HOME)', 'Marcel ${HOME}', 'a;b', 'Marcel "x"'):
            with self.assertRaises(edition.Refused, msg=value):
                self.names(SETTINGS.replace('Marcel Sample', value))

    def test_an_app_id_link_scheme_or_icon_with_other_signs_is_refused(self):
        for line, bad in (('MARCEL_APP_ID=org.example.sample', 'MARCEL_APP_ID=org example'),
                          ('MARCEL_LINK_SCHEME=sample', 'MARCEL_LINK_SCHEME=sam ple'),
                          ('MARCEL_LINK_SCHEME=sample', 'MARCEL_LINK_SCHEME=1sample'),
                          ('MARCEL_APP_ICON=sample', 'MARCEL_APP_ICON=../sample')):
            with self.assertRaises(edition.Refused, msg=bad):
                self.names(SETTINGS.replace(line, bad))


class TheFileXcodeIsGiven(unittest.TestCase):
    def test_it_has_one_line_for_each_name(self):
        text = edition.xcconfig({'MARCEL_BUNDLE_ID': 'org.example.sample', 'MARCEL_DISPLAY_NAME': 'Marcel Sample'})
        lines = [line for line in text.splitlines() if not line.startswith('//')]
        self.assertEqual(lines, ['MARCEL_BUNDLE_ID = org.example.sample', 'MARCEL_DISPLAY_NAME = Marcel Sample'])

    def test_the_two_slashes_of_an_address_do_not_start_a_comment(self):
        """Xcode reads `//` as the start of a comment. `/$()/` is how its settings files write two slashes."""
        text = edition.xcconfig({'MARCEL_SERVER_ADDRESS': 'https://marcel.example.org'})
        self.assertIn('MARCEL_SERVER_ADDRESS = https:/$()/marcel.example.org\n', text)

    def test_writing_it_again_unchanged_leaves_the_file_alone(self):
        """Xcode builds everything again when the file is newer; a build that changes nothing must stay quick."""
        folder = folder_with()
        out = folder / 'build' / 'sample.xcconfig'
        self.assertEqual(edition.main(['xcconfig', 'sample', str(out)], folder), 0)
        first = out.stat().st_mtime_ns
        self.assertIn('MARCEL_BUNDLE_ID = org.example.sample', out.read_text())
        self.assertEqual(edition.main(['xcconfig', 'sample', str(out)], folder), 0)
        self.assertEqual(out.stat().st_mtime_ns, first)

    def test_a_refusal_is_said_plainly_and_writes_nothing(self):
        folder = folder_with()
        out = folder / 'sample.xcconfig'
        self.assertEqual(edition.main(['xcconfig', 'nobody', str(out)], folder), 1)
        self.assertFalse(out.exists())


class TheEditionsOfThisRepository(unittest.TestCase):
    def test_each_has_every_name_and_they_share_none(self):
        family, test = (edition.names(edition.read(name)) for name in ('family', 'test'))
        self.assertEqual(set(family), set(test))
        for key in family:
            if key != 'DEVELOPMENT_TEAM':  # one owner signs both
                self.assertNotEqual(family[key], test[key], key)


if __name__ == '__main__':
    unittest.main()
