"""PostgreSQL mapping. Balance amounts use the account's native sign."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import CURRENCIES, AccountType
from financial_core.card_rewards import RewardCategory, RewardUnit
from financial_core.connections import ConnectionState, HoldingsState
from financial_core.jobs import JobCause, JobReason, JobState
from financial_core.ledger import LABELS, SPENDING, Category
from financial_core.own_categories import MAX_NAME, STAND_INS
from financial_core.paydays import PayRhythm
from financial_core.privacy import Action
from financial_core.rhythms import Rhythm
from financial_core.watches import MAX_NAME as MAX_WATCH_NAME
from financial_core.watches import WATCHABLE
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Owner(Base):
    __tablename__ = "owners"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    # Bank links on top of the free ones. Only an administrator changes it, ADR 0029.
    extra_bank_links: Mapped[int] = mapped_column(server_default="0")
    # False for our own accounts, so that the usage numbers leave them out, ADR 0032.
    counted: Mapped[bool] = mapped_column(server_default=sa.true())
    __table_args__ = (
        sa.CheckConstraint("extra_bank_links >= 0", name="only_adds_bank_links"),
    )


class AccountRow(Base):
    __tablename__ = "accounts"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]
    nickname: Mapped[str | None] = mapped_column(sa.String(100))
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


class BalanceSnapshot(Base):
    """The provider's last reading of a day, one for each account.

    It points at the entry that holds the amount. source_at is when the provider
    says the balance was true. Write with database.refresh."""

    __tablename__ = "balance_snapshots"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    as_of: Mapped[date] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    source_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    # In the account's currency. Null if not reported. See ADR 0028.
    credit_limit: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "observed_at"],
            [
                "balance_observations.owner_id",
                "balance_observations.account_id",
                "balance_observations.observed_at",
            ],
        ),
        sa.CheckConstraint(
            "credit_limit > '-Infinity'::numeric "
            "AND credit_limit < 'Infinity'::numeric",
            name="finite_credit_limit",
        ),
    )


def key_of(text: str) -> str:
    """Two texts are the same if they differ only in letter case and spaces."""
    return rf"NULLIF(btrim(lower(regexp_replace({text}, '\s+', ' ', 'g'))), '')"


def key_from(text: str) -> sa.ColumnElement[str]:
    """The same for a text that is not stored. It is empty where that is null."""
    single = sa.func.regexp_replace(sa.literal(text), r"\s+", " ", "g")
    return sa.func.btrim(sa.func.lower(single))


MERCHANT_KEY = key_of("merchant")


class TransactionRow(Base):
    """What the source reported. Inflows are positive in every account.

    Only current rows count. database.ledger clears the flag on a row that the
    source withdrew, which removed_at records, or replaced with a newer one."""

    __tablename__ = "transactions"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    source_id: Mapped[str]
    predecessor_source_id: Mapped[str | None]
    currency: Mapped[str]
    amount: Mapped[Decimal] = mapped_column(sa.Numeric())
    posted_on: Mapped[date]
    pending: Mapped[bool]
    merchant: Mapped[str | None]
    merchant_key: Mapped[str | None] = mapped_column(
        sa.Computed(MERCHANT_KEY, persisted=True)
    )
    provider_category: Mapped[str | None]
    # Nothing reads these four yet, and an import has none. See ADR 0028. The day of
    # the purchase, the provider's ID of the merchant, and its own finer category.
    authorized_on: Mapped[date | None]
    merchant_source_id: Mapped[str | None]
    category_detail: Mapped[str | None]
    category_confidence: Mapped[str | None]
    removed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    current: Mapped[bool] = mapped_column(server_default=sa.true())
    # That of the provider account when it last listed the row. See ADR 0021.
    link_number: Mapped[int] = mapped_column(server_default="0")
    # When aadaa first had any version of the charge. See ADR 0030.
    known_since: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # The file import that added the row. Null for a row from a provider.
    import_id: Mapped[UUID | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "import_id"],
            ["imports.owner_id", "imports.account_id", "imports.id"],
            name="transaction_import",
        ),
        sa.UniqueConstraint(
            "owner_id", "account_id", "source_id", name="transaction_source"
        ),
        sa.CheckConstraint(
            "amount > '-Infinity'::numeric AND amount < 'Infinity'::numeric",
            name="finite_transaction_amount",
        ),
        sa.CheckConstraint(
            "char_length(source_id) BETWEEN 1 AND 255", name="source_id_length"
        ),
        sa.CheckConstraint(
            "predecessor_source_id <> source_id", name="predecessor_differs"
        ),
        sa.CheckConstraint(
            "char_length(predecessor_source_id) BETWEEN 1 AND 255",
            name="predecessor_source_id_length",
        ),
        sa.CheckConstraint(
            "NOT (current AND removed_at IS NOT NULL)", name="removed_is_not_current"
        ),
        sa.CheckConstraint(
            sa.column("provider_category").in_(
                [c.value for c in Category if c not in LABELS]
            ),
            name="provider_category",
        ),
        sa.Index("transactions_newest", "owner_id", "posted_on", "id"),
        sa.Index(
            "transactions_predecessor",
            "owner_id",
            "account_id",
            "predecessor_source_id",
            postgresql_where=sa.text("predecessor_source_id IS NOT NULL"),
        ),
        sa.Index(
            "transactions_import",
            "owner_id",
            "import_id",
            postgresql_where=sa.text("import_id IS NOT NULL"),
        ),
    )


class ImportPreviewRow(Base):
    """A raw file that waits for the owner to confirm it, one for each account.

    It is deleted when they confirm or cancel, or after expires_at."""

    __tablename__ = "import_previews"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    file_name: Mapped[str]
    content: Mapped[bytes]
    mapping: Mapped[dict[str, str]] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.text("now() + interval '24 hours'"),
    )
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"], ["accounts.owner_id", "accounts.id"]
        ),
        sa.UniqueConstraint("owner_id", "account_id", name="one_preview_per_account"),
        sa.CheckConstraint(
            "octet_length(content) BETWEEN 1 AND 1000000", name="preview_size"
        ),
        sa.CheckConstraint(
            "char_length(file_name) BETWEEN 1 AND 255", name="preview_name_length"
        ),
    )


class ImportRecord(Base):
    """A confirmed import. Undoing it hides its transactions and keeps this record."""

    __tablename__ = "imports"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    file_name: Mapped[str]
    skipped_lines: Mapped[list[int]] = mapped_column(ARRAY(sa.Integer))
    confirmed_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    undone_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"], ["accounts.owner_id", "accounts.id"]
        ),
        sa.UniqueConstraint("owner_id", "account_id", "id", name="import_account"),
        sa.CheckConstraint(
            "char_length(file_name) BETWEEN 1 AND 255", name="import_name_length"
        ),
    )


class OwnCategory(Base):
    """A category that the owner added to the built-in ones. See ADR 0039.

    What refers to it also holds what it counts as. The database keeps the two equal,
    and removes both the choices and the rules together with it.
    """

    __tablename__ = "own_categories"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    # As the owner wrote it.
    name: Mapped[str]
    name_key: Mapped[str] = mapped_column(sa.Computed(key_of("name"), persisted=True))
    # The built-in category that the totals treat it like.
    counts_as: Mapped[str]
    __table_args__ = (
        sa.UniqueConstraint("owner_id", "name_key", name="one_category_per_name"),
        sa.UniqueConstraint("owner_id", "id", "counts_as", name="own_category_counts"),
        sa.CheckConstraint(
            f"char_length(name) <= {MAX_NAME}", name="own_category_name"
        ),
        sa.CheckConstraint(
            sa.column("counts_as").in_([c.value for c in STAND_INS.values()]),
            name="own_category_effect",
        ),
    )


def _of_own_category(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["owner_id", "own_category_id", "category"],
        ["own_categories.owner_id", "own_categories.id", "own_categories.counts_as"],
        name=name,
        onupdate="CASCADE",
        ondelete="CASCADE",
    )


class WatchRow(Base):
    """Spending that the owner watches. See ADR 0050."""

    __tablename__ = "watches"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]
    # In USD for one month.
    target: Mapped[Decimal | None]
    __table_args__ = (
        sa.CheckConstraint(
            f"char_length(name) BETWEEN 1 AND {MAX_WATCH_NAME}", name="watch_name"
        ),
        sa.CheckConstraint(
            "target > 0 AND target <= 1000000000 AND scale(target) <= 2",
            name="watch_target",
        ),
    )


class WatchMember(Base):
    """One merchant or category in a watch."""

    __tablename__ = "watch_members"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    watch_id: Mapped[UUID]
    # As a transaction wrote it. What counts as the same is decided when it is read.
    merchant: Mapped[str | None]
    category: Mapped[str | None]
    own_category_id: Mapped[UUID | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "watch_id"],
            ["watches.owner_id", "watches.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "own_category_id"],
            ["own_categories.owner_id", "own_categories.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "owner_id",
            "watch_id",
            "merchant",
            "category",
            "own_category_id",
            name="once_in_a_watch",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "num_nonnulls(merchant, category, own_category_id) = 1",
            name="one_kind_of_member",
        ),
        sa.CheckConstraint(
            sa.column("category").in_([c.value for c in Category if c in WATCHABLE]),
            name="watched_category",
        ),
    )


class CategoryOverride(Base):
    """The owner's own category, kept apart so that a sync cannot replace it."""

    __tablename__ = "category_overrides"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(primary_key=True)
    category: Mapped[str]
    # One of the owner's own. The category is then what it counts as.
    own_category_id: Mapped[UUID | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"], ["transactions.owner_id", "transactions.id"]
        ),
        _of_own_category("override_own_category"),
        sa.CheckConstraint(
            sa.column("category").in_(
                [c.value for c in Category if c != Category.UNLINKED_CARDS]
            ),
            name="override_category",
        ),
    )


