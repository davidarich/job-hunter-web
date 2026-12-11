from typing import cast, final, override

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..company_import import HEADER_ALIASES
from ..csv_import import MAX_ROWS, guess_columns
from ..models import Company

UPLOAD = reverse("tracker:company_import")
REVIEW = reverse("tracker:company_import_review")
RESULT = reverse("tracker:company_import_result")


@final
class CompanyImportViewTests(TestCase):
    @override
    def setUp(self) -> None:
        self.client.force_login(
            User.objects.create(email="staff@example.com", is_staff=True)
        )

    def upload(self, content: str | bytes, name: str = "companies.csv"):
        data = content.encode() if isinstance(content, str) else content
        return self.client.post(UPLOAD, {"file": SimpleUploadedFile(name, data)})

    def upload_id(self) -> str:
        stored = cast(dict[str, str], self.client.session["company_import"])
        return stored["id"]

    def submit(self, **columns: str):
        return self.client.post(REVIEW, {"upload": self.upload_id(), **columns})

    def totals(self) -> dict[str, int]:
        response = self.client.get(RESULT)
        return dict(cast(list[tuple[str, int]], response.context["totals"]))

    def test_the_companies_page_links_to_the_import_for_staff(self):
        self.assertContains(self.client.get(reverse("tracker:companies")), UPLOAD)

    def test_only_staff_can_import(self):
        self.client.force_login(User.objects.create(email="user@example.com"))
        for url in (UPLOAD, REVIEW, RESULT):
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url).status_code, 403, url)
        self.assertNotContains(self.client.get(reverse("tracker:companies")), UPLOAD)

    def test_refuses_files_it_cannot_import(self):
        cases = [
            ("a.txt", b"name\nAcme\n", "Upload a .csv file."),
            ("a.csv", b"\n\n", "This file is empty."),
            ("a.csv", b"name\n", "header row but no companies"),
            ("a.csv", "name\nAcme\n".encode("utf-16"), "can&#x27;t be read"),
            ("a.csv", b'name\n"Acme\n', "can&#x27;t be read"),
            ("a.csv", b"name\n" + b"A\n" * (MAX_ROWS + 1), "more than 2,000 rows"),
            ("a.csv", b"x" * (1024 * 1024 + 1), "too big"),
        ]
        for name, content, message in cases:
            with self.subTest(message):
                self.assertContains(self.upload(content, name), message)
                self.assertNotIn("company_import", self.client.session)

    def test_matches_headings_to_fields(self):
        self.assertEqual(
            guess_columns(
                ["Career Page URL", "COMPANY_NAME", "Notes", "Staffing-Agency"],
                HEADER_ALIASES,
            ),
            {"careers_url": 0, "name": 1, "is_staffing_agency": 3},
        )

    def test_review_shows_the_columns_without_saving(self):
        response = self.upload("Company Name,Website\nAcme,https://acme.example\n")
        self.assertRedirects(response, REVIEW)
        response = self.client.get(REVIEW)
        self.assertContains(response, '<option value="0" selected>Company Name')
        self.assertContains(response, '<option value="1" selected>Website')
        self.assertContains(response, "https://acme.example")
        self.assertFalse(Company.objects.exists())

    def test_imports_the_mapped_columns(self):
        _ = self.upload(
            "Org,Site,Jobs,About,Recruiter,Ignored\n"
            + 'Acme,https://acme.example,https://acme.example/jobs,"Two\nlines",YES,x\n'
            + "Beta,,,,no\n"
        )
        response = self.submit(
            name="0",
            website="1",
            careers_url="2",
            mission_statement="3",
            is_staffing_agency="4",
        )
        self.assertRedirects(response, RESULT)
        acme, beta = Company.objects.order_by("name")
        self.assertEqual(acme.website, "https://acme.example")
        self.assertEqual(acme.careers_url, "https://acme.example/jobs")
        self.assertEqual(acme.mission_statement, "Two\nlines")
        self.assertTrue(acme.is_staffing_agency)
        self.assertEqual(beta.name, "Beta")
        self.assertFalse(beta.is_staffing_agency)
        self.assertEqual(self.totals()["Added"], 2)

    def test_only_the_name_is_required(self):
        _ = self.upload("Org,Site\nAcme,https://acme.example\n")
        response = self.submit(name="", website="1")
        self.assertContains(response, "Choose the column that holds the company name.")
        self.assertFalse(Company.objects.exists())
        _ = self.submit(name="0")
        self.assertEqual(Company.objects.get().website, "")

    def test_a_column_fills_only_one_field(self):
        _ = self.upload("Org\nAcme\n")
        response = self.submit(name="0", website="0")
        self.assertContains(response, "already used for another field")
        self.assertFalse(Company.objects.exists())

    def test_existing_deleted_duplicate_and_invalid_rows(self):
        existing = Company.objects.create(
            name="Acme", website="https://acme.example", is_staffing_agency=True
        )
        _ = Company.objects.create(name="Gone", is_deleted=True)
        _ = self.upload(
            "name,website,mission,staffing agency\n"
            + "ACME,https://other.example,Anvils,no\n"
            + "Gone,,,\n"
            + "New,,,\n"
            + "new,,,\n"
            + "Bad,not a url,,\n"
            + "Odd,,,maybe\n"
            + ",https://x.example,,\n"
        )
        _ = self.submit(
            name="0", website="1", mission_statement="2", is_staffing_agency="3"
        )
        existing.refresh_from_db()
        self.assertEqual(existing.name, "Acme")
        self.assertEqual(existing.website, "https://acme.example")
        self.assertEqual(existing.mission_statement, "Anvils")
        self.assertTrue(existing.is_staffing_agency)
        self.assertEqual(
            self.totals(),
            {
                "Added": 1,
                "Blank fields filled in": 1,
                "Unchanged": 1,
                "Skipped as deleted": 1,
                "Invalid": 3,
            },
        )
        response = self.client.get(RESULT)
        self.assertContains(response, "isn&#x27;t yes or no")
        invalid = cast(list[dict[str, object]], response.context["invalid"])
        self.assertEqual([row["line"] for row in invalid], [6, 7, 8])

    def test_reads_excel_windows_text(self):
        _ = self.upload("name\nCafé\n".encode("cp1252"))
        _ = self.submit(name="0")
        self.assertEqual(Company.objects.get().name, "Café")

    def test_cannot_import_twice(self):
        _ = self.upload("name\nAcme\n")
        upload_id = self.upload_id()
        _ = self.submit(name="0")
        response = self.client.post(REVIEW, {"upload": upload_id, "name": "0"})
        self.assertRedirects(response, UPLOAD)

    def test_a_review_of_a_replaced_file_imports_nothing(self):
        _ = self.upload("name\nAcme\n")
        old = self.upload_id()
        _ = self.upload("name\nBeta\n")
        response = self.client.post(REVIEW, {"upload": old, "name": "0"})
        self.assertRedirects(response, UPLOAD)
        self.assertFalse(Company.objects.exists())

    def test_review_and_results_need_an_upload(self):
        self.assertRedirects(self.client.get(REVIEW), UPLOAD)
        self.assertRedirects(self.client.get(RESULT), UPLOAD)
