"""Reading a CSV file. Every value is made up."""

import time
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from financial_core.accounts import Money
from financial_core.imports import ImportRow
from providers.csv_import import (
    MAX_BYTES,
    MAX_ROWS,
    DateFormat,
    InvalidFile,
    Mapping,
    ParsedFile,
    PositiveAmounts,
    parse_csv,
)

LATEST = date(2026, 6, 30)
MAPPING = Mapping(
    date_column="Date",
    date_format=DateFormat.US,
    amount_column="Amount",
    positive_amounts=PositiveAmounts.MONEY_IN,
    merchant_column="Description",
)


def parse(
    *lines: str, mapping: Mapping = MAPPING, currency: str = "USD", end: str = "\n"
) -> ParsedFile:
    text = end.join(("Date,Description,Amount", *lines))
    return parse_csv(text.encode(), mapping, currency, LATEST)


def test_rows_keep_their_line_date_sign_and_exact_amount() -> None:
    parsed = parse(
        "03/01/2026,Synthetic cafe,-4.50",
        "",
        '3/2/2026,"Synthetic\n  market, west","$1,234.10"',
        ",,",
        "03/03/2026,,(7.00)",
    )
    assert parsed.rejected == ()
    assert parsed.rows == tuple(
        ImportRow(
            line=first,
            last_line=last,
            posted_on=day,
            amount=Money(Decimal(amount), "USD"),
            merchant=merchant,
        )
        for first, last, day, amount, merchant in (
            (2, 2, date(2026, 3, 1), "-4.50", "Synthetic cafe"),
            (4, 5, date(2026, 3, 2), "1234.10", "Synthetic market, west"),
            (7, 7, date(2026, 3, 3), "-7.00", None),
        )
    )


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("start", ["", "\ufeff", "\n"])
def test_line_endings_and_byte_order_marks(start: str, end: str) -> None:
    text = start + end.join(("Date , Description,Amount", "03/01/2026,Café,1"))
    [row] = parse_csv(text.encode(), MAPPING, "USD", LATEST).rows
    assert row.merchant == "Café" and row.line == 2 + (start == "\n")


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("12", "12"),
        ("+12.5", "12.5"),
        (" -$12.50 ", "-12.50"),
        ("$-12.50", "-12.50"),
        ("($1,012.50)", "-1012.50"),
        ("\u221212.50", "-12.50"),
        (".50", "0.50"),
        ("1,234,567.89", "1234567.89"),
        ("999999999999.99", "999999999999.99"),
    ],
)
def test_amounts(text: str, amount: str) -> None:
    expected = Decimal(amount)
    [row] = parse(f'03/01/2026,Shop,"{text}"').rows
    assert row.amount.amount == expected
    # Many card files list purchases as positive numbers.
    flipped = replace(MAPPING, positive_amounts=PositiveAmounts.MONEY_OUT)
    [row] = parse(f'03/01/2026,Shop,"{text}"', mapping=flipped).rows
    assert row.amount.amount == -expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "abc",
        "0.00",
        "-",
        "$",
        "--5",
        "-(5)",
        "(-5)",
        "(5",
        "5-",
        "1e3",
        "NaN",
        "Infinity",
        "٣",
        "1.234",
        "1.234,56",
        "12,50",
        "1,23",
        "1 234",
        "€5",
        "5.",
        "1234567890123",
    ],
)
def test_unclear_amounts_are_rejected(text: str) -> None:
    parsed = parse(f'03/01/2026,Shop,"{text}"')
    assert not parsed.rows
    [bad] = parsed.rejected
    assert bad.line == bad.last_line == 2 and len(bad.reasons) == 1
    assert "amount" in bad.reasons[0].casefold()


def test_decimals_and_symbols_follow_the_currency() -> None:
    assert parse("03/01/2026,Shop,1500", currency="JPY").rows
    assert parse("03/01/2026,Shop,1500.0", currency="JPY").rejected
    assert parse("03/01/2026,Shop,1.234", currency="KWD").rows
    assert parse("03/01/2026,Shop,$5", currency="CAD").rows
    assert parse("03/01/2026,Shop,$5", currency="EUR").rejected


