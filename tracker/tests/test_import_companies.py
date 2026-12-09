from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import final, override

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from ..models import Company

HEADER = "Company Name,Career Page URL\n"


@final
class ImportCompaniesTests(TestCase):
    path: Path  # pyright: ignore[reportUninitializedInstanceVariable]

    @override
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "companies.csv"

    def run_import(self, text: str, *args: str) -> tuple[str, str]:
        _ = self.path.write_text(text, encoding="utf-8-sig")
        out, err = StringIO(), StringIO()
        _ = call_command(
            "import_companies", str(self.path), *args, stdout=out, stderr=err
        )
        return out.getvalue(), err.getvalue()

    def test_adds_companies(self):
        out, _ = self.run_import(HEADER + " Acme ,https://acme.example/careers\n")
        company = Company.objects.get()
        self.assertEqual(company.name, "Acme")
        self.assertEqual(company.careers_url, "https://acme.example/careers")
        self.assertIn("1 added", out)

    def test_running_again_changes_nothing(self):
        text = HEADER + "Acme,https://acme.example/careers\n"
        _ = self.run_import(text)
        out, _ = self.run_import(text)
        self.assertIn("1 unchanged", out)
        self.assertEqual(Company.objects.count(), 1)

    def test_fills_a_blank_careers_page_matching_the_name_ignoring_case(self):
        company = Company.objects.create(
            name="Acme", website="https://acme.example", is_staffing_agency=True
        )
        out, _ = self.run_import(HEADER + "ACME,https://acme.example/jobs\n")
        company.refresh_from_db()
        self.assertEqual(company.name, "Acme")
        self.assertEqual(company.website, "https://acme.example")
        self.assertTrue(company.is_staffing_agency)
        self.assertEqual(company.careers_url, "https://acme.example/jobs")
        self.assertIn("1 given a careers page", out)

    def test_keeps_an_existing_careers_page(self):
        company = Company.objects.create(
            name="Acme", careers_url="https://acme.example/careers"
        )
        _ = self.run_import(HEADER + "Acme,https://other.example/jobs\n")
        company.refresh_from_db()
        self.assertEqual(company.careers_url, "https://acme.example/careers")

    def test_leaves_a_deleted_company_deleted(self):
        _ = Company.objects.create(name="Acme", is_deleted=True)
        out, _ = self.run_import(HEADER + "Acme,https://acme.example/careers\n")
        self.assertIn("1 skipped as deleted", out)
        self.assertEqual(Company.objects.count(), 1)

    def test_reports_invalid_rows_and_imports_the_rest(self):
        out, err = self.run_import(
            HEADER + ",https://x.example\nBad,not a url\nGood,https://good.example\n"
        )
        self.assertIn("2 invalid", out)
        self.assertIn("Line 2", err)
        self.assertIn("Line 3", err)
        self.assertEqual(Company.objects.get().name, "Good")

    def test_dry_run_saves_nothing(self):
        out, _ = self.run_import(HEADER + "Acme,https://acme.example\n", "--dry-run")
        self.assertIn("Dry run", out)
        self.assertIn("1 added", out)
        self.assertFalse(Company.objects.exists())

    def test_refuses_a_file_without_the_columns(self):
        with self.assertRaises(CommandError):
            _ = self.run_import("Name,URL\nAcme,https://acme.example\n")
