"""Exported files hold exact values and nothing that a spreadsheet would run."""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib import import_module
from zipfile import ZipFile

import pytest

export = import_module("finance_api.export")


@pytest.mark.parametrize(
    "text",
    [
        '=HYPERLINK("https://example.test","Refund")',
        "+1+1",
        "-2+3",
        "@SUM(A1:A9)",
        "\t=1+1",
        "\r=1+1",
        "\n=1+1",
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


def test_a_value_cannot_leave_its_cell() -> None:
    name = 'Shop",=1+1\r\n=2+2;=3+3'
    content = export.write_zip([("shops", ["name"], [{"name": name}])])
    with ZipFile(io.BytesIO(content)) as archive:
        assert archive.namelist() == ["README.txt", "shops.csv"]
        text = archive.read("shops.csv").decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(text, newline=""))) == [["name"], [name]]
