"""Reading CSV files and saving their rows, shared by the company and skill
imports (tracker/company_import.py and tracker/skill_import.py)."""

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from django import forms
from django.db import IntegrityError, transaction
from django.db.models import Model

MAX_ROWS = 2000


class Outcome(StrEnum):
    ADDED = "added"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    DELETED = "deleted"
    INVALID = "invalid"


@dataclass(frozen=True)
class RowResult:
    outcome: Outcome
    problems: str = ""  # why an invalid row was skipped


class CSVReadError(Exception):
    """The file can't be imported; the message is for the user."""


@dataclass(frozen=True)
class CSVRow:
    line: int
    cells: list[str]


@dataclass(frozen=True)
class CSVFile:
    headers: list[str]
    rows: list[CSVRow]


def read_csv(data: bytes, plural: str) -> CSVFile:
    """The header and the rows that aren't blank. Raises CSVReadError, naming
    what the rows hold as `plural`."""
    unreadable = "This file can't be read. Save it as a CSV (UTF-8) file."
    try:
        # utf-8-sig: spreadsheet programs often start the file with a BOM.
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")  # Excel's plain "CSV" on Windows
        except UnicodeDecodeError as error:
            raise CSVReadError(unreadable) from error
    if "\0" in text:  # not text (or UTF-16), and PostgreSQL can't store it
        raise CSVReadError(unreadable)

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    headers: list[str] = []
    rows: list[CSVRow] = []
    try:
        for raw in reader:
            cells = [cell.strip() for cell in raw]
            if not any(cells):
                continue
            if not headers:
                headers = cells
                continue
            if len(rows) == MAX_ROWS:
                raise CSVReadError(
                    f"This file has more than {MAX_ROWS:,} rows. Split it up."
                )
            rows.append(CSVRow(reader.line_num, cells))
    except csv.Error as error:
        raise CSVReadError(f"Line {reader.line_num} can't be read: {error}.") from error

    if not headers:
        raise CSVReadError("This file is empty.")
    if not rows:
        raise CSVReadError(f"This file has a header row but no {plural}.")
    return CSVFile(headers, rows)


def normalized(header: str) -> str:
    return " ".join(header.replace("_", " ").replace("-", " ").lower().split())


def guess_columns(
    headers: Sequence[str], aliases: Mapping[str, tuple[str, ...]]
) -> dict[str, int]:
    """The column (by position) that each field's heading suggests. `aliases`
    is the headings that suggest each field, as normalized()."""
    names = [normalized(header) for header in headers]
    columns: dict[str, int] = {}
    for field, headings in aliases.items():
        for alias in headings:  # most specific first
            if alias in names:
                columns[field] = names.index(alias)
                break
    return columns


def save_row[M: Model](form: forms.ModelForm[M], outcome: Outcome) -> RowResult:
    """Save a row through the app's own form, so imported values pass the same
    checks."""
    if not form.is_valid():
        problems = "; ".join(
            f"{field}: {message}"
            for field, errors in form.errors.as_data().items()
            for error in errors
            for message in error.messages
        )
        return RowResult(Outcome.INVALID, problems)
    try:
        with transaction.atomic():
            _ = form.save()
    except IntegrityError:  # added by someone else since the form checked
        name = form.instance._meta.verbose_name
        return RowResult(Outcome.INVALID, f"name: A {name} with this name exists.")
    return RowResult(outcome)
