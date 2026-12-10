"""Importing companies from a CSV file.

Shared by `manage.py import_companies` and the Import companies pages
(tracker/company_import_views.py), so both follow the same rules: names match
ignoring case, a company that exists only has its blank fields filled in,
deleted companies are left deleted, and every row passes CompanyForm's checks.
"""

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from django.db import IntegrityError, transaction

from .forms import CompanyForm
from .models import Company
from .ownership import active_companies

MAX_ROWS = 2000

# Filled in on an existing company when blank. Not the name (it's what matched),
# nor the staffing agency tickbox (unticked is an answer, not a blank).
FILLABLE_FIELDS = ("website", "careers_url", "mission_statement")

TRUE_WORDS = frozenset({"yes", "true", "1"})
FALSE_WORDS = frozenset({"no", "false", "0", ""})

# Column headings matched to each field automatically, as normalized().
HEADER_ALIASES: Mapping[str, tuple[str, ...]] = {
    "name": ("name", "company", "company name"),
    "website": ("website", "company website", "url"),
    "careers_url": (
        "careers url",
        "career url",
        "careers page",
        "career page",
        "careers page url",
        "career page url",
    ),
    "mission_statement": ("mission statement", "mission"),
    "is_staffing_agency": ("is staffing agency", "staffing agency"),
}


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


def read_csv(data: bytes) -> CSVFile:
    """The header and the rows that aren't blank. Raises CSVReadError."""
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
        raise CSVReadError("This file has a header row but no companies.")
    return CSVFile(headers, rows)


def normalized(header: str) -> str:
    return " ".join(header.replace("_", " ").replace("-", " ").lower().split())


def guess_columns(headers: Sequence[str]) -> dict[str, int]:
    """The column (by position) that each field's heading suggests."""
    names = [normalized(header) for header in headers]
    columns: dict[str, int] = {}
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:  # most specific first
            if alias in names:
                columns[field] = names.index(alias)
                break
    return columns


def parse_flag(value: str) -> bool | None:
    """A yes/no cell, or None if it's neither."""
    word = value.strip().lower()
    if word in TRUE_WORDS:
        return True
    return False if word in FALSE_WORDS else None


def import_company(values: Mapping[str, str]) -> RowResult:
    """Add or complete one company from a row's text, keyed by field name.
    Fields the file has no column for are left out."""
    name = values.get("name", "").strip()
    flag = parse_flag(values.get("is_staffing_agency", ""))
    if flag is None:
        value = values["is_staffing_agency"]
        return RowResult(
            Outcome.INVALID, f"is_staffing_agency: {value!r} isn't yes or no."
        )

    company = active_companies().filter(name__iexact=name).first()
    if company is None:
        if Company.objects.filter(name__iexact=name, is_deleted=True).exists():
            return RowResult(Outcome.DELETED)
        outcome, instance = Outcome.ADDED, Company()
        data: dict[str, str] = {**values, "name": name}
    else:
        fill = {
            field: values[field]
            for field in FILLABLE_FIELDS
            if values.get(field) and not cast(str, getattr(company, field))
        }
        if not fill:
            return RowResult(Outcome.UNCHANGED)
        outcome, instance = Outcome.UPDATED, company
        flag = company.is_staffing_agency
        data = {field: cast(str, getattr(company, field)) for field in FILLABLE_FIELDS}
        data |= {"name": company.name, **fill}
    data["is_staffing_agency"] = "true" if flag else ""

    # The app's own form, so imported values pass the same checks.
    form = CompanyForm(data, instance=instance)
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
        return RowResult(Outcome.INVALID, "name: A company with this name exists.")
    return RowResult(outcome)
