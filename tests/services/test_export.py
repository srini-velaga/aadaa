"""Exported files hold exact values and nothing that a spreadsheet would run."""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib import import_module
from zipfile import ZipFile

import pytest
from providers.csv_import import DateFormat, Mapping, PositiveAmounts, parse_csv

export = import_module("finance_api.export")


@pytest.mark.parametrize(
    "text",
    [
        '=HYPERLINK("https://example.test","Refund")',
        "+1+1",
        "-2+3",
        "@SUM(A1:A9)",
        "\tPlain",
        "\rPlain",
        "\nPlain",
        "  =1+1",
        "\u00a0=1+1",
        "＝1+1",
    ],
)
def test_formulas_become_text(text: str) -> None:
    assert export.safe_cell(text) == "'" + text


@pytest.mark.parametrize(
    ("value", "cell"),
    [
        (Decimal("-0.10"), "-0.10"),
        (Decimal("1E+3"), "1000"),
        (
            Decimal("0.123456789012345678901234567890"),
            "0.123456789012345678901234567890",
        ),
        (None, ""),
        (False, "False"),
        (date(2026, 3, 1), "2026-03-01"),
        (datetime(2026, 3, 1, tzinfo=UTC), "2026-03-01T00:00:00+00:00"),
        ([2, 5], "[2, 5]"),
        ("Corner Grocery = more", "Corner Grocery = more"),
        ("", ""),
    ],
)
def test_other_values_stay_exact(value: object, cell: str) -> None:
    assert export.safe_cell(value) == cell


@pytest.mark.parametrize("separator", list(",;\t"))
def test_a_value_cannot_become_a_formula_in_another_cell(separator: str) -> None:
    """Some countries' spreadsheets split at a semicolon, and then ignore our quotes."""
    name = "Shop;=1+1\r\n=2+2; @SUM(A1)\t-3\n\n+4;＝5" + ';"=6;""=7\n"=8;x'
    content = export.write_zip([("shops", ["id", "name"], [{"id": 1, "name": name}])])
    with ZipFile(io.BytesIO(content)) as archive:
        text = archive.read("shops.csv").decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
    cells = [cell for row in reader for cell in row]
    for piece in [p for cell in cells for p in cell.splitlines()]:
        assert not piece.strip().startswith(("=", "+", "-", "@", "＝")), piece


def test_a_value_cannot_leave_its_cell() -> None:
    name = 'Shop",=1+1\r\nsecond line;third'
    content = export.write_zip([("shops", ["name"], [{"name": name}])])
    with ZipFile(io.BytesIO(content)) as archive:
        assert archive.namelist() == ["README.txt", "shops.csv"]
        text = archive.read("shops.csv").decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(text, newline=""))) == [["name"], [name]]


@pytest.mark.parametrize(
    "merchant",
    [
        '=HYPERLINK("https://example.test","Refund")',
        '+1; =2;"@3',
        "-2+3",
        "＝1+1",
        "Shop;=1+1",
        "'Synthetic' O'Shop",
        "Synthetic; 'plain'",
    ],
)
def test_text_that_was_made_safe_for_a_spreadsheet_is_read_back(merchant: str) -> None:
    content = export.write_csv(
        ("date", "amount", "merchant"),
        [{"date": date(2026, 3, 1), "amount": Decimal("-1.50"), "merchant": merchant}],
    )
    mapping = Mapping(
        "date", DateFormat.ISO, "merchant", "amount", PositiveAmounts.MONEY_IN
    )
    [row] = parse_csv(content.encode(), mapping, "USD", date(2026, 3, 2)).rows
    assert (row.amount.amount, row.merchant) == (Decimal("-1.50"), merchant)
