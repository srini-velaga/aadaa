"""Recognize an account after its provider gave it a new ID. See ADR 0021."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from financial_core.accounts import AccountType


@dataclass(frozen=True)
class Description:
    """What a provider says about an account. A name or mask can be unknown."""

    name: str | None
    mask: str | None  # The last digits of its number.
    kind: AccountType
    currency: str


@dataclass(frozen=True)
class Matches:
    # Each new ID that certainly continues an account, with that account's old ID.
    same: dict[str, str]
    # Each new ID that may continue one of these. Only the owner knows.
    unclear: dict[str, tuple[str, ...]]


def match_accounts(
    gone: Mapping[str, Description],
    reported: Mapping[str, Description],
    new: Collection[str],
) -> Matches:
    """Compare the new IDs, all of them reported, with those that are not any more.

    A new ID that is in neither result belongs to another account.
    """
    same: dict[str, str] = {}
    for new_id in new:
        this = reported[new_id]
        if this.name is None or this.mask is None:
            continue
        old = [old_id for old_id, other in gone.items() if other == this]
        alike = [other for other in reported.values() if other == this]
        if len(old) == len(alike) == 1:
            same[new_id] = old[0]
    left = {old_id: gone[old_id] for old_id in gone if old_id not in same.values()}
    unclear = {
        new_id: tuple(i for i, old in left.items() if _may_be(old, reported[new_id]))
        for new_id in new
        if new_id not in same
    }
    return Matches(same, {new_id: old for new_id, old in unclear.items() if old})


def _may_be(old: Description, new: Description) -> bool:
    """A bank can change the name and the number at once, as with a replaced card."""
    if old.currency != new.currency or old.kind.is_debt != new.kind.is_debt:
        return False
    if old.kind == new.kind:
        return True
    return not _differ(old.name, new.name) and not _differ(old.mask, new.mask)


def _differ(one: str | None, other: str | None) -> bool:
    return one is not None and other is not None and one != other
