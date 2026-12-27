"""Payments to a card whose purchases are not in the ledger. See ADR 0042."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.cash_flow import (
    CashFlow,
    TransferDecision,
    TransferPair,
    cash_flow,
)
from financial_core.category_rules import card_keyword
from financial_core.exclusions import ExclusionKind, explain
from financial_core.ledger import Category, Transaction
from financial_core.unlinked_cards import UnlinkedCard, with_answers

OWNER = UUID(int=1)
CHECKING = Account(OWNER, UUID(int=101), AccountType.CHECKING, "USD", None)
SAVINGS = Account(OWNER, UUID(int=102), AccountType.SAVINGS, "USD", None)
CARD = Account(OWNER, UUID(int=103), AccountType.CREDIT_CARD, "USD", None)
OTHER_CARD = Account(OWNER, UUID(int=104), AccountType.CREDIT_CARD, "USD", None)
ACCOUNTS = (CHECKING, SAVINGS, CARD, OTHER_CARD)
DAY = date(2026, 3, 10)

PAYMENT = Category.CARD_PAYMENT
UNLINKED = Category.UNLINKED_CARDS


def row(
    i: int,
    account: Account,
    amount: str,
    category: Category | None = PAYMENT,
    *,
    day: int = 0,
    card: str | None = None,
    counts: bool = False,
    override: Category | None = None,
    pending: bool = False,
    left_out: bool = False,
    currency: str = "USD",
) -> Transaction:
    return Transaction(
        owner_id=OWNER,
        id=UUID(int=i),
        account_id=account.id,
        amount=Money(Decimal(amount), currency),
        posted_on=DAY + timedelta(days=day),
        pending=pending,
        merchant=card,
        provider_category=category,
        user_category=override,
        left_out=left_out,
        card=card,
        card_counts=counts,
    )


def flow(
    rows: Sequence[Transaction], decisions: Sequence[TransferDecision] = ()
) -> CashFlow:
    return cash_flow(OWNER, ACCOUNTS, rows, decisions)


def spent(result: CashFlow) -> str:
    return format(result.spending.amount, "f")


def ids(*values: int) -> tuple[UUID, ...]:
    return tuple(UUID(int=i) for i in values)


def test_a_payment_counts_only_after_the_answer_for_its_card() -> None:
    def rows(store: bool) -> list[Transaction]:
        return [
            row(1, CHECKING, "-200", card="store card", counts=store),
            row(2, CHECKING, "-90", card="air card", day=1),
            row(3, CHECKING, "-210", card="store card", counts=store, day=30),
        ]

    before = flow(rows(False))
    assert spent(before) == "0"
    assert before.one_sided == ids(1, 2, 3)
    assert before.unlinked_cards == (
        UnlinkedCard(ids(1, 3), counted=False, linked=False, latest=UUID(int=3)),
        UnlinkedCard(ids(2), counted=False, linked=False, latest=UUID(int=2)),
    )

    after = flow(rows(True))
    assert spent(after) == "410"
    assert after.categories == ((UNLINKED, Money(Decimal(410), "USD")),)
    # Payments to the other card stay as they are.
    assert after.one_sided == ids(2)
    assert [card.counted for card in after.unlinked_cards] == [True, False]
    assert after.transfers == before.transfers
    # Each payment counts on the day it left the account.
    march = cash_flow(OWNER, ACCOUNTS, rows(True), start=DAY, end=date(2026, 4, 1))
    assert spent(march) == "200"
    # The question is about the whole ledger, whatever the period.
    assert march.unlinked_cards == after.unlinked_cards


def test_linking_the_card_later_never_counts_a_purchase_twice() -> None:
    """The bank gives a history from day 0. Before it, only the payments are known."""
    payments = [
        row(1, CHECKING, "-100", card="store card", counts=True, day=-60),
        row(2, CHECKING, "-110", card="store card", counts=True, day=-30),
        row(3, CHECKING, "-120", card="store card", counts=True, day=5),
        row(4, CHECKING, "-130", card="store card", counts=True, day=35),
    ]
    assert spent(flow(payments)) == "460"

    history = [
        row(11, CARD, "-70", Category.DINING, day=0),
        row(12, CARD, "120", day=6),
        row(13, CARD, "-130", Category.SHOPPING, day=10),
    ]
    linked = flow([*payments, *history])
    # The payment on day 35 has not reached the card yet, and waits instead of counting.
    assert linked.one_sided == ids(4)
    assert dict(linked.categories) == {
        UNLINKED: Money(Decimal(210), "USD"),
        Category.SHOPPING: Money(Decimal(130), "USD"),
        Category.DINING: Money(Decimal(70), "USD"),
    }
    assert linked.unlinked_cards == (
        UnlinkedCard(ids(1, 2), counted=True, linked=True, latest=UUID(int=2)),
    )
    arrived = flow([*payments, *history, row(14, CARD, "130", day=36)])
    assert arrived.spending == linked.spending
    assert arrived.one_sided == ()


def test_a_linked_card_raises_no_question() -> None:
    rows = [
        row(1, CHECKING, "-100", card="store card", day=-60),
        row(2, CHECKING, "-120", card="store card", day=5),
        row(3, CHECKING, "-130", card="store card", day=35),
        row(11, CARD, "-70", Category.DINING),
        row(12, CARD, "120", day=6),
    ]
    assert flow(rows).unlinked_cards == ()


def test_a_transfer_that_the_owner_accepted_shows_that_a_card_is_linked() -> None:
    rows = [
        row(1, CHECKING, "-100", card="store card", counts=True),
        row(2, CHECKING, "-90", card="store card", counts=True, day=30),
        # An uploaded file has no categories.
        row(11, CARD, "-70", None, day=-1),
        row(12, CARD, "100", None, day=1),
    ]
    waiting = flow(rows)
    # The first may have reached the card, so it waits and doesn't count.
    assert waiting.one_sided == ids(1)
    assert spent(waiting) == "160"
    pair = TransferPair(UUID(int=1), UUID(int=12))
    accepted = flow(rows, [TransferDecision(pair, True)])
    assert spent(accepted) == "70"
    assert accepted.one_sided == ids(2)
    # A move into savings says nothing about a card.
    rows[3] = row(12, SAVINGS, "100", None, day=1)
    assert spent(flow(rows, [TransferDecision(pair, True)])) == "160"


def test_two_cards_are_told_apart() -> None:
    rows = [
        row(1, CHECKING, "-100", card="air card", counts=True),
        row(2, CHECKING, "-120", card="store card", counts=True),
        row(11, CARD, "120", day=1),
    ]
    assert spent(flow(rows)) == "100"


def test_a_returned_payment_takes_its_spending_back() -> None:
    rows = [
        row(1, CHECKING, "-100", card="store card", counts=True),
        row(2, CHECKING, "100", card="store card", counts=True, day=2),
        row(3, CHECKING, "-100", card="store card", counts=True, day=9),
    ]
    result = flow(rows)
    assert spent(result) == "100"
    assert result.unlinked_cards[0].payments == ids(1, 2, 3)
    # Money that only came back is no payment to ask about.
    assert flow([row(2, CHECKING, "100", card="store card")]).unlinked_cards == ()


@pytest.mark.parametrize(
    "other",
    [
        row(1, CHECKING, "-50", card="store card", counts=True, pending=True),
        row(1, CHECKING, "-50", card="store card", counts=True, left_out=True),
        row(1, CHECKING, "-50", card="store card", counts=True, currency="EUR"),
        # The owner's own category for one of them wins.
        row(1, CHECKING, "-50", card="store card", counts=True, override=PAYMENT),
        # What reaches a card is a payment from an account that isn't linked.
        row(1, CARD, "50", card="store card", counts=True),
        row(1, CARD, "-50", card="store card", counts=True),
        # Nothing says which card it is.
        row(1, CHECKING, "-50"),
    ],
)
def test_what_never_counts_as_a_payment_to_an_unlinked_card(other: Transaction) -> None:
    result = flow([other])
    assert spent(result) == "0"
    assert result.unlinked_cards == ()


def test_the_list_and_the_reasons_agree_with_the_totals() -> None:
    rows = [
        row(1, CHECKING, "-100", card="store card", counts=True),
        row(2, CHECKING, "-90", card="air card"),
        row(3, CHECKING, "-120", card="store card", counts=True, day=5),
        row(11, CARD, "120", day=5),
    ]
    result = flow(rows)
    shown = with_answers(rows, result.unlinked_cards)
    assert [each.shown_category for each in shown] == [
        UNLINKED,
        PAYMENT,
        PAYMENT,
        PAYMENT,
    ]
    reasons = explain(result, ACCOUNTS, rows)
    assert reasons.keys() == set(ids(2, 3, 11))
    assert reasons[UUID(int=2)].kind == ExclusionKind.CARD_PAYMENT


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("SYNTH CARD AUTOPAY PPD ID 4760039224", "SYNTH CARD AUTOPAY PPD ID"),
        # The last digits tell two cards of one bank apart.
        (
            "Payment to Synth card ending in 1234 12/05",
            "Payment to Synth card ending in 1234",
        ),
        (
            "Payment 12/05 to Synth card ending in 5678",
            "Payment to Synth card ending in 5678",
        ),
        ("Payment to CRD 4321 Confirmation# 8812ab", "Payment to CRD 4321"),
        ("Payment to CRD 8765 Confirmation# abcdef", "Payment to CRD 8765"),
        ("SYNTH CARD x1234", "SYNTH CARD x1234"),
        ("Payment to Card #1234", "Payment to Card #1234"),
        ("Payment to Card# 1234", "Payment to Card# 1234"),
        ("PMT VISA XXXX-XXXX-XXXX-1234", "PMT VISA XXXX-XXXX-XXXX-1234"),
        ("PMT VISA XXXX XXXX XXXX 1234", "PMT VISA XXXX XXXX XXXX 1234"),
        ("PMT VISA 4147XXXXXXXX1234 0105", "PMT VISA 4147XXXXXXXX1234"),
        ("PMT VISA *1234", "PMT VISA *1234"),
        ("Synth card ending in 51234", "Synth card ending in 51234"),
        ("Synth card ending in #1234.", "Synth card ending in #1234."),
        ("SYNTH E-PAYMENT 5678 WEB ID: 2510020270", "SYNTH E-PAYMENT 5678 WEB ID:"),
        # A day, a year or a reference is not the number of a card.
        ("SYNTH CARD 2024-01-15 PAYMENT 0115 2024", "SYNTH CARD PAYMENT"),
        ("SYNTH EPAYMENT ACH PMT M1234", "SYNTH EPAYMENT ACH PMT"),
        ("SYNTH CARD Transaction#: abcdefg", "SYNTH CARD"),
        # What follows a reference can be the card.
        ("BILL PMT 123456 SYNTH AIR CARD", "BILL PMT SYNTH AIR CARD"),
        ("BILL PMT 987654 SYNTH STORE CARD", "BILL PMT SYNTH STORE CARD"),
        ("4760039224", "4760039224"),
        ("ONLINE PAYMENT TO CRD XXXX1234 REF 99", "ONLINE PAYMENT TO CRD XXXX1234 REF"),
        (
            "Transfer from CHK ...9876 to CRD ...1234",
            "Transfer from CHK ...9876 to CRD ...1234",
        ),
        ("  Synth   Bank ", "Synth Bank"),
    ],
)
def test_telling_cards_apart_by_the_description(
    description: str, expected: str
) -> None:
    assert card_keyword(description) == expected
    # The database compares small letters.
    lower = " ".join(description.lower().split())
    assert card_keyword(lower) == expected.lower()


@pytest.mark.parametrize(
    "written",
    [
        "Synth card ending in {}",
        "Synth card ending in: {}",
        "Synth card ending in {}*",
        "Synth card ending {} 01/05",
        "Synth card ending in ...{}",
        "Synth card ending in …{}",
        "Synth card ending in ****{}",
        "Synth card ending in XXXX{}",
        "Payment to CRD {} Confirmation# 88123",
        "Payment to CRD {}*",
        "Payment to CRD:{}",
        "Payment to CRD{}",
        "SYNTH DES:E-PAYMENT ID:{} INDN:SYNTH OWNER",
        "Payment to Card #{}",
        "Payment to Card# {}",
        "Payment to Card # {}",
        "Payment to Card # XXXX{}",
        "Payment to Card no. {}",
        "Payment to Card (x{})",
        "Payment to account# XXXX{}",
        "Payment to account x{}",
        "Payment to Visa x{}",
        "Payment to Visa -{}",
        "Payment to Visa-{}",
        "Payment to Visa *{}",
        "Payment to Visa ····{}",
        "Payment to Visa XXXX XXXX XXXX {}",
        "Payment to Visa XXXX-XXXX-XXXX-{}",
        "Payment to Visa 4147XXXXXXXX{}",
    ],
)
def test_different_digits_are_different_cards(written: str) -> None:
    # Some digits also look like a day or a year.
    names = {card_keyword(written.format(d)) for d in ("4321", "8765", "0105", "2024")}
    assert len(names) == 4
    assert {name.lower() for name in names} == {
        card_keyword(written.format(d).lower())
        for d in ("4321", "8765", "0105", "2024")
    }


@pytest.mark.parametrize(
    "written",
    [
        "SYNTH BANK AUTOPAY PPD ID: {}",
        "Payment to Synth card ending in 1234 {}",
        "SYNTH CARD ONLINE PAYMENT {} WEB ID: SYNTHCTP",
        "SYNTH EPAYMENT ACH PMT {} WEB ID: 2005032111",
        "Online Banking payment to CRD 4321 Confirmation# {}",
    ],
)
def test_references_and_days_never_name_another_card(written: str) -> None:
    found = {
        card_keyword(written.format(reference))
        for reference in (
            "4760039224",
            "XXXXX67890",
            "XXXXX12345",
            "01/05",
            "12/28/2026",
            "01-05-2026",
            "0105",
            "M9876",
            "260105",
        )
        if "XXXXX" not in reference or "#" in written
    }
    assert len(found) == 1


def test_a_masked_payment_id_is_a_reference() -> None:
    # Five digits of it are left, and they differ each time.
    written = "SYNTH CARD ONLINE DES:PAYMENT ID:{} INDN:SYNTH OWNER WEB"
    ids = ("XXXXX67890", "XXXXX12345", "4760039224")
    assert len({card_keyword(written.format(each)) for each in ids}) == 1


def test_a_very_long_name_keeps_the_digits_of_the_card() -> None:
    long = card_keyword(f"{'a' * 300} ending in 1234 {'b' * 300}")
    assert len(long) == 100 and long.endswith("1234")
    # Any length is read in one go.
    for odd in ("." * 50_000, "x" * 50_000 + "1", "* " * 20_000):
        assert len(card_keyword(odd)) <= 100
    assert card_keyword("\u00a0") == ""
