"""Recognize an account that a provider lists as new. See ADRs 0021 and 0034."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace

from financial_core.accounts import AccountType

# What a provider's adapter calls an account that has no name.
UNNAMED = "Unnamed account"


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


def may_be_typed_in(
    typed: Description, new: Description, *, asked: bool = False
) -> bool:
    """Whether a provider's account can be one that its owner typed in.

    Nobody types in the last digits, and the name is the owner's own. Once the owner is
    asked, another name or type does not take the question back.
    """
    if asked:
        return _on_one_side(typed, new)
    return _may_be(
        replace(typed, name=_simple(typed.name)), replace(new, name=_simple(new.name))
    )


def _simple(name: str | None) -> str | None:
    return None if name is None else " ".join(name.casefold().split())


def _may_be(old: Description, new: Description) -> bool:
    """A bank can change the name and the number at once, as with a replaced card."""
    return _on_one_side(old, new) and (
        old.kind == new.kind
        or any(
            one is not None and one == other
            for one, other in ((old.name, new.name), (old.mask, new.mask))
        )
    )


def _on_one_side(old: Description, new: Description) -> bool:
    return old.currency == new.currency and old.kind.is_debt == new.kind.is_debt
