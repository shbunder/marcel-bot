"""Puts the pieces together. Start with: uvicorn marcel_server.main:build --factory"""

import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import httpx2
from fastapi import FastAPI
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import Model, parse_model_id
from pydantic_ai.toolsets import AbstractToolset

from marcel_server.agent import Kept, MarcelAgent, MemberDeps, build_agent
from marcel_server.api import Answering, create_app
from marcel_server.avatar_drawings import AvatarDrawings
from marcel_server.backup_watch import BackupWatch
from marcel_server.config import NoSpendingAllowedError, Settings
from marcel_server.connections import KitService, OfferConnections
from marcel_server.conversations import MemberConversations
from marcel_server.family import FamilyFile
from marcel_server.files import MEMBERS, clear_staged, memory_store
from marcel_server.helper_tasks import HelpWithTasks
from marcel_server.jobs import Jobs
from marcel_server.no_key import key_missing_for
from marcel_server.own_settings import OwnSettings
from marcel_server.projects import Projects
from marcel_server.proofs import Proofs
from marcel_server.push import ApplePush, Push, PushAddresses
from marcel_server.sidekick import Sidekicks
from marcel_server.spending import SqliteSpendStore
from marcel_server.summaries import writes_its_own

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
        refuse_to_start_with_a_model_that_cannot_be_used(settings)
        refuse_to_start_with_an_unpriced_model(settings)
        return build_backend(settings).app
    except NoSpendingAllowedError as refused:
        # The sentence alone, and the start stops with an error code: no traceback.
        raise SystemExit(str(refused)) from None


def say_the_commit() -> None:
    """The first line of the log, also of a start that is then refused: which commit this is. The image holds
    it (`make image`). Only in the log: `/health` answers anyone on the internet (MAR-78)."""
    logger.info('marcel-server starts, commit %s', os.environ.get('MARCEL_COMMIT') or 'not known')


def refuse_to_start_with_a_model_that_cannot_be_used(settings: Settings) -> None:
    """Stops at the start, in one sentence, when a model Marcel is set to use cannot be made, for another reason
    than a missing key: otherwise every message would fail later. Without its provider's key Marcel starts, and a
    message is answered with the sentence that says where to put it (no_key.py)."""
    for setting, model in _models(settings):
        key, error = key_missing_for(model)
        if key is not None:
            logger.warning(
                '%s is empty, and %s (%r) needs it: no message is answered until it is set', key, setting, model
            )
        if error is not None:
            raise RuntimeError(
                f'{setting} is {model!r}, which the model library cannot use: {error}. '
                'Fix that, then start Marcel again.'
            )


def _models(settings: Settings) -> list[tuple[str, str]]:
    """The models Marcel is set to use, by the setting that names them. `test` is the library's stand-in."""
    return [
        (setting, model)
        for setting, model in (
            ('MARCEL_MODEL', settings.model),
            ('MARCEL_FALLBACK_MODEL', settings.fallback_model),
            ('MARCEL_SIDE_CHAT_MODEL', settings.side_chat_model),
            ('MARCEL_JOB_MODEL', settings.job_model),
            ('MARCEL_HELPER_MODEL', settings.helper_model),
        )
        if model not in ('', 'test')
    ]


def refuse_to_start_with_an_unpriced_model(settings: Settings) -> None:
    """Stops at the start, in one sentence, when a model Marcel is set to use has no price in the model
    library's price list: the daily limits would count its replies as free (BE-16). The library's
    stand-in, `test`, costs nothing."""
    for setting, model in _models(settings):
        if not _priced(model):
            raise RuntimeError(
                f'{setting} is {model!r}, a model the price list does not know, so the daily limits would '
                'count it as free. Choose a model it knows, or update marcel-server. Then start Marcel again.'
            )


def _priced(model: str) -> bool:
    """Whether the daily limits can price a reply of `model`, asked the way they ask."""
    provider, name = parse_model_id(model)
    try:
        ModelResponse(parts=[], model_name=name, provider_name=provider).cost()
    except LookupError:
        return False
    return True


class _ToStandardError(logging.Handler):
    """Writes each line to the standard error of the moment, the way Python's own last-resort
    handler does."""

    def emit(self, record: logging.LogRecord) -> None:
        sys.stderr.write(self.format(record) + '\n')


def show_marcels_log() -> None:
    """Writes marcel_server's own lines, from INFO up, with their level and source. Uvicorn sets up only
    its own loggers; without this, Python prints warnings only and the usage lines are lost."""
    marcels = logging.getLogger('marcel_server')
    marcels.setLevel(logging.INFO)
    if not any(isinstance(handler, _ToStandardError) for handler in marcels.handlers):
        handler = _ToStandardError()
        handler.setFormatter(logging.Formatter('%(levelname)s %(name)s: %(message)s'))
        marcels.addHandler(handler)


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
    side_chat_model: Model | str | None = None,
) -> Backend:
    """Everything kept on disk lives in the data folder: the family, conversations, memory, and the
    key marcel-server signs its proofs to connection services with.

    `services`: the family's connection service, built with the kit, or none. Its tools are read at the start.
    `side_chat_model`: the model side chats are answered by, given as an object; left out, the one in settings."""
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
            HelpWithTasks(services, settings, spending),
        ],
        kept=Kept(jobs=jobs, conversations=conversations, spending=spending),
    )
    own = OwnSettings(data / MEMBERS, family, ZoneInfo(settings.timezone))
    push = Push(PushAddresses(data / 'push.json'), apple_push(settings), own, family.now)
    drawings = AvatarDrawings.of(settings, data / MEMBERS, family.now, spending)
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
            side_chat_model=settings.side_chat_model if side_chat_model is None else side_chat_model,
            job_model=settings.job_model,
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