@pytest.mark.parametrize(
    ("date_format", "good", "bad"),
    [
        (
            DateFormat.ISO,
            ["2026-03-01"],
            ["2026-3-1", "03/01/2026", "2026-02-30", "20260301", "2026-03-01T00:00"],
        ),
        (
            DateFormat.US,
            ["03/01/2026", "3/1/2026"],
            ["13/01/2026", "02/30/2026", "03/01/26", "2026-03-01", "03-01-2026", ""],
        ),
        (DateFormat.US_SHORT, ["03/01/26", "3/1/26"], ["03/01/2026", "13/01/26"]),
    ],
)
def test_dates(date_format: DateFormat, good: list[str], bad: list[str]) -> None:
    mapping = replace(MAPPING, date_format=date_format)
    parsed = parse(*(f"{day},Shop,1" for day in good + bad), mapping=mapping)
    assert [row.posted_on for row in parsed.rows] == [date(2026, 3, 1)] * len(good)
    assert [row.line for row in parsed.rejected] == [
        2 + len(good) + i for i in range(len(bad))
    ]


def test_dates_must_be_plausible() -> None:
    parsed = parse(
        "06/30/2026,Shop,1", "07/01/2026,Shop,1", "01/01/1900,Shop,1", "1/1/0026,Shop,1"
    )
    assert [row.line for row in parsed.rows] == [2, 4]
    assert [row.line for row in parsed.rejected] == [3, 5]


def test_malformed_rows_give_lines_and_every_reason_without_the_values() -> None:
    parsed = parse(
        "03/01/2026,Good,1",
        "secret,Shop,secret",
        "03/01/2026,Shop",
        "03/01/2026,Shop,1,secret",
        "03/01/2026,Good,1",
        '03/01/2026,"Shop"secret,1',
        f"03/01/2026,{'x' * 201},1",
        '03/01/2026,"Shop,1',
        '03/02/2026,"Shop",2',
        "03/01/2026,Good,2",
    )
    assert [row.line for row in parsed.rows] == [2, 6, 11]
    assert [(r.line, r.last_line, len(r.reasons)) for r in parsed.rejected] == [
        (3, 3, 2),
        (4, 4, 1),
        (5, 5, 1),
        (7, 7, 1),
        (8, 8, 1),
        # A stray quote joins two lines, so the owner must see that both are out.
        (9, 10, 1),
    ]
    assert "secret" not in repr(parsed.rejected)


def parse_wide(*lines: str) -> ParsedFile:
    text = "\n".join(("Date,Description,Amount,Memo", *lines))
    return parse_csv(text.encode(), MAPPING, "USD", LATEST)


def test_a_spare_comma_must_end_every_row() -> None:
    assert len(parse("03/01/2026,Shop,1,", "03/02/2026,Shop,2,").rows) == 2
    mixed = parse("03/01/2026,Shop,1", "03/02/2026,Shop,2,")
    assert [r.line for r in mixed.rows] == [2]
    assert [r.line for r in mixed.rejected] == [3]
    # A closing line with fewer values does not count against the others.
    footer = parse("03/01/2026,Shop,1,", "03/02/2026,Shop,2,", "Total")
    assert len(footer.rows) == 2 and [r.line for r in footer.rejected] == [4]


