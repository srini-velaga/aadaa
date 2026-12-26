"""Read one account's transactions from a CSV file. See ADR 0014.

Nothing is guessed. The owner names the columns, the date format and the sign, and
whatever does not fit is rejected with its line number. Messages never repeat the
file's contents.
"""

import csv
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from io import StringIO
from itertools import islice

from financial_core.accounts import Money
from financial_core.imports import ImportRow

MAX_BYTES = 1_000_000
MAX_ROWS = 5_000
MAX_MERCHANT = 200
EARLIEST = date(1900, 1, 1)
MINOR_DIGITS = {"JPY": 0, "KWD": 3}  # Every other supported currency has two.
# Lets an open quote run to the end of the file, where it is reported. With the lower
# default the reader would stop midway and take the rest for ordinary rows.
csv.field_size_limit(MAX_BYTES)
DOLLARS = frozenset({"USD", "CAD", "AUD", "NZD", "HKD", "SGD", "MXN"})


class DateFormat(StrEnum):
    ISO = "YYYY-MM-DD"
    US = "MM/DD/YYYY"
    US_SHORT = "MM/DD/YY"


class PositiveAmounts(StrEnum):
    """What a number without a minus sign means. Card files often use money_out."""

    MONEY_IN = "money_in"
    MONEY_OUT = "money_out"


@dataclass(frozen=True)
class Mapping:
    """Amounts are in one column with a sign, or in two columns without one."""

    date_column: str
    date_format: DateFormat
    merchant_column: str
    amount_column: str | None = None
    positive_amounts: PositiveAmounts | None = None
    money_out_column: str | None = None
    money_in_column: str | None = None


@dataclass(frozen=True)
class RejectedRow:
    line: int
    last_line: int  # Differs from line when a quoted value spans several lines.
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class ParsedFile:
    rows: tuple[ImportRow, ...]
    rejected: tuple[RejectedRow, ...]


