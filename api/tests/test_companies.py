"""The companies endpoints: shared by all users, changed by staff only."""

from typing import override

from accounts.models import User
from tracker.models import Company, Job

from .helpers import ApiTestCase, items, names


class CompanyApiTests(ApiTestCase):
    @override
    def setUp(self) -> None:
        # Staff: only staff add or change companies.
        _ = User.objects.filter(id=self.user.id).update(is_staff=True)

    def test_create(self):
        company = self.ok(
            "POST",
            "companies",
            {
                "name": " Acme ",
                "website": "https://acme.example",
                "careers_url": "https://acme.example/careers",
                "is_staffing_agency": True,
            },
            status=201,
        )
        self.assertEqual(
            {k: company[k] for k in ("name", "website", "careers_url", "mission_statement", "is_staffing_agency", "job_count")},
            {"name": "Acme", "website": "https://acme.example", "careers_url": "https://acme.example/careers", "mission_statement": "", "is_staffing_agency": True, "job_count": 0},
        )  # fmt: skip
        saved = Company.objects.get(id=company["id"])
        self.assertEqual(saved.creation_source, "api")

    def test_create_checks_the_fields(self):
        self.assertEqual(
            self.errors("POST", "companies", {})["name"], ["Field required"]
        )
        self.assertIn(
            "website",
            self.errors("POST", "companies", {"name": "A", "website": "nope"}),
        )
        self.assertIn(
            "Input should be a valid boolean",
            self.errors(
                "POST", "companies", {"name": "A", "is_staffing_agency": "maybe"}
            )["is_staffing_agency"][0],
        )

    def test_names_are_unique_ignoring_case(self):
        _ = Company.objects.create(name="Acme")
        self.assertEqual(
            self.errors("POST", "companies", {"name": "ACME"}),
            {"name": ["A company with this name already exists."]},
        )
        _ = Company.objects.create(name="Gone", is_deleted=True)
        _ = self.ok("POST", "companies", {"name": "gone"}, status=201)

    def test_list_shows_the_companies_by_name_with_search_and_paging(self):
        for name in ("beta", "Alpha", "Gamma"):
            _ = Company.objects.create(name=name)
        _ = Company.objects.create(name="Deleted", is_deleted=True)
        page = self.ok("GET", "companies")
        self.assertEqual((page["count"], names(page)), (3, ["Alpha", "beta", "Gamma"]))
        self.assertEqual(names(self.ok("GET", "companies?q=MM")), ["Gamma"])
        page = self.ok("GET", "companies?limit=1&offset=1")
        self.assertEqual((page["count"], names(page)), (3, ["beta"]))
        self.assertIn("limit", self.errors("GET", "companies?limit=101"))

    def test_detail_counts_only_your_jobs_not_deleted(self):
        company = Company.objects.create(name="Acme")
        other = User.objects.create_user("bob@example.com", "x")
        _ = Job.objects.create(user_owner=self.user, company=company, title="One")
        _ = Job.objects.create(
            user_owner=self.user, company=company, title="Gone", is_deleted=True
        )
        _ = Job.objects.create(user_owner=other, company=company, title="Bob's")
        detail = self.ok("GET", f"companies/{company.id}")
        self.assertEqual((detail["name"], detail["job_count"]), ("Acme", 1))
        self.assertEqual(items(self.ok("GET", "companies"))[0]["job_count"], 1)

    def test_deleted_companies_are_not_found(self):
        gone = Company.objects.create(name="Gone", is_deleted=True)
        for company in (gone,):
            response = self.call("GET", f"companies/{company.id}")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"detail": "No company with this ID."})
            self.assertEqual(
                self.call(
                    "PATCH", f"companies/{company.id}", {"name": "Mine"}
                ).status_code,
                404,
            )
        self.assertEqual(Company.objects.get(id=gone.id).name, "Gone")
        self.assertEqual(self.call("GET", "companies/not-an-id").status_code, 422)

    def test_patch_changes_only_the_fields_sent(self):
        company = Company.objects.create(
            name="Acme", website="https://acme.example", is_staffing_agency=True
        )
        updated = self.ok(
            "PATCH", f"companies/{company.id}", {"mission_statement": "Rockets."}
        )
        self.assertEqual(
            (
                updated["name"],
                updated["website"],
                updated["mission_statement"],
                updated["is_staffing_agency"],
            ),
            ("Acme", "https://acme.example", "Rockets.", True),
        )
        updated = self.ok(
            "PATCH",
            f"companies/{company.id}",
            {"is_staffing_agency": False, "website": ""},
        )
        self.assertEqual(
            (updated["is_staffing_agency"], updated["website"]), (False, "")
        )

    def test_patch_checks_the_fields(self):
        company = Company.objects.create(name="Acme")
        _ = Company.objects.create(name="Globex")
        self.assertIn(
            "name", self.errors("PATCH", f"companies/{company.id}", {"name": None})
        )
        self.assertEqual(
            self.errors("PATCH", f"companies/{company.id}", {"name": "globex"}),
            {"name": ["A company with this name already exists."]},
        )
        # Renaming to its own name in another case is fine.
        self.assertEqual(
            self.ok("PATCH", f"companies/{company.id}", {"name": "ACME"})["name"],
            "ACME",
        )


class CompanyAccessTests(ApiTestCase):
    """Anyone can read the shared companies; only staff change them."""

    def test_non_staff_can_read_but_not_change(self):
        company = Company.objects.create(name="Acme")
        self.assertEqual(names(self.ok("GET", "companies")), ["Acme"])
        self.assertEqual(self.ok("GET", f"companies/{company.id}")["name"], "Acme")
        for method, path, body in (
            ("POST", "companies", {"name": "New"}),
            ("PATCH", f"companies/{company.id}", {"name": "Changed"}),
        ):
            response = self.call(method, path, body)
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(
                response.json(), {"detail": "Only staff can add or change companies."}
            )
        company.refresh_from_db()
        self.assertEqual(company.name, "Acme")
        self.assertEqual(Company.objects.count(), 1)