class TransferLink(Base):
    """The owner's answer for one pair. A rejection reverses a match."""

    __tablename__ = "transfer_links"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    outflow_id: Mapped[UUID] = mapped_column(primary_key=True)
    inflow_id: Mapped[UUID] = mapped_column(primary_key=True)
    accepted: Mapped[bool]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "outflow_id"], ["transactions.owner_id", "transactions.id"]
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "inflow_id"], ["transactions.owner_id", "transactions.id"]
        ),
        sa.CheckConstraint("outflow_id <> inflow_id", name="two_transactions"),
    )


class LeftOutTransaction(Base):
    """A row that the owner keeps out of income and spending. No row means it counts."""

    __tablename__ = "left_out_transactions"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(primary_key=True)
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"], ["transactions.owner_id", "transactions.id"]
        ),
    )


class NotRecurring(Base):
    """A payment of the owner's that they do not want in the recurring ones.

    It stands for every payment that it is found to come back with. See ADR 0044."""

    __tablename__ = "not_recurring"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(primary_key=True)
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"],
            ["transactions.owner_id", "transactions.id"],
            ondelete="CASCADE",
        ),
    )


class BillSchedule(Base):
    """How often a bill comes, as its owner said. See ADR 0048."""

    __tablename__ = "bill_schedules"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    rhythm: Mapped[str]
    # When the next one was expected on the day it was saved.
    due_on: Mapped[date]
    varies: Mapped[bool]
    # In USD. Null if the owner did not say what the next one costs.
    amount: Mapped[Decimal | None]
    # A payment that fits two of them belongs to the one with the lower turn.
    turn: Mapped[int]
    stopped_on: Mapped[date | None]
    # The day that is meant if due_on is the last one of a shorter month.
    month_day: Mapped[int | None] = mapped_column(sa.SmallInteger)
    __table_args__ = (
        sa.CheckConstraint("month_day BETWEEN 1 AND 31", name="bill_month_day"),
        sa.CheckConstraint(
            "rhythm IN (" + ", ".join(f"'{rhythm.value}'" for rhythm in Rhythm) + ")",
            name="bill_rhythm",
        ),
        sa.CheckConstraint("amount > 0 AND amount < 'Infinity'", name="bill_amount"),
    )


