"""Importing companies or skills from a CSV file (staff only): upload, then match
the columns to fields, then the results. The URL pattern passes which, as `kind`.

The file's rows are kept in the session until the user imports them; nothing is
saved before that. The rules are in tracker/company_import.py and
tracker/skill_import.py.
"""

import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TypedDict, cast

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from accounts.http import require_staff

from . import company_import, skill_import
from .csv_import import CSVReadError, Outcome, RowResult, guess_columns, read_csv
from .forms import CompanyForm, CSVMappingForm, CSVUploadForm, SkillForm

PREVIEW_ROWS = 5


@dataclass(frozen=True)
class ImportKind:
    """What is being imported, and the pages' names and notes for it."""

    name: str  # prefixes its URL names and session keys
    plural: str  # also the URL name of its list page
    model_form: type[CompanyForm | SkillForm]
    aliases: Mapping[str, tuple[str, ...]]
    import_row: Callable[[Mapping[str, str]], RowResult]
    hints: Mapping[str, str]  # shown under a field's column choice

    @property
    def list_url(self) -> str:
        return f"tracker:{self.plural}"

    @property
    def upload_url(self) -> str:
        return f"tracker:{self.name}_import"

    @property
    def review_url(self) -> str:
        return f"tracker:{self.name}_import_review"

    @property
    def result_url(self) -> str:
        return f"tracker:{self.name}_import_result"

    @property
    def upload_key(self) -> str:
        return f"{self.name}_import"

    @property
    def result_key(self) -> str:
        return f"{self.name}_import_result"


COMPANIES = ImportKind(
    name="company",
    plural="companies",
    model_form=CompanyForm,
    aliases=company_import.HEADER_ALIASES,
    import_row=company_import.import_company,
    hints={
        "is_staffing_agency": "Values must be yes/true/1 or no/false/0, or blank for no."
    },
)
SKILLS = ImportKind(
    name="skill",
    plural="skills",
    model_form=SkillForm,
    aliases=skill_import.HEADER_ALIASES,
    import_row=skill_import.import_skill,
    hints={},
)


class StoredUpload(TypedDict):
    id: str  # so a review page can't import a file uploaded after it
    headers: list[str]
    rows: list[tuple[int, list[str]]]  # line number and cells


class SkippedRow(TypedDict):
    line: int
    name: str
    problems: str


class StoredResult(TypedDict):
    counts: dict[str, int]
    invalid: list[SkippedRow]


@login_required
def upload(request: HttpRequest, kind: ImportKind) -> HttpResponse:
    """Upload a CSV file; its columns are matched on the next page."""
    _ = require_staff(request)
    form = CSVUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            file = read_csv(cast(bytes, form.cleaned_data["file"]), kind.plural)
        except CSVReadError as error:
            form.add_error("file", str(error))
        else:
            stored: StoredUpload = {
                "id": uuid.uuid4().hex,
                "headers": file.headers,
                "rows": [(row.line, row.cells) for row in file.rows],
            }
            request.session[kind.upload_key] = stored
            return redirect(kind.review_url)
    return render(request, "tracker/csv_import.html", {"form": form, "kind": kind})


@login_required
def review(request: HttpRequest, kind: ImportKind) -> HttpResponse:
    """Match the uploaded file's columns to fields, then import."""
    _ = require_staff(request)
    stored = cast("StoredUpload | None", request.session.get(kind.upload_key))
    if stored is None or (
        request.method == "POST" and request.POST.get("upload") != stored["id"]
    ):
        messages.info(request, "Upload your CSV file again to import it.")
        return redirect(kind.upload_url)

    headers = stored["headers"]
    form = CSVMappingForm(
        request.POST if request.method == "POST" else None,
        headers=headers,
        model_form=kind.model_form,
        initial=guess_columns(headers, kind.aliases),
    )
    if request.method == "POST" and form.is_valid():
        request.session[kind.result_key] = import_rows(kind, stored, form.columns())
        del request.session[kind.upload_key]
        return redirect(kind.result_url)

    width = len(headers)
    return render(
        request,
        "tracker/csv_import_review.html",
        {
            "kind": kind,
            "fields": [(field, kind.hints.get(field.name)) for field in form],
            "upload_id": stored["id"],
            "headers": headers,
            # Pad or cut short rows to the header's width, for the table.
            "preview": [
                (cells + [""] * width)[:width]
                for _line, cells in stored["rows"][:PREVIEW_ROWS]
            ],
            "total_rows": len(stored["rows"]),
        },
    )


def import_rows(
    kind: ImportKind, stored: StoredUpload, columns: dict[str, int]
) -> StoredResult:
    counts: Counter[str] = Counter()
    invalid: list[SkippedRow] = []
    with transaction.atomic():
        for line, cells in stored["rows"]:
            values = {
                field: cells[column] if column < len(cells) else ""
                for field, column in columns.items()
            }
            result = kind.import_row(values)
            counts[result.outcome] += 1
            if result.outcome == Outcome.INVALID:
                invalid.append(
                    {"line": line, "name": values["name"], "problems": result.problems}
                )
    return {"counts": dict(counts), "invalid": invalid}


@login_required
def result(request: HttpRequest, kind: ImportKind) -> HttpResponse:
    """What the last import did."""
    _ = require_staff(request)
    stored = cast("StoredResult | None", request.session.get(kind.result_key))
    if stored is None:
        return redirect(kind.upload_url)
    labels = {
        Outcome.ADDED: "Added",
        Outcome.UPDATED: "Blank fields filled in",
        Outcome.UNCHANGED: "Unchanged",
        Outcome.DELETED: "Skipped as deleted",
        Outcome.INVALID: "Invalid",
    }
    return render(
        request,
        "tracker/csv_import_result.html",
        {
            "kind": kind,
            "totals": [
                (label, stored["counts"].get(outcome, 0))
                for outcome, label in labels.items()
            ],
            "invalid": stored["invalid"],
        },
    )
