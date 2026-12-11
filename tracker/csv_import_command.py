"""The command line version of the CSV imports (`manage.py import_companies` and
`import_skills`): fixed column headings, and an optional dry run."""

import csv
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import ClassVar, override

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from .csv_import import Outcome, RowResult


class CSVImportCommand(BaseCommand):
    columns: ClassVar[Mapping[str, str]]  # each field's column heading
    updated_summary: ClassVar[str]  # what a completed record was given

    @property
    def import_row(self) -> Callable[[Mapping[str, str]], RowResult]:
        raise NotImplementedError

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        _ = parser.add_argument("csv_file", type=Path)
        _ = parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would change without saving it.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        path, dry_run = options["csv_file"], options["dry_run"]
        assert isinstance(path, Path)

        rows = self.read_rows(path)
        counts: Counter[str] = Counter()
        with transaction.atomic():
            for line, values in rows:
                result = self.import_row(values)
                counts[result.outcome] += 1
                if result.outcome == Outcome.INVALID:
                    self.stderr.write(
                        f"Line {line} ({values['name']!r}) skipped. {result.problems}"
                    )
            if dry_run:
                transaction.set_rollback(True)

        summary = (
            f"{counts['added']} added, {counts['updated']} {self.updated_summary}, "
            + f"{counts['unchanged']} unchanged, {counts['deleted']} skipped as "
            + f"deleted, {counts['invalid']} invalid."
        )
        if dry_run:
            summary = f"Dry run, nothing saved: {summary}"
        self.stdout.write(self.style.SUCCESS(summary))

    def read_rows(self, path: Path) -> list[tuple[int, dict[str, str]]]:
        """Each row's line number and values, keyed by field name."""
        try:
            # utf-8-sig: spreadsheet programs often start the file with a BOM.
            with path.open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                headings = set(self.columns.values())
                if missing := headings - set(reader.fieldnames or []):
                    raise CommandError(
                        f"{path} has no column: {', '.join(sorted(missing))}."
                    )
                return [
                    (
                        reader.line_num,
                        {
                            field: (row[heading] or "").strip()
                            for field, heading in self.columns.items()
                        },
                    )
                    for row in reader
                ]
        except (OSError, UnicodeDecodeError, csv.Error) as error:
            raise CommandError(f"Can't read {path}: {error}") from error