class BillPayment(Base):
    """A payment that the owner said is one of a bill, or is not. See ADR 0048."""

    __tablename__ = "bill_payments"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    schedule_id: Mapped[UUID] = mapped_column(primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(primary_key=True)
    belongs: Mapped[bool]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "schedule_id"],
            ["bill_schedules.owner_id", "bill_schedules.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"],
            ["transactions.owner_id", "transactions.id"],
            ondelete="CASCADE",
        ),
        # A payment is one of a single bill.
        sa.Index(
            "one_bill",
            "owner_id",
            "transaction_id",
            unique=True,
            postgresql_where=sa.text("belongs"),
        ),
    )


class PaydayRow(Base):
    """When income is expected, as its owner confirmed. See ADR 0055."""

    __tablename__ = "paydays"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    rhythm: Mapped[str]
    # When the next one was expected on the day it was saved.
    due_on: Mapped[date]
    # One for monthly pay and two for pay that comes twice a month. 31 is the last day
    # of any month.
    month_days: Mapped[list[int]] = mapped_column(ARRAY(sa.SmallInteger))
    varies: Mapped[bool]
    # In USD. Null if the owner did not say how much the next one is.
    amount: Mapped[Decimal | None]
    # A deposit that fits two of them belongs to the one with the lower turn.
    turn: Mapped[int]
    paused_on: Mapped[date | None]
    # Expected days that the owner left out.
    skipped: Mapped[list[date]] = mapped_column(ARRAY(sa.Date))
    __table_args__ = (
        sa.CheckConstraint(
            "rhythm IN (" + ", ".join(f"'{r.value}'" for r in PayRhythm) + ")",
            name="payday_rhythm",
        ),
        sa.CheckConstraint(
            "cardinality(month_days) = CASE rhythm WHEN 'twice_a_month' THEN 2 "
            "WHEN 'monthly' THEN 1 ELSE 0 END "
            "AND 1 <= ALL (month_days) AND 31 >= ALL (month_days)",
            name="payday_month_days",
        ),
        sa.CheckConstraint("amount > 0 AND amount < 'Infinity'", name="payday_amount"),
    )


class PaydayDeposit(Base):
    """A deposit that the owner said is one of a payday, or is not. See ADR 0055."""

    __tablename__ = "payday_deposits"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    payday_id: Mapped[UUID] = mapped_column(primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(primary_key=True)
    belongs: Mapped[bool]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "payday_id"],
            ["paydays.owner_id", "paydays.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"],
            ["transactions.owner_id", "transactions.id"],
            ondelete="CASCADE",
        ),
        # A deposit is one of a single payday.
        sa.Index(
            "one_payday",
            "owner_id",
            "transaction_id",
            unique=True,
            postgresql_where=sa.text("belongs"),
        ),
    )


class NotPayday(Base):
    """A deposit of a source for which the owner wants no payday suggested.

    It stands for every deposit of that source in its account. See ADR 0055.
    """

    __tablename__ = "not_paydays"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(primary_key=True)
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"],
            ["transactions.owner_id", "transactions.id"],
            ondelete="CASCADE",
        ),
    )


