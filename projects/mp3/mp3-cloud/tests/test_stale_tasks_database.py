"""Outil de maintenance : taches bloquees (D14)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.catalogue import initialize_catalogue
from app.models.tables import Task
from scripts.mark_stale_tasks import mark_stale_tasks

pytestmark = pytest.mark.postgres
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


@pytest_asyncio.fixture
async def factory(committed_postgres_database):
    engine = create_async_engine(committed_postgres_database.url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        await initialize_catalogue(session)
    try:
        yield factory
    finally:
        await engine.dispose()


def task(status, age_minutes):
    created = NOW - timedelta(minutes=age_minutes + 5)
    return {
        "task_id": str(uuid4()), "task_type": "FAILURE_PREDICTION", "priority": "MEDIUM",
        "critical": False, "origin_fog_id": "FOG_A", "current_fog_id": "FOG_A",
        "machine_id": "M01", "status": status, "created_at": created,
        "last_received_at": NOW - timedelta(minutes=age_minutes),
    }


async def seed(factory):
    rows = [
        task("QUEUED", 180), task("RUNNING", 120), task("CREATED", 90),   # perimees (> 60 min)
        task("RUNNING", 5), task("QUEUED", 30),                           # recentes : a laisser
        task("COMPLETED", 500), task("FAILED", 500),                      # terminees : intactes
    ]
    async with factory() as session, session.begin():
        await session.execute(insert(Task), rows)


async def statuses(factory):
    async with factory() as session:
        return sorted((await session.execute(select(Task.status))).scalars().all())


@pytest.mark.asyncio
async def test_preview_changes_nothing(factory):
    await seed(factory)
    before = await statuses(factory)
    async with factory() as session, session.begin():
        result = await mark_stale_tasks(session, timedelta(minutes=60), apply=False, now=NOW)
    assert result["stale_total"] == 3
    assert result["marked_failed"] == 0 and result["dry_run"] is True
    assert result["stale_by_status"] == {"QUEUED": 1, "RUNNING": 1, "CREATED": 1}
    assert await statuses(factory) == before


@pytest.mark.asyncio
async def test_apply_marks_only_old_unfinished_tasks(factory):
    await seed(factory)
    async with factory() as session, session.begin():
        result = await mark_stale_tasks(session, timedelta(minutes=60), apply=True, now=NOW)
    assert result["marked_failed"] == 3
    # 4 FAILED (3 perimees + 1 deja FAILED), 1 COMPLETED, 2 recentes intactes (QUEUED, RUNNING)
    expected = ["COMPLETED", "FAILED", "FAILED", "FAILED", "FAILED", "QUEUED", "RUNNING"]
    assert await statuses(factory) == expected


@pytest.mark.asyncio
async def test_nothing_stale_is_a_noop(factory):
    async with factory() as session, session.begin():
        result = await mark_stale_tasks(session, timedelta(minutes=60), apply=True, now=NOW)
    assert result["stale_total"] == 0 and result["marked_failed"] == 0
