"""No key, and no part of one, in what is written for others to read."""

import logging
import sys

import pytest

from marcel_server.hide_keys import HIDDEN, WithoutKeys, hidden

A_KEY = 'sk-ant-not-a-real-key-0123456789'


@pytest.mark.parametrize(
    'name',
    ['MARCEL_KEY_WORK', 'MARCEL_KEY_HOME', 'ANTHROPIC_API_KEY', 'AWS_BEARER_TOKEN_BEDROCK', 'AWS_SECRET_ACCESS_KEY'],
)
def test_the_value_of_a_variable_that_holds_a_key_is_taken_out(name: str) -> None:
    value = 'Zq8-no-usual-shape-of-a-key'

    assert hidden(f'refused: {value}!', {name: value}) == f'refused: {HIDDEN}!'


def test_the_value_of_another_variable_stays() -> None:
    assert hidden('the model is claude-sonnet-5-6', {'MARCEL_MODEL': 'claude-sonnet-5-6'}) == (
        'the model is claude-sonnet-5-6'
    )


def test_a_short_value_is_no_key() -> None:
    # An empty or a tiny value would be taken out of every word of the log.
    assert hidden('a model of the family', {'MARCEL_KEY_HOME': '', 'MARCEL_KEY_WORK': 'mod'}) == 'a model of the family'


@pytest.mark.parametrize(
    'looks_like_one',
    [
        'sk-ant-api03-abcdefghijklmnop',
        'sk-proj-abcdefgh12345678',
        # As OpenAI quotes back the key it refused.
        'sk-proj-********************************************abcd',
        'sk-abcd*****wxyz',
        'gsk_abcdefgh12345678',
        'xai-abcdefgh12345678',
        'AIzaSyA-abcdefgh12345678',
        'AKIAABCDEFGHIJKLMNOP',
        'Bearer abcdefgh12345678abcdefgh',
    ],
)
def test_what_looks_like_a_key_or_a_part_of_one_is_taken_out_also_when_the_server_does_not_have_it(
    looks_like_one: str,
) -> None:
    said = hidden(f'Incorrect API key provided: {looks_like_one}. Find yours on the site.', {})

    assert said == f'Incorrect API key provided: {HIDDEN}. Find yours on the site.'


@pytest.mark.parametrize(
    'plain',
    [
        'anthropic:claude-sonnet-5-6 answered',
        'the setting key_of_the_garden_gate',
        'a project called sk-learn-something',
        'the file pk_garden_plans is lent',
        'MARCEL_KEY_WORK is empty: nobody on the AI account work is answered until it is set',
        'a task-list of 12 skills, key-value pairs and a risk-free try',
    ],
)
def test_plain_words_stay_as_they_are(plain: str) -> None:
    assert hidden(plain, {}) == plain


@pytest.mark.parametrize(
    'key',
    [
        'sk-abcdefgh1234.SECRETTAIL99',
        'sk-abcdefgh1234/SECRETTAIL99',
        'sk-abcdefgh1234+SECRET=TAIL99',
        'Zq8.no/usual+shape',
    ],
)
def test_a_key_of_the_server_goes_whole_whatever_characters_it_holds(key: str) -> None:
    assert hidden(f'refused: {key}, sorry', {'MARCEL_KEY_WORK': key}) == f'refused: {HIDDEN}, sorry'


def test_a_key_of_the_server_that_holds_another_goes_whole() -> None:
    keys = {'MARCEL_KEY_HOME': 'Zq8.no/usual', 'MARCEL_KEY_WORK': 'Zq8.no/usual+and.more'}

    assert hidden('refused: Zq8.no/usual+and.more, sorry', keys) == f'refused: {HIDDEN}, sorry'


def test_a_key_of_the_server_inside_what_looks_like_a_key_leaves_neither_end() -> None:
    said = hidden('refused: sk-proj-frontQz81Lm40Xw77tail99x, sorry', {'MARCEL_KEY_WORK': 'Qz81Lm40Xw77'})

    assert said == f'refused: {HIDDEN}, sorry'


def test_a_line_of_the_log_and_its_traceback_hold_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('MARCEL_KEY_WORK', 'Zq8-no-usual-shape-of-a-key')
    try:
        raise RuntimeError(f'401 for Zq8-no-usual-shape-of-a-key, also known as {A_KEY}')
    except RuntimeError:
        record = logging.LogRecord('marcel_server', logging.ERROR, __file__, 1, 'A turn ended: %s', (A_KEY,), None)
        record.exc_info = sys.exc_info()

    line = WithoutKeys('%(levelname)s %(message)s').format(record)

    assert line.startswith(f'ERROR A turn ended: {HIDDEN}\nTraceback')
    assert f'RuntimeError: 401 for {HIDDEN}, also known as {HIDDEN}' in line
    assert 'not-a-real-key' not in line
    assert 'Zq8' not in line