class PlannedPaymentRow(Base):
    """A payment or transfer that its owner plans. See ADR 0056."""

    __tablename__ = "planned_payments"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    from_account_id: Mapped[UUID]
    # Null if it leaves for something that is not one of the owner's accounts.
    to_account_id: Mapped[UUID | None]
    # In USD, and always above zero.
    amount: Mapped[Decimal]
    due_on: Mapped[date]
    # When it was planned. An older transaction can't be it.
    made_on: Mapped[date]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "from_account_id"],
            ["accounts.owner_id", "accounts.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "to_account_id"],
            ["accounts.owner_id", "accounts.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("amount > 0 AND amount < 'Infinity'", name="planned_amount"),
        sa.CheckConstraint("from_account_id <> to_account_id", name="planned_accounts"),
    )


class SavingsGoal(Base):
    """What its owner wants to save for, in USD. See ADR 0057."""

    __tablename__ = "savings_goals"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]
    target: Mapped[Decimal]
    # What there was before the first progress.
    start_amount: Mapped[Decimal]
    # The first day of a month.
    starts_on: Mapped[date]
    due_on: Mapped[date | None]
    # The owner's own amount for each month, instead of the suggestion.
    monthly: Mapped[Decimal | None]
    paused: Mapped[bool]
    __table_args__ = (
        sa.CheckConstraint("target > 0 AND target < 'Infinity'", name="goal_target"),
        sa.CheckConstraint(
            "start_amount >= 0 AND start_amount < 'Infinity'", name="goal_start"
        ),
        sa.CheckConstraint("monthly > 0 AND monthly < 'Infinity'", name="goal_monthly"),
        sa.CheckConstraint("extract(day FROM starts_on) = 1", name="goal_starts_on"),
    )


class GoalProgress(Base):
    """What the owner says they added to a goal, or took out if below zero."""

    __tablename__ = "goal_progress"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    goal_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    amount: Mapped[Decimal]
    made_on: Mapped[date]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "goal_id"],
            ["savings_goals.owner_id", "savings_goals.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "amount <> 0 AND amount > '-Infinity' AND amount < 'Infinity'",
            name="goal_progress_amount",
        ),
    )


class MonthlyPlanRow(Base):
    """The owner turned the monthly plan on. Its amounts are never stored. ADR 0058."""

    __tablename__ = "monthly_plans"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    # When they last said that their paydays, bills and goals are complete.
    checked_on: Mapped[date]
    # Without any payday, they expect none.
    no_income: Mapped[bool]


class CategoryRule(Base):
    """The category that the owner always wants for a merchant or a keyword.

    A row has one of the two. Only older rows have a merchant. See ADRs 0030 and 0037.
    With the category unlinked_cards, the keyword is the name of a card, see ADR 0042.
    """

    __tablename__ = "category_rules"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    # As it was written where the owner chose it.
    merchant: Mapped[str | None]
    merchant_key: Mapped[str | None] = mapped_column(
        sa.Computed(MERCHANT_KEY, persisted=True)
    )
    # As the owner wrote it.
    keyword: Mapped[str | None]
    keyword_key: Mapped[str | None] = mapped_column(
        sa.Computed(key_of("keyword"), persisted=True)
    )
    category: Mapped[str]
    # As in category_overrides. A rule for a merchant has none.
    own_category_id: Mapped[UUID | None]
    # Null if it also counts for the transactions that aadaa already had.
    only_after: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.UniqueConstraint("owner_id", "merchant_key", name="one_rule_per_merchant"),
        # The same words can be a keyword and the name of a card. See ADR 0042.
        sa.Index(
            "one_rule_per_keyword",
            "owner_id",
            "keyword_key",
            unique=True,
            postgresql_where=sa.text("category <> 'unlinked_cards'"),
        ),
        sa.Index(
            "one_answer_per_card",
            "owner_id",
            "keyword_key",
            unique=True,
            postgresql_where=sa.text("category = 'unlinked_cards'"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(merchant_key, keyword_key) = 1", name="merchant_or_keyword"
        ),
        _of_own_category("rule_own_category"),
        sa.CheckConstraint(
            "own_category_id IS NULL OR keyword_key IS NOT NULL",
            name="own_category_needs_keyword",
        ),
        # Older code reads the rules of merchants and fails on any other category.
        sa.CheckConstraint(
            sa.or_(
                sa.column("category").in_([c.value for c in Category if c in SPENDING]),
                sa.and_(
                    sa.column("keyword_key").is_not(None),
                    sa.column("category").in_([c.value for c in Category]),
                ),
            ),
            name="rule_sets_category",
        ),
    )


