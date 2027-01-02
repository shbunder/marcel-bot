"""MAR-250: what marcel-server writes for the member comes in the language their phone asks for, English or Dutch.

The app sends `Accept-Language` with every request. The English is what it always was: the other tests check it
without the header, and these check it with `en` asked for as well.
"""

import importlib
import re
from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx2
import pytest
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ToolCallPart
from pydantic_ai_harness.spend_limits import SpendLimitExceeded

import marcel_server
from marcel_server import (
    api,
    attachments,
    backup_watch,
    connections,
    cut_off,
    errors,
    introduction,
    job_runs,
    jobs,
    link,
    no_key,
    pairing_page,
    push,
    task_watch,
)
from marcel_server.errors import TookTooLongError, after_a_yes, plainly
from marcel_server.family import Member, Phone
from marcel_server.jobs import Job
from marcel_server.proofs import Proofs
from marcel_server.push import PushAddress, PushAddresses
from marcel_server.words import Said
from tests.support import app_driver
from tests.support.app_driver import AppDriver, events_in, start_marcel, turn_body
from tests.unit.test_backup_watch import Home
from tests.unit.test_files import streaming
from tests.unit.test_task_watch import Harry, phone_of, row

ANN = {'Authorization': 'Bearer ann-app-token'}
DUTCH = {'Accept-Language': 'nl-BE;q=1, en-BE;q=0.9'}
ENGLISH = {'Accept-Language': 'en-BE;q=1, nl-BE;q=0.9'}
BINS = 'Zet de vuilnisbakken buiten.'


# Every sentence in both languages: the Dutch the owner reads.

