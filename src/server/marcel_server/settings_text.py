"""A file of settings as a member reads and types it: JSON with comments (docs/contract.md, "Settings").

The server writes the text from the values, every setting with its one line of explanation above it, so the list
and the file can never differ. What a member typed is read back with the line of everything in it, so a mistake
is told with its line. A comment the member adds is not kept.
"""

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from marcel_server.hide_keys import hidden
from marcel_server.words import ENGLISH, Language, Said

_CANNOT_BE_READ = Said('This cannot be read: {what}', 'Dit kan niet gelezen worden: {what}')
_TEXT_CANNOT_BE_READ = Said('This text cannot be read: {what}', 'Deze tekst kan niet gelezen worden: {what}')
_MISSING = Said('{what} is missing here.', 'Hier ontbreekt {what}.')
_NO_VALUE = Said(
    '{what} is not a value. A text goes between quotes.',
    '{what} is geen waarde. Een tekst staat tussen aanhalingstekens.',
)
_NO_NUMBER = Said('{what} is not a number a file can hold.', '{what} is geen getal dat in een bestand past.')
_TWICE = Said('{what} is here twice.', '{what} staat hier twee keer.')
_TOO_DEEP = Said('This is nested too deep.', 'Dit is te diep genest.')
_TOO_LONG = Said('This file is too long.', 'Dit bestand is te lang.')
_ENDS_BEFORE = Said('The file ends at the } before this.', 'Het bestand eindigt bij de } hiervoor.')

A_VALUE = Said('A value', 'een waarde')
A_NAME = Said('A name between quotes', 'een naam tussen aanhalingstekens')
A_COLON = Said('A colon', 'een dubbelepunt')
A_COMMA_OR_BRACKET = Said('A comma or ]', 'een komma of ]')
A_COMMA_OR_BRACE = Said('A comma or }', 'een komma of }')
THE_FIRST_BRACE = Said('The { the file begins with', 'de { waarmee het bestand begint')

LONGEST_QUOTE = 40
"""The most characters of what was typed that a mistake quotes."""

LOOKED_AT = 400
"""The most characters of what was typed that are looked at for a key, before the quote is cut."""

MOST_MISTAKES = 20
"""The most mistakes one answer holds; the last one then says how many more there are."""

_MORE = Said('And {count} more mistakes.', 'En nog {count} fouten.')

LARGEST_TEXT = 200_000
"""The most characters a typed file may be."""

DEEPEST = 8
"""How deep a typed file may be nested."""


@dataclass(frozen=True)
class Mistake:
    """Something wrong in what the member typed or sent: the line, from 1, and a sentence. Line 0: no line, as for
    a change that came without a text."""

    line: int
    says: Said
    # The setting it is about, so an app can show the sentence beside it. None: about the text itself.
    key: str | None = None

    def shown(self, language: Language = ENGLISH) -> dict[str, object]:
        return {'line': self.line, 'key': self.key, 'says': self.says.in_(language)}


class SavedInBetweenError(Exception):
    """Somebody saved since this was read. Nothing is changed."""


class MistakesError(Exception):
    """What was typed or sent cannot be saved. Nothing is changed."""

    def __init__(self, mistakes: Sequence[Mistake]) -> None:
        if len(mistakes) > MOST_MISTAKES:
            more = len(mistakes) - (MOST_MISTAKES - 1)
            mistakes = [*mistakes[: MOST_MISTAKES - 1], Mistake(0, _MORE.format(count=more))]
        super().__init__('; '.join(mistake.says.en for mistake in mistakes))
        self.mistakes = list(mistakes)


def shortly(text: str) -> str:
    """What was typed, as a mistake may quote it: its beginning, and nothing an answer cannot hold. This is the
    one place a mistake takes words of the member from, so no answer is far larger than what was sent, and half a
    character (a lone surrogate) cannot break it."""
    # Without anything that is or looks like a key: somebody may type one where a name belongs. Taken out before
    # the cut, so that no half of one is left.
    whole = hidden(text[:LOOKED_AT].encode(errors='replace').decode())
    return whole if len(whole) <= LONGEST_QUOTE else f'{whole[:LONGEST_QUOTE]}…'