class ProviderConnection(Base):
    """An owner's sign-in at one institution, with the position of its last sync.

    A null cursor means that the next sync fetches everything. Only a connection that
    is active or disconnecting has a next attempt. Write with database.sync and
    database.refresh."""

    __tablename__ = "provider_connections"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    provider: Mapped[str]
    source_id: Mapped[str]
    # Null only for a connection that was stored before 0011.
    institution_id: Mapped[str | None]
    institution_name: Mapped[str | None]
    cursor: Mapped[str | None]
    state: Mapped[str] = mapped_column(server_default=ConnectionState.ACTIVE.value)
    # Failed attempts since the last one that succeeded.
    failures: Mapped[int] = mapped_column(server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    last_success_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # When the owner withdrew consent, and when the provider confirmed it.
    withdrawn_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # When we noticed that access had ended without us. Set by a trigger, ADR 0033.
    access_ended_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # When the owner's permission at the institution runs out, if it says so.
    access_expires_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True)
    )
    # The last attempt to fetch holdings, which never counts in state or failures. Null
    # until the first one after the owner agreed. See ADR 0025.
    holdings_state: Mapped[str | None]
    holdings_failures: Mapped[int] = mapped_column(server_default="0")
    holdings_success_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True)
    )
    __table_args__ = (
        sa.UniqueConstraint(
            "owner_id", "provider", "source_id", name="connection_source"
        ),
        sa.CheckConstraint(
            sa.column("state").in_([s.value for s in ConnectionState]),
            name="connection_state",
        ),
        sa.CheckConstraint(
            "(state IN ('active', 'disconnecting')) = (next_attempt_at IS NOT NULL)",
            name="only_open_is_scheduled",
        ),
        sa.CheckConstraint("failures >= 0", name="failure_count"),
        sa.CheckConstraint(
            sa.column("holdings_state").in_([s.value for s in HoldingsState]),
            name="holdings_state",
        ),
        sa.CheckConstraint(
            "holdings_failures >= 0 AND (holdings_failures > 0) = "
            "(holdings_state IS NOT DISTINCT FROM 'failed')",
            name="holdings_failure_count",
        ),
    )


class ConnectionCredential(Base):
    """The provider's token for a connection, encrypted. See ADR 0021.

    Only database.credentials reads or writes it."""

    __tablename__ = "connection_credentials"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    connection_id: Mapped[UUID] = mapped_column(primary_key=True)
    # Names the key that sealed it, and is not a secret.
    key_id: Mapped[str]
    sealed: Mapped[bytes]
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
    )


class BankConsent(Base):
    """What an owner agreed to before signing in at an institution.

    It names no connection until that sign-in succeeds. The terms behind a version
    are in finance_api.linking and ADR 0021."""

    __tablename__ = "bank_consents"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    connection_id: Mapped[UUID | None]
    provider: Mapped[str]
    version: Mapped[str]
    scopes: Mapped[list[str]] = mapped_column(ARRAY(sa.String()))
    granted_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # When a request began to finish the sign-in. Null when none is at work. One from
    # more than a few minutes ago was cut off.
    claimed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # When the owner disconnected the bank, see ADR 0022. Without a connection, when a
    # finished sign-in could not be linked, see ADR 0029.
    withdrawn_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
    )


class ProviderAccountRow(Base):
    """Which account holds a provider account's rows.

    Null when the ledger cannot hold them, for example in another currency, or when it
    may be a copy of an account."""

    __tablename__ = "provider_accounts"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    connection_id: Mapped[UUID] = mapped_column(primary_key=True)
    source_id: Mapped[str] = mapped_column(primary_key=True)
    account_id: Mapped[UUID | None]
    # The provider gave the account another ID or stopped listing it. If it lists this
    # one again, the sync stops until the connection is resumed. See ADR 0021.
    retired: Mapped[bool] = mapped_column(server_default=sa.false())
    # Counts how often the account had gone on under another ID when it got this one.
    link_number: Mapped[int] = mapped_column(server_default="0")
    # What the provider called it last time, to recognize a duplicate.
    name: Mapped[str | None]
    mask: Mapped[str | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"], ["accounts.owner_id", "accounts.id"]
        ),
        sa.Index(
            "one_source_per_account",
            "owner_id",
            "account_id",
            unique=True,
            postgresql_where=sa.text("NOT retired"),
        ),
    )


class PossibleCopy(Base):
    """A provider account that may be one of the owner's accounts under a new ID, or
    one that the owner typed in.

    It counts nowhere until the owner decides. If it is another account, that account
    gets this row's ID, also if it goes on from a typed-in one. The owner can change
    the answer, and the worker carries that out. See ADRs 0021 and 0034."""

    __tablename__ = "possible_copies"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    connection_id: Mapped[UUID]
    source_id: Mapped[str]
    kind: Mapped[str]
    currency: Mapped[str]
    # Accounts that the provider no longer reported under their old IDs, or typed in.
    may_be: Mapped[list[UUID]] = mapped_column(ARRAY(sa.Uuid()))
    answered_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # One of may_be, or null for another account.
    same_as: Mapped[UUID | None]
    # The time of the newest holdings that same_as had before the answer.
    holdings_until: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # Set while the worker has not carried out another answer yet, which is change_to.
    change_asked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    change_to: Mapped[UUID | None]
    # The provider has changed the IDs again, so the answer is history.
    closed: Mapped[bool] = mapped_column(server_default=sa.false())
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id", "source_id"],
            [
                "provider_accounts.owner_id",
                "provider_accounts.connection_id",
                "provider_accounts.source_id",
            ],
        ),
        sa.Index(
            "one_question_per_account",
            "owner_id",
            "connection_id",
            "source_id",
            unique=True,
            postgresql_where=sa.text("NOT closed"),
        ),
        sa.CheckConstraint("cardinality(may_be) > 0", name="names_an_account"),
        sa.CheckConstraint(
            "answered_at IS NOT NULL OR (same_as IS NULL AND change_asked_at IS NULL)",
            name="only_answers_change",
        ),
        sa.CheckConstraint(
            "change_asked_at IS NOT NULL OR change_to IS NULL", name="change_was_asked"
        ),
    )