EVERY_SENTENCE = [
    (
        api._KEPT_AFTER_TOO_LONG,
        'Marcel took too long to answer and was stopped. What it did and wrote so far is kept.',
        'Marcel deed er te lang over en is gestopt. Wat hij tot nu toe deed en schreef, is bewaard.',
    ),
    (
        api._SIDE_CHAT_TOOK_TOO_LONG,
        'Marcel took too long to answer and was stopped. Its words were not kept, and what it did may have been done.',
        'Marcel deed er te lang over en is gestopt. Zijn woorden zijn niet bewaard, en wat hij deed kan gedaan zijn.',
    ),
    (
        errors.NOT_FINISHED,
        "Something went wrong on Marcel's side, so this was not finished.",
        'Er ging iets mis bij Marcel, dus dit is niet afgemaakt.',
    ),
    (
        errors.MAY_HAVE_BEEN_DONE,
        'What you said yes to may have been done, and it will not be done again.',
        'Waar je ja op zei, kan gedaan zijn, en het wordt niet nog eens gedaan.',
    ),
    (
        api._ANSWER_HAD_BEFORE,
        'Marcel already acted on a yes to this, and what it was for may have been done. '
        'This answer was not carried out.',
        'Marcel heeft al gedaan wat je hier ja op zei, en dat kan gebeurd zijn. Dit antwoord is niet uitgevoerd.',
    ),
    (
        api._ANSWERED_BEFORE,
        'Marcel already has an answer to this, and this one was not carried out. '
        'Load the conversation to see what was answered.',
        'Marcel heeft hier al een antwoord op, en dit antwoord is niet uitgevoerd. '
        'Laad het gesprek om te zien wat er geantwoord is.',
    ),
    (
        api._NOT_WAITED_FOR,
        'Marcel no longer waits for this answer. Load the conversation to see what was answered.',
        'Marcel wacht niet meer op dit antwoord. Laad het gesprek om te zien wat er geantwoord is.',
    ),
    (api._NO_SUCH_FILE, 'There is no such photo or file.', 'Die foto of dat bestand bestaat niet.'),
    (
        attachments.TOO_LARGE,
        'This file is larger than 5 MB, so Marcel cannot take it. Send a smaller one.',
        'Dit bestand is groter dan 5 MB, dus Marcel kan het niet aannemen. Stuur een kleiner bestand.',
    ),
    (
        attachments.TOO_MANY,
        'A message can carry at most 5 photos or files. Send the rest in another one.',
        "Een bericht kan hoogstens 5 foto's of bestanden meenemen. Stuur de rest in een volgend bericht.",
    ),
    (
        attachments.UNKNOWN_KIND,
        'Marcel takes photos (JPEG, PNG, GIF or WebP) and PDF files. This one is another kind, so it was not sent.',
        "Marcel neemt foto's (JPEG, PNG, GIF of WebP) en pdf-bestanden aan. Dit is een andere soort, dus het is niet "
        'verstuurd.',
    ),
    (
        attachments.TOO_LONG,
        'This message is longer than Marcel can read at once, about 4 MB of text. Send it in shorter parts.',
        'Dit bericht is langer dan Marcel in één keer kan lezen, ongeveer 4 MB tekst. Stuur het in kortere delen.',
    ),
    (
        attachments.UNREADABLE,
        'This photo or file could not be read, so it was not sent. Try it again.',
        'Deze foto of dit bestand kon niet gelezen worden, dus het is niet verstuurd. Probeer het opnieuw.',
    ),
    (
        errors.TOO_MUCH_FOR_ONE_MESSAGE,
        'This needed more work than Marcel may do for one message, so it was stopped. '
        'Try again, or ask for less at once.',
        'Dit vroeg meer werk dan Marcel voor één bericht mag doen, dus het is gestopt. '
        'Probeer opnieuw, of vraag minder tegelijk.',
    ),
    (
        errors.DAILY_LIMIT,
        "You have reached today's spending limit. A parent can raise it.",
        'Je hebt de uitgavenlimiet van vandaag bereikt. Een ouder kan ze verhogen.',
    ),
    (
        errors.FAILED,
        "Something went wrong on Marcel's side, so this message was not answered. Try again in a moment.",
        'Er ging iets mis bij Marcel, dus dit bericht kreeg geen antwoord. Probeer het zo meteen opnieuw.',
    ),
    (
        api._HAD_BEFORE,
        'Marcel already has this message. Load the conversation to see it, or send it as a new message.',
        'Marcel heeft dit bericht al. Laad het gesprek om het te zien, of stuur het als een nieuw bericht.',
    ),
    (
        api._CANNOT_KEEP,
        'Marcel cannot keep track of messages right now, so this one was not answered. Try again later.',
        'Marcel kan nu geen berichten bijhouden, dus dit bericht kreeg geen antwoord. Probeer het later opnieuw.',
    ),
    (api._STILL_ANSWERING, 'Marcel is still answering your last message', 'Marcel is nog bezig met je vorige bericht'),
    (
        api._STILL_ANSWERING_ON_THE_SIDE,
        'Marcel is still answering your last message in this side chat',
        'Marcel is nog bezig met je vorige bericht in dit zijgesprek',
    ),
    (
        api._MAIN_STILL_ANSWERING,
        'Marcel is still answering in your conversation. Send it again when the answer is done.',
        'Marcel is nog aan het antwoorden in je gesprek. Stuur het opnieuw als dat antwoord klaar is.',
    ),
    (
        api._MAIN_WAITS_FOR_AN_ANSWER,
        'Your conversation is waiting for your answer to a question. Answer it, then send this again.',
        'Je gesprek wacht op je antwoord op een vraag. Beantwoord die, en stuur dit dan opnieuw.',
    ),
    (api._NO_SIDE_CHAT, 'There is no side chat with that id.', 'Er is geen zijgesprek met die id.'),
    (
        api._NO_SERVICE,
        'This family has no connection service set up, so there is nothing to sign in to or switch off.',
        'Dit gezin heeft geen verbindingsdienst, dus er is niets om je bij aan te melden of uit te zetten.',
    ),
    (
        connections.SCREENS_NOT_ANSWERING,
        'The connection service is not answering right now. Nothing was changed. Try again in a moment.',
        'De verbindingsdienst antwoordt nu niet. Er is niets veranderd. Probeer het zo meteen opnieuw.',
    ),
    (
        connections.SCREENS_CANNOT_USE,
        'The connection service gave an answer Marcel could not use. Nothing is known to have changed. '
        'If it keeps happening, tell whoever looks after the family server.',
        'De verbindingsdienst gaf een antwoord waar Marcel niets mee kan. Voor zover bekend is er niets veranderd. '
        'Blijft het gebeuren, laat het dan weten aan wie Marcel thuis beheert.',
    ),
    (connections.NO_SUCH_CONNECTION, 'There is no connection with that name.', 'Er is geen verbinding met die naam.'),
    (connections.NO_SUCH_ENTRY, 'There is no list or entry with that name.', 'Er is geen lijst of item met die naam.'),
    (push.ANSWERED, 'Answered your message.', 'Heeft je bericht beantwoord.'),
    (push.GO_ON, 'Open Marcel to go on.', 'Open Marcel om verder te gaan.'),
    (job_runs._ON_THE_PHONE[job_runs.JOB_DONE], 'Did something you asked for.', 'Heeft iets gedaan wat je vroeg.'),
    (
        job_runs._ON_THE_PHONE[job_runs.NEEDS_YOU],
        'Something you asked for needs you.',
        'Iets wat je vroeg, heeft jou nodig.',
    ),
    (
        job_runs._ON_THE_PHONE[job_runs.JOB_FAILED],
        'Something you asked for could not be done.',
        'Iets wat je vroeg, kon niet gebeuren.',
    ),
    (
        job_runs._ON_THE_PHONE[job_runs.JOB_UNSURE],
        'Something you asked for may not have been done.',
        'Iets wat je vroeg, is misschien niet gebeurd.',
    ),
    (
        backup_watch._LATE,
        'The nightly backup of {name} has not worked since {en}.',
        'De nachtelijke back-up van {name} werkt niet meer sinds {nl}.',
    ),
    (
        backup_watch._AGAIN,
        'The nightly backup of {name} works again.',
        'De nachtelijke back-up van {name} werkt weer.',
    ),
    (
        task_watch._SILENT,
        'The connection service {service} has not answered for an hour.',
        'De verbindingsdienst {service} antwoordt al een uur niet.',
    ),
    (
        task_watch._ANSWERS_AGAIN,
        'The connection service {service} answers again.',
        'De verbindingsdienst {service} antwoordt weer.',
    ),
    # What a member reads when a device of theirs could not be asked (link.py).
    (
        link.DeviceOffError().said,
        'That device is off or out of reach right now, so this could not be done.',
        'Dat apparaat staat uit of is nu niet bereikbaar, dus dit kon niet.',
    ),
    (
        link.NotOfferedError('read_file').said,
        'That device does not offer read_file right now.',
        'Dat apparaat biedt read_file nu niet aan.',
    ),
    (
        link.RefusedError('not  in\na lent folder').said,
        'The device refused: not in a lent folder',
        'Het apparaat weigerde: not in a lent folder',
    ),
    (
        link.NotTheFormError().said,
        'The device answered in a form Marcel does not know, so its answer was not used.',
        'Het apparaat antwoordde in een vorm die Marcel niet kent, dus het antwoord is niet gebruikt.',
    ),
    (
        link.NoAnswerError().said,
        'The device did not answer within 60 seconds, so this was stopped. Ask for less at one time.',
        'Het apparaat antwoordde niet binnen 60 seconden, dus dit is gestopt. Vraag minder in één keer.',
    ),
    # A server without the key of its AI, told where its keys are kept and not told (no_key.py).
    (
        no_key.sentence('ANTHROPIC_API_KEY', '~/keys.env'),
        'Marcel has no key for its AI yet, so it cannot answer. On the server, put ANTHROPIC_API_KEY in the file '
        '~/keys.env and start Marcel again.',
        'Marcel heeft nog geen sleutel voor zijn AI en kan dus niet antwoorden. Zet op de server ANTHROPIC_API_KEY in '
        'het bestand ~/keys.env en start Marcel opnieuw.',
    ),
    (
        no_key.sentence('ANTHROPIC_API_KEY', ''),
        'Marcel has no key for its AI yet, so it cannot answer. On the server, put ANTHROPIC_API_KEY in its settings '
        'and start Marcel again.',
        'Marcel heeft nog geen sleutel voor zijn AI en kan dus niet antwoorden. Zet op de server ANTHROPIC_API_KEY in '
        'de instellingen en start Marcel opnieuw.',
    ),
]


