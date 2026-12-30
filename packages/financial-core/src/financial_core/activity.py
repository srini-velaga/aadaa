"""What a person can do that changes something, and what happens to their bank.

Each one is stored as an event. The rules are in docs/adr/0031-activity-log.md. Opening
a page changes nothing and is recorded apart from them, see docs/adr/0032-usage.md.
"""

from enum import StrEnum


class Activity(StrEnum):
    """Only lowercase letters and underscores, at most 40. The database checks that."""

    SIGNED_IN = "signed_in"
    # The record is the passkey.
    PASSKEY_ADDED = "passkey_added"
    PASSKEY_REMOVED = "passkey_removed"

    # The record is the account. For a balance it is the entry's request ID.
    ACCOUNT_ADDED = "account_added"
    ACCOUNT_RENAMED = "account_renamed"
    ACCOUNT_ARCHIVED = "account_archived"
    ACCOUNT_RESTORED = "account_restored"
    BALANCE_ADDED = "balance_added"

    # The record is the import, which has one ID from the upload on.
    FILE_UPLOADED = "file_uploaded"
    UPLOAD_CANCELLED = "upload_cancelled"
    IMPORT_CONFIRMED = "import_confirmed"
    IMPORT_UNDONE = "import_undone"

    # The record is the transaction. For a transfer it is the one with money going out.
    CATEGORY_CHOSEN = "category_chosen"
    CATEGORY_REMOVED = "category_removed"
    # A category that is always used for a merchant. Never which merchant or category.
    CATEGORY_RULE_SET = "category_rule_set"
    CATEGORY_RULE_REMOVED = "category_rule_removed"
    TRANSACTION_LEFT_OUT = "transaction_left_out"
    TRANSACTION_BROUGHT_BACK = "transaction_brought_back"
    # The first payment of a recurring one that was dropped, or taken back.
    NOT_RECURRING_CHOSEN = "not_recurring_chosen"
    NOT_RECURRING_REMOVED = "not_recurring_removed"
    # The record is the schedule. Never which bill it is.
    BILL_SCHEDULE_SAVED = "bill_schedule_saved"
    BILL_SCHEDULE_REMOVED = "bill_schedule_removed"
    # The record is the payday. Never whom it is from.
    PAYDAY_SAVED = "payday_saved"
    PAYDAY_REMOVED = "payday_removed"
    # The deposit by which a suggestion was dismissed, or taken back.
    PAYDAY_DISMISSED = "payday_dismissed"
    PAYDAY_DISMISSAL_REMOVED = "payday_dismissal_removed"
    # The record is the planned payment. Never how much or between which accounts.
    PLANNED_PAYMENT_SAVED = "planned_payment_saved"
    PLANNED_PAYMENT_REMOVED = "planned_payment_removed"
    # The record is the goal. Never its name or an amount.
    SAVINGS_GOAL_SAVED = "savings_goal_saved"
    SAVINGS_GOAL_REMOVED = "savings_goal_removed"
    GOAL_PROGRESS_SAVED = "goal_progress_saved"
    GOAL_PROGRESS_REMOVED = "goal_progress_removed"
    # Turned on or checked again, and turned off. An owner has only one.
    MONTHLY_PLAN_CHECKED = "monthly_plan_checked"
    MONTHLY_PLAN_REMOVED = "monthly_plan_removed"
    TRANSFER_ANSWERED = "transfer_answered"
    TRANSFER_ANSWER_REMOVED = "transfer_answer_removed"
    # The record is the owner's own category. Never its name.
    OWN_CATEGORY_ADDED = "own_category_added"
    OWN_CATEGORY_CHANGED = "own_category_changed"
    OWN_CATEGORY_REMOVED = "own_category_removed"

    # The record is the watch. Never its name, its target or what is in it.
    WATCH_ADDED = "watch_added"
    WATCH_CHANGED = "watch_changed"
    WATCH_REMOVED = "watch_removed"

    # The record is the account. Never which card it is.
    CARD_PICKED = "card_picked"
    CARD_PICK_REMOVED = "card_pick_removed"
    # The record is the rate that the owner added.
    CARD_RATE_ADDED = "card_rate_added"
    CARD_RATE_REMOVED = "card_rate_removed"

    # The record is the consent.
    BANK_LINK_STARTED = "bank_link_started"
    INVESTMENTS_STARTED = "investments_started"
    # The record is the bank connection.
    BANK_LINKED = "bank_linked"
    INVESTMENTS_SHARED = "investments_shared"
    BANK_RESUMED = "bank_resumed"
    # Accounts that the person shared later, all at once.
    BANK_ACCOUNTS_ADDED = "bank_accounts_added"
    BANK_DISCONNECTED = "bank_disconnected"
    # The bank let us in, but the link was refused here and ended again at once. It has
    # no record.
    BANK_LINK_NOT_KEPT = "bank_link_not_kept"
    # What happened to the connection. Never the person's own action. First what the
    # bank or Plaid said, then what we did after trying for days.
    BANK_NEEDS_SIGN_IN = "bank_needs_sign_in"
    BANK_ACCESS_ENDED = "bank_access_ended"
    BANK_PAUSED = "bank_paused"
    # Disconnected here, but nobody confirmed that the bank's access has ended.
    BANK_END_UNCONFIRMED = "bank_end_unconfirmed"

    # The record is the question about an account that may be a copy, ADR 0021.
    COPY_ANSWERED = "copy_answered"
    COPY_ANSWER_CHANGED = "copy_answer_changed"
    # Settled without asking, because no other account was left that it could be.
    COPY_SETTLED = "copy_settled"
    # The other answer was carried out, or was no longer possible.
    COPY_CHANGE_DONE = "copy_change_done"
    COPY_CHANGE_DROPPED = "copy_change_dropped"

    # The record is the confirmation with the new code.
    DATA_DOWNLOADED = "data_downloaded"
    TRANSACTIONS_DOWNLOADED = "transactions_downloaded"
    # No record. These events are deleted with everything else, minutes later.
    DELETION_REQUESTED = "deletion_requested"


# What aadaa or the bank did, also when a request of the person led to it.
NOT_BY_THE_PERSON = frozenset(
    {
        Activity.BANK_LINK_NOT_KEPT,
        Activity.BANK_NEEDS_SIGN_IN,
        Activity.BANK_ACCESS_ENDED,
        Activity.BANK_PAUSED,
        Activity.BANK_END_UNCONFIRMED,
        Activity.COPY_SETTLED,
        Activity.COPY_CHANGE_DONE,
        Activity.COPY_CHANGE_DROPPED,
    }
)


class Page(StrEnum):
    """The pages behind the sign-in. The same rule for names as above."""

    OVERVIEW = "overview"
    TRENDS = "trends"
    ACCOUNTS = "accounts"
    TRANSACTIONS = "transactions"
    IMPORT = "import"
    INVESTMENTS = "investments"
    SETTINGS = "settings"