class UnreadableRow(Base):
    """A transaction that a sync could not store, so its account is incomplete."""

    __tablename__ = "unreadable_transactions"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    connection_id: Mapped[UUID] = mapped_column(primary_key=True)
    source_id: Mapped[str] = mapped_column(primary_key=True)
    source_account_id: Mapped[str]
    # Null when it is pending or its date is unknown.
    posted_on: Mapped[date | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id", "source_account_id"],
            [
                "provider_accounts.owner_id",
                "provider_accounts.connection_id",
                "provider_accounts.source_id",
            ],
        ),
    )


class SyncJob(Base):
    """One attempt to refresh a connection, kept as a record after it ends.

    An open job has a time by which its next step is expected. When that passes, the
    sweep sends another task. Write with database.jobs."""

    __tablename__ = "sync_jobs"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    connection_id: Mapped[UUID]
    cause: Mapped[str]
    state: Mapped[str] = mapped_column(server_default=JobState.QUEUED.value)
    reason: Mapped[str | None]
    # The number of the task that started last. A task can start only once.
    attempt: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    expected_by: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
        sa.CheckConstraint(
            sa.column("cause").in_([c.value for c in JobCause]), name="job_cause"
        ),
        sa.CheckConstraint(
            sa.column("state").in_([s.value for s in JobState]), name="job_state"
        ),
        sa.CheckConstraint(
            sa.column("reason").in_([r.value for r in JobReason]), name="job_reason"
        ),
        sa.CheckConstraint(
            "(state IN ('queued', 'running')) = (expected_by IS NOT NULL) "
            "AND (expected_by IS NULL) = (finished_at IS NOT NULL)",
            name="only_open_jobs_are_expected",
        ),
        # Events that arrive before a job starts share it.
        sa.Index(
            "one_queued_job",
            "owner_id",
            "connection_id",
            "cause",
            unique=True,
            postgresql_where=sa.text("state = 'queued'"),
        ),
        sa.Index(
            "open_jobs",
            "owner_id",
            "connection_id",
            postgresql_where=sa.text("expected_by IS NOT NULL"),
        ),
    )


class OutboxTask(Base):
    """A task to send to the worker, stored together with the reason to send it."""

    __tablename__ = "job_outbox"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # Null until the queue has accepted it.
    dispatched_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "job_id"], ["sync_jobs.owner_id", "sync_jobs.id"]
        ),
        # Room to raise TASK_LIMIT, and an end to what a login can add.
        sa.CheckConstraint("number BETWEEN 1 AND 10", name="task_number"),
        sa.Index(
            "undispatched_tasks",
            "owner_id",
            postgresql_where=sa.text("dispatched_at IS NULL"),
        ),
    )


class Confirmation(Base):
    """A sensitive action that the owner asked for, and the code that allowed it.

    A used one is the record that the action happened. Write with database.privacy."""

    __tablename__ = "confirmations"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    session_id: Mapped[UUID]
    action: Mapped[str]
    connection_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # When Supabase accepted the code. One code can allow one action only.
    proven_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
        sa.UniqueConstraint(
            "owner_id", "session_id", "proven_at", name="one_action_per_code"
        ),
        sa.CheckConstraint(
            sa.column("action").in_([a.value for a in Action]), name="confirmed_action"
        ),
        sa.CheckConstraint(
            "(action = 'disconnect') = (connection_id IS NOT NULL)",
            name="disconnect_names_a_connection",
        ),
        sa.CheckConstraint(
            "(used_at IS NULL) = (proven_at IS NULL)", name="used_with_a_code"
        ),
    )


class Erasure(Base):
    """An owner who asked to be deleted. It stays after everything else is gone.

    The ID is random and leads to nothing then, so there is no foreign key. It shows
    which owners to erase again after a backup is restored. Write with
    database.privacy and database.erasure."""

    __tablename__ = "erasures"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    requested_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # When all financial data and the sign-in were deleted.
    erased_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # When the last bank connection was gone too.
    completed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class ActivityEvent(Base):
    """Something that a person or the worker changed. Events are only ever added.

    Write with database.activity. The database fills in the time and the writer."""

    __tablename__ = "activity_events"
    # A worker from before this table does not know it, and must still delete an owner.
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    happened_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # A name from financial_core.activity. A new one needs no migration, so the database
    # only makes sure that it cannot be an amount, an address or a file name.
    action: Mapped[str]
    # What was changed. The action says which kind of record it is.
    record_id: Mapped[UUID | None]
    # From the login, so the worker's changes cannot pass for the person's own.
    written_by: Mapped[str] = mapped_column(
        server_default=sa.text(
            "CASE CURRENT_USER WHEN 'finance_private' THEN 'app' "
            "WHEN 'finance_worker' THEN 'worker' ELSE 'administrator' END"
        )
    )
    __table_args__ = (
        sa.CheckConstraint("action ~ '^[a-z_]{1,40}$'", name="activity_name"),
        sa.CheckConstraint(
            "written_by IN ('app', 'worker', 'administrator')", name="activity_writer"
        ),
        sa.Index("activity_by_time", "happened_at"),
    )