def _mistake(line: int, says: Said, what: str | Said = '') -> MistakesError:
    """One mistake on this line. `what` is filled in: a word of the file, or a name in both languages."""
    if isinstance(what, Said):
        return MistakesError([Mistake(line, Said(says.en.format(what=what.en), says.nl.format(what=what.nl)))])
    what = shortly(what)
    return MistakesError([Mistake(line, Said(says.en.replace('{what}', what), says.nl.replace('{what}', what)))])


def written(values: Sequence[tuple[str, str, object]], notes: Mapping[str, str] | None = None) -> str:
    """The text of a file: each setting by its dotted key, with its sentence above it, in the order given. A key
    with a dot is nested in a group named by what stands before the dot; a group's settings stand together.
    `notes`: by the dotted name of a group, one line that stands first inside it, as a comment."""
    return '{\n' + _group(_nested(values), 1, '', notes or {}) + '\n}\n'


type _Tree = dict[str, '_Tree | tuple[str, object]']


def _nested(values: Sequence[tuple[str, str, object]]) -> _Tree:
    tree: _Tree = {}
    for key, says, value in values:
        *groups, name = key.split('.')
        inner = tree
        for group in groups:
            found = inner.setdefault(group, {})
            assert isinstance(found, dict), f'{key}: {group} is a setting and a group'
            inner = found
        inner[name] = (says, value)
    return tree


def _group(tree: _Tree, depth: int, under: str, notes: Mapping[str, str]) -> str:
    indent = '  ' * depth
    entries: list[str] = []
    for name, inner in tree.items():
        if isinstance(inner, dict):
            key = f'{under}{name}'
            note = f'{indent}  // {notes[key]}\n\n' if key in notes else ''
            within = _group(inner, depth + 1, f'{key}.', notes)
            entries.append(f'{indent}{json.dumps(name)}: {{\n{note}{within}\n{indent}}}')
        else:
            says, value = inner
            entries.append(f'{indent}// {says}\n{indent}{json.dumps(name)}: {_value(value, depth)}')
    return ',\n\n'.join(entries)


def _value(value: object, depth: int) -> str:
    """A value as JSON. A list or an object of more than a few words is spread over lines."""
    flat = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, dict | list) or len(flat) <= 60:
        return flat
    indent = '  ' * depth
    return json.dumps(value, ensure_ascii=False, indent=2).replace('\n', f'\n{indent}')


# MARK: Reading what was typed

_TOKEN = re.compile(
    r"""
    (?P<space>[ \t\r]+)
  | (?P<line>\n)
  | (?P<comment>//[^\n]*)
  | (?P<long>/\*.*?\*/)
  | (?P<mark>[{}\[\]:,])
  | (?P<text>"(?:[^"\\\n]|\\.)*")
  | (?P<word>[-+0-9A-Za-z_.]+)
    """,
    re.VERBOSE | re.DOTALL,
)


@dataclass(frozen=True)
class _Token:
    kind: str
    text: str
    line: int


def _tokens(text: str) -> list[_Token]:
    found: list[_Token] = []
    line, at = 1, 0
    while at < len(text):
        match = _TOKEN.match(text, at)
        if match is None:
            raise _mistake(line, _CANNOT_BE_READ, text[at : at + 20].splitlines()[0])
        kind = match.lastgroup or ''
        if kind in ('mark', 'text', 'word'):
            found.append(_Token(kind, match[0], line))
        line += match[0].count('\n')
        at = match.end()
    found.append(_Token('end', '', line))
    return found


class _Entries(dict[str, tuple[object, int]]):
    """An object as it was typed: its entries, each with its line."""


def _bare(value: object) -> object:
    """A value without the lines it was typed on."""
    if isinstance(value, _Entries):
        return {name: _bare(inner) for name, (inner, _) in value.items()}
    if isinstance(value, list):
        return [_bare(inner) for inner in value]  # pyright: ignore[reportUnknownVariableType]
    return value