@pytest.mark.parametrize(('said', 'english', 'dutch'), EVERY_SENTENCE)
def test_every_sentence_in_both_languages(said: Any, english: str, dutch: str) -> None:
    assert (said.in_('en'), said.in_('nl')) == (english, dutch)


# Turn errors, in both languages.


@pytest.mark.parametrize(
    ('error', 'code', 'sentence'),
    [
        (TookTooLongError(api._SIDE_CHAT_TOOK_TOO_LONG), 'took_too_long', api._SIDE_CHAT_TOOK_TOO_LONG),
        (SpendLimitExceeded("Budget 'turn' of $1 is spent"), 'failed', errors.TOO_MUCH_FOR_ONE_MESSAGE),
        (SpendLimitExceeded("Budget 'daily' of $1 is spent"), 'daily_limit', errors.DAILY_LIMIT),
        (UsageLimitExceeded('anything else'), 'failed', errors.FAILED),
    ],
)
def test_a_turn_error_in_either_language(error: Exception, code: str, sentence: Any) -> None:
    assert plainly(error, 'nl') == (code, sentence.nl)
    assert plainly(error, 'en') == (code, sentence.en)
    assert plainly(error) == (code, sentence.en)


def test_a_turn_that_ran_out_of_time_keeps_its_english_text_for_the_log() -> None:
    assert str(TookTooLongError(api._SIDE_CHAT_TOOK_TOO_LONG)) == api._SIDE_CHAT_TOOK_TOO_LONG.en


@pytest.mark.parametrize(
    ('names', 'english', 'dutch'),
    [
        ([], '', ''),
        (
            ['find_it'],
            ' This step did not finish, so it is not known whether they were done: find it.',
            ' Deze stap is niet afgemaakt, dus het is niet bekend of hij gedaan is: find it.',
        ),
        (
            ['find_it', 'read_it', 'find_it'],
            ' These steps did not finish, so it is not known whether they were done: find it, read it.',
            ' Deze stappen zijn niet afgemaakt, dus het is niet bekend of ze gedaan zijn: find it, read it.',
        ),
    ],
)
def test_a_turn_that_ran_out_of_time_names_its_hung_steps_in_both_languages(
    names: list[str], english: str, dutch: str
) -> None:
    hung = [ToolCallPart(name, {}) for name in names]

    said = api._took_too_long_and_kept(hung)

    assert said.en == api._KEPT_AFTER_TOO_LONG.en + english
    assert said.nl == api._KEPT_AFTER_TOO_LONG.nl + dutch


def test_after_a_yes_the_error_says_the_yes_may_have_been_done_in_both_languages() -> None:
    failed = after_a_yes(errors.FAILED)
    limit = after_a_yes(errors.DAILY_LIMIT)

    assert failed.en == f'{errors.NOT_FINISHED.en} {errors.MAY_HAVE_BEEN_DONE.en}'
    assert failed.nl == f'{errors.NOT_FINISHED.nl} {errors.MAY_HAVE_BEEN_DONE.nl}'
    assert limit.nl == f'{errors.DAILY_LIMIT.nl} {errors.MAY_HAVE_BEEN_DONE.nl}'