class Passkey(Base):
    """A passkey that its owner allowed with a new authenticator code, ADR 0036.

    Supabase keeps the passkey itself. One that is only there opens nothing here. Write
    with database.passkeys."""

    __tablename__ = "passkeys"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    # Supabase's own ID for it.
    id: Mapped[UUID] = mapped_column(primary_key=True)
    added_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )


class PasskeySession(Base):
    """A session that one of these passkeys opened, checked by ourselves.

    It stays after the session, so that nobody can use the same proof again."""

    __tablename__ = "passkey_sessions"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    session_id: Mapped[UUID] = mapped_column(primary_key=True)
    passkey_id: Mapped[UUID]
    # The SHA-256 of what the device signed.
    proof: Mapped[bytes] = mapped_column(sa.LargeBinary(), unique=True)
    signed_in_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    __table_args__ = (
        # Removing a passkey ends what it opened.
        sa.ForeignKeyConstraint(
            ["owner_id", "passkey_id"],
            ["passkeys.owner_id", "passkeys.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("length(proof) = 32", name="passkey_proof_is_a_hash"),
    )


class PageOpening(Base):
    """A page that a signed-in person opened. Deleted after 90 days, ADR 0032."""

    __tablename__ = "page_openings"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.func.gen_random_uuid()
    )
    opened_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )
    # A name from financial_core.activity. No address and nothing that was searched for.
    page: Mapped[str]
    __table_args__ = (
        sa.CheckConstraint("page ~ '^[a-z_]{1,40}$'", name="page_name"),
        sa.Index("page_openings_by_time", "opened_at"),
    )


class AlertRead(Base):
    """An alert that the owner has read, by its ID. See ADR 0043."""

    __tablename__ = "alert_reads"
    owner_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("owners.id", ondelete="CASCADE"), primary_key=True
    )
    # Names the kind, and then the category and month, a code for the source and the
    # day, or the connection.
    alert: Mapped[str] = mapped_column(primary_key=True)
    read_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.CheckConstraint("char_length(alert) BETWEEN 1 AND 100", name="alert_length"),
    )


class PageTotal(Base):
    """What stays of one day's openings after 90 days. It names nobody."""

    __tablename__ = "page_totals"
    day: Mapped[date] = mapped_column(primary_key=True)
    page: Mapped[str] = mapped_column(primary_key=True)
    openings: Mapped[int]
    people: Mapped[int]


class DeletedAccountCost(Base):
    """What deleted accounts used in a month, for all of them together, ADR 0033."""

    __tablename__ = "deleted_account_costs"
    month: Mapped[date] = mapped_column(primary_key=True)
    banks: Mapped[int]
    investments: Mapped[int]
    updates: Mapped[int]


class CostMonth(Base):
    """The totals and prices of a month that is over. It names nobody, ADR 0033."""

    __tablename__ = "cost_months"
    month: Mapped[date] = mapped_column(primary_key=True)
    banks: Mapped[int]
    investments: Mapped[int]
    updates: Mapped[int]
    # In USD. For each bank, and for each bank that shares investments.
    bank_price: Mapped[Decimal]
    investments_price: Mapped[Decimal]
    # In USD for the whole month.
    google: Mapped[Decimal]
    supabase: Mapped[Decimal]
    vercel: Mapped[Decimal]
    resend: Mapped[Decimal]
    plaid_bill: Mapped[Decimal]
    saved_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp()
    )


class CardProduct(Base):
    """A credit card that a bank offers, from a public list. It names nobody, ADR 0046.

    Write with database.card_list."""

    __tablename__ = "card_products"
    # The list's own name for it, such as us-harbor-everyday.
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    issuer: Mapped[str]
    # In USD. Null when the list doesn't say.
    annual_fee: Mapped[Decimal | None]
    unit: Mapped[str]
    # False once the list no longer has it. People may still hold it.
    listed: Mapped[bool]
    __table_args__ = (
        sa.CheckConstraint(
            sa.column("unit").in_([u.value for u in RewardUnit]), name="reward_unit"
        ),
        sa.CheckConstraint(
            "annual_fee >= 0 AND annual_fee < 'Infinity'::numeric", name="usable_fee"
        ),
    )


