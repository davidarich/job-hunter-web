"""GET /application-context: the profile, resume and context notes in one response."""

from datetime import date
from typing import ClassVar, cast, override

from accounts.api_tokens import issue_grant, refresh_tokens
from accounts.models import User
from tracker.models import (
    Certification,
    Company,
    ContextNote,
    Education,
    Job,
    Resume,
    Skill,
    WorkExperience,
)

from .helpers import ApiTestCase, Json

PATH = "application-context"


class ApplicationContextTests(ApiTestCase):
    other: ClassVar[User]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.user.first_name = "William"
        cls.user.middle_name = "James"
        cls.user.last_name = "Smith"
        cls.user.preferred_name = "Bill"
        cls.user.phone_number = "+14125550100"
        cls.user.save()
        cls.other = User.objects.create_user("other@example.com", "x")

    def test_empty_resume_and_context(self):
        payload = self.ok("GET", PATH)
        self.assertEqual(
            payload["profile"],
            {
                "first_name": "William",
                "middle_name": "James",
                "last_name": "Smith",
                "preferred_name": "Bill",
                "full_name": "William James Smith",
                "display_name": "Bill J. Smith",
                "email": "owner@example.com",
                "phone_number": "+1 (412) 555-0100",  # as the field stores it
            },
        )
        self.assertEqual(
            payload["resume"],
            {
                "summary": "",
                "skills": [],
                "work_history": [],
                "education": [],
                "certifications": [],
                "updated_at": None,
            },
        )
        self.assertEqual(payload["context"], [])
        self.assertIsNone(payload["job"])  # no application_id
        self.assertIsNone(payload["purpose"])  # all the notes
        # Reading doesn't create a resume.
        self.assertFalse(Resume.objects.filter(user_owner=self.user).exists())

    def test_resume_entries_with_month_dates(self):
        resume = Resume.objects.create(
            user_owner=self.user, summary="Backend engineer."
        )
        python, deleted = (
            Skill.objects.create(name="Python"),
            Skill.objects.create(name="Cobol", is_deleted=True),
        )
        resume.skills.set([python, deleted])
        _ = WorkExperience.objects.create(
            user_owner=self.user,
            title="Engineer",
            employer="Acme",
            location="Pittsburgh, PA",
            start_date=date(2020, 3, 1),
            end_date=date(2023, 6, 1),
            description="- Built things",
        )
        _ = WorkExperience.objects.create(
            user_owner=self.user,
            title="Lead",
            employer="Globex",
            start_date=date(2023, 7, 1),
        )
        _ = WorkExperience.objects.create(
            user_owner=self.user,
            title="Gone",
            start_date=date(2010, 1, 1),
            is_deleted=True,
        )
        _ = Education.objects.create(
            user_owner=self.user,
            institution="State University",
            degree="BS",
            field_of_study="Computer Science",
            start_date=date(2012, 9, 1),
            end_date=date(2016, 5, 1),
        )
        _ = Certification.objects.create(
            user_owner=self.user, name="CKA", issuer="CNCF", in_progress=True
        )

        resume_json = cast(Json, self.ok("GET", PATH)["resume"])
        self.assertEqual(resume_json["summary"], "Backend engineer.")
        self.assertEqual(
            resume_json["skills"], [{"id": str(python.id), "name": "Python"}]
        )
        self.assertEqual(
            resume_json["work_history"],
            [
                {
                    "title": "Lead",
                    "employer": "Globex",
                    "location": "",
                    "start_date": "2023-07",
                    "end_date": None,
                    "is_current": True,
                    "description": "",
                },
                {
                    "title": "Engineer",
                    "employer": "Acme",
                    "location": "Pittsburgh, PA",
                    "start_date": "2020-03",
                    "end_date": "2023-06",
                    "is_current": False,
                    "description": "- Built things",
                },
            ],
        )
        self.assertEqual(
            resume_json["education"],
            [
                {
                    "institution": "State University",
                    "degree": "BS",
                    "field_of_study": "Computer Science",
                    "start_date": "2012-09",
                    "end_date": "2016-05",
                    "in_progress": False,
                    "description": "",
                }
            ],
        )
        self.assertEqual(
            resume_json["certifications"],
            [
                {
                    "name": "CKA",
                    "issuer": "CNCF",
                    "issued_on": None,
                    "expires_on": None,
                    "in_progress": True,
                    "credential_id": "",
                    "credential_url": "",
                }
            ],
        )
        self.assertIsNotNone(resume_json["updated_at"])

    def test_context_notes_oldest_first_without_deleted(self):
        first = ContextNote.objects.create(
            user_owner=self.user, title="Work authorization", text="US citizen."
        )
        second = ContextNote.objects.create(
            user_owner=self.user, title="Salary", text="At least $150k."
        )
        _ = ContextNote.objects.create(
            user_owner=self.user, title="Old", text="Hidden", is_deleted=True
        )
        notes = cast(list[Json], self.ok("GET", PATH)["context"])
        self.assertEqual(
            [(note["id"], note["title"], note["text"]) for note in notes],
            [
                (str(first.id), "Work authorization", "US citizen."),
                (str(second.id), "Salary", "At least $150k."),
            ],
        )

    def test_purpose_gives_only_the_notes_for_it(self):
        everything = ContextNote.objects.create(
            user_owner=self.user, title="Work authorization", text="US citizen."
        )
        resume = ContextNote.objects.create(
            user_owner=self.user,
            title="Resume Notes",
            text="One page.",
            use_for_application=False,
            use_for_cover_letter=False,
        )
        letter = ContextNote.objects.create(
            user_owner=self.user,
            title="Cover Letter Notes",
            text="Mention relocation.",
            use_for_application=False,
            use_for_resume=False,
        )
        parked = ContextNote.objects.create(
            user_owner=self.user,
            title="Parked",
            text="Not now.",
            use_for_application=False,
            use_for_resume=False,
            use_for_cover_letter=False,
        )
        cases = {
            "application": [everything],
            "resume": [everything, resume],
            "cover_letter": [everything, letter],
            None: [everything, resume, letter, parked],
        }
        for purpose, wanted in cases.items():
            with self.subTest(purpose=purpose):
                query = f"?purpose={purpose}" if purpose else ""
                payload = self.ok("GET", f"{PATH}{query}")
                notes = cast(list[Json], payload["context"])
                self.assertEqual(
                    [note["id"] for note in notes], [str(note.id) for note in wanted]
                )
                self.assertEqual(payload["purpose"], purpose)
        # The rest doesn't change with the purpose.
        self.assertEqual(
            cast(Json, self.ok("GET", f"{PATH}?purpose=resume")["profile"]),
            cast(Json, self.ok("GET", PATH)["profile"]),
        )

    def test_purpose_with_the_job(self):
        company = Company.objects.create(name="Acme")
        job = Job.objects.create(user_owner=self.user, company=company, title="Lead")
        payload = self.ok("GET", f"{PATH}?application_id={job.id}&purpose=cover_letter")
        self.assertEqual(cast(Json, payload["job"])["title"], "Lead")
        self.assertEqual(payload["purpose"], "cover_letter")

    def test_purpose_must_be_known(self):
        response = self.call("GET", f"{PATH}?purpose=email")
        self.assertEqual(response.status_code, 422)
        errors = cast(dict[str, list[str]], cast(Json, response.json())["errors"])
        self.assertIn("purpose", errors)

    def test_only_the_token_owners_data(self):
        _ = Resume.objects.create(user_owner=self.other, summary="Someone else")
        _ = WorkExperience.objects.create(
            user_owner=self.other, title="Spy", start_date=date(2020, 1, 1)
        )
        _ = ContextNote.objects.create(user_owner=self.other, title="Secret", text="x")
        _grant, refresh = issue_grant(self.other, "Other")
        other_token = refresh_tokens(refresh).access_token

        mine = self.ok("GET", PATH)
        self.assertEqual(cast(Json, mine["resume"])["work_history"], [])
        self.assertEqual(mine["context"], [])

        response = self.call("GET", PATH, token=other_token)
        theirs = cast(Json, response.json())
        self.assertEqual(cast(Json, theirs["profile"])["email"], "other@example.com")
        self.assertEqual(cast(Json, theirs["resume"])["summary"], "Someone else")

    def test_application_id_adds_the_job(self):
        company = Company.objects.create(name="Acme")
        job = Job.objects.create(
            user_owner=self.user,
            company=company,
            title="Backend Engineer",
            description="Build APIs.",
        )
        payload = self.ok("GET", f"{PATH}?application_id={job.id}")
        got = cast(Json, payload["job"])
        self.assertEqual(got, self.ok("GET", f"jobs/{job.id}"))  # same as the job's
        self.assertEqual(got["title"], "Backend Engineer")
        self.assertEqual(cast(Json, got["company"])["name"], "Acme")
        # The rest is still there.
        self.assertEqual(cast(Json, payload["profile"])["first_name"], "William")

    def test_application_id_must_be_one_of_the_users_jobs(self):
        company = Company.objects.create(name="Acme")
        theirs = Job.objects.create(user_owner=self.other, company=company, title="X")
        deleted = Job.objects.create(
            user_owner=self.user, company=company, title="Y", is_deleted=True
        )
        for job_id in (theirs.id, deleted.id, "00000000-0000-0000-0000-000000000000"):
            with self.subTest(job_id=job_id):
                response = self.call("GET", f"{PATH}?application_id={job_id}")
                self.assertEqual(response.status_code, 404)
                self.assertEqual(
                    cast(Json, response.json())["detail"], "No job with this ID."
                )

    def test_application_id_must_be_an_id(self):
        response = self.call("GET", f"{PATH}?application_id=not-an-id")
        self.assertEqual(response.status_code, 422)
        errors = cast(dict[str, list[str]], cast(Json, response.json())["errors"])
        self.assertIn("application_id", errors)

    def test_requires_an_access_token(self):
        response = self.call("GET", PATH, token="at_not-a-real-token")
        self.assertEqual(response.status_code, 401)
