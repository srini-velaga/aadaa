"""CSV imports against a fresh PostgreSQL container. Every value is made up."""

from base64 import b64encode
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.cash_flow import TransferPair
from financial_core.ledger import Category
from postgres import add_account, admin  # noqa: F401
from postgres_ledger import CARD, CHECKING, everything, record, state
from postgres_transactions import owners  # noqa: F401
from sqlalchemy import Engine, select

from database.connection import owner_transaction
from database.demo import DEMO
from database.history import seed_history
from database.imports import delete_all_expired
from database.ledger import (
    answer_transfer,
    load_ledger,
    lock_ledger,
    set_category,
    set_left_out,
)
from database.models import (
    AccountRow,
    CategoryOverride,
    ImportPreviewRow,
    ImportRecord,
    LeftOutTransaction,
    TransactionRow,
)
from database.portfolio import seed_portfolio
from database.private import private_engine
from database.provision_demo import provision
from database.recurring import drop_payment, dropped_payments
from database.seed import seed

IMPORTS = "/v1/imports"
PREVIEW = IMPORTS + "/preview"
CONFIG = Config("database/alembic.ini")
HEAD = "Date,Description,Amount"
SHOP = "03/01/2026,Synthetic shop,-75.00"
CAFE = "03/01/2026,Synthetic cafe,-4.50"
PAY = "03/02/2026,Synthetic employer,1200.00"
Send = Callable[..., Any]


@pytest.fixture
def send(token: Callable[..., str]) -> Iterator[Send]:
    with TestClient(app) as client:

        def request(
            user: int, method: str, path: str, status: int, body: object = None
        ) -> Any:
            headers = {"Authorization": "Bearer " + token(user)}
            result: httpx.Response = client.request(
                method, path, headers=headers, json=body
            )
            assert result.status_code == status, result.text
            assert "no-store" in result.headers["cache-control"]
            return result.json() if result.content else None

        yield request


def file(*lines: str, **changes: object) -> dict[str, object]:
    return {
        "account_id": str(CHECKING),
        "file_name": "synthetic.csv",
        "content": b64encode("\n".join((HEAD, *lines)).encode()).decode(),
        "date_column": "Date",
        "date_format": "MM/DD/YYYY",
        "amount_column": "Amount",
        "positive_amounts": "money_in",
        "merchant_column": "Description",
    } | changes


def confirm_url(preview: dict[str, Any]) -> str:
    return f"{IMPORTS}/{preview['id']}/confirm"


def shown(send: Send, user: int) -> list[tuple[str, str, str]]:
    items = send(user, "GET", "/v1/transactions", 200)["items"]
    return sorted((r["account_id"], r["merchant"], r["amount"]) for r in items)