class CardRateRow(Base):
    """What a card earns, in the list's own words. A changed rate is a new row."""

    __tablename__ = "card_rates"
    card_id: Mapped[str] = mapped_column(
        sa.ForeignKey("card_products.id"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.func.gen_random_uuid()
    )
    # Null for the rate of every purchase that no other one covers.
    label: Mapped[str | None]
    rate: Mapped[Decimal]
    limit_amount: Mapped[Decimal | None]
    limit_currency: Mapped[str | None]
    limit_period: Mapped[str | None]
    # The day we first saw it. Null if the card came with it.
    starts_on: Mapped[date | None]
    # The first day on which it no longer counts.
    ended_on: Mapped[date | None]
    __table_args__ = (
        sa.CheckConstraint(
            "rate >= 0 AND rate < 'Infinity'::numeric", name="usable_rate"
        ),
        sa.CheckConstraint("ended_on >= starts_on", name="ends_after_it_starts"),
    )


class CardListRefresh(Base):
    """When the card list is due again. The table has one row at most."""

    __tablename__ = "card_list_refresh"
    single: Mapped[bool] = mapped_column(primary_key=True, server_default=sa.true())
    next_try_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    succeeded_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (sa.CheckConstraint("single", name="one_row"),)


class PickedCard(Base):
    """Which card of the public list one of the owner's accounts is. See ADR 0047."""

    __tablename__ = "picked_cards"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    card_id: Mapped[str] = mapped_column(sa.ForeignKey("card_products.id"))
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"],
            ["accounts.owner_id", "accounts.id"],
            ondelete="CASCADE",
        ),
    )


class AddedCardRate(Base):
    """What the owner says that their card earns for some categories. See ADR 0047."""

    __tablename__ = "added_card_rates"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    # In percent, or in points or miles for a dollar.
    rate: Mapped[Decimal]
    categories: Mapped[list[str]] = mapped_column(ARRAY(sa.String()))
    # The first and the last day on which it counts. Null is open.
    starts_on: Mapped[date | None]
    ends_on: Mapped[date | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"],
            ["picked_cards.owner_id", "picked_cards.account_id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("rate > 0 AND rate <= 100", name="added_rate"),
        sa.CheckConstraint(
            "cardinality(categories) > 0 AND array_position(categories, NULL) IS NULL "
            "AND categories <@ ARRAY["
            + ", ".join(f"'{c.value}'" for c in RewardCategory)
            + "]::varchar[]",
            name="added_categories",
        ),
        sa.CheckConstraint("ends_on >= starts_on", name="added_dates"),
    )


class SecurityRow(Base):
    """Identified by ID within an owner. The symbol is only a label."""

    __tablename__ = "securities"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]
    symbol: Mapped[str | None]
    # In the provider's words. See ADR 0028.
    type: Mapped[str | None]
    sector: Mapped[str | None]


class HoldingSnapshotRow(Base):
    """One complete, unchanging list of an account's holdings at an instant.

    Null cash was not reported. Write with database.holdings."""

    __tablename__ = "holding_snapshots"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    as_of: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), primary_key=True
    )
    currency: Mapped[str]
    cash: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    # Borrowed to invest, in the account's currency. No total subtracts it.
    margin_loan: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.CheckConstraint(
            "cash > '-Infinity'::numeric AND cash < 'Infinity'::numeric",
            name="finite_cash",
        ),
        sa.CheckConstraint(
            "margin_loan > '-Infinity'::numeric AND margin_loan < 'Infinity'::numeric",
            name="finite_margin_loan",
        ),
    )


class HoldingRow(Base):
    """A position in a snapshot, with its price per single unit if known."""

    __tablename__ = "holdings"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    as_of: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), primary_key=True
    )
    security_id: Mapped[UUID] = mapped_column(primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric())
    price: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    price_currency: Mapped[str | None]
    # What the owner paid for the whole position, if known.
    cost_basis: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    cost_currency: Mapped[str | None]
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "as_of"],
            [
                "holding_snapshots.owner_id",
                "holding_snapshots.account_id",
                "holding_snapshots.as_of",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "security_id"], ["securities.owner_id", "securities.id"]
        ),
        sa.CheckConstraint(
            "quantity <> 0 AND quantity > '-Infinity'::numeric "
            "AND quantity < 'Infinity'::numeric",
            name="usable_quantity",
        ),
        sa.CheckConstraint(
            "price >= 0 AND price < 'Infinity'::numeric", name="usable_price"
        ),
        sa.CheckConstraint(
            "(price IS NULL) = (price_currency IS NULL)", name="price_has_currency"
        ),
        sa.CheckConstraint(
            sa.column("price_currency").in_(sorted(CURRENCIES)),
            name="price_currency_code",
        ),
        sa.CheckConstraint(
            "cost_basis > '-Infinity'::numeric AND cost_basis < 'Infinity'::numeric",
            name="finite_cost_basis",
        ),
        sa.CheckConstraint(
            "(cost_basis IS NULL) = (cost_currency IS NULL)", name="cost_has_currency"
        ),
        sa.CheckConstraint(
            sa.column("cost_currency").in_(sorted(CURRENCIES)),
            name="cost_currency_code",
        ),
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