def test_the_app_is_told_of_a_turn_error_in_its_language(marcel: AppDriver) -> None:
    marcel.family.change('ben', daily_budget_usd=Decimal('0'))
    for language, sentence in ((DUTCH, errors.DAILY_LIMIT.nl), (ENGLISH, errors.DAILY_LIMIT.en)):
        headers = {'Authorization': 'Bearer ben-app-token', **language}
        told = events_in(marcel.client.post('/agent', json=turn_body('Hallo'), headers=headers).text)[-1]
        assert (told['type'], told['code'], told['message']) == ('RUN_ERROR', 'daily_limit', sentence)


def test_a_failed_side_chat_turn_is_told_in_its_language_too(marcel: AppDriver) -> None:
    side_chat = marcel.start_side_chat('ann')
    marcel.model.break_next_reply()

    answer = marcel.client.post(f'/side-chats/{side_chat}/agent', json=turn_body('Hallo'), headers=ANN | DUTCH)

    assert events_in(answer.text)[-1]['message'] == errors.FAILED.nl


# Refusals, in both languages.


def test_a_refusal_comes_in_the_language_asked_for(marcel: AppDriver) -> None:
    dutch = marcel.client.get('/side-chats/nothing-here', headers=ANN | DUTCH)
    english = marcel.client.get('/side-chats/nothing-here', headers=ANN | ENGLISH)
    neither = marcel.client.get('/side-chats/nothing-here', headers=ANN)

    assert (dutch.status_code, dutch.json()) == (404, {'detail': api._NO_SIDE_CHAT.nl})
    assert english.json() == neither.json() == {'detail': api._NO_SIDE_CHAT.en}


def test_a_refusal_with_only_one_sentence_is_sent_as_it_is(marcel: AppDriver) -> None:
    refused = marcel.client.get('/conversation', headers=DUTCH)

    assert (refused.status_code, refused.json()) == (401, {'detail': 'unknown or missing app token'})


def test_a_refusal_keeps_its_headers(marcel: AppDriver) -> None:
    refused = marcel.client.delete('/conversation', headers=ANN | DUTCH)

    assert (refused.status_code, refused.json()) == (405, {'detail': 'Method Not Allowed'})
    assert refused.headers['allow'] == 'GET'


def test_a_message_sent_twice_is_refused_in_dutch(marcel: AppDriver) -> None:
    hello = turn_body('Hallo')
    assert marcel.client.post('/agent', json=hello, headers=ANN).status_code == 200
    assert marcel.client.post('/agent', json=turn_body('Iets anders'), headers=ANN).status_code == 200

    again = marcel.client.post('/agent', json=hello, headers=ANN | DUTCH)

    assert (again.status_code, again.json()) == (409, {'detail': api._HAD_BEFORE.nl})


# Job lines, in both languages.


def test_a_job_line_is_in_the_language_of_the_turn_that_added_it(marcel: AppDriver) -> None:
    call = ('schedule_job', {'instruction': BINS, 'first_time': '2026-12-21 08:00', 'repeat': 'weekly'})
    with marcel.agent.override(model=streaming(call)):
        events = events_in(marcel.client.post('/agent', json=turn_body('Graag'), headers=ANN | DUTCH).text)

    [line] = [event['content']['text'] for event in events if event.get('activityType') == 'job_change']
    assert line == f'Taak toegevoegd: elke maandag om 08:00, voor het eerst op maandag 21 december 2026. {BINS}'


def test_a_cancelled_job_line_is_in_dutch(marcel: AppDriver) -> None:
    job = marcel.jobs.add('ann', BINS, datetime(2026, 12, 21, 8, 0), 'daily')
    with marcel.agent.override(model=streaming(('cancel_job', {'job_id': job.id}))):
        events = events_in(marcel.client.post('/agent', json=turn_body('Stop'), headers=ANN | DUTCH).text)

    [line] = [event['content']['text'] for event in events if event.get('activityType') == 'job_change']
    assert line == f'Taak geschrapt: elke dag om 08:00. {BINS}'


@pytest.mark.parametrize(
    ('repeat', 'english', 'dutch'),
    [
        (
            'once',
            'Job added: once, on Monday 21 December 2026 at 08:00. {i}',
            'Taak toegevoegd: één keer, op maandag 21 december 2026 om 08:00. {i}',
        ),
        (
            'daily',
            'Job added: every day at 08:00, first on Monday 21 December 2026. {i}',
            'Taak toegevoegd: elke dag om 08:00, voor het eerst op maandag 21 december 2026. {i}',
        ),
        (
            'weekly',
            'Job added: every Monday at 08:00, first on Monday 21 December 2026. {i}',
            'Taak toegevoegd: elke maandag om 08:00, voor het eerst op maandag 21 december 2026. {i}',
        ),
        (
            'weekdays',
            'Job added: every weekday at 08:00, first on Monday 21 December 2026. {i}',
            'Taak toegevoegd: elke werkdag om 08:00, voor het eerst op maandag 21 december 2026. {i}',
        ),
    ],
)
def test_each_kind_of_job_line_in_both_languages(repeat: jobs.Repeat, english: str, dutch: str) -> None:
    job = Job('j1', BINS, datetime(2026, 12, 21, 8, 0), repeat)

    assert job.added('en') == job.added() == english.format(i=BINS)
    assert job.added('nl') == dutch.format(i=BINS)