@pytest.mark.parametrize(
    "row",
    [
        # The blank memo moves to a fifth cell, which looks like a spare comma.
        "03/01/2026,Rent,-2,500.00,",
        "03/01/2026,Rent,-2,500,",
        "03/01/2026,Rent,($2,500.00),",
        "03/01/2026,Rent,1,234,567.89,",
        # Without the memo the row even has the right number of cells.
        "03/01/2026,Rent,-2,500.00",
        "03/01/2026,Rent,-2,500",
        "03/01/2026,Rent,\u22122,500.00,",
        "03/01/2026,Rent,2,500.00-",
        "03/01/2026,Rent,2,500.00\u2212",
        "03/01/2026,Rent,2,500.00 CR",
        "03/01/2026,Rent,2,500.00\u00a0Cr.",
        "03/01/2026,Rent,2,500.00 - CR",
        "03/01/2026,Rent,2,500 $",
        "03/01/2026,Rent,2,500+",
    ],
)
def test_an_amount_split_by_its_own_comma_is_rejected(row: str) -> None:
    parsed = parse_wide(row)
    assert not parsed.rows and [r.line for r in parsed.rejected] == [2]


def test_a_number_beside_the_amount_is_not_a_split_amount() -> None:
    rows = (
        "03/01/2026,Shop,-2.00,500.00",
        "03/01/2026,Shop,-2,1500.00",
        "03/01/2026,Shop,-2,-500.00",
        "03/01/2026,Shop,-2,50",
        "03/01/2026,Shop,-2.0,500",
        "03/01/2026,Shop,-2,500 Synthetic Street",
        '03/01/2026,Shop,"-2,500.00",500.00',
    )
    assert len(parse_wide(*rows).rows) == len(rows)


def test_a_row_that_took_in_later_lines_shows_its_last_line() -> None:
    parsed = parse_wide(
        '03/01/2026,A,-1,"note', "03/02/2026,B,-2000,x", '03/03/2026,C,-3,12"'
    )
    assert [(row.line, row.last_line) for row in parsed.rows] == [(2, 4)]


def rejects(content: bytes, mapping: Mapping = MAPPING) -> tuple[str, str]:
    with pytest.raises(InvalidFile) as error:
        parse_csv(content, mapping, "USD", LATEST)
    assert "secret" not in str(error.value)
    return error.value.field, str(error.value)


def test_unusable_files() -> None:
    head, row = "Date,Description,Amount\n", "03/01/2026,secret,1\n"
    assert rejects(b"")[0] == "content"
    assert rejects(b"\n , ,\n")[0] == "content"
    assert rejects(head.encode())[0] == "content"
    for encoding in ("utf-16", "latin-1"):
        assert "UTF-8" in rejects((head + "03/01/2026,é,1").encode(encoding))[1]
    assert rejects((head + "03/01/2026,a\0b,1").encode())[0] == "content"
    # Whatever follows an open quote is unreadable, so skipping it could lose rows.
    unclosed = head + row + '03/01/2026,"secret,1\n' + row
    assert "line 3" in rejects(unclosed.encode())[1]
    # Even when it takes in more text than Python's csv module reads by default.
    assert "line 2" in rejects((head + '03/01/2026,"' + row * 9_000).encode())[1]
    # A stray quote in the column names takes in the rows below it.
    joined = 'Date,Description,Amount,"Memo\n' + row + '03/02/2026,Shop,2,x"\n' + row
    assert rejects(joined.encode())[0] == "content"
    assert rejects(b'"Date"x,Description,Amount\n')[0] == "content"
    parse_csv((head + row * MAX_ROWS).encode(), MAPPING, "USD", LATEST)
    assert rejects((head + row * (MAX_ROWS + 1)).encode())[0] == "content"


def test_every_mapped_column_exists_once() -> None:
    row = "03/01/2026,secret,1\n"
    assert rejects(("Day,Description,Amount\n" + row).encode())[0] == "date_column"
    assert rejects(("Date,Description,Total\n" + row).encode())[0] == "amount_column"
    assert rejects(("Date,Payee,Amount\n" + row).encode())[0] == "merchant_column"
    twice = ("Date,Amount,Amount\n" + row).encode()
    assert rejects(twice)[0] == "amount_column"
    same = replace(MAPPING, merchant_column="Date")
    assert rejects(("Date,Description,Amount\n" + row).encode(), same)[0] == (
        "merchant_column"
    )
    # An unmapped column can have any name, even a repeated one.
    extra = "Date,Description,Amount,Note,Note\n03/01/2026,Shop,1,a,b\n"
    assert parse_csv(extra.encode(), MAPPING, "USD", LATEST).rows


