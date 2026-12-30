"""Puts the pieces together. Start with: uvicorn marcel_server.main:build --factory"""

import logging
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import httpx2
from fastapi import FastAPI
from pydantic_ai.toolsets import AbstractToolset

from marcel_server.agent import Kept, MarcelAgent, MemberDeps, build_agent
from marcel_server.ai_file import HOME, FamilyAI, UnreadableError, home, job_model_of_home
from marcel_server.api import Answering, create_app
from marcel_server.avatar_drawings import AvatarDrawings
from marcel_server.backup_watch import BackupWatch
from marcel_server.config import NoSpendingAllowedError, Settings
from marcel_server.connections import KitService, OfferConnections
from marcel_server.conversations import MemberConversations
from marcel_server.family import FamilyFile
from marcel_server.family_settings import FamilySettings
from marcel_server.files import MEMBERS, clear_staged, memory_store
from marcel_server.helper_tasks import HelpWithTasks
from marcel_server.hide_keys import WithoutKeys, keep_keys_out_of
from marcel_server.jobs import Jobs
from marcel_server.no_key import key_missing_for
from marcel_server.own_settings import OwnSettings
from marcel_server.prices import priced
from marcel_server.projects import Projects
from marcel_server.proofs import Proofs
from marcel_server.push import ApplePush, Push, PushAddresses
from marcel_server.sidekick import Sidekicks
from marcel_server.spending import SqliteSpendStore
from marcel_server.summaries import writes_its_own
from marcel_server.which_model import Models, WhichModel, has_key, key_of, with_keys

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Backend:
    app: FastAPI
    agent: MarcelAgent
    services: tuple[KitService, ...] = ()
    push: Push | None = None
    drawings: AvatarDrawings | None = None
    sidekicks: Sidekicks | None = None


def build() -> FastAPI:
    show_marcels_log()
    say_the_commit()
    try:
        settings = Settings()
        ai = FamilyAI.with_settings(settings)
        say_which_ai(settings, ai)
        if not ai.saves():
            # Once the family saved its accounts, each was looked at when it was saved, and a start is never
            # refused for one: the owner changes it in the app, which needs the server.
            refuse_to_start_with_a_model_that_cannot_be_used(settings)
            refuse_to_start_with_an_unpriced_model(settings)
        return build_backend(settings).app
    except (NoSpendingAllowedError, UnreadableError) as refused:
        # The sentence alone, and the start stops with an error code: no traceback.
        raise SystemExit(str(refused)) from None


def say_the_commit() -> None:
    """The first line of the log, also of a start that is then refused: which commit this is. The image holds
    it (`make image`). Only in the log: `/health` answers anyone on the internet (MAR-78)."""
    logger.info('marcel-server starts, commit %s', os.environ.get('MARCEL_COMMIT') or 'not known')


GONE = ('MARCEL_SIDE_CHAT_MODEL', 'MARCEL_FALLBACK_MODEL', 'MARCEL_HELPER_MODEL')
"""Settings the server had before the family's AI accounts. A side chat uses what the member chose for Marcel, a
helper the normal model of the member's account, and what answers when a model cannot is the next level down."""


def say_which_ai(settings: Settings, ai: FamilyAI, keys: Mapping[str, str] = os.environ) -> None:
    """Says in the log which AI the family uses, and what somebody who looks after the server should know of it: a
    setting that means nothing any more, and an account whose key is missing. Never a key."""
    for account in ai.accounts():
        logger.info(
            'AI account %s (%s): quick is %s, normal is %s, deep is %s. Jobs and helpers work with normal.',
            account.name,
            account.provider or 'the stand-in',
            account.quick,
            account.normal,
            account.deep,
        )
    for setting in GONE:
        if keys.get(setting):
            logger.warning('%s is set and means nothing any more: the AI accounts say which model is used', setting)
    if ai.saves():
        _say_what_the_saved_accounts_leave_unused_and_miss(settings, ai, keys)
    elif settings.job_model and job_model_of_home(settings) is None:
        logger.warning(
            'MARCEL_JOB_MODEL (%r) is not of the provider of MARCEL_MODEL, so it is not used: an AI account has one '
            'provider',
            settings.job_model,
        )


def _say_what_the_saved_accounts_leave_unused_and_miss(
    settings: Settings, ai: FamilyAI, keys: Mapping[str, str]
) -> None:
    if 'model' in settings.model_fields_set or settings.job_model:
        logger.info('MARCEL_MODEL and MARCEL_JOB_MODEL are not used: the family saved its AI accounts')
    # For `home` the provider's own variable counts too: a message says which one, when it is missing (no_key.py).
    others = [account.name for account in ai.accounts() if account.name != HOME]
    for name in others:
        if not keys.get(key_of(name), '').strip():
            logger.warning('%s is empty: nobody on the AI account %s is answered until it is set', key_of(name), name)