def test_a_cancelled_job_once_in_both_languages() -> None:
    job = Job('j1', '{not a place}', datetime(2026, 12, 21, 8, 0), 'once')

    assert job.cancelled() == 'Job cancelled: once, on Monday 21 December 2026 at 08:00. {not a place}'
    assert job.cancelled('nl') == 'Taak geschrapt: één keer, op maandag 21 december 2026 om 08:00. {not a place}'
    # What the model reads stays English.
    assert job.listed() == 'j1: once, on Monday 21 December 2026 at 08:00. {not a place}'


def test_a_family_job_line_in_both_languages() -> None:
    job = Job('j1', BINS, datetime(2026, 12, 21, 8, 0), 'daily', by='ann')

    assert job.added() == f'Family job added: every day at 08:00, first on Monday 21 December 2026. {BINS}'
    assert (
        job.added('nl')
        == f'Gezinstaak toegevoegd: elke dag om 08:00, voor het eerst op maandag 21 december 2026. {BINS}'
    )
    assert job.cancelled() == f'Family job cancelled: every day at 08:00. {BINS}'
    assert job.cancelled('nl') == f'Gezinstaak geschrapt: elke dag om 08:00. {BINS}'


# Notifications, in both languages.


def give_address(marcel: AppDriver, language: dict[str, str], member: str = 'ann') -> None:
    headers = {'Authorization': f'Bearer {member}-app-token', **language}
    given = marcel.client.put('/push', json={'address': phone_of(member), 'sandbox': True}, headers=headers)
    assert given.status_code == 204, given.text


def test_a_notification_is_in_the_language_the_phone_gave_with_its_address(marcel: AppDriver) -> None:
    give_address(marcel, DUTCH)

    marcel.say_and_lose_the_connection('ann', 'Plan mijn week')
    marcel.wait_for_the_reply('ann')

    assert marcel.pushed == [(PushAddress(phone_of('ann'), sandbox=True, language='nl'), 'Marcel', push.ANSWERED.nl)]


def test_a_phone_that_asks_for_english_again_is_told_in_english(marcel: AppDriver) -> None:
    give_address(marcel, DUTCH)
    give_address(marcel, ENGLISH)

    marcel.say_and_lose_the_connection('ann', 'Plan my week')
    marcel.wait_for_the_reply('ann')

    assert [body for _, _, body in marcel.pushed] == [push.ANSWERED.en]


def ann_with_phones(*token_sha256: str) -> Member:
    return Member(
        id='ann', name='Ann', role='owner', phones=tuple(Phone(str(i), t) for i, t in enumerate(token_sha256))
    )


def test_the_language_is_kept_with_the_address_across_a_restart(tmp_path: Path) -> None:
    dutch = PushAddress('a1' * 32, sandbox=False, language='nl')
    PushAddresses(tmp_path / 'push.json').keep('ann', dutch, token_sha256='t1')

    assert PushAddresses(tmp_path / 'push.json').of(ann_with_phones('t1')) == {'t1': dutch}


def test_each_phone_of_a_member_keeps_its_own_language(tmp_path: Path) -> None:
    addresses = PushAddresses(tmp_path / 'push.json')
    dutch = PushAddress('a1', sandbox=True, language='nl')
    english = PushAddress('a2', sandbox=True, language='en')
    addresses.keep('ann', dutch, token_sha256='t1')
    addresses.keep('ann', english, token_sha256='t2')

    assert addresses.of(ann_with_phones('t1', 't2')) == {'t1': dutch, 't2': english}


def test_an_address_kept_without_a_language_is_told_in_english(tmp_path: Path) -> None:
    (tmp_path / 'push.json').write_text('{"t1": {"member": "ann", "address": "a1", "sandbox": true}}')

    assert PushAddresses(tmp_path / 'push.json').of(ann_with_phones('t1')) == {'t1': PushAddress('a1', sandbox=True)}


def test_a_job_that_ran_is_told_on_the_phone_in_dutch(marcel: AppDriver) -> None:
    give_address(marcel, DUTCH)
    marcel.jobs.add('ann', BINS, datetime(2026, 12, 13, 9, 0), 'once')

    marcel.run_due_jobs()

    assert [body for _, _, body in marcel.pushed] == ['Heeft iets gedaan wat je vroeg.']


@pytest.fixture
def harry() -> Harry:
    return Harry()


@pytest.fixture
def marcel_with_harry(harry: Harry) -> Generator[AppDriver]:
    with start_marcel(kit=harry.service) as driver:
        give_address(driver, DUTCH)
        yield driver


