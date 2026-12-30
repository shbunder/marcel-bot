"""A file of settings as text: written from the values, and read back with the line of everything in it."""

import pytest

from marcel_server.settings_text import LARGEST_TEXT, Mistake, MistakesError, read, written
from marcel_server.words import DUTCH, Said
from tests.support.contract import example

MINE = [
    ('look', 'Light, dark, or the same as your device', 'dark'),
    ('language', 'The language Marcel writes in: English (en), Dutch (nl), or the same as your device', 'device'),
    ('quiet_hours', 'No sound between these times, or off', '22:00-07:00'),
    ('marcel.name', 'What your assistant is called', 'Marcel'),
    ('marcel.tone', 'How your assistant talks to you: plain, warm or playful', 'warm'),
    ('marcel.model', 'Which AI Marcel uses: auto, quick, normal, deep, or an exact model', 'auto'),
]


def mistakes(text: str, groups: tuple[str, ...] = ()) -> list[tuple[int, str]]:
    with pytest.raises(MistakesError) as refused:
        read(text, groups)
    return [(mistake.line, mistake.says.en) for mistake in refused.value.mistakes]


def test_the_text_is_every_setting_with_its_sentence_above_it_as_in_the_contract() -> None:
    assert written(MINE) == example('settings_mine')['text']


def test_what_was_written_reads_back_as_the_same_values_each_with_its_line() -> None:
    assert read(written(MINE), groups=('marcel',)) == {
        'look': ('dark', 3),
        'language': ('device', 6),
        'quiet_hours': ('22:00-07:00', 9),
        'marcel.name': ('Marcel', 13),
        'marcel.tone': ('warm', 16),
        'marcel.model': ('auto', 19),
    }


def test_the_settings_of_a_group_stand_together_and_a_group_may_hold_a_group() -> None:
    text = written([('a.x', 'One', 1), ('b', 'Two', True), ('a.y.z', 'Three', None), ('a.w', 'Four', 2.5)])

    assert text == (
        '{\n'
        '  "a": {\n'
        '    // One\n'
        '    "x": 1,\n\n'
        '    "y": {\n'
        '      // Three\n'
        '      "z": null\n'
        '    },\n\n'
        '    // Four\n'
        '    "w": 2.5\n'
        '  },\n\n'
        '  // Two\n'
        '  "b": true\n'
        '}\n'
    )
    assert read(text, groups=('a', 'a.y')) == {'a.x': (1, 4), 'a.y.z': (None, 8), 'a.w': (2.5, 12), 'b': (True, 16)}


def test_a_long_list_or_object_is_spread_over_lines_and_a_short_one_is_not() -> None:
    levels = ['quick', 'normal', 'deep']
    account = {'provider': 'anthropic', 'quick': 'claude-haiku-5-5', 'normal': 'claude-sonnet-5-6'}

    text = written([('people.ann.levels', 'The levels', levels), ('accounts', 'The accounts', {'home': account})])

    assert '      "levels": ["quick", "normal", "deep"]\n' in text
    assert '  "accounts": {\n    "home": {\n      "provider": "anthropic",\n' in text
    read_back = read(text, groups=('people', 'people.ann'))
    assert read_back['people.ann.levels'][0] == levels
    assert read_back['accounts'][0] == {'home': account}


def test_comments_a_comma_after_the_last_one_and_letters_of_any_language_are_read() -> None:
    text = '{\n  /* a note\n over two lines */\n  "a": "één \\"woord\\"", // why\n'
    text += '  "b": [1, 2,],\n  "c": {"d": -1.5e2,},\n}\n'

    assert read(text) == {'a': ('één "woord"', 4), 'b': ([1, 2], 5), 'c': ({'d': -150.0}, 6)}


def test_an_object_that_is_no_group_is_a_value() -> None:
    assert read('{"marcel": {"model": "auto"}}') == {'marcel': ({'model': 'auto'}, 1)}
    assert read('{"marcel": "x"}', groups=('marcel',)) == {'marcel': ('x', 1)}


