"""Jobs imported by an external app: the source fields, HTML
descriptions and the sync endpoint."""

from typing import ClassVar, cast, override

from django.urls import reverse

from accounts.models import User
from tracker.models import Company, Job, Skill

from .helpers import ApiTestCase, Json, items

URL = "https://acme.example/jobs/1"


def skill_names(job: Json) -> list[str]:
    return [s["name"] for s in cast(list[dict[str, str]], job["skills"])]


class JobSyncTests(ApiTestCase):
    acme: ClassVar[Company]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.acme = Company.objects.create(name="Acme")

    def create(self, **fields: object) -> Json:
        body = {"company": str(self.acme.id), "title": "Engineer", **fields}
        return self.ok("POST", "jobs", body, status=201)

    def imported(self, **fields: object) -> Json:
        return self.create(
            posting_url=URL,
            source_job_id=7,
            posting_active=True,
            description="<p>Old</p>",
            description_format="html",
            location_text="Draper, UT (Hybrid)",
            source_snapshot={"url": URL},
            **fields,
        )

    def sync(self, job: Json, status: int = 200, **values: object) -> Json:
        body: Json = {"source_job_id": 7, **values}
        return self.ok("POST", f"jobs/{job['id']}/sync", body, status)

    def test_an_import_keeps_every_field(self):
        job = self.imported(
            employment_type="Full-time",
            department="Platform",
            posted_at="2026-12-01T09:30:00Z",
        )
        self.assertEqual(job["location_text"], "Draper, UT (Hybrid)")
        self.assertEqual(job["employment_type"], "Full-time")
        self.assertEqual(job["department"], "Platform")
        self.assertEqual(job["posted_at"], "2026-12-01T09:30:00Z")
        self.assertEqual(job["source_job_id"], 7)
        self.assertEqual(job["source_snapshot"], {"url": URL})
        self.assertIs(job["posting_active"], True)
        self.assertEqual(Job.objects.get().location, "Draper, UT (Hybrid)")

    def test_html_is_sanitized_and_shown_as_html(self):
        job = self.imported()
        patched = self.ok(
            "PATCH",
            f"jobs/{job['id']}",
            {
                "description": '<p onclick="x()">Hi<script>x()</script></p>',
                "description_format": "html",
            },
        )
        self.assertEqual(patched["description"], "<p>Hi</p>")
        self.client.force_login(self.user)
        page = self.client.get(reverse("tracker:job_detail", args=[job["id"]]))
        self.assertContains(page, "<p>Hi</p>", html=True)

    def test_a_description_without_a_format_is_plain_text(self):
        job = self.imported()
        patched = self.ok("PATCH", f"jobs/{job['id']}", {"description": "<b>x</b>"})
        self.assertEqual(patched["description_format"], "text")
        self.assertEqual(patched["description"], "<b>x</b>")

    def test_a_patch_leaves_the_other_new_fields_alone(self):
        job = self.imported(posted_at="2026-12-01T09:30:00Z")
        patched = self.ok("PATCH", f"jobs/{job['id']}", {"title": "Senior"})
        for name in ("posted_at", "location_text", "description_format"):
            self.assertEqual(patched[name], job[name])

    def test_sync_replaces_edits_and_ignores_empty_values(self):
        job = self.imported(department="Platform")
        _ = self.ok("PATCH", f"jobs/{job['id']}", {"title": "My title"})
        values: Json = {
            "title": "Staff Engineer",
            "description": "<p>New<script>x()</script></p>",
            "department": "",
        }
        synced = self.sync(job, 200, **values)
        self.assertEqual(synced["title"], "Staff Engineer")
        self.assertEqual(synced["description"], "<p>New</p>")
        self.assertEqual(synced["description_format"], "html")
        self.assertEqual(synced["department"], "Platform")
        self.assertEqual(synced["location_text"], "Draper, UT (Hybrid)")
        self.assertIsNotNone(synced["source_synced_at"])
        again = self.sync(job, 200, **values)
        self.assertEqual(again["title"], "Staff Engineer")

    def test_sync_replaces_skills_and_ignores_unknown_ones(self):
        python = Skill.objects.create(name="Python")
        django = Skill.objects.create(name="Django")
        gone = Skill.objects.create(name="Perl", is_deleted=True)
        job = self.imported(skills=["Python"])
        self.assertEqual(skill_names(job), ["Python"])
        # Names or IDs; unknown and deleted ones are left out, not refused.
        synced = self.sync(
            job, 200, skills=["django", str(python.id), "Nope", str(gone.id)]
        )
        self.assertEqual(skill_names(synced), ["Django", "Python"])
        self.assertEqual(set(Job.objects.get().skills.all()), {python, django})

    def test_sync_without_known_skills_keeps_the_jobs_skills(self):
        _ = Skill.objects.create(name="Python")
        job = self.imported(skills=["Python"])
        for skills in ([], ["Nope"]):
            synced = self.sync(job, 200, skills=skills)
            self.assertEqual(skill_names(synced), ["Python"])

    def test_closing_and_reopening(self):
        job = self.imported()
        closed = self.sync(
            job, posting_active=False, posting_closed_at="2026-12-02T00:00:00Z"
        )
        self.assertIs(closed["posting_active"], False)
        self.assertEqual(closed["posting_closed_at"], "2026-12-02T00:00:00Z")
        self.assertEqual(closed["description"], "<p>Old</p>")
        self.assertIsNone(self.sync(job, posting_active=True)["posting_closed_at"])

    def test_a_job_added_by_hand_is_linked_by_its_posting_link(self):
        job = self.create(posting_url=URL, title="Mine")
        _ = self.sync(job, 409, posting_url="https://acme.example/jobs/2", title="T")
        linked = self.sync(job, posting_url=URL + "?utm_source=x", title="Theirs")
        self.assertEqual(linked["title"], "Theirs")
        self.assertEqual(linked["source_job_id"], 7)

    def test_another_posting_or_another_users_job_is_refused(self):
        job = self.imported()
        _ = self.ok("POST", f"jobs/{job['id']}/sync", {"source_job_id": 8}, 409)
        other = User.objects.create_user("other@example.com", "x")
        theirs = Job.objects.create(
            user_owner=other, company=self.acme, title="T", source_job_id=7
        )
        _ = self.sync({"id": str(theirs.id)}, 404)

    def test_values_are_checked(self):
        job = self.imported()
        errors = self.errors(
            "POST",
            f"jobs/{job['id']}/sync",
            {"source_job_id": 7, "title": "x" * 501},
        )
        self.assertIn("title", errors)

    def test_listing_by_source_job(self):
        job = self.imported()
        _ = self.create(title="Other")
        found = self.ok("GET", "jobs?source_job_id=7")
        self.assertEqual([item["id"] for item in items(found)], [job["id"]])

    def test_a_large_snapshot_is_refused(self):
        errors = self.errors(
            "POST",
            "jobs",
            {
                "company": str(self.acme.id),
                "title": "E",
                "source_snapshot": {"x": "y" * 10_000},
            },
        )
        self.assertIn("source_snapshot", errors)