def refuse_to_start_with_a_model_that_cannot_be_used(settings: Settings, keys: Mapping[str, str] = os.environ) -> None:
    """Stops at the start, in one sentence, when a model of the account the server's settings make cannot be made,
    for another reason than a missing key: otherwise every message would fail later. Without its provider's key
    Marcel starts, and a message is answered with the sentence that says where to put it (no_key.py)."""
    missing: list[str] = []
    for setting, model in _models(settings):
        key, error = key_missing_for(model)
        if error is not None:
            raise RuntimeError(
                f'{setting} is {model!r}, which the model library cannot use: {error}. '
                'Fix that, then start Marcel again.'
            )
        if key is not None and key not in missing:
            missing.append(key)
    if not keys.get(key_of(HOME), '').strip():
        for key in missing:
            logger.warning(
                '%s is empty, and the AI account %s needs it: no message is answered until it is set', key, HOME
            )


def _models(settings: Settings) -> list[tuple[str, str]]:
    """The models of the account the server's settings make, each once, by what names it. `test` is the library's
    stand-in."""
    account = home(settings)
    named = {
        account.model('normal'): 'MARCEL_MODEL' if 'model' in settings.model_fields_set else _level('normal'),
        account.model('deep'): 'MARCEL_MODEL' if 'model' in settings.model_fields_set else _level('deep'),
    }
    quick = 'MARCEL_JOB_MODEL' if job_model_of_home(settings) is not None else _level('quick')
    named.setdefault(account.model('quick'), quick)
    return [(setting, model) for model, setting in named.items() if model != 'test']


def _level(level: str) -> str:
    return f'The {level} model of the AI account {HOME}'


def refuse_to_start_with_an_unpriced_model(settings: Settings) -> None:
    """Stops at the start, in one sentence, when a model of the account the server's settings make has no price in
    the model library's price list: the daily limits would count its replies as free (BE-16). The library's
    stand-in, `test`, costs nothing."""
    for setting, model in _models(settings):
        if not priced(model):
            raise RuntimeError(
                f'{setting} is {model!r}, a model the price list does not know, so the daily limits would '
                'count it as free. Choose a model it knows, or update marcel-server. Then start Marcel again.'
            )


class _ToStandardError(logging.Handler):
    """Writes each line to the standard error of the moment, the way Python's own last-resort
    handler does."""

    def emit(self, record: logging.LogRecord) -> None:
        sys.stderr.write(self.format(record) + '\n')


UVICORNS = ('uvicorn', 'uvicorn.error', 'uvicorn.access')
"""The loggers uvicorn writes with, each with handlers of its own."""


def show_marcels_log() -> None:
    """Writes marcel_server's own lines, from INFO up, with their level and source. Uvicorn sets up only
    its own loggers; without this, Python prints warnings only and the usage lines are lost."""
    marcels = logging.getLogger('marcel_server')
    marcels.setLevel(logging.INFO)
    if not any(isinstance(handler, _ToStandardError) for handler in marcels.handlers):
        handler = _ToStandardError()
        # A provider's error may quote the key it refused (hide_keys.py).
        handler.setFormatter(WithoutKeys('%(levelname)s %(name)s: %(message)s'))
        marcels.addHandler(handler)
    # The web server lays out its own lines, and has set that up by now. A request's address or an error it writes
    # may quote a key just the same.
    keep_keys_out_of(*UVICORNS)


def build_backend(settings: Settings | None = None) -> Backend:
    """The backend as the server starts it, with the family's connection service at the configured address, or
    without one when none is named. `settings`: left out, read from the environment, as the server does."""
    settings = settings or Settings()
    service = settings.connection_service()
    if service is None:
        return assemble(settings)
    # Signs with the key assemble() makes at the start, in the same folder.
    proofs = Proofs.in_folder(settings.data_dir)
    kept = settings.data_dir / CONNECTIONS_KEPT
    kit = KitService(service.url, service=service.service, proofs=proofs, kept=kept)
    return assemble(settings, services=[kit])


APPLE_PUSH_KEY = 'apple-push-key.p8'


def apple_push(settings: Settings) -> ApplePush | None:
    """Apple's push service, when the family's key (`apple-push-key.p8` in the data folder) and its two
    ids are there. Without them, no phone is told anything (PUSH-1)."""
    key = settings.data_dir / APPLE_PUSH_KEY
    if not (key.exists() and settings.push_key_id and settings.push_team_id):
        return None
    return ApplePush(
        key_pem=key.read_text(),
        key_id=settings.push_key_id,
        team_id=settings.push_team_id,
        topic=settings.push_topic,
        # Apple's push service speaks HTTP/2 only.
        client=httpx2.AsyncClient(http2=True),
    )


