"""Downloading a list of transactions as one file, through the private login.

Every value is made up. The rules are in docs/adr/0022-export-and-deletion.md.
"""

import csv
import io
import json
import logging
import sys
from base64 import b64encode
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from financial_core.ledger import Category
from financial_core.own_categories import CountsAs, OwnCategory
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import record
from postgres_overview import owners  # noqa: F401
from postgres_privacy import SHOP, Owners, owned, two  # noqa: F401
from postgres_sync import CARD, CHECKING, worker  # noqa: F401
from sqlalchemy import Connection, Engine

from database.category_rules import save_rule
from database.connection import owner_transaction
from database.ledger import set_category
from database.own_categories import add_category, own_categories, remove_category

LIST = "/v1/transactions"
DOWNLOAD = LIST + "/download"
COLUMNS = [
    "date",
    "account",
    "merchant",
    "amount",
    "currency",
    "category",
    "status",
    "left_out_of_totals",
]


def download(
    two: Owners,  # noqa: F811
    kind: str,
    filters: dict[str, str],
    user: int = 1,
    status: int = 200,
) -> Any:
    proof = two.confirm(user, "export")
    body = {"confirmation_id": proof["id"], "format": kind, **filters}
    return two.call(user, "POST", DOWNLOAD, status, proof["code_at"], json=body)


def read_csv(content: str) -> list[dict[str, str]]:
    # Excel needs the mark to read the file as UTF-8.
    assert content[0] == "\ufeff"
    return list(csv.DictReader(io.StringIO(content[1:], newline="")))


def listed(two: Owners, **filters: str) -> list[Any]:  # noqa: F811
    found: list[Any] = []
    cursor = None
    while True:
        params = filters | {"limit": 3} | ({"cursor": cursor} if cursor else {})
        page = two.call(1, "GET", LIST, 200, params=params)
        found += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return found


