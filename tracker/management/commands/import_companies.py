"""`manage.py import_companies`: add companies and careers pages from a CSV file."""

from collections.abc import Callable, Mapping
from typing import ClassVar, final, override

from ...company_import import import_company
from ...csv_import import RowResult
from ...csv_import_command import CSVImportCommand

NAME_COLUMN = "Company Name"
URL_COLUMN = "Career Page URL"


@final
class Command(CSVImportCommand):
    help = (
        f'Add companies from a CSV file with "{NAME_COLUMN}" and "{URL_COLUMN}" '
        "columns. Names match ignoring case. A company that exists only gets a "
        "careers page if it has none; deleted companies are left deleted."
    )
    columns: ClassVar = {"name": NAME_COLUMN, "careers_url": URL_COLUMN}
    updated_summary = "given a careers page"

    @property
    @override
    def import_row(self) -> Callable[[Mapping[str, str]], RowResult]:
        return import_company
