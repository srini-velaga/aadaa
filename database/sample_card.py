"""The made-up card of the demo's credit card account. See ADR 0047.

It is part of the code and stored nowhere. So the demo's database needs no card tables,
and nobody can pick it for a real account. Neither the card nor the bank exists.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from financial_core.card_rewards import (
    CardRate,
    DatedRate,
    RewardCategory,
    RewardUnit,
)
from financial_core.estimated_rewards import AddedRate, HeldCard

from database.history import CARD, YEAR
from database.picked_cards import Product

PRODUCT = Product(
    id="sample-quarterly-cash",
    name="Quarterly Cash",
    issuer="Sample Bank",
    annual_fee=Decimal(95),
    unit=RewardUnit.PERCENT,
    listed=True,
)


ROTATING = CardRate(
    label="Rotating quarterly categories",
    rate=Decimal(5),
    limit_amount=Decimal(1500),
    limit_currency="USD",
    limit_period="quarter",
)
# The highest first, as database.card_list returns them.
RATES = (
    ROTATING,
    CardRate(label="Groceries", rate=Decimal(3)),
    # Nothing tells these purchases apart, so this one never has an amount.
    CardRate(label="Wholesale clubs", rate=Decimal(2)),
    CardRate(label=None, rate=Decimal(1)),
)
HELD = HeldCard(
    CARD,
    tuple(DatedRate(rate, None, None) for rate in RATES),
    # The categories of the sample's last quarter. Those of the next one are open.
    (
        AddedRate(
            UUID(int=1),
            ROTATING.rate,
            frozenset({RewardCategory.DINING}),
            date(YEAR, 10, 1),
            date(YEAR, 12, 31),
        ),
    ),
)
