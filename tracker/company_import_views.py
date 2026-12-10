"""Importing companies from a CSV file (staff only): upload, then match the
columns to fields, then the results.

The file's rows are kept in the session until the user imports them; nothing is
saved before that. The rules are in tracker/company_import.py.
"""

import uuid
from collections import Counter
from typing import TypedDict, cast

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from accounts.http import require_staff

from .company_import import (
    CSVReadError,
    Outcome,
    guess_columns,
    import_company,
    read_csv,
)
from .forms import CompanyImportMappingForm, CompanyImportUploadForm

UPLOAD_KEY = "company_import"
RESULT_KEY = "company_import_result"
PREVIEW_ROWS = 5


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
def company_import(request: HttpRequest) -> HttpResponse:
    """Upload a CSV file; its columns are matched on the next page."""
    _ = require_staff(request)
    form = CompanyImportUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            file = read_csv(cast(bytes, form.cleaned_data["file"]))
        except CSVReadError as error:
            form.add_error("file", str(error))
        else:
            upload: StoredUpload = {
                "id": uuid.uuid4().hex,
                "headers": file.headers,
                "rows": [(row.line, row.cells) for row in file.rows],
            }
            request.session[UPLOAD_KEY] = upload
            return redirect("tracker:company_import_review")
    return render(request, "tracker/company_import.html", {"form": form})


@login_required
def company_import_review(request: HttpRequest) -> HttpResponse:
    """Match the uploaded file's columns to company fields, then import."""
    _ = require_staff(request)
    upload = cast("StoredUpload | None", request.session.get(UPLOAD_KEY))
    if upload is None or (
        request.method == "POST" and request.POST.get("upload") != upload["id"]
    ):
        messages.info(request, "Upload your CSV file again to import it.")
        return redirect("tracker:company_import")

    headers = upload["headers"]
    form = CompanyImportMappingForm(
        request.POST if request.method == "POST" else None,
        headers=headers,
        initial=guess_columns(headers),
    )
    if request.method == "POST" and form.is_valid():
        request.session[RESULT_KEY] = import_rows(upload, form.columns())
        del request.session[UPLOAD_KEY]
        return redirect("tracker:company_import_result")

    width = len(headers)
    return render(
        request,
        "tracker/company_import_review.html",
        {
            "form": form,
            "upload_id": upload["id"],
            "headers": headers,
            # Pad or cut short rows to the header's width, for the table.
            "preview": [
                (cells + [""] * width)[:width]
                for _line, cells in upload["rows"][:PREVIEW_ROWS]
            ],
            "total_rows": len(upload["rows"]),
        },
    )


def import_rows(upload: StoredUpload, columns: dict[str, int]) -> StoredResult:
    counts: Counter[str] = Counter()
    invalid: list[SkippedRow] = []
    with transaction.atomic():
        for line, cells in upload["rows"]:
            values = {
                field: cells[column] if column < len(cells) else ""
                for field, column in columns.items()
            }
            result = import_company(values)
            counts[result.outcome] += 1
            if result.outcome == Outcome.INVALID:
                invalid.append(
                    {"line": line, "name": values["name"], "problems": result.problems}
                )
    return {"counts": dict(counts), "invalid": invalid}


@login_required
def company_import_result(request: HttpRequest) -> HttpResponse:
    """What the last import did."""
    _ = require_staff(request)
    result = cast("StoredResult | None", request.session.get(RESULT_KEY))
    if result is None:
        return redirect("tracker:company_import")
    labels = {
        Outcome.ADDED: "Added",
        Outcome.UPDATED: "Blank fields filled in",
        Outcome.UNCHANGED: "Unchanged",
        Outcome.DELETED: "Skipped as deleted",
        Outcome.INVALID: "Invalid",
    }
    return render(
        request,
        "tracker/company_import_result.html",
        {
            "totals": [
                (label, result["counts"].get(outcome, 0))
                for outcome, label in labels.items()
            ],
            "invalid": result["invalid"],
        },
    )