class InvalidFile(ValueError):
    """No row can be trusted. The field says which input to correct."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


DATES = {
    DateFormat.ISO: r"(?P<y>[0-9]{4})-(?P<m>[0-9]{2})-(?P<d>[0-9]{2})",
    DateFormat.US: r"(?P<m>[0-9]{1,2})/(?P<d>[0-9]{1,2})/(?P<y>[0-9]{4})",
    DateFormat.US_SHORT: r"(?P<m>[0-9]{1,2})/(?P<d>[0-9]{1,2})/(?P<y>[0-9]{2})",
}
# The sign can come before or after the dollar sign.
AMOUNT = re.compile(
    r"(?P<sign>[-+]?)(?P<dollar>\$?)(?P<late>[-+]?)"
    r"(?P<whole>[0-9]{1,3}(?:,[0-9]{3})+|[0-9]*)(?:\.(?P<minor>[0-9]+))?"
)
# An amount such as 2,500.00 without quotes, which CSV reads as two values. Whatever
# follows the cents still counts, and so does a short suffix such as CR or a sign.
SPLIT_AMOUNT = re.compile(
    r"\(?[-+\u2212]?\$?[-+\u2212]?[0-9]{1,3}(?:,[0-9]{3})+"
    r"(?:\.[0-9]|[^\w,]*(?:[A-Za-z]{2,3}[^\w,]*)?(?:,|$))"
)
# An apostrophe that keeps a spreadsheet from running text as a formula, such as in our
# own downloads. It is not part of the name. See safe_cell in finance_api.export.
# Every run of spaces is read once, so that a long one in a file takes no longer.
ESCAPED = re.compile(
    r"(^|;[\s\"]*+|(?<![\s\"])(?>[\s\"]*?[\t\r\n])[\s\"]*+)"
    r"'(?=\s*[=+\-@\t\r\n＝＋－＠])"
)


def parse_csv(
    content: bytes, mapping: Mapping, currency: str, latest: date
) -> ParsedFile:
    """Sort every row into usable or rejected. Dates after latest are rejected."""
    amount_fields = _amount_fields(mapping)
    if len(content) > MAX_BYTES:
        raise InvalidFile("content", f"The file is larger than {MAX_BYTES} bytes")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise InvalidFile("content", "The file must be CSV text encoded as UTF-8")

    reader = _records(text)
    first, last, header = next(reader, (0, 0, None))
    if header is None:
        raise InvalidFile("content", "The file must start with a row of column names")
    if first != last:
        raise InvalidFile("content", "A quote joins the column names to the next line")
    date_at, *amounts_at, merchant_at = _columns(
        header, mapping, ("date_column", *amount_fields, "merchant_column")
    )

    records = list(islice(reader, MAX_ROWS + 1))
    if not records:
        raise InvalidFile("content", "The file has no rows below its column names")
    if len(records) > MAX_ROWS:
        raise InvalidFile("content", f"The file has more than {MAX_ROWS} rows")
    # Some banks end every row with a spare comma. In some rows only, an extra value
    # more likely means that an unquoted comma moved the others along.
    widths = {len(cells) for _, _, cells in records if cells is not None}
    spare_allowed = len({width for width in widths if width >= len(header)}) == 1

    rows: list[ImportRow] = []
    rejected: list[RejectedRow] = []
    for line, last_line, cells in records:
        reasons: list[str] = []
        if cells is None:
            reasons.append("The quotes in this row are not valid CSV")
        elif len(cells) != len(header) and not (
            spare_allowed and len(cells) > len(header) and not _filled(cells, header)
        ):
            reasons.append("The row has a different number of values than the header")
        elif any(_cut_off(cells, at, len(amounts_at) == 2) for at in amounts_at):
            reasons.append(
                "The amount may be cut off at a comma. Quote it if it was 2,500.00, or "
                "write 2.00 if it was 2"
            )
        else:
            day = _date(cells[date_at], mapping.date_format, latest)
            if mapping.positive_amounts is None:
                out_at, in_at = amounts_at
                amount = _one_of_two(cells[out_at], cells[in_at], currency)
            else:
                [at] = amounts_at
                amount = _amount(cells[at], mapping.positive_amounts, currency)
            merchant = " ".join(ESCAPED.sub(r"\1", cells[merchant_at]).split())
            reasons += [part for part in (day, amount) if isinstance(part, str)]
            if len(merchant) > MAX_MERCHANT:
                reasons.append(f"The merchant is longer than {MAX_MERCHANT} characters")
            if not (reasons or isinstance(day, str) or isinstance(amount, str)):
                rows.append(
                    ImportRow(
                        line=line,
                        last_line=last_line,
                        posted_on=day,
                        amount=amount,
                        merchant=merchant or None,
                    )
                )
        if reasons:
            rejected.append(RejectedRow(line, last_line, tuple(reasons)))
    return ParsedFile(tuple(rows), tuple(rejected))


def _records(text: str) -> Iterator[tuple[int, int, list[str] | None]]:
    """Yield the first line, last line and cells of each row that is not blank.

    Cells are None when the row's quoting is broken.
    """
    ended = False

    def lines() -> Iterator[str]:
        nonlocal ended
        yield from StringIO(text, newline="")
        ended = True

    reader = csv.reader(lines(), strict=True)
    while True:
        line = reader.line_num + 1
        cells: list[str] | None = None
        try:
            cells = next(reader)
        except StopIteration:
            return
        except csv.Error:
            if ended:
                # The open quote took in every later row, so skipping it loses them.
                raise InvalidFile(
                    "content", f"A quote that opens on line {line} is never closed"
                ) from None
        if cells is None or any(cell.strip() for cell in cells):
            yield line, reader.line_num, cells


def _filled(cells: list[str], header: list[str]) -> bool:
    """Whether a value stands beyond the last named column."""
    return any(cell.strip() for cell in cells[len(header) :])


def _amount_fields(mapping: Mapping) -> tuple[str, ...]:
    """Name the fields that say where the amounts are."""
    two = ("money_out_column", "money_in_column")
    if mapping.money_out_column is None and mapping.money_in_column is None:
        for field in ("amount_column", "positive_amounts"):
            if getattr(mapping, field) is None:
                raise InvalidFile(field, "This is needed for amounts in one column")
        return ("amount_column",)
    for field in two:
        if getattr(mapping, field) is None:
            raise InvalidFile(field, "This is needed for amounts in two columns")
    for field in ("amount_column", "positive_amounts"):
        if getattr(mapping, field) is not None:
            raise InvalidFile(field, "Leave this out for amounts in two columns")
    return two


def _cut_off(cells: list[str], at: int, one_of_two: bool) -> bool:
    """Whether a comma without quotes may have split this amount."""
    if one_of_two and not cells[at].strip(" $0."):
        return False  # The other column has the amount.
    rest = ",".join(cell.strip() for cell in cells[at:])
    return "," not in cells[at] and SPLIT_AMOUNT.match(rest) is not None


def _columns(header: list[str], mapping: Mapping, fields: tuple[str, ...]) -> list[int]:
    names = [name.strip() for name in header]
    found: list[int] = []
    for field in fields:
        name = getattr(mapping, field).strip()
        if names.count(name) != 1:
            many = "More than one" if name in names else "No"
            raise InvalidFile(field, f"{many} column in the file has this name")
        if names.index(name) in found:
            raise InvalidFile(field, "Choose a different column for each value")
        found.append(names.index(name))
    return found


def _date(text: str, date_format: DateFormat, latest: date) -> date | str:
    """Return the date, or why it cannot be used."""
    match = re.fullmatch(DATES[date_format], text.strip())
    if match is None:
        return f"The date is not written as {date_format}"
    year, month, day = (int(match[part]) for part in "ymd")
    if date_format is DateFormat.US_SHORT:
        year += 2000
    try:
        found = date(year, month, day)
    except ValueError:
        return "The date does not exist in the calendar"
    if not EARLIEST <= found <= latest:
        return "The date is in the future or too long ago"
    return found


def _amount(text: str, positive: PositiveAmounts, currency: str) -> Money | str:
    """Return the amount with inflows positive, or why it cannot be used."""
    value = _number(text, currency)
    if isinstance(value, str):
        return value
    if not value:
        return "The amount is zero, so it is neither money in nor money out"
    return Money(-value if positive is PositiveAmounts.MONEY_OUT else value, currency)


def _one_of_two(money_out: str, money_in: str, currency: str) -> Money | str:
    """Return the one that is filled. A zero is as good as nothing."""
    values: list[Decimal] = []
    for text in (money_out, money_in):
        value = _number(text, currency) if text.strip() else Decimal(0)
        if isinstance(value, str):
            return value
        values.append(value)
    outflow, inflow = values
    if outflow < 0 or inflow < 0:
        return (
            "The amount has a minus sign, although its column already says which way "
            "it went"
        )
    if outflow and inflow:
        return "The money out and money in columns both have an amount"
    if not outflow and not inflow:
        return "The amount is missing, because neither column has one"
    return Money(inflow or -outflow, currency)


def _number(text: str, currency: str) -> Decimal | str:
    """Return the number as it is signed in the file, or why it cannot be used."""
    text = text.strip().replace("\u2212", "-")
    bracketed = text.startswith("(") and text.endswith(")")
    match = AMOUNT.fullmatch(text[1:-1] if bracketed else text)
    if match is None or not (match["whole"] or match["minor"]):
        return "The amount is not a plain number such as -1,234.56"
    signs = [part for part in (match["sign"], match["late"]) if part]
    if len(signs) + bracketed > 1:
        return "The amount has more than one sign"
    if match["dollar"] and currency not in DOLLARS:
        return f"The amount has a dollar sign but the account uses {currency}"
    whole, minor = match["whole"].replace(",", ""), match["minor"] or ""
    # Three decimals can also be a thousands separator, so never round them.
    if len(minor) > MINOR_DIGITS.get(currency, 2):
        return f"The amount has more decimals than {currency} uses"
    if len(whole) > 12:
        return "The amount is too large"
    value = Decimal(f"{whole or 0}.{minor or 0}" if minor else whole)
    return -value if bracketed or "-" in signs else value
