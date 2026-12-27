"""Labels for transactions that arrive without a category, against a fresh PostgreSQL.

Every value is made up. The rules are in docs/adr/0040-automatic-labels.md.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from postgres import admin, runtime  # noqa: F401
from postgres_category_rules import ask, body_of, listed, rule_url, spending
from postgres_imports import PREVIEW, confirm_url, file, send  # noqa: F401
from postgres_ledger import CARD, CONFIG, everything, record
from postgres_own_categories import add, choose, remove
from postgres_transactions import LIST, Call, call, ids, owners  # noqa: F401
from sqlalchemy import Engine

from database.demo import DEMO
from database.models import (
    AccountRow,
    CategoryOverride,
    CategoryRule,
    TransactionRow,
)
from database.seed import seed

ROWS: dict[str, tuple[str, dict[str, Any]]] = {
    "sent": ("-40", {"merchant": "Zelle payment to Synth Rivera"}),
    "rent": ("-900", {"merchant": "Zelle payment to Synth Rentals"}),
    "got": ("35", {"merchant": "Zelle payment from Synth Rivera"}),
    "cash": ("-60", {"merchant": "ATM withdrawal 12"}),
    "loan": (
        "-300",
        {
            "merchant": "Synthetic motors",
            "category_detail": "LOAN_PAYMENTS_CAR_PAYMENT",
            "category_confidence": "HIGH",
        },
    ),
    "reward": ("25", {"merchant": "CASH REDEMPTION", "account_id": CARD}),
    "unclear": ("-7", {"merchant": "Synthetic shop"}),
    # The bank's own category always comes first.
    "bank": ("-10", {"merchant": "Zelle to shop", "provider_category": "shopping"}),
}
LABELLED = {
    "sent": "sent_to_people",
    "rent": "sent_to_people",
    "got": "received_from_people",
    "cash": "cash_and_checks",
    "loan": "loan_payments",
    "reward": "income",
    "unclear": None,
    "bank": None,
}


def add_rows(admin: Engine, owner: UUID) -> dict[str, str]:  # noqa: F811
    with admin.begin() as conn:
        return {
            name: str(
                record(conn, owner, name, amount, **{"provider_category": None} | row)
            )
            for name, (amount, row) in ROWS.items()
        }


def test_labels_need_nobody_and_are_easy_to_change(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    rows = add_rows(admin, owners[1])
    stored, before = everything(admin), listed(call)
    found = {name: before[row]["automatic_category"] for name, row in rows.items()}
    assert found == LABELLED
    assert all(not row["category_override"] for row in before.values())
    sent = ids(call, 1, category="sent_to_people")
    assert set(map(str, sent)) == {rows["sent"], rows["rent"]}
    assert list(map(str, ids(call, 1, category="uncategorized"))) == [rows["unclear"]]

    report = call(1, "GET", "/v1/cash-flow")
    assert report["total"] == {"income": "25", "spending": "1317", "net": "-1292"}
    assert spending(call) == {
        "sent_to_people": "940",
        "loan_payments": "300",
        "cash_and_checks": "60",
        "shopping": "10",
        None: "7",
        "total": "1317",
    }
    # Money from people is listed apart, and is nothing that anyone has to settle.
    [apart] = report["excluded"]
    assert (apart["id"], apart["reason"]) == (rows["got"], "not_counted_category")
    assert "transactions_left_out" not in {w["code"] for w in report["warnings"]}
    assert before[rows["got"]]["exclusion"]["kind"] == "not_counted_category"
    # Reading them stored nothing.
    assert everything(admin) == stored

    # One choice covers the payee, and says what it would change first.
    question = ask(call, rows["rent"], "housing", "synth rentals")
    assert (question["matches"], question["changes"]) == (1, 1)
    # The label counts as the category from before.
    question = ask(call, rows["sent"], "sent_to_people", "zelle payment to synth")
    assert (question["matches"], question["changes"]) == (2, 0)
    call(1, "PUT", rule_url(rows["rent"]), json=body_of("housing", 1, "synth rentals"))
    totals = spending(call)
    assert (totals["housing"], totals["sent_to_people"]) == ("900", "40")
    assert totals["total"] == "1317"
    # A choice for one wins, and without it the label is back.
    url = f"{LIST}/{rows['got']}/category"
    assert call(1, "PUT", url, json={"category": "income"})["exclusion"] is None
    assert call(1, "GET", "/v1/cash-flow")["total"]["income"] == "60"
    back = call(1, "PUT", url, json={"category": None})
    assert back["automatic_category"] == "received_from_people"
    assert back["exclusion"]["kind"] == "not_counted_category"
    # A label can also be chosen by hand, for one and for a keyword.
    url = f"{LIST}/{rows['unclear']}/category"
    chosen = call(1, "PUT", url, json={"category": "sent_to_people"})
    assert chosen["category_override"] == "sent_to_people"
    shop = body_of("cash_and_checks", 1, "synthetic motors")
    call(1, "PUT", rule_url(rows["loan"]), json=shop)
    assert spending(call)["cash_and_checks"] == "360"
    assert listed(call, 2) == {}
    # One of the owner's own wins too, and the label is back once that is removed.
    gifts = add(call, "Gifts")["id"]
    choose(call, rows["sent"], gifts)
    assert spending(call)[gifts] == "40"
    remove(call, gifts, 1)
    assert spending(call)["sent_to_people"] == "47"


def test_a_zelle_that_may_be_a_transfer_waits_as_before(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    unknown: dict[str, Any] = {"provider_category": None}
    with admin.begin() as conn:
        out = record(
            conn, owners[1], "out", "-500", merchant="Zelle to Synth", **unknown
        )
        into = record(
            conn,
            owners[1],
            "into",
            "500",
            merchant="Zelle from Synth",
            account_id=CARD,
            **unknown,
        )
    found = listed(call)
    assert {row["exclusion"]["kind"] for row in found.values()} == {"uncategorized"}
    assert found[str(out)]["transfers"][0]["state"] == "review"
    assert call(1, "GET", "/v1/cash-flow")["total"]["spending"] == "0"
    answer = f"/v1/transfers/{out}/{into}"
    call(1, "PUT", answer, json={"accepted": False})
    assert spending(call)["sent_to_people"] == "500"
    call(1, "PUT", answer, json={"accepted": True})
    assert spending(call)["total"] == "0"


def test_uploaded_files_get_labels_too(
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
    send: Call,  # noqa: F811
) -> None:
    lines = file("03/01/2026,Zelle to Synth,-20.00", "03/02/2026,CHECK 1042,-30.00")
    # Files go into accounts that the owner typed in.
    preview = send(1, "POST", PREVIEW, 201, lines)
    send(1, "POST", confirm_url(preview), 200, {})
    assert spending(call) == {
        "sent_to_people": "20.00",
        "cash_and_checks": "30.00",
        "total": "50.00",
    }


def test_the_migration_only_widens_what_an_owner_can_choose(
    admin: Engine,  # noqa: F811
) -> None:
    command.upgrade(CONFIG, "head")
    seed(admin)
    with admin.begin() as conn:
        account = conn.scalars(
            sa.select(AccountRow.id).where(AccountRow.owner_id == DEMO).limit(1)
        ).one()
        row = record(conn, DEMO, "row", account_id=account)
        choice = dict(owner_id=DEMO, transaction_id=row)
        conn.execute(
            sa.insert(CategoryOverride).values(**choice, category="loan_payments")
        )
    rule = dict(owner_id=DEMO, id=uuid4())
    for wrong in (
        # No source says this, and an older rule stays within spending.
        sa.update(TransactionRow).values(provider_category="sent_to_people"),
        sa.insert(CategoryRule).values(
            **rule, merchant="Synth", category="received_from_people"
        ),
        sa.update(CategoryOverride).values(category="gifts"),
    ):
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            conn.execute(wrong)
    # Older code cannot read it, so it has to be gone before a rollback.
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0024")
    with admin.begin() as conn:
        conn.execute(sa.update(CategoryOverride).values(category="other"))
    command.downgrade(CONFIG, "0024")
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