def test_a_file_holds_exactly_the_filtered_list(
    two: Owners,  # noqa: F811
    runtime: Engine,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner = two.ids[1]
    with owner_transaction(runtime, owner) as conn:
        for i in range(8):
            record(
                conn,
                owner,
                f"many-{i}",
                f"-{i}.10",
                posted_on=date(2026, 2, 1 + i),
                merchant=None if i == 7 else "Synthetic Café 🌲",
                pending=i % 4 == 0,
                account_id=CARD if i % 2 else CHECKING,
                provider_category=None if i == 5 else Category.DINING,
            )
        record(conn, owner, "sent", merchant="Zelle to Sam", provider_category=None)
        own = record(conn, owner, "own", "0.123456789012345678")
        assert set_category(conn, owner, own, Category.TRAVEL)
        pets = add_category(conn, owner, "=Pets", CountsAs.SPENDING)
        assert set_category(conn, owner, record(conn, owner, "vet"), pets.id)
        kiosk = record(conn, owner, "kiosk", merchant="Synthetic kiosk")
        assert save_rule(conn, owner, kiosk, Category.HEALTH, "kiosk", 1)
    names = {a["id"]: a["name"] for a in two.call(1, "GET", "/v1/accounts", 200)}
    everything = {"start": "2026-02-01", "end": "2026-02-05"}
    caplog.set_level(logging.DEBUG)
    choices: tuple[dict[str, str], ...] = (
        {},
        {"account_id": str(CARD)},
        everything,
        {"category": "travel"},
        {"category": "health"},
        {"category": "uncategorized"},
        {"category": "sent_to_people"},
        {"category": str(pets.id)},
        {"status": "pending"},
        {"search": "  CAFÉ "},
        {"search": "synthetic", "status": "posted", "account_id": str(CHECKING)},
        {"search": "nothing like this"},
    )
    for filters in choices:
        rows = listed(two, **filters)
        expected = [
            {
                "date": row["posted_on"],
                "account": names[row["account_id"]],
                "merchant": row["merchant"],
                "amount": row["amount"],
                "currency": row["currency"],
                "category": "=Pets"
                if row["category_override"] == str(pets.id)
                else row["category_override"]
                or row["rule_category"]
                or row["provider_category"]
                or row["automatic_category"],
                "status": row["status"],
                "left_out_of_totals": row["exclusion"] and row["exclusion"]["kind"],
            }
            for row in rows
        ]
        caplog.clear()
        found = download(two, "json", filters)
        assert found["transactions"] == len(rows)
        assert json.loads(found["content"]) == expected
        found = download(two, "csv", filters)
        assert found["transactions"] == len(rows)
        cells = read_csv(found["content"])
        assert [
            {name: value or None for name, value in row.items()} for row in cells
        ] == [
            row
            | {
                name: "'" + row[name]
                for name, risky in (("merchant", SHOP), ("category", "=Pets"))
                if row[name] == risky
            }
            for row in expected
        ]
        assert found["content"].startswith('\ufeff"' + '","'.join(COLUMNS) + '"\r\n')
        # Not even at the most detailed level. The list itself is not logged here.
        assert "café" not in caplog.text.casefold()
        assert DOWNLOAD + "?" not in caplog.text
    assert len(listed(two)) > 9
    # One by the rule, and the one that the first rule started from.
    assert len(listed(two, category="health")) == 2
    assert len(listed(two, category="sent_to_people")) == 1
    kinds = {row["exclusion"]["kind"] for row in listed(two) if row["exclusion"]}
    assert {"pending", "left_out_by_owner"} <= kinds


def test_a_category_removed_meanwhile_does_not_stop_a_file(
    two: Owners,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = two.ids[1]
    with two.admin.begin() as conn:
        pets = add_category(conn, owner, "Pets", CountsAs.INCOME)
        row = record(conn, owner, "vet", merchant="Synthetic vet")
        assert set_category(conn, owner, row, pets.id)

    # Another tab removes it between the two reads.
    def names(conn: Connection, owner_id: UUID) -> list[OwnCategory]:
        with two.admin.begin() as other:
            remove_category(other, owner, pets.id, 1)
        return own_categories(conn, owner_id)

    module = sys.modules["finance_api.downloads"]
    monkeypatch.setattr(module, "own_categories", names)
    found = download(two, "json", {"search": "Synthetic vet"})
    assert [row["category"] for row in json.loads(found["content"])] == ["income"]


def test_only_the_owners_own_rows_and_only_with_a_new_code(
    two: Owners,  # noqa: F811
    runtime: Engine,  # noqa: F811
) -> None:
    for user in (1, 2):
        with owner_transaction(runtime, two.ids[user]) as conn:
            record(conn, two.ids[user], "mine", merchant=f"Synthetic of {user}")
    for user, other in ((1, 2), (2, 1)):
        for kind in ("csv", "json"):
            content = download(two, kind, {}, user)["content"]
            assert f"Synthetic of {user}" in content
            assert f"Synthetic of {other}" not in content
    # An account of nobody, as in the list.
    download(two, "csv", {"account_id": str(uuid4())}, status=404)

    before = owned(two.admin, two.ids[1])
    asked = two.ask(1, "export")
    body = {"confirmation_id": asked, "format": "csv"}
    now = two.last_code + 1
    assert "code" in two.call(1, "POST", DOWNLOAD, 403, json=body)["detail"]
    theirs = body | {"confirmation_id": two.ask(2, "export")}
    two.call(1, "POST", DOWNLOAD, 403, now, json=theirs)
    wrong = body | {"confirmation_id": two.ask(1, "delete")}
    two.call(1, "POST", DOWNLOAD, 403, now, json=wrong)
    two.call(1, "POST", DOWNLOAD, 200, now, json=body)
    two.call(1, "POST", DOWNLOAD, 403, now + 1, json=body)
    for bad in (
        {"format": "xlsx"},
        {"cursor": "x"},
        {"limit": 5},
        {"merchant": "x"},
        {"start": "2026-03-02", "end": "2026-03-01"},
    ):
        two.call(1, "POST", DOWNLOAD, 422, now + 2, json=body | bad)
    # Nothing is stored but the confirmations and the event of the one download.
    after = owned(two.admin, two.ids[1])
    added = {"confirmations": 2, "activity_events": 1}
    assert after == before | {name: before[name] + n for name, n in added.items()}


def test_a_csv_can_be_uploaded_again(
    two: Owners,  # noqa: F811
    runtime: Engine,  # noqa: F811
) -> None:
    owner = two.ids[1]
    merchants = [
        SHOP,
        "@home; =store;+1",
        'Synthetic "quoted", with a comma',
        "Synthetic; plain",
        "'Synthetic apostrophe'",
        "- Synthetic dash",
        "Synthetic Café 🌲",
        None,
    ]
    with owner_transaction(runtime, owner) as conn:
        for i, merchant in enumerate(merchants):
            record(
                conn,
                owner,
                f"again-{i}",
                f"{'-' if i % 2 else ''}{i + 1}.50",
                account_id=CHECKING,
                merchant=merchant,
                posted_on=date(2025, 1, 1 + i),
            )
    period = {"start": "2025-01-01", "end": "2025-02-01"}
    content = download(two, "csv", period)["content"]
    new = two.call(
        1,
        "POST",
        "/v1/accounts",
        201,
        json={
            "request_id": str(uuid4()),
            "name": "Synthetic copy",
            "kind": "checking",
            "currency": "USD",
        },
    )["id"]
    preview = two.call(
        1,
        "POST",
        "/v1/imports/preview",
        201,
        json={
            "account_id": new,
            "file_name": "again.csv",
            "content": b64encode(content.encode()).decode(),
            "date_column": "date",
            "date_format": "YYYY-MM-DD",
            "amount_column": "amount",
            "positive_amounts": "money_in",
            "merchant_column": "merchant",
        },
    )
    assert preview["rejected"] == []
    two.call(1, "POST", f"/v1/imports/{preview['id']}/confirm", 200, json={})

    def facts(account: str) -> list[tuple[Any, ...]]:
        rows = listed(two, account_id=account, **period)
        return [(r["posted_on"], Decimal(r["amount"]), r["merchant"]) for r in rows]

    assert len(facts(new)) == len(merchants)
    assert facts(new) == facts(str(CHECKING))