@pytest.mark.parametrize(
    ('text', 'line', 'says'),
    [
        ('', 1, 'The { the file begins with is missing here.'),
        ('[1]', 1, 'The { the file begins with is missing here.'),
        ('{\n  "look": dark\n}', 2, 'dark is not a value. A text goes between quotes.'),
        ('{\n  "look": "dark"\n  "language": "nl"\n}', 3, 'A comma or } is missing here.'),
        ('{\n  "look" "dark"\n}', 2, 'A colon is missing here.'),
        ('{\n  look: "dark"\n}', 2, 'A name between quotes is missing here.'),
        ('{\n  "look": ,\n}', 2, 'A value is missing here.'),
        ('{\n  "look": "dark",\n\n  "look": "light"\n}', 4, '"look" is here twice.'),
        ('{\n  "a": [1 2]\n}', 2, 'A comma or ] is missing here.'),
        ('{\n  "a": 1\n}\n\n{}', 5, 'The file ends at the } before this.'),
        ('{\n  "a": 1\n', 3, 'A comma or } is missing here.'),
        ('{\n  "a": "one\ntwo"\n}', 2, 'This cannot be read: "one'),
        ('{\n  "a": @\n}', 2, 'This cannot be read: @'),
        ('{\n  "a": "\\q"\n}', 2, 'This text cannot be read: "\\q"'),
        ('{\n  "a": NaN\n}', 2, 'NaN is not a number a file can hold.'),
        ('{\n  "a": 1e999\n}', 2, '1e999 is not a number a file can hold.'),
        ('{"a": ' + '[' * 9 + ']' * 9 + '}', 1, 'This is nested too deep.'),
        ('{"a": ' + '{"b": ' * 8 + '1' + '}' * 9, 1, 'This is nested too deep.'),
    ],
)
def test_what_cannot_be_read_is_told_with_its_line(text: str, line: int, says: str) -> None:
    assert mistakes(text) == [(line, says)]


def test_eight_deep_is_read_and_a_file_that_is_too_long_is_not() -> None:
    assert read('{"a": ' + '[' * 7 + ']' * 7 + '}') == {'a': ([[[[[[[]]]]]]], 1)}
    assert read('{' + ' ' * (LARGEST_TEXT - 2) + '}') == {}

    assert mistakes('{' + ' ' * (LARGEST_TEXT - 1) + '}') == [(1, 'This file is too long.')]


def test_a_mistake_is_shown_as_the_contract_has_it_in_the_members_language() -> None:
    [shown] = example('settings_mistakes')['mistakes']
    with pytest.raises(MistakesError) as refused:
        read('{\n  "look" "dark",\n}')
    [mistake] = refused.value.mistakes

    assert sorted(mistake.shown()) == sorted(shown)
    assert mistake.shown() == {'line': 2, 'key': None, 'says': 'A colon is missing here.'}
    assert mistake.shown(DUTCH) == {'line': 2, 'key': None, 'says': 'Hier ontbreekt een dubbelepunt.'}
    assert Mistake(0, Said('One.', 'Een.'), 'look').shown() == {'line': 0, 'key': 'look', 'says': 'One.'}
    assert str(MistakesError([Mistake(1, Said('One.', 'Een.')), Mistake(2, Said('Two.', 'Twee.'))])) == 'One.; Two.'


def test_a_word_of_the_file_with_braces_in_it_is_told_as_it_stands() -> None:
    assert mistakes('{\n  "a": x{what}\n}') == [(2, 'x is not a value. A text goes between quotes.')]
    assert mistakes('{\n  "{0}": 1,\n  "{0}": 2\n}') == [(3, '"{0}" is here twice.')]


def test_a_comma_too_many_is_told_on_its_own_line() -> None:
    assert mistakes('{\n  "a": 1,\n  ,\n  "b": 2\n}') == [(3, 'A name between quotes is missing here.')]
    assert mistakes('{\n  "a": [1,\n  ,2]\n}') == [(3, 'A value is missing here.')]


def test_a_quote_or_two_slashes_inside_a_value_are_part_of_the_value() -> None:
    text = (
        '{\n  // she said "hi" // twice\n  "a": "http://example.org \\"x\\" /* no comment */", // "b": 1\n  "c": 2\n}'
    )

    assert read(text) == {'a': ('http://example.org "x" /* no comment */', 3), 'c': (2, 4)}


def test_a_group_can_begin_with_a_note_that_is_no_setting() -> None:
    text = written(
        [('accounts.home.provider', 'Whose it is', 'anthropic'), ('people.ann.web', 'The web', True)],
        notes={'accounts.home': 'has its key: yes', 'people': 'everyone'},
    )

    assert text == (
        '{\n'
        '  "accounts": {\n'
        '    "home": {\n'
        '      // has its key: yes\n'
        '\n'
        '      // Whose it is\n'
        '      "provider": "anthropic"\n'
        '    }\n'
        '  },\n'
        '\n'
        '  "people": {\n'
        '    // everyone\n'
        '\n'
        '    "ann": {\n'
        '      // The web\n'
        '      "web": true\n'
        '    }\n'
        '  }\n'
        '}\n'
    )
    # A note is a comment: read back, only the settings are there.
    assert read(text, lambda name: True) == {'accounts.home.provider': ('anthropic', 7), 'people.ann.web': (True, 16)}


def test_the_groups_of_a_file_can_be_said_by_what_knows_them() -> None:
    text = '{\n  "accounts": {\n    "work": {"provider": "openai"},\n    "old": null\n  },\n  "look": {"a": 1}\n}'

    found = read(text, lambda name: name == 'accounts' or name.startswith('accounts.'))

    # A group that is null is a value, and so is an object under a name that is no group.
    assert found == {'accounts.work.provider': ('openai', 3), 'accounts.old': (None, 4), 'look': ({'a': 1}, 6)}
