"""Write an owner's data as CSV files that are safe to open in a spreadsheet."""

import csv
import io
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

# A spreadsheet can run a cell that starts with one of these as a formula. The last
# four are the wide forms that some of them treat the same way.
# https://owasp.org/www-community/attacks/CSV_Injection
FORMULA_STARTS = tuple("=+-@\t\r\n＝＋－＠")
# Opened with another separator than ours, a value can also break into cells here.
INNER_CELL = re.compile(r"([;\t\r\n][\s\"]*)(?=[=+\-@＝＋－＠])")
README = """Your aadaa data

Each CSV file holds one kind of record. An ID in one file refers to the same ID in
another, so account_id in transactions.csv is the id in accounts.csv.

- Amounts are exact. In transactions.csv, money in is positive and money out is
  negative. In balances.csv, money that you owe on a card or loan is positive.
- An empty cell means unknown or none, never zero.
- transactions.csv also lists transactions that the bank replaced or withdrew. They
  count nowhere, and "current" is False for them.
- Text that a spreadsheet could run as a formula has an extra apostrophe (') before it.
- Your sign-in email address and the keys to your bank connections are not included.
"""


def safe_cell(value: Any) -> str:
    """Write one value. Only text can be a formula, so numbers keep their minus sign."""
    if value is None:
        return ""
    if isinstance(value, bool | int):
        return str(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date | datetime):
        return value.isoformat()
    # IDs in a list are written as text.
    nested = isinstance(value, dict | list)
    text = json.dumps(value, default=str) if nested else str(value)
    # Some programs ignore spaces before a formula.
    risky = text.startswith(FORMULA_STARTS) or text.lstrip().startswith(FORMULA_STARTS)
    text = INNER_CELL.sub(r"\1'", text)
    return "'" + text if risky else text


def write_zip(
    files: Iterable[tuple[str, Sequence[str], Iterable[Mapping[Any, Any]]]],
) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", README)
        for name, columns, rows in files:
            text = io.StringIO()
            # Quoting everything keeps a separator in a value from starting a new cell.
            writer = csv.writer(text, quoting=csv.QUOTE_ALL)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([safe_cell(row[column]) for column in columns])
            # The mark tells Excel that the file is UTF-8.
            archive.writestr(f"{name}.csv", "\ufeff" + text.getvalue())
    return output.getvalue()
