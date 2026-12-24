"""Store manual account types, archive state and dated balance corrections."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"

BEFORE = "'checking', 'savings', 'credit_card'"
AFTER = (
    f"{BEFORE}, 'cash', 'investment', 'other_asset', 'loan', 'mortgage', 'other_debt'"
)
OBSERVED_DAY = "(observed_at AT TIME ZONE 'UTC')::date"


def _allow_kinds(kinds: str) -> None:
    op.drop_constraint("account_kind", "accounts")
    op.create_check_constraint("account_kind", "accounts", f"kind IN ({kinds})")


def upgrade() -> None:
    _allow_kinds(AFTER)
    op.add_column("accounts", sa.Column("institution_name", sa.String()))
    op.add_column("accounts", sa.Column("archived_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "institution_name_length",
        "accounts",
        "char_length(institution_name) BETWEEN 1 AND 80",
    )

    op.add_column("balance_observations", sa.Column("as_of", sa.Date()))
    # A rewrite fills every owner's rows. An UPDATE would skip rows hidden by the
    # forced row security whenever the migration login cannot bypass it.
    op.alter_column(
        "balance_observations",
        "as_of",
        type_=sa.Date(),
        postgresql_using=OBSERVED_DAY,
        nullable=False,
    )
    op.alter_column(
        "balance_observations",
        "observed_at",
        server_default=sa.func.clock_timestamp(),
    )
    op.add_column("balance_observations", sa.Column("note", sa.String()))
    op.add_column("balance_observations", sa.Column("request_id", sa.Uuid()))
    op.create_check_constraint(
        "note_length", "balance_observations", "char_length(note) BETWEEN 1 AND 240"
    )
    op.create_unique_constraint(
        "balance_request", "balance_observations", ["owner_id", "request_id"]
    )


def downgrade() -> None:
    # Revision 0002 cannot hold this data and would count or order it wrongly, so
    # stop instead. Constraints also see the rows that row security hides.
    op.create_check_constraint(
        "downgrade_accounts",
        "accounts",
        "archived_at IS NULL AND institution_name IS NULL",
    )
    op.create_check_constraint(
        "downgrade_balances",
        "balance_observations",
        f"note IS NULL AND as_of = {OBSERVED_DAY}",
    )
    _allow_kinds(BEFORE)
    op.drop_constraint("downgrade_accounts", "accounts")
    op.drop_constraint("downgrade_balances", "balance_observations")
    op.alter_column("balance_observations", "observed_at", server_default=None)
    for column in ("request_id", "note", "as_of"):
        op.drop_column("balance_observations", column)
    for column in ("archived_at", "institution_name"):
        op.drop_column("accounts", column)
