"""PostgreSQL mapping. Balance amounts use the account's native sign."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import CURRENCIES, AccountType
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Owner(Base):
    __tablename__ = "owners"
    id: Mapped[UUID] = mapped_column(primary_key=True)


class AccountRow(Base):
    __tablename__ = "accounts"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]
    kind: Mapped[str]
    currency: Mapped[str]
    source: Mapped[str]
    institution_name: Mapped[str | None]
    archived_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.UniqueConstraint("owner_id", "id", "currency"),
        sa.CheckConstraint(
            sa.column("kind").in_([k.value for k in AccountType]), name="account_kind"
        ),
        sa.CheckConstraint(
            sa.column("currency").in_(sorted(CURRENCIES)), name="account_currency"
        ),
        sa.CheckConstraint(
            "char_length(institution_name) BETWEEN 1 AND 80",
            name="institution_name_length",
        ),
    )


class Observation(Base):
    """An append-only entry: as_of is the day it describes, observed_at when we
    learned it. Corrections are new rows."""

    __tablename__ = "balance_observations"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        primary_key=True,
        server_default=sa.func.clock_timestamp(),
    )
    as_of: Mapped[date]
    currency: Mapped[str]
    amount: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    note: Mapped[str | None]
    request_id: Mapped[UUID | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.CheckConstraint(
            "amount > '-Infinity'::numeric AND amount < 'Infinity'::numeric",
            name="finite_amount",
        ),
        sa.CheckConstraint("char_length(note) BETWEEN 1 AND 240", name="note_length"),
        sa.UniqueConstraint("owner_id", "request_id", name="balance_request"),
    )


class Identity(Base):
    __tablename__ = "identities"
    issuer: Mapped[str] = mapped_column(primary_key=True)
    subject: Mapped[UUID] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), unique=True)
    __table_args__ = (
        sa.CheckConstraint(
            "owner_id <> '00000000-0000-0000-0000-000000000001'",
            name="exclude_demo",
        ),
    )