@dataclass
class _Reader:
    """Reads the tokens of a file into `values`: every value by its dotted key, with its line."""

    tokens: list[_Token]
    at: int = 0

    def next(self) -> _Token:
        token = self.tokens[self.at]
        self.at += 1
        return token

    def peek(self) -> _Token:
        return self.tokens[self.at]

    def expect(self, mark: str, what: Said) -> _Token:
        token = self.next()
        if token.text != mark or token.kind != 'mark':
            raise _mistake(token.line, _MISSING, what)
        return token

    def value(self, depth: int) -> object:
        token = self.next()
        if token.kind == 'text':
            return _plain(token)
        if token.kind == 'word':
            return _word(token)
        if token.text == '[':
            return self.list_(depth + 1)
        if token.text == '{':
            return _Entries(self.object_(depth + 1))
        raise _mistake(token.line, _MISSING, A_VALUE)

    def list_(self, depth: int) -> list[object]:
        _not_deeper(depth, self.peek())
        found: list[object] = []
        while self.peek().text != ']':
            found.append(self.value(depth))
            if self.peek().text != ']':
                self.expect(',', A_COMMA_OR_BRACKET)
        self.next()
        return found

    def object_(self, depth: int) -> dict[str, tuple[object, int]]:
        """The entries between { and }, each with its line. A comma after the last one is fine."""
        _not_deeper(depth, self.peek())
        found: dict[str, tuple[object, int]] = {}
        while self.peek().text != '}':
            name = self.next()
            if name.kind != 'text':
                raise _mistake(name.line, _MISSING, A_NAME)
            key = str(_plain(name))
            if key in found:
                raise _mistake(name.line, _TWICE, json.dumps(key, ensure_ascii=False))
            self.expect(':', A_COLON)
            found[key] = (self.value(depth), name.line)
            if self.peek().text != '}':
                self.expect(',', A_COMMA_OR_BRACE)
        self.next()
        return found


def _not_deeper(depth: int, token: _Token) -> None:
    if depth > DEEPEST:
        raise _mistake(token.line, _TOO_DEEP)


def _plain(token: _Token) -> object:
    try:
        return json.loads(token.text)
    except ValueError:
        raise _mistake(token.line, _TEXT_CANNOT_BE_READ, token.text[:40]) from None


def _word(token: _Token) -> object:
    try:
        value = json.loads(token.text)
    except ValueError:
        raise _mistake(token.line, _NO_VALUE, token.text[:40]) from None
    if isinstance(value, float) and not math.isfinite(value):
        raise _mistake(token.line, _NO_NUMBER, token.text[:40])
    return value


def read(text: str, groups: Sequence[str] | Callable[[str], bool] = ()) -> dict[str, tuple[object, int]]:
    """Every value a member typed, by its dotted key, with its line. `groups`: the dotted names that are groups
    of settings, or what says of a dotted name whether it is one, for a file whose groups come and go; an object
    under any other name is a value. Raises MistakesError when it cannot be read."""
    if len(text) > LARGEST_TEXT:
        raise _mistake(1, _TOO_LONG)
    # Some editors begin a file with a byte order mark; it is no part of the text.
    reader = _Reader(_tokens(text.removeprefix('\ufeff')))
    reader.expect('{', THE_FIRST_BRACE)
    top = reader.object_(1)
    end = reader.next()
    if end.kind != 'end':
        raise _mistake(end.line, _ENDS_BEFORE)
    return _flat(top, '', groups if callable(groups) else frozenset(groups).__contains__)


def _flat(
    entries: Mapping[str, tuple[object, int]], under: str, groups: Callable[[str], bool]
) -> dict[str, tuple[object, int]]:
    found: dict[str, tuple[object, int]] = {}
    for name, (value, line) in entries.items():
        key = f'{under}{name}'
        inner = _flat(value, f'{key}.', groups) if isinstance(value, _Entries) and groups(key) else None
        for name, (kept, at) in ({key: (_bare(value), line)} if inner is None else inner).items():
            if name in found:
                # Written with a dot and inside its group as well: the second one is the mistake.
                raise _mistake(max(at, found[name][1]), _TWICE, json.dumps(name, ensure_ascii=False))
            found[name] = (kept, at)
    return found