def test_preview_confirm_and_undo_for_two_owners(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    start = everything(admin)
    previews = {}
    for user in owners:
        shown_file = send(user, "POST", PREVIEW, 201, file(SHOP, CAFE, CAFE, PAY))
        previews[user] = shown_file
        assert shown_file["rows"][0] == {
            "line": 2,
            "last_line": 2,
            "posted_on": "2026-03-01",
            "amount": "-75.00",
            "merchant": "Synthetic shop",
            "possible_duplicate": None,
            "needs_choice": False,
        }
        # An identical purchase is flagged for a decision and not dropped.
        assert [r["possible_duplicate"] for r in shown_file["rows"][1:]] == [
            None,
            {"transaction_id": None, "line": 3, "merchant": "Synthetic cafe"},
            None,
        ]
        assert shown_file["rejected"] == [] and shown_file["currency"] == "USD"
        assert (shown_file["money_in"], shown_file["money_out"]) == (
            "1200.00",
            "-84.00",
        )
        kept_for = datetime.fromisoformat(shown_file["expires_at"]) - datetime.now(UTC)
        assert timedelta(hours=23) < kept_for <= timedelta(hours=24, minutes=1)
    # Only the raw files are stored so far.
    waiting = everything(admin)
    assert len(waiting.pop("import_previews")) == 2
    assert waiting.items() <= start.items()

    # Another owner's preview looks the same as one that does not exist.
    keep = {"keep_lines": [4]}
    before = everything(admin)
    for target in (confirm_url(previews[1]), f"{IMPORTS}/{uuid4()}/confirm"):
        send(2, "POST", target, 404, keep)
    send(2, "DELETE", f"{IMPORTS}/{previews[1]['id']}", 404)
    assert everything(admin) == before

    done = send(1, "POST", confirm_url(previews[1]), 200, keep)
    assert done["added"] == 4 and done["undone_at"] is None
    assert done["file_name"] == "synthetic.csv" and done["skipped_lines"] == []
    account = str(CHECKING)
    added = [
        (account, "Synthetic cafe", "-4.50"),
        (account, "Synthetic cafe", "-4.50"),
        (account, "Synthetic employer", "1200.00"),
        (account, "Synthetic shop", "-75.00"),
    ]
    assert shown(send, 1) == added and shown(send, 2) == []
    # Confirming again adds nothing, and the raw file is gone at once.
    after = everything(admin)
    assert [row[0] for row in after["import_previews"]] == [owners[2]]
    for _ in range(2):
        assert send(1, "POST", confirm_url(previews[1]), 200, keep) == done
    send(1, "POST", confirm_url(previews[1]), 409, {"skip_lines": [4]})
    assert everything(admin) == after

    # A second batch, and another owner's, survive undoing the first.
    second = send(1, "POST", PREVIEW, 201, file("03/05/2026,Later shop,-1.00"))
    send(1, "POST", confirm_url(second), 200, {})
    send(2, "POST", confirm_url(previews[2]), 200, {"skip_lines": [4]})
    assert send(2, "GET", IMPORTS, 200)[0]["skipped_lines"] == [4]
    batches = send(1, "GET", IMPORTS, 200)
    assert [b["id"] for b in batches] == [second["id"], done["id"]]
    others = shown(send, 2)
    before = everything(admin)
    send(2, "DELETE", f"{IMPORTS}/{done['id']}", 404)
    assert everything(admin) == before
    send(1, "DELETE", f"{IMPORTS}/{done['id']}", 204)
    assert shown(send, 1) == [(account, "Later shop", "-1.00")]
    assert shown(send, 2) == others and len(others) == 3
    undone = everything(admin)
    send(1, "DELETE", f"{IMPORTS}/{done['id']}", 204)
    # A late retry of the confirmation cannot bring the rows back.
    send(1, "POST", confirm_url(previews[1]), 409, keep)
    assert everything(admin) == undone
    assert send(1, "GET", IMPORTS, 200)[1]["undone_at"] is not None

    # The same file can be imported again, and nothing looks like a duplicate.
    again = send(1, "POST", PREVIEW, 201, file(SHOP))
    assert again["rows"][0]["possible_duplicate"] is None
    send(1, "POST", confirm_url(again), 200, {})
    assert len(shown(send, 1)) == 2


def test_rows_that_need_a_choice_block_the_whole_import(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    with admin.begin() as conn:
        saved = record(conn, owners[1], "a", "-75", merchant="SYNTHETIC SHOP")
        # The same purchase in another account or for another owner is unrelated.
        record(conn, owners[1], "b", "-4.50", account_id=CARD)
        record(conn, owners[2], "c", "-4.50")
    preview = send(1, "POST", PREVIEW, 201, file(SHOP, SHOP, CAFE, "x,Bad,y", PAY))
    assert preview["rejected"] == [
        {
            "line": 5,
            "last_line": 5,
            "reasons": [
                "The date is not written as MM/DD/YYYY",
                "The amount is not a plain number such as -1,234.56",
            ],
        }
    ]
    flags = {r["line"]: r["possible_duplicate"] for r in preview["rows"]}
    assert flags == {
        2: {"transaction_id": str(saved), "line": None, "merchant": "SYNTHETIC SHOP"},
        3: {"transaction_id": None, "line": 2, "merchant": "Synthetic shop"},
        4: None,
        6: None,
    }
    before = everything(admin)
    url = confirm_url(preview)
    for status, choices in (
        (409, {}),
        (409, {"skip_lines": [2, 3]}),
        (409, {"skip_lines": [5], "keep_lines": [3]}),
        (409, {"skip_lines": [2], "keep_lines": [3, 5]}),
        (422, {"skip_lines": [2, 5], "keep_lines": [2, 3]}),
        (422, {"skip_lines": [1, 2, 3, 5]}),
        (422, {"skip_lines": [2, 3, 5], "keep_lines": [7]}),
        (422, {"skip_lines": [2, 3, 4, 5, 6]}),
        (422, {"skip_lines": ["x"]}),
        (422, {"skip_lines": [2, 3, 5], "owner_id": str(owners[2])}),
    ):
        send(1, "POST", url, status, choices)
        assert everything(admin) == before
    # A purchase saved after the preview also needs a decision.
    choices = {"skip_lines": [5, 2], "keep_lines": [3]}
    with admin.begin() as conn:
        record(conn, owners[1], "late", "-4.5")
    send(1, "POST", url, 409, choices)
    choices["keep_lines"] = [3, 4]
    assert send(1, "POST", url, 200, choices)["added"] == 3


def test_a_row_that_took_in_other_lines_needs_a_choice(
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    """A stray quote can hide whole rows in a column that nobody mapped."""
    wide = "\n".join(
        (
            "Date,Description,Amount,Memo",
            '03/01/2026,A,-1,"note',
            "03/02/2026,B,-2000,x",
            '03/03/2026,C,-3,12"',
            "03/04/2026,D,-4,x",
        )
    )
    body = file(content=b64encode(wide.encode()).decode())
    preview = send(1, "POST", PREVIEW, 201, body)
    assert [
        (r["line"], r["last_line"], r["needs_choice"]) for r in preview["rows"]
    ] == [
        (2, 4, True),
        (5, 5, False),
    ]
    send(1, "POST", confirm_url(preview), 409, {})
    done = send(1, "POST", confirm_url(preview), 200, {"keep_lines": [2]})
    assert done["added"] == 2


def test_confirm_and_undo_wait_for_other_ledger_changes(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    """Otherwise a category saved meanwhile could stay behind on a hidden row."""
    preview = send(1, "POST", PREVIEW, 201, file(SHOP))
    undo = f"{IMPORTS}/{preview['id']}"
    with ThreadPoolExecutor(1) as pool:
        for method, path, status in (
            ("POST", confirm_url(preview), 200),
            ("DELETE", undo, 204),
        ):
            with admin.begin() as conn:
                lock_ledger(conn, owners[1])
                for row in load_ledger(conn, owners[1])[0]:
                    assert set_category(conn, owners[1], row.id, Category.HEALTH)
                waiting = pool.submit(send, 1, method, path, status, {})
                with pytest.raises(TimeoutError):
                    waiting.result(0.5)
            waiting.result(10)
    with admin.connect() as conn:
        assert not conn.execute(select(CategoryOverride)).all()


def test_a_failure_while_saving_leaves_nothing_behind(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    preview = send(1, "POST", PREVIEW, 201, file(SHOP, CAFE, PAY))
    with admin.begin() as conn:
        # Occupy the last row's source ID, so that only the last insert fails.
        record(conn, owners[1], f"{preview['id']}/4", "-9")
    before = everything(admin)
    send(1, "POST", confirm_url(preview), 503, {})
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.delete(TransactionRow))
    assert send(1, "POST", confirm_url(preview), 200, {})["added"] == 3


def test_confirming_at_the_same_time_adds_one_batch(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    preview = send(1, "POST", PREVIEW, 201, file(SHOP, CAFE))
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(lambda _: send(1, "POST", confirm_url(preview), 200, {}), range(4))
        )
    assert all(result == results[0] for result in results)
    assert len(shown(send, 1)) == 2 and len(send(1, "GET", IMPORTS, 200)) == 1


def test_only_an_open_manual_account_of_the_owner(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    linked, closed, theirs, euro = (UUID(int=i) for i in (801, 802, 803, 804))
    with admin.begin() as conn:
        add_account(conn, owners[1], linked.int, source="provider")
        add_account(conn, owners[2], theirs.int)
        for account, currency in ((closed, "USD"), (euro, "EUR")):
            conn.execute(
                sa.insert(AccountRow).values(
                    owner_id=owners[1],
                    id=account,
                    name="Synthetic",
                    kind="checking",
                    currency=currency,
                    source="manual",
                )
            )
    waiting = send(1, "POST", PREVIEW, 201, file(SHOP, account_id=str(closed)))
    done = send(1, "POST", PREVIEW, 201, file(SHOP))
    send(1, "POST", confirm_url(done), 200, {})
    for account in (closed, CHECKING):
        send(1, "POST", f"/v1/accounts/{account}/archive", 200)
    before = everything(admin)
    for account, status in (
        (linked, 409),
        (closed, 409),
        (theirs, 404),
        (UUID(int=899), 404),
    ):
        send(1, "POST", PREVIEW, status, file(SHOP, account_id=str(account)))
    send(1, "POST", confirm_url(waiting), 409, {})
    # A retry still returns what was saved before archiving.
    assert send(1, "POST", confirm_url(done), 200, {})["added"] == 1
    assert everything(admin) == before
    preview = send(1, "POST", PREVIEW, 201, file(SHOP, account_id=str(euro)))
    assert preview["currency"] == "EUR"
    # A card file that lists purchases as positive numbers.
    flipped = {"account_id": str(CARD), "positive_amounts": "money_out"}
    card = send(1, "POST", PREVIEW, 201, file("03/01/2026,Shop,5", **flipped))
    assert card["rows"][0]["amount"] == "-5"
    # An archived account's import can still be undone.
    send(1, "DELETE", f"{IMPORTS}/{done['id']}", 204)


def test_money_out_and_money_in_from_two_columns(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    def stored() -> dict[str, str]:
        with admin.connect() as conn:
            return conn.execute(select(ImportPreviewRow.mapping)).scalar_one()

    one = send(1, "POST", PREVIEW, 201, file(SHOP))
    # A file that waits during a deployment is read by the code of the other version.
    assert stored() == {
        "date_column": "Date",
        "date_format": "MM/DD/YYYY",
        "amount_column": "Amount",
        "positive_amounts": "money_in",
        "merchant_column": "Description",
    }
    send(1, "POST", confirm_url(one), 200, {})

    lines = (
        "Date,Description,Debit,Credit",
        "03/01/2026,Synthetic shop,75.00,0.00",
        "03/02/2026,Synthetic employer,,1200.00",
        "03/03/2026,Synthetic cafe,4.50,4.50",
    )
    body = file() | {"content": b64encode("\n".join(lines).encode()).decode()}
    del body["amount_column"], body["positive_amounts"]
    body |= {"money_out_column": "Debit", "money_in_column": "Credit"}
    two = send(1, "POST", PREVIEW, 201, body)
    assert (two["money_in"], two["money_out"]) == ("1200.00", "-75.00")
    [shop, employer] = two["rows"]
    assert (shop["amount"], employer["amount"]) == ("-75.00", "1200.00")
    # The row from the other layout is the same transaction.
    assert shop["possible_duplicate"]["merchant"] == "Synthetic shop"
    [cafe] = two["rejected"]
    assert cafe["line"] == 4 and "both" in cafe["reasons"][0]
    assert stored().keys() == {
        "date_column",
        "date_format",
        "money_out_column",
        "money_in_column",
        "merchant_column",
    }
    done = send(1, "POST", confirm_url(two), 200, {"skip_lines": [2, 4]})
    assert done["added"] == 1
    assert shown(send, 1) == [
        (str(CHECKING), "Synthetic employer", "1200.00"),
        (str(CHECKING), "Synthetic shop", "-75.00"),
    ]


def test_unusable_requests_store_nothing(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
    token: Callable[..., str],
) -> None:
    before = everything(admin)
    future = (datetime.now(UTC) + timedelta(days=2)).strftime("%m/%d/%Y")

    def encoded(content: bytes) -> str:
        return b64encode(content).decode()

    changes: list[dict[str, object]] = [
        {"content": "not base64!"},
        {"content": ""},
        {"content": encoded(b"a" * 1_000_001)},
        {"content": encoded(HEAD.encode("utf-16"))},
        {"content": encoded(b'Date,Description,Amount\n"open')},
        {"date_column": "Day"},
        {"date_column": " "},
        {"date_format": "DD/MM/YYYY"},
        {"amount_column": "Date"},
        {"positive_amounts": "unknown"},
        {"merchant_column": "Payee"},
        {"file_name": "a\0b"},
        {"file_name": "x" * 256},
        {"owner_id": str(owners[2])},
    ]
    for change in changes:
        error = send(1, "POST", PREVIEW, 422, file(SHOP, **change))
        assert error["detail"][0]["loc"] == ["body", next(iter(change))]
    for field in ("amount_column", "positive_amounts"):
        without = file(SHOP)
        del without[field]
        error = send(1, "POST", PREVIEW, 422, without)
        assert error["detail"][0]["loc"] == ["body", field]
    both = file(SHOP, money_out_column="Debit", money_in_column="Credit")
    error = send(1, "POST", PREVIEW, 422, both)
    assert error["detail"][0]["loc"] == ["body", "amount_column"]
    assert everything(admin) == before
    preview = send(1, "POST", PREVIEW, 201, file(f"{future},Shop,-1"))
    assert not preview["rows"] and len(preview["rejected"]) == 1
    send(1, "POST", confirm_url(preview), 422, {"skip_lines": [2]})
    with TestClient(app) as client:
        for method, path in (
            ("GET", IMPORTS),
            ("POST", PREVIEW),
            ("POST", confirm_url(preview)),
            ("DELETE", f"{IMPORTS}/{preview['id']}"),
        ):
            body = file(SHOP) if path == PREVIEW else {}
            assert client.request(method, path, json=body).status_code == 401
            partial = {"Authorization": "Bearer " + token(1, aal="aal1")}
            result = client.request(method, path, json=body, headers=partial)
            assert result.status_code == 403


def test_raw_files_do_not_outlive_their_use(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    def files() -> set[UUID]:
        with admin.connect() as conn:
            return set(conn.scalars(select(ImportPreviewRow.id)))

    def expire() -> None:
        with admin.begin() as conn:
            conn.execute(sa.update(ImportPreviewRow).values(expires_at=sa.func.now()))

    # A new preview replaces the one waiting for the same account only.
    first = send(1, "POST", PREVIEW, 201, file(SHOP))
    card = send(1, "POST", PREVIEW, 201, file(SHOP, account_id=str(CARD)))
    second = send(1, "POST", PREVIEW, 201, file(CAFE))
    assert files() == {UUID(card["id"]), UUID(second["id"])}
    send(1, "POST", confirm_url(first), 404, {})
    # Cancelling deletes the file at once.
    send(1, "DELETE", f"{IMPORTS}/{card['id']}", 204)
    send(1, "DELETE", f"{IMPORTS}/{card['id']}", 404)
    assert files() == {UUID(second["id"])}
    # An expired file cannot be used, and the owner's next preview deletes it.
    expire()
    send(1, "POST", confirm_url(second), 404, {})
    third = send(1, "POST", PREVIEW, 201, file(SHOP, account_id=str(CARD)))
    assert files() == {UUID(third["id"])}
    # The scheduled command covers owners who never return.
    expire()
    send(2, "POST", PREVIEW, 201, file(SHOP))
    expire()
    fresh = send(2, "POST", PREVIEW, 201, file(SHOP, account_id=str(CARD)))
    # A login that cannot see every owner must fail, not report that none expired.
    with pytest.raises(PermissionError):
        delete_all_expired(private_engine())
    assert delete_all_expired(admin) == 1
    assert delete_all_expired(admin) == 0
    assert files() == {UUID(fresh["id"])}
    assert shown(send, 1) == shown(send, 2) == []


def test_undo_removes_the_answers_about_its_rows_only(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    preview = send(1, "POST", PREVIEW, 201, file(SHOP, CAFE))
    send(1, "POST", confirm_url(preview), 200, {})
    with admin.begin() as conn:
        rows = {r.merchant: r.id for r in load_ledger(conn, owners[1])[0]}
        shop = rows["Synthetic shop"]
        back, out = (
            record(conn, owners[1], name, amount, account_id=CARD)
            for name, amount in (("in", "75"), ("out", "-75"))
        )
        kept = record(conn, owners[1], "kept", "75")
        assert set_category(conn, owners[1], shop, Category.TRANSFER)
        assert set_category(conn, owners[1], back, Category.TRANSFER)
        assert answer_transfer(conn, owners[1], TransferPair(shop, back), True)
        assert answer_transfer(conn, owners[1], TransferPair(out, kept), True)
        assert set_left_out(conn, owners[1], shop, True)
        assert set_left_out(conn, owners[1], kept, True)
        for row in (shop, kept):
            drop_payment(conn, owners[1], row)
    send(1, "DELETE", f"{IMPORTS}/{preview['id']}", 204)
    with admin.begin() as conn:
        ledger, decisions = load_ledger(conn, owners[1])
        assert {r.id: r.user_category for r in ledger} == {
            back: Category.TRANSFER,
            out: None,
            kept: None,
        }
        # An answer left behind would be reported as unapplied forever.
        assert [d.pair for d in decisions] == [TransferPair(out, kept)]
        marks = conn.scalars(select(LeftOutTransaction.transaction_id)).all()
        assert marks == [kept]
        assert dropped_payments(conn, owners[1]) == {kept}


def test_the_private_login_changes_imported_rows_only(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    for user in owners:
        preview = send(user, "POST", PREVIEW, 201, file(SHOP))
        send(user, "POST", confirm_url(preview), 200, {})
        send(user, "POST", PREVIEW, 201, file(CAFE))
    mine = UUID(send(1, "GET", IMPORTS, 200)[0]["id"])
    theirs = UUID(send(2, "GET", IMPORTS, 200)[0]["id"])
    with admin.begin() as conn:
        provider = record(conn, owners[1], "provider")
    row = dict(
        owner_id=owners[1],
        id=uuid4(),
        account_id=CHECKING,
        source_id="new",
        currency="USD",
        amount=1,
        posted_on=sa.func.current_date(),
        pending=False,
    )
    batch = dict(
        owner_id=owners[2],
        id=uuid4(),
        account_id=CHECKING,
        file_name="x",
        skipped_lines=[],
    )
    waiting = batch | {"content": b"x", "mapping": {}}
    del waiting["skipped_lines"]
    late = waiting | {"owner_id": owners[1], "expires_at": datetime.now(UTC)}
    refused: list[tuple[sa.Executable, str]] = [
        # Neither a provider's row nor one without a batch.
        (sa.insert(TransactionRow).values(row), "42501"),
        (sa.update(TransactionRow).values(amount=0), "42501"),
        (sa.update(TransactionRow).values(import_id=mine), "42501"),
        (sa.delete(TransactionRow), "42501"),
        (
            sa.insert(TransactionRow).values(
                row | {"import_id": mine, "provider_category": "other"}
            ),
            "42501",
        ),
        # A batch belongs to one owner and one account.
        (sa.insert(TransactionRow).values(row | {"import_id": theirs}), "23503"),
        (
            sa.insert(TransactionRow).values(
                row | {"import_id": mine, "account_id": CARD}
            ),
            "23503",
        ),
        (sa.insert(ImportRecord).values(batch), "42501"),
        (sa.insert(ImportPreviewRow).values(waiting), "42501"),
        # The history of imports and the deadline of a file are not editable.
        (sa.insert(ImportPreviewRow).values(late), "42501"),
        (sa.update(ImportPreviewRow).values(expires_at=sa.func.now()), "42501"),
        (sa.update(ImportRecord).values(file_name="y"), "42501"),
        (sa.delete(ImportRecord), "42501"),
    ]
    engine = private_engine()
    for statement, expected in refused:
        with (
            pytest.raises(sa.exc.DBAPIError) as error,
            owner_transaction(engine, owners[1]) as conn,
        ):
            conn.execute(statement)
        assert state(error) == expected, statement
    with owner_transaction(engine, owners[1]) as conn:
        for model in (ImportRecord, ImportPreviewRow):
            assert set(conn.scalars(select(model.owner_id))) == {owners[1]}
        hidden = conn.scalars(
            sa.update(TransactionRow).values(current=False).returning(TransactionRow.id)
        ).all()
        assert len(hidden) == 1 and provider not in hidden
        gone = sa.delete(ImportPreviewRow).returning(ImportPreviewRow.owner_id)
        assert conn.scalars(gone).all() == [owners[1]]
    with admin.connect() as conn:
        left = conn.scalars(select(ImportPreviewRow.owner_id)).all()
        assert left == [owners[2]]


def test_downgrade_keeps_every_import(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
) -> None:
    with admin.begin() as conn:
        record(conn, owners[1], "provider")
    preview = send(1, "POST", PREVIEW, 201, file(CAFE))
    send(1, "POST", confirm_url(preview), 200, {})
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0005")
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(
            sa.delete(TransactionRow).where(TransactionRow.import_id.is_not(None))
        )
        conn.execute(sa.delete(ImportRecord))

    def assert_facts_are_read_only() -> None:
        for change in (
            "UPDATE transactions SET current = false",
            "UPDATE transactions SET removed_at = now()",
            "INSERT INTO transactions (owner_id, id, account_id, source_id, currency, "
            f"amount, posted_on, pending) VALUES ('{owners[1]}', gen_random_uuid(), "
            f"'{CHECKING}', 'forged', 'USD', 999, '2026-03-01', false)",
        ):
            with (
                pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
                owner_transaction(private_engine(), owners[1]) as conn,
            ):
                conn.exec_driver_sql(change)

    # The private login's own rules must not block the way back, and what they
    # guarded must go with them.
    command.downgrade(CONFIG, "0005")
    assert_facts_are_read_only()
    assert not {"imports", "import_previews"} & set(sa.inspect(admin).get_table_names())
    # Private requests stop rather than run without the new tables.
    send(1, "GET", "/v1/transactions", 503)
    command.upgrade(CONFIG, "head")
    assert_facts_are_read_only()
    command.check(CONFIG)
    with admin.connect() as conn:
        # Forced, so that a login that owns the tables is restricted as well.
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"
        for table in ("imports", "import_previews"):
            assert conn.scalar(sa.text(forced), {"t": table}) is True
        assert conn.scalars(select(TransactionRow.source_id)).all() == ["provider"]


def test_the_demo_works_without_this_migration(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hosted demo's database is migrated by hand, after its API is deployed."""
    command.upgrade(CONFIG, "0005")
    seed(admin)
    seed_history(admin)
    seed_portfolio(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    schema = app.openapi()["paths"]
    paths = [path for path in schema if path.startswith("/v1/demo/")]
    assert "/v1/demo/transactions" in paths and "/v1/demo/overview" in paths
    # Only these need to know what to look for.
    needed = {
        "/v1/demo/cash-flow/vendors": {"period": "2025-12", "category": "transport"},
        "/v1/demo/cash-flow/merchants": {"period": "2025-12"},
    }
    with TestClient(app) as client:
        for path in paths:
            response = client.get(
                # The month is a full one of the sample, which the estimate uses.
                path.format(account_id=UUID(int=105), month="2025-11"),
                params=needed.get(path),
            )
            assert response.status_code == 200, (path, response.text)
            assert response.json()
    command.upgrade(CONFIG, "head")
    with admin.connect() as conn:
        assert conn.scalar(
            select(sa.func.count())
            .select_from(TransactionRow)
            .where(TransactionRow.owner_id == DEMO, TransactionRow.import_id.is_(None))
        )