def test_the_owner_is_told_of_a_failing_task_in_dutch(marcel_with_harry: AppDriver, harry: Harry) -> None:
    marcel = marcel_with_harry
    harry.rows = [row(failed=3, success=marcel.clock.now), row(failed=3, member='ben')]
    marcel.look_at_the_tasks()
    harry.rows = [row(success=marcel.clock.now), row(success=marcel.clock.now, member='ben')]
    marcel.look_at_the_tasks()

    assert sorted(body for _, _, body in marcel.pushed) == [
        'De achtergrondtaak bank_fetch van harry blijft mislukken.',
        'De achtergrondtaak bank_fetch van harry werkt weer.',
        'De achtergrondtaak mail_sync van harry blijft mislukken voor een gezinslid.',
        'De achtergrondtaak mail_sync van harry werkt weer voor een gezinslid.',
    ]


def test_the_owner_is_told_of_a_silent_service_in_dutch(marcel_with_harry: AppDriver, harry: Harry) -> None:
    marcel = marcel_with_harry
    harry.instead = httpx2.ConnectError('down')
    marcel.look_at_the_tasks()
    marcel.clock.passes(hours=1)
    marcel.look_at_the_tasks()
    harry.instead = None
    marcel.look_at_the_tasks()

    assert [body for _, _, body in marcel.pushed] == [
        'De verbindingsdienst harry antwoordt al een uur niet.',
        'De verbindingsdienst harry antwoordt weer.',
    ]


def test_a_notice_kept_before_there_was_dutch_is_told_in_english() -> None:
    kept = task_watch._Notice(owner='ann', body='The connection service harry answers again.')

    assert kept.said().in_('nl') == 'The connection service harry answers again.'


@pytest.mark.anyio
async def test_the_owner_is_told_of_a_late_backup_in_dutch(tmp_path: Path) -> None:
    home = Home(tmp_path)
    [ann] = [member for member in home.family.members() if member.id == 'ann']
    dutch = PushAddress('ann-phone', sandbox=True, language='nl')
    PushAddresses(home.data / 'push.json').keep('ann', dutch, token_sha256=ann.phones[0].token_sha256)
    home.copy(hours_ago=27)
    await home.watch().look()
    home.copy(hours_ago=1)
    await home.watch().look()

    assert home.told() == [
        ('ann-phone', 'Marcel', 'De nachtelijke back-up van Marcel werkt niet meer sinds zaterdag 12 december.'),
        ('ann-phone', 'Marcel', 'De nachtelijke back-up van Marcel werkt weer.'),
    ]


# The assistant's introduction, in both languages.


def introduced(marcel: AppDriver, language: dict[str, str]) -> str:
    response = marcel.client.post('/assistant/introduction', headers=ANN | language)
    assert response.status_code == 201, response.text
    return response.json()['content']


def test_the_introduction_is_in_the_language_of_the_phone_that_finished_create_your_marcel(marcel: AppDriver) -> None:
    assert introduced(marcel, DUTCH) == (
        'Hoi, ik ben Marcel, je eigen assistent. Ik onthoud wat je me vertelt, en ik vraag het voor ik iets voor je '
        'verander.\n'
        'Tik op je iPhone bovenaan op mijn afbeelding om te veranderen hoe ik eruitzie en praat.'
    )


def test_the_introduction_in_english_is_as_it_was(marcel: AppDriver) -> None:
    assert introduced(marcel, ENGLISH) == introduction.words('Marcel', None)
    assert introduction.words('Marcel', None) == (
        "Hi, I'm Marcel, your own assistant. I remember what you tell me, and I ask before I change anything for you.\n"
        'On your iPhone, tap my picture at the top to change how I look and talk.'
    )


def test_the_pointer_to_connections_is_there_in_both_languages_when_something_can_be_connected() -> None:
    assert introduction.words('Pip', None, can_connect=True).endswith(
        '\nOne thing to start with: on your iPhone, tap my picture at the top and open Connections, and I can help '
        'with whatever you connect there.'
    )
    assert introduction.words('Pip', None, 'nl', can_connect=True).endswith(
        '\nOm te beginnen: tik op je iPhone bovenaan op mijn afbeelding en open Verbindingen, dan kan ik helpen met '
        'alles wat je daar verbindt.'
    )
    # One that is on comes first: then there is something to ask about right away.
    assert 'Connections' not in introduction.words('Pip', 'Agenda', can_connect=True)


def test_the_introduction_names_a_connection_that_is_on_in_dutch() -> None:
    said = introduction.words('Mar{cel}', 'Ag{enda}', 'nl')

    assert said == (
        'Hoi, ik ben Mar{cel}, je eigen assistent. Ik onthoud wat je me vertelt, en ik vraag het voor ik iets voor je '
        'verander.\nAg{enda} is al verbonden, dus je kunt me er meteen iets over vragen.\n'
        'Tik op je iPhone bovenaan op mijn afbeelding om te veranderen hoe ik eruitzie en praat.'
    )
    assert introduction.words('Marcel', 'Agenda').endswith(
        '\nAgenda is connected already, so you can ask me about it right away.\n'
        'On your iPhone, tap my picture at the top to change how I look and talk.'
    )


# A reply cut off by a restart, in both languages.


