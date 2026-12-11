"""`manage.py import_skills`: add skills and their descriptions from a CSV file."""

from collections.abc import Callable, Mapping
from typing import ClassVar, final, override

from ...csv_import import RowResult
from ...csv_import_command import CSVImportCommand
from ...skill_import import import_skill

NAME_COLUMN = "Skill Name"
DESCRIPTION_COLUMN = "Description"


@final
class Command(CSVImportCommand):
    help = (
        f'Add skills from a CSV file with "{NAME_COLUMN}" and "{DESCRIPTION_COLUMN}" '
        "columns. Names match ignoring case. A skill that exists only gets a "
        "description if it has none; deleted skills are left deleted."
    )
    columns: ClassVar = {"name": NAME_COLUMN, "description": DESCRIPTION_COLUMN}
    updated_summary = "given a description"

    @property
    @override
    def import_row(self) -> Callable[[Mapping[str, str]], RowResult]:
        return import_skill
