"""Previsualise (ou marque FAILED) les taches restees CREATED/QUEUED/RUNNING trop longtemps.

Une tache reste bloquee quand ses evenements de fin (COMPLETED/FAILED) n'arrivent jamais, par
exemple apres une perte de messages MQTT sous saturation. Sans cet outil elle reste indefiniment
« en cours » dans l'API et dans le dashboard.

Depuis mp3-cloud :
    python -m scripts.mark_stale_tasks                       # apercu, ne modifie rien
    python -m scripts.mark_stale_tasks --older-than-minutes 120
    python -m scripts.mark_stale_tasks --apply               # passe les taches perimees en FAILED

Outil de maintenance volontaire : aucun worker ne l'execute. Seul le champ ``status`` est modifie.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.models.tables import Task

STALE_STATUSES = ("CREATED", "QUEUED", "RUNNING")


def positive_minutes(value: str) -> int:
    minutes = int(value)
    if minutes < 1:
        raise argparse.ArgumentTypeError("--older-than-minutes must be at least 1.")
    return minutes


async def mark_stale_tasks(
    session: AsyncSession,
    older_than: timedelta,
    apply: bool = False,
    now: datetime | None = None,
) -> dict:
    """Retourne un resume ; ne modifie la base que si ``apply`` est vrai."""
    cutoff = (now or datetime.now(UTC)) - older_than
    stale = (Task.status.in_(STALE_STATUSES), Task.last_received_at < cutoff)
    rows = (
        await session.execute(select(Task.status, func.count()).where(*stale).group_by(Task.status))
    ).all()
    by_status = {status: count for status, count in rows}
    total = sum(by_status.values())
    if apply and total:
        await session.execute(update(Task).where(*stale).values(status="FAILED"))
    return {
        "cutoff": cutoff.isoformat(),
        "stale_by_status": by_status,
        "stale_total": total,
        "marked_failed": total if apply else 0,
        "dry_run": not apply,
    }


async def run(args: argparse.Namespace) -> None:
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions.begin() as session:
            result = await mark_stale_tasks(
                session, timedelta(minutes=args.older_than_minutes), apply=args.apply
            )
        print(json.dumps(result))
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        raise SystemExit(
            f"Base indisponible ({type(exc).__name__}); rien n'a ete modifie"
        ) from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--older-than-minutes", type=positive_minutes, default=60, help="age minimal (defaut 60)"
    )
    parser.add_argument("--apply", action="store_true", help="applique (sinon simple apercu)")
    asyncio.run(run(parser.parse_args()))
