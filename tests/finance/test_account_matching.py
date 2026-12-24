"""Which reported accounts continue one that disappeared. See ADR 0021."""

from dataclasses import replace

import pytest
from financial_core.account_matching import Description, Matches, match_accounts
from financial_core.accounts import AccountType

CHECKING = Description("Everyday Checking", "0001", AccountType.CHECKING, "USD")
CARD = Description("Rewards Card", "0003", AccountType.CREDIT_CARD, "USD")


def test_the_same_account_under_a_new_id_is_recognized() -> None:
    found = match_accounts(
        {"old": CHECKING, "old card": CARD},
        {"new card": CARD, "new": CHECKING},
        {"new", "new card"},
    )
    assert found == Matches({"new": "old", "new card": "old card"}, {})


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Main Checking"},
        {"mask": "0009"},
        {"kind": AccountType.SAVINGS},
        {"mask": None},
        {"name": None},
        {"mask": None, "name": "Main Checking"},
        # A replaced card or a changed product can get both.
        {"name": "Main Checking", "mask": "0009"},
    ],
)
@pytest.mark.parametrize("swapped", [False, True])
def test_a_difference_or_a_missing_fact_is_unclear(
    change: dict[str, object], swapped: bool
) -> None:
    old, new = CHECKING, replace(CHECKING, **change)  # type: ignore[arg-type]
    if swapped:
        old, new = new, old
    found = match_accounts({"old": old}, {"new": new}, {"new"})
    assert found == Matches({}, {"new": ("old",)})


def test_two_unknown_masks_prove_nothing() -> None:
    unknown = replace(CHECKING, mask=None)
    found = match_accounts({"old": unknown}, {"new": unknown}, {"new"})
    assert found == Matches({}, {"new": ("old",)})


@pytest.mark.parametrize(
    "change",
    [
        # Some banks give all accounts of a member the same last digits.
        {"name": "Holiday Savings", "kind": AccountType.SAVINGS},
        {"mask": "0009", "kind": AccountType.SAVINGS},
        {"currency": "EUR"},
        {"kind": AccountType.CREDIT_CARD},
    ],
)
def test_different_accounts_are_not_compared_further(change: dict[str, object]) -> None:
    new = replace(CHECKING, **change)  # type: ignore[arg-type]
    assert match_accounts({"old": CHECKING}, {"new": new}, {"new"}) == Matches({}, {})


def test_accounts_that_look_alike_are_never_matched() -> None:
    twins = {"new 1": CHECKING, "new 2": CHECKING}
    assert match_accounts({"old": CHECKING}, twins, set(twins)) == Matches(
        {}, {"new 1": ("old",), "new 2": ("old",)}
    )
    old = {"old 1": CHECKING, "old 2": CHECKING}
    assert match_accounts(old, {"new": CHECKING}, {"new"}) == Matches(
        {}, {"new": ("old 1", "old 2")}
    )
    # One of the two kept its ID.
    found = match_accounts(
        {"old": CHECKING}, {"kept": CHECKING, "new": CHECKING}, {"new"}
    )
    assert found == Matches({}, {"new": ("old",)})


def test_an_account_that_was_found_is_no_candidate_for_another() -> None:
    renamed = replace(CHECKING, name="Main Checking")
    found = match_accounts(
        {"old": CHECKING}, {"other": renamed, "new": CHECKING}, {"other", "new"}
    )
    assert found == Matches({"new": "old"}, {})


def test_an_account_that_is_still_reported_changes_nothing() -> None:
    assert match_accounts({}, {"kept": CHECKING, "new": CHECKING}, {"new"}) == Matches(
        {}, {}
    )