TWO = replace(
    MAPPING,
    amount_column=None,
    positive_amounts=None,
    money_out_column="Debit",
    money_in_column="Credit",
)


def parse_two(*lines: str, currency: str = "USD") -> ParsedFile:
    text = "\n".join(("Date,Description,Debit,Credit,Balance", *lines))
    return parse_csv(text.encode(), TWO, currency, LATEST)


def test_a_column_each_for_money_out_and_money_in() -> None:
    parsed = parse_two(
        "03/01/2026,Shop,75.00,,925.00",
        '03/02/2026,Employer,,"$2,500.10",',
        # An explicit zero in the other column is no amount.
        "03/03/2026,Shop,4.50,0.00,1",
        "03/04/2026,Refund,$0,+500,1",
        "03/05/2026,Shop,2,-0,1",
    )
    assert parsed.rejected == ()
    assert [str(row.amount.amount) for row in parsed.rows] == [
        "-75.00",
        "2500.10",
        "-4.50",
        "500",
        "-2",
    ]
    assert parse_two("03/01/2026,Shop,1500,,", currency="JPY").rows


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ("5,6", "both"),
        (",", "neither"),
        ("0.00,0", "neither"),
        ("-5,", "minus sign"),
        (",(5)", "minus sign"),
        ("-5,6", "minus sign"),
        ("abc,", "plain number"),
        ("5,abc", "plain number"),
        ("1.234,", "more decimals"),
        # Each of these may be one amount that its own comma cut in two.
        ("2,500.00", "cut off"),
        (",2,500.00", "cut off"),
    ],
)
def test_two_columns_need_one_plain_amount(values: str, reason: str) -> None:
    fill = "," * (3 - 1 - values.count(","))
    parsed = parse_two(f"07/01/2026,Shop,{values}{fill}")
    assert not parsed.rows
    [bad] = parsed.rejected
    assert bad.line == 2
    if reason != "cut off":
        # The date is in the future, and every reason is given.
        assert "future" in bad.reasons[0]
    assert reason in bad.reasons[-1]


def test_amounts_are_in_one_column_or_in_two() -> None:
    content = b"Date,Description,Debit,Credit,Amount\n03/01/2026,secret,1,,1\n"
    one = replace(MAPPING, positive_amounts=None)
    for mapping, field in (
        (replace(MAPPING, amount_column=None), "amount_column"),
        (one, "positive_amounts"),
        (replace(TWO, money_in_column=None), "money_in_column"),
        (replace(TWO, money_out_column=None), "money_out_column"),
        (replace(TWO, amount_column="Amount"), "amount_column"),
        (
            replace(TWO, positive_amounts=PositiveAmounts.MONEY_IN),
            "positive_amounts",
        ),
        (replace(TWO, money_in_column="Paid in"), "money_in_column"),
        (replace(TWO, money_in_column="Debit"), "money_in_column"),
        (replace(TWO, merchant_column="Debit"), "merchant_column"),
    ):
        assert rejects(content, mapping)[0] == field


@pytest.mark.parametrize("filler", ["\t", " ", "\n", "\r\n", '""', "; ", "' ", "'\t"])
def test_a_long_merchant_is_rejected_in_little_time(filler: str) -> None:
    # As much of it as one file can hold.
    text = "x" + filler * ((MAX_BYTES - 200) // len(filler.encode())) + "x"
    started = time.process_time()
    parsed = parse(f'03/01/2026,"{text}",-4.50', "03/02/2026,Synthetic cafe,-4.50")
    assert time.process_time() - started < 5
    assert [row.merchant for row in parsed.rows][-1] == "Synthetic cafe"
