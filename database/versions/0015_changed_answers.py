"""Keep the owner's answers about possible copies, so that they can change them."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"

TABLE = "possible_copies"
COLUMNS = ["owner_id", "connection_id", "source_id"]


def upgrade() -> None:
    for name in ("answered_at", "holdings_until", "change_asked_at"):
        op.add_column(TABLE, sa.Column(name, sa.DateTime(timezone=True)))
    for name in ("same_as", "change_to"):
        op.add_column(TABLE, sa.Column(name, sa.Uuid()))
    op.add_column(
        TABLE,
        sa.Column("closed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_check_constraint(
        "only_answers_change",
        TABLE,
        "answered_at IS NOT NULL OR (same_as IS NULL AND change_asked_at IS NULL)",
    )
    op.create_check_constraint(
        "change_was_asked", TABLE, "change_asked_at IS NOT NULL OR change_to IS NULL"
    )
    op.drop_constraint("one_question_per_account", TABLE, type_="unique")
    op.create_index(
        "one_question_per_account",
        TABLE,
        COLUMNS,
        unique=True,
        postgresql_where=sa.text("NOT closed"),
    )
    # Whoever writes, a transaction changes its account only for an owner's new answer.
    op.execute("""
        CREATE FUNCTION transaction_may_move() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$ BEGIN
            IF NOT EXISTS (
                SELECT FROM public.possible_copies c
                WHERE c.owner_id = NEW.owner_id AND c.change_asked_at IS NOT NULL
                    AND OLD.account_id IN (c.id, c.same_as)
                    AND NEW.account_id IN (c.id, c.change_to)
            ) THEN
                RAISE EXCEPTION 'permission denied to move a transaction'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER transaction_may_move BEFORE UPDATE OF account_id ON transactions
        FOR EACH ROW WHEN (OLD.account_id <> NEW.account_id)
        EXECUTE FUNCTION transaction_may_move()
    """)


def downgrade() -> None:
    # The worker may delete some rows because of an answer. Take that back first, so
    # that it can again delete only for an owner who asked to be deleted.
    op.execute("""
        DO $$ DECLARE found record; BEGIN
            FOR found IN
                SELECT tablename FROM pg_policies
                WHERE schemaname = 'public' AND policyname = 'worker_erases'
                    AND qual LIKE '%possible_copies%' AND tablename <> 'possible_copies'
            LOOP
                EXECUTE format(
                    'ALTER POLICY worker_erases ON public.%1$I USING (EXISTS ('
                    'SELECT FROM public.erasures e WHERE e.owner_id = %1$I.owner_id))',
                    found.tablename
                );
            END LOOP;
        END $$
    """)
    op.execute("DROP POLICY IF EXISTS worker_ends_changes ON possible_copies")
    op.execute("DROP POLICY IF EXISTS worker_adds_copies ON accounts")
    op.execute("""
        DO $$ BEGIN
            IF to_regrole('finance_worker') IS NOT NULL THEN
                REVOKE INSERT ON accounts FROM finance_worker;
                REVOKE UPDATE (account_id) ON transactions FROM finance_worker;
                REVOKE UPDATE (account_id, retired, link_number) ON provider_accounts
                    FROM finance_worker;
            END IF;
        END $$
    """)
    op.execute("DROP TRIGGER transaction_may_move ON transactions")
    op.execute("DROP FUNCTION transaction_may_move()")
    # The older code keeps only open questions. Every answer stays as it is now.
    # Without FORCE, the owner of the table sees every row.
    op.execute("ALTER TABLE possible_copies NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM possible_copies WHERE answered_at IS NOT NULL")
    op.execute("ALTER TABLE possible_copies FORCE ROW LEVEL SECURITY")
    op.drop_index("one_question_per_account", TABLE)
    for name in ("change_was_asked", "only_answers_change"):
        op.drop_constraint(name, TABLE, type_="check")
    for name in (
        "closed",
        "change_to",
        "change_asked_at",
        "holdings_until",
        "same_as",
        "answered_at",
    ):
        op.drop_column(TABLE, name)
    op.create_unique_constraint("one_question_per_account", TABLE, COLUMNS)
