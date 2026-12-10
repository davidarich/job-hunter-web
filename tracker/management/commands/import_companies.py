"""`manage.py import_companies`: add companies and careers pages from a CSV file."""

import csv
from collections import Counter
from pathlib import Path
from typing import final, override

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from ...company_import import Outcome, import_company

NAME_COLUMN = "Company Name"
URL_COLUMN = "Career Page URL"


@final
class Command(BaseCommand):
    help = (
        f'Add companies from a CSV file with "{NAME_COLUMN}" and "{URL_COLUMN}" '
        "columns. Names match ignoring case. A company that exists only gets a "
        "careers page if it has none; deleted companies are left deleted."
    )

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
            for line, name, url in rows:
                result = import_company({"name": name, "careers_url": url})
                counts[result.outcome] += 1
                if result.outcome == Outcome.INVALID:
                    self.stderr.write(
                        f"Line {line} ({name!r}) skipped. {result.problems}"
                    )
            if dry_run:
                transaction.set_rollback(True)

        summary = (
            f"{counts['added']} added, {counts['updated']} given a careers page, "
            + f"{counts['unchanged']} unchanged, {counts['deleted']} skipped as "
            + f"deleted, {counts['invalid']} invalid."
        )
        if dry_run:
            summary = f"Dry run, nothing saved: {summary}"
        self.stdout.write(self.style.SUCCESS(summary))

    def read_rows(self, path: Path) -> list[tuple[int, str, str]]:
        """Each row's line number, company name and careers URL."""
        try:
            # utf-8-sig: spreadsheet programs often start the file with a BOM.
            with path.open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                if missing := {NAME_COLUMN, URL_COLUMN} - set(reader.fieldnames or []):
                    raise CommandError(
                        f"{path} has no column: {', '.join(sorted(missing))}."
                    )
                return [
                    (
                        reader.line_num,
                        (row[NAME_COLUMN] or "").strip(),
                        (row[URL_COLUMN] or "").strip(),
                    )
                    for row in reader
                ]
        except (OSError, UnicodeDecodeError, csv.Error) as error:
            raise CommandError(f"Can't read {path}: {error}") from error