def assemble(
    settings: Settings,
    *,
    toolsets: Sequence[AbstractToolset[MemberDeps]] = (),
    services: Sequence[KitService] = (),
    models: WhichModel | None = None,
) -> Backend:
    """Everything kept on disk lives in the data folder: the family, conversations, memory, and the
    key marcel-server signs its proofs to connection services with.

    `services`: the family's connection service, built with the kit, or none. Its tools are read at the start.
    `models`: says which model a member's work runs with; left out, the family's AI accounts say."""
    data = settings.data_dir
    family_file = data / 'family.json'
    if not family_file.exists():
        # Started on the wrong folder, a backend would otherwise look like a family with nobody in it.
        raise FileNotFoundError(
            f'{family_file} is missing. Add the first family member: python -m marcel_server.members add "<name>"'
        )
    family = FamilyFile(family_file)
    # Read once now, so that a family file that cannot be read stops the start. Otherwise the
    # backend would report itself healthy and then fail every member's request.
    family.members()
    # The key is made now if there is none yet, and a key that cannot be read stops the start.
    proofs = Proofs.in_folder(data)
    proofs.public_keys()
    # Memory's files go here; the library will not make the folder itself.
    (data / MEMBERS).mkdir(mode=0o700, exist_ok=True)
    clear_staged(data / MEMBERS)
    jobs = Jobs(data / MEMBERS, settings.timezone)
    conversations = MemberConversations(data / MEMBERS, two_copies=writes_its_own(settings.model))
    spending = SqliteSpendStore(data / 'spending.sqlite')
    own = OwnSettings(data / MEMBERS, family, ZoneInfo(settings.timezone))
    ai = FamilyAI.with_settings(settings)
    if models is None:
        models = Models(ai, with_keys(settings.secrets_file), own.model)
    # A member's choice of an exact model is looked at by the account they have.
    own.takes = models.takes
    agent = build_agent(
        settings,
        memory_store=memory_store(data / MEMBERS),
        toolsets=toolsets,
        connections=[
            *(service.capability() for service in services),
            # Marcel offers one of the member's connections with a card (MAR-8), only where there is a service.
            *([OfferConnections(services)] if services else []),
            # A goal for a helper with one connection's steps, such as the browser's (MAR-278).
            # Without a service it offers nothing.
            HelpWithTasks(services, settings, spending, models),
        ],
        kept=Kept(jobs=jobs, conversations=conversations, spending=spending),
        models=models,
    )
    push = Push(PushAddresses(data / 'push.json'), apple_push(settings), own, family.now)
    drawings = AvatarDrawings.of(settings, data / MEMBERS, family.now, spending, models)
    sidekicks = Sidekicks.of(settings, Projects(data / MEMBERS, family.now), spending)
    backups = BackupWatch(
        backups=settings.backup_dir,
        told=data / BACKUPS_TOLD,
        family=family,
        push=push,
        timezone=ZoneInfo(settings.timezone),
    )
    app = create_app(
        answering=Answering(
            agent,
            settings.max_seconds_per_turn,
            models=models,
            jobs=jobs,
            backups=backups,
            tasks_told=data / TASKS_TOLD,
            get_the_app=settings.get_the_app,
            public_url=settings.public_url,
            devices_seen=data / DEVICES_SEEN,
            devices_offers=data / DEVICES_OFFERS,
            sidekicks=sidekicks,
            drawings=drawings,
            own=own,
            of_the_family=FamilySettings(family, ai, has_key),
        ),
        family=family,
        proofs=proofs,
        conversations=conversations,
        services=services,
        push=push,
    )
    return Backend(app=app, agent=agent, services=tuple(services), push=push, sidekicks=sidekicks, drawings=drawings)


CONNECTIONS_KEPT = 'connections-kept.json'
"""The connection service's groups and tools as last read, for a start while it is out of reach (MAR-171)."""


DEVICES_OFFERS = 'devices-offers.json'
"""What each device last offered over its link, for the list of a member's devices while it is off."""

DEVICES_SEEN = 'devices-seen.json'
"""When each device last asked the server something, for the list of a member's devices."""

BACKUPS_TOLD = 'backups-told.json'
"""Which backups the owner was last told had stopped (OPS-8), so a restart does not tell them again."""

TASKS_TOLD = 'tasks-told.json'
"""What the owner was last told of the connection services' background tasks (KIT-13b), and what still has to be."""