@pytest.mark.parametrize(
    ('language', 'line', 'pushed'),
    [
        (
            'nl',
            r'Mijn antwoord op je bericht van \w+dag \d+ \w+ om \d\d:\d\d is afgebroken doordat de server thuis '
            r'opnieuw opstartte, dus wat je vroeg, is misschien wel en misschien niet gedaan\.',
            'Een antwoord aan jou is afgebroken.',
        ),
        (
            'en',
            r'My reply to your message of \w+day \d+ \w+ at \d\d:\d\d was cut off by a restart of the home server, '
            r'so what you asked may or may not have been done\.',
            'A reply to you was cut off.',
        ),
    ],
)
def test_a_reply_cut_off_by_a_restart_is_told_in_the_language_of_its_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, language: str, line: str, pushed: str
) -> None:
    monkeypatch.setattr(app_driver, 'members_folder', lambda: tmp_path)
    with start_marcel() as before:
        before.say_and_lose_the_connection('ann', 'Bel de loodgieter', marcel_finishes=False, language=language)
        with start_marcel() as restarted:
            give_address(restarted, {'Accept-Language': language})
            portal = restarted.client.portal
            assert portal is not None
            kept = portal.call(restarted.conversations.of('ann').load, 'ann')
            assert kept is not None
            [told] = [found.content for message in kept.messages if (found := cut_off.cut_off_in(message))]
            assert re.fullmatch(line, told), told
            restarted.look_at_the_cut_offs()
            assert [body for _, _, body in restarted.pushed] == [pushed]


def test_a_turn_kept_before_there_was_dutch_is_told_in_english() -> None:
    [begun] = cut_off._KEPT.validate_json('[{"run": "r1", "at": "2026-12-21T08:00:00Z"}]')

    assert begun.language == 'en'


def test_a_reply_after_a_yes_cut_off_by_a_restart_in_dutch() -> None:
    at = datetime(2026, 12, 21, 8, 0, tzinfo=UTC)
    turns = cut_off.CutOffTurns.__new__(cut_off.CutOffTurns)
    turns.zone = ZoneInfo('Europe/Brussels')

    said = turns._line(cut_off.Begun(run='r1', at=at, yes=True, language='nl'))

    assert said == (
        'Mijn antwoord op je ja van maandag 21 december om 09:00 is afgebroken doordat de server thuis opnieuw '
        'opstartte, dus waar je ja op zei, kan gedaan zijn, en het wordt niet nog eens gedaan.'
    )


# The pairing page, in both languages.


def test_the_pairing_page_is_in_the_browsers_language(marcel: AppDriver) -> None:
    dutch = marcel.client.get('/pair', headers=DUTCH)
    english = marcel.client.get('/pair', headers={'Accept-Language': 'en'})

    assert '<html lang="nl">' in dutch.text
    assert '<h1>Open de Marcel-app en plak deze link</h1>' in dutch.text
    assert '<p>Het is de link waarop je tikte om hier te komen.</p>' in dutch.text
    assert '<html lang="en">' in english.text
    assert '<h1>Open the Marcel app and paste this link</h1>' in english.text
    assert '<p>It is the link you tapped to get here.</p>' in english.text
    assert dutch.headers['Vary'] == 'Accept-Language'
    assert dutch.headers['Content-Security-Policy'] == "default-src 'none'; style-src 'unsafe-inline'"


def test_the_page_for_a_code_scanned_outside_the_app_is_in_the_browsers_language(marcel: AppDriver) -> None:
    dutch = marcel.client.get('/sign-in', headers=DUTCH)
    english = marcel.client.get('/sign-in', headers={'Accept-Language': 'en'})

    assert '<html lang="nl">' in dutch.text
    assert '<h1>Scan deze code in de Marcel-app</h1>' in dutch.text
    assert (
        '<p>Open Marcel op een apparaat waarop je al bent aangemeld, ga naar je apparaten en scan de code daar.</p>'
        in dutch.text
    )
    assert '<html lang="en">' in english.text
    assert '<h1>Scan this code inside the Marcel app</h1>' in english.text
    assert (
        '<p>Open Marcel on a device where you are signed in already, go to your devices, and scan the code there.</p>'
        in english.text
    )


def test_that_page_has_the_owners_line_on_getting_the_app_and_nothing_without_one() -> None:
    last = (
        '<p>Open Marcel op een apparaat waarop je al bent aangemeld, ga naar je apparaten en scan de code daar.</p>\n'
    )

    assert f'{last}</main>' in pairing_page.sign_in_page('  ', 'nl')
    assert f'{last}<p>Ask Ann for &lt;the app&gt;</p>\n</main>' in pairing_page.sign_in_page(
        'Ask Ann for <the app>', 'nl'
    )


def test_without_the_owners_line_nothing_stands_after_the_page_says_where_the_link_came_from() -> None:
    assert '<p>Het is de link waarop je tikte om hier te komen.</p>\n</main>' in pairing_page.page('  ', 'nl')


def test_a_refusal_of_a_photo_keeps_its_english_for_the_log() -> None:
    refused = attachments.RefusedError(413, attachments.TOO_LARGE)

    assert (str(refused), refused.status, refused.said) == (attachments.TOO_LARGE.en, 413, attachments.TOO_LARGE)


