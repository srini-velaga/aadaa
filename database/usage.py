"""Record which pages people open, and count what they use. See ADR 0032."""

import argparse
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import sqlalchemy as sa
from financial_core.activity import NOT_BY_THE_PERSON, Activity, Page
from sqlalchemy import Connection, Engine, func, select, text

from database.connection import service_engine
from database.models import ActivityEvent, Owner, PageOpening, PageTotal

LOGIN = "finance_usage"


def record_page(conn: Connection, owner_id: UUID, page: Page) -> None:
    """Add one opening. The database fills in the time."""
    conn.execute(sa.insert(PageOpening).values(owner_id=owner_id, page=page.value))


def expire_pages(engine: Engine) -> None:
    """Turn openings that are 90 days old into totals of their day, as the worker."""
    with engine.begin() as conn:
        conn.execute(text("SELECT finance_sync.expire_pages()"))


@dataclass(frozen=True)
class Used:
    people: int
    times: int


@dataclass(frozen=True)
class Usage:
    """What the people whom we count did on the days of a period, in UTC."""

    active: int
    pages: dict[Page, Used]
    # Some openings are only left as totals. Their people are not in any other number,
    # because the same person can be in the totals of many days.
    only_totals: bool
    actions: dict[Activity, Used]
    started_linking: int
    # Those of them who linked a bank after that, also after the period.
    finished_linking: int


def load_usage(conn: Connection, first: date, last: date) -> Usage:
    start = datetime(first.year, first.month, first.day, tzinfo=UTC)
    end = datetime(last.year, last.month, last.day, tzinfo=UTC) + timedelta(days=1)
    counted = select(Owner.id).where(Owner.counted)
    event, opening = ActivityEvent, PageOpening
    acts = (
        event.owner_id.in_(counted),
        event.written_by == "app",
        event.action.not_in([action.value for action in NOT_BY_THE_PERSON]),
    )
    in_period = (event.happened_at >= start, event.happened_at < end)
    opened = (
        opening.owner_id.in_(counted),
        opening.opened_at >= start,
        opening.opened_at < end,
    )
    active = sa.union(
        select(event.owner_id).where(*acts, *in_period),
        select(opening.owner_id).where(*opened),
    ).subquery()
    actions = conn.execute(
        select(event.action, func.count(event.owner_id.distinct()), func.count())
        .where(*acts, *in_period)
        .group_by(event.action)
    )
    pages = {
        name: Used(people, times)
        for name, people, times in conn.execute(
            select(opening.page, func.count(opening.owner_id.distinct()), func.count())
            .where(*opened)
            .group_by(opening.page)
        )
    }
    older = {
        name: times
        for name, times in conn.execute(
            select(PageTotal.page, func.sum(PageTotal.openings))
            .where(PageTotal.day.between(first, last))
            .group_by(PageTotal.page)
        )
    }
    started = (
        select(event.owner_id, func.min(event.happened_at).label("at"))
        .where(*acts, *in_period, event.action == Activity.BANK_LINK_STARTED.value)
        .group_by(event.owner_id)
        .subquery()
    )
    linked = event.__table__.alias()
    # The login may not read every column, so the usual SELECT * would fail.
    finished = sa.exists(linked.c.owner_id).where(
        linked.c.owner_id == started.c.owner_id,
        linked.c.action == Activity.BANK_LINKED.value,
        linked.c.happened_at >= started.c.at,
    )
    acted = {name: Used(people, times) for name, people, times in actions}
    none = Used(0, 0)
    return Usage(
        active=conn.scalar(select(func.count()).select_from(active)) or 0,
        pages={
            page: Used(
                pages.get(page, none).people,
                pages.get(page, none).times + older.get(page, 0),
            )
            for page in Page
        },
        only_totals=bool(older),
        actions={
            action: acted.get(action, none)
            for action in Activity
            if action not in NOT_BY_THE_PERSON
        },
        started_linking=conn.scalar(select(func.count()).select_from(started)) or 0,
        finished_linking=conn.scalar(
            select(func.count()).select_from(started).where(finished)
        )
        or 0,
    )


def _lines(usage: Usage, first: date, last: date) -> list[str]:
    def table(title: str, rows: dict[Page, Used] | dict[Activity, Used]) -> list[str]:
        head = f"{title:<26}{'People':>8}{'Times':>8}"
        ordered = sorted(rows.items(), key=lambda row: (-row[1].people, -row[1].times))
        return ["", head] + [
            f"{name.replace('_', ' '):<26}{used.people:>8}{used.times:>8}"
            for name, used in ordered
        ]

    lines = [f"{first} to {last}, in UTC, without our own accounts", ""]
    if first <= datetime.now(UTC).date() - timedelta(days=365):
        lines.append("Actions of more than a year ago are deleted, and missing here.")
    if usage.only_totals:
        lines += [
            "Of pages opened more than 90 days ago, only the number is left. Whoever",
            "did nothing else then is missing from all numbers of people.",
        ]
    lines += [
        f"People who used aadaa: {usage.active}",
        f"Started linking a bank: {usage.started_linking}, "
        f"finished: {usage.finished_linking}",
        *table("Page", usage.pages),
    ]
    return lines + table("Action", usage.actions)


def main(args: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Print how many people used what.")
    today = datetime.now(UTC).date()
    month = today - timedelta(days=29)
    day = date.fromisoformat
    parser.add_argument("first", type=day, nargs="?", default=month, help="YYYY-MM-DD")
    parser.add_argument("last", type=day, nargs="?", default=today, help="YYYY-MM-DD")
    given = parser.parse_args(args)
    if given.first > given.last:
        parser.error("The first day is after the last one")
    engine = service_engine(LOGIN, os.environ["USAGE_DB_PASSWORD"])
    # All numbers from one moment, because the worker turns openings into totals.
    engine = engine.execution_options(isolation_level="REPEATABLE READ")
    with engine.connect() as conn:
        usage = load_usage(conn, given.first, given.last)
    engine.dispose()
    print("\n".join(_lines(usage, given.first, given.last)))


if __name__ == "__main__":
    main()
