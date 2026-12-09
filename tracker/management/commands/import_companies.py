"""`manage.py import_companies`: add companies and careers pages from a CSV file."""

import csv
from collections import Counter
from pathlib import Path
from typing import final, override

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from ...forms import CompanyForm
from ...models import Company
from ...ownership import active_companies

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
                counts[self.import_company(line, name, url)] += 1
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

    def import_company(self, line: int, name: str, url: str) -> str:
        """Add or complete one company, and say which of the counts it belongs in."""
        company = active_companies().filter(name__iexact=name).first()
        if company is None:
            if Company.objects.filter(name__iexact=name, is_deleted=True).exists():
                return "deleted"
            outcome, instance = "added", Company()
            data = {"name": name, "careers_url": url}
        else:
            if company.careers_url or not url:
                return "unchanged"
            outcome, instance = "updated", company
            data = {
                "name": company.name,
                "website": company.website,
                "careers_url": url,
                "mission_statement": company.mission_statement,
                "is_staffing_agency": "true" if company.is_staffing_agency else "",
            }

        # The app's own form, so imported values pass the same checks.
        form = CompanyForm(data, instance=instance)
        if not form.is_valid():
            problems = "; ".join(
                f"{field}: {message}"
                for field, errors in form.errors.as_data().items()
                for error in errors
                for message in error.messages
            )
            self.stderr.write(f"Line {line} ({name!r}) skipped. {problems}")
            return "invalid"
        _ = form.save()
        return outcome