def test_the_owners_line_on_getting_the_app_stands_as_written_in_either_language() -> None:
    page = pairing_page.page('Ask Ann for <the app>', 'nl')

    assert '<h1>Open de Marcel-app en plak deze link</h1>' in page
    assert '<p>Ask Ann for &lt;the app&gt;</p>\n</main>' in page


def test_the_pairing_page_keeps_its_style_whole() -> None:
    page = pairing_page.page('', 'nl')

    assert ':root { color-scheme: light dark; font: 100%/1.5 system-ui, sans-serif; }' in page
    assert 'h1 { font-size: 1.5rem; line-height: 1.3; }' in page
    assert '{{' not in page


# The connection screens, in both languages.


@pytest.fixture
def kit_requests() -> list[httpx2.Request]:
    return []


@pytest.fixture
def marcel_with_a_kit(kit_requests: list[httpx2.Request]) -> Generator[AppDriver]:
    def answer(request: httpx2.Request) -> httpx2.Response:
        kit_requests.append(request)
        if request.url.path.endswith('sign-in'):
            raise httpx2.ConnectError('down')
        return httpx2.Response(500 if request.method == 'POST' else 200, json={'connections': []})

    def service(proofs: Proofs) -> connections.KitService:
        return connections.KitService(
            'http://127.0.0.1:9/mcp', service='our-family', proofs=proofs, transport=httpx2.MockTransport(answer)
        )

    with start_marcel(kit=service) as driver:
        yield driver


def test_the_members_language_goes_on_to_the_connection_service(
    marcel_with_a_kit: AppDriver, kit_requests: list[httpx2.Request]
) -> None:
    marcel_with_a_kit.client.get('/connections', headers=ANN | DUTCH)
    marcel_with_a_kit.client.get('/connections', headers=ANN)

    assert [request.headers['Accept-Language'] for request in kit_requests] == ['nl', 'en']
    assert kit_requests[0].headers['Content-Type'] == 'application/json'


def test_the_connection_screens_own_sentences_are_in_dutch(marcel_with_a_kit: AppDriver) -> None:
    client = marcel_with_a_kit.client
    not_answering = client.post('/connections/vault/sign-in', json={}, headers=ANN | DUTCH)
    cannot_use = client.post('/connections/vault/switch-off', json={}, headers=ANN | DUTCH)
    no_such = client.post('/connections/No-Such/sign-in', json={}, headers=ANN | DUTCH)
    no_entry = client.post('/connections/vault/lists/keys/entries/X!/remove', json={}, headers=ANN | DUTCH)

    assert (not_answering.status_code, not_answering.json()) == (503, {'error': connections.SCREENS_NOT_ANSWERING.nl})
    assert (cannot_use.status_code, cannot_use.json()) == (503, {'error': connections.SCREENS_CANNOT_USE.nl})
    assert (no_such.status_code, no_such.json()) == (404, {'error': connections.NO_SUCH_CONNECTION.nl})
    assert (no_entry.status_code, no_entry.json()) == (404, {'error': connections.NO_SUCH_ENTRY.nl})


def test_without_a_connection_service_it_says_so_in_dutch(marcel: AppDriver) -> None:
    refused = marcel.client.post('/connections/vault/sign-in', json={}, headers=ANN | DUTCH)

    assert (refused.status_code, refused.json()) == (404, {'error': api._NO_SERVICE.nl})


# Every sentence the server holds ready in both languages, wherever it stands.


def _held_ready(found: object, seen: set[int]) -> list[Said]:
    """Every sentence in this value: itself, or inside a list, a tuple or a record of them."""
    if id(found) in seen:
        return []
    seen.add(id(found))
    if isinstance(found, Said):
        return [found]
    inside: object = found.values() if isinstance(found, dict) else found
    if isinstance(inside, list | tuple | type({}.values())):
        return [said for each in inside for said in _held_ready(each, seen)]
    return []


def _sentences_of_the_server() -> list[tuple[str, Said]]:
    """Each sentence a module of the server holds under a name of its own, with that name."""
    folder = Path(marcel_server.__file__).parent
    seen: set[int] = set()
    return [
        (f'{file.stem}.{name}', said)
        for file in sorted(folder.glob('*.py'))
        for name, value in sorted(vars(importlib.import_module(f'marcel_server.{file.stem}')).items())
        for said in _held_ready(value, seen)
    ]


def _places(text: str, language: str) -> list[str]:
    """What is filled in. A place named after the language itself takes a word that is given in both (a day)."""
    # By their look and not by `format`: a sentence that shows a brace of its own is filled in by no one.
    names = set(re.findall(r'\{([a-z_]+)\}', text))
    return sorted(names - {language})


def test_every_sentence_the_server_holds_ready_is_there_in_both_languages_with_the_same_places_to_fill_in() -> None:
    """Not their words, which only a reader can judge: that neither is missing or empty, that the Dutch is not the
    English left standing, and that what is filled in is filled in both."""
    sentences = _sentences_of_the_server()

    assert len(sentences) > 100, 'the sentences are no longer found where they stand'
    for name, said in sentences:
        assert said.en.strip() and said.nl.strip(), name
        assert said.en != said.nl, f'{name}: the Dutch is the English left standing'
        assert _places(said.en, 'en') == _places(said.nl, 'nl'), name
