"""Read everything that an owner can download. See ADR 0022."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, select

from database.ledger import lock_ledger
from database.models import Base

# Each file of the export with the table that it holds.
FILES = {
    "accounts": "accounts",
    "balances": "balance_observations",
    "bank_balance_times": "balance_snapshots",
    "transactions": "transactions",
    "categories_you_added": "own_categories",
    "categories_you_chose": "category_overrides",
    "categories_you_always_use": "category_rules",
    "what_you_watch": "watches",
    "watched_merchants_and_categories": "watch_members",
    "transfers_you_answered": "transfer_links",
    "transactions_you_left_out": "left_out_transactions",
    "payments_not_recurring": "not_recurring",
    "bills_you_set_up": "bill_schedules",
    "bill_payments_you_chose": "bill_payments",
    "paydays_you_set_up": "paydays",
    "payday_deposits_you_chose": "payday_deposits",
    "paydays_you_dismissed": "not_paydays",
    "payments_you_planned": "planned_payments",
    "savings_goals": "savings_goals",
    "savings_goal_progress": "goal_progress",
    "monthly_plan": "monthly_plans",
    "transactions_not_readable": "unreadable_transactions",
    "securities": "securities",
    "holding_dates": "holding_snapshots",
    "holdings": "holdings",
    "csv_imports": "imports",
    "bank_connections": "provider_connections",
    "bank_accounts": "provider_accounts",
    "bank_account_questions": "possible_copies",
    "bank_consents": "bank_consents",
    "confirmed_actions": "confirmations",
    "passkeys": "passkeys",
    "activity": "activity_events",
    "page_openings": "page_openings",
    "alerts_you_read": "alert_reads",
    "cards_you_picked": "picked_cards",
    "card_rates_you_added": "added_card_rates",
}
# Everything else must be named here with a reason, or a test fails.
LEFT_OUT_TABLES = {
    "owners": "Holds only a random ID and two settings of ours.",
    "page_totals": "Counts of a day without any person.",
    "cost_months": "What a month cost, without any person.",
    "deleted_account_costs": "Counts of deleted accounts, without any person.",
    "card_products": "A public list of credit cards, without any person.",
    "card_rates": "Belongs to that list.",
    "card_list_refresh": "When that list is fetched again.",
    "identities": "Links the sign-in to that ID.",
    "passkey_sessions": "Technical record of a sign-in. The log has its time.",
    "erasures": "An owner who asked to be deleted cannot export any more.",
    "connection_credentials": "Opens the bank connection.",
    "import_previews": "An unconfirmed upload, deleted after a day at the latest.",
    "sync_jobs": "Technical record of background work.",
    "job_outbox": "Technical record of background work.",
}
LEFT_OUT_COLUMNS = {
    ("provider_connections", "source_id"): "The provider's key to the connection.",
    ("provider_connections", "cursor"): "The provider's position of the last sync.",
    ("provider_connections", "access_ended_at"): "For the costs. The log has it too.",
    ("transactions", "merchant_key"): "The merchant again, in small letters.",
    ("category_rules", "merchant_key"): "The merchant again, in small letters.",
    ("category_rules", "keyword_key"): "The keyword again, in small letters.",
    ("own_categories", "name_key"): "The name again, in small letters.",
    ("confirmations", "session_id"): "Identifies a sign-in.",
}


def columns_of(table: str) -> list[str]:
    return [
        column.name
        for column in Base.metadata.tables[table].columns
        if column.name != "owner_id" and (table, column.name) not in LEFT_OUT_COLUMNS
    ]


def load_export(
    conn: Connection, owner_id: UUID
) -> Iterator[tuple[str, list[str], Iterable[Mapping[Any, Any]]]]:
    """Yield the name, the columns and the rows of each file.

    Read the rows of a file before asking for the next one. They arrive in batches, so
    that a long history does not fill the memory.
    """
    # Keeps transactions and the answers about them consistent across the files.
    lock_ledger(conn, owner_id)
    for name, table_name in FILES.items():
        table = Base.metadata.tables[table_name]
        columns = columns_of(table_name)
        rows = conn.execute(
            select(*(table.c[column] for column in columns))
            .where(table.c.owner_id == owner_id)
            .order_by(*table.primary_key.columns),
            execution_options={"yield_per": 2000},
        )
        yield name, columns, rows.mappings()
