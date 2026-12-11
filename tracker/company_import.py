"""Importing companies from a CSV file.

Shared by `manage.py import_companies` and the Import companies pages
(tracker/csv_import_views.py), so both follow the same rules: names match
ignoring case, a company that exists only has its blank fields filled in,
deleted companies are left deleted, and every row passes CompanyForm's checks.
"""

from collections.abc import Mapping
from typing import cast

from .csv_import import Outcome, RowResult, save_row
from .forms import CompanyForm
from .models import Company
from .ownership import active_companies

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

    return save_row(CompanyForm(data, instance=instance), outcome)
