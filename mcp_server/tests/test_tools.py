"""The MCP server's tools: the same behaviour as the JSON API's endpoints,
for the user of the access token, with failures as tool errors."""

import base64
import uuid
from datetime import datetime
from typing import ClassVar, cast, override

from django.core.files.base import ContentFile
from django.utils import timezone
from mcp.client import Client
from mcp.client.client import ConnectMode
from mcp_types import Tool

from accounts.models import User
from tracker.models import (
    Application,
    ApplicationStatusChange,
    Company,
    ContextNote,
    File,
    Job,
    Resume,
    Skill,
)
from tracker.tests.helpers import temporary_media

from .helpers import Json, McpTestCase, items, names

ALL_TOOLS = {
    "get_application_context",
    "list_context_notes",
    "get_context_note",
    "create_context_note",
    "update_context_note",
    "list_jobs",
    "get_job",
    "create_job",
    "update_job",
    "set_job_status",
    "record_application",
    "get_application_documents",
    "get_resume_file",
    "list_companies",
    "get_company",
    "create_company",
    "update_company",
    "list_skills",
    "get_skill",
    "create_skill",
    "update_skill",
}
STAFF_TOOLS = {"create_company", "update_company", "create_skill", "update_skill"}


class ToolListTests(McpTestCase):
    def test_staff_only_tools_are_listed_only_to_staff(self):
        self.assertEqual(self.tool_names(), ALL_TOOLS - STAFF_TOOLS)
        _ = User.objects.filter(id=self.user.id).update(is_staff=True)
        self.assertEqual(self.tool_names(), ALL_TOOLS)

    def test_tools_are_described_for_agents(self):
        async def work(client: Client) -> list[Tool]:
            return (await client.list_tools()).tools

        tools = {tool.name: tool for tool in self.session(work)}
        annotations = {
            name: tool.annotations
            for name, tool in tools.items()
            if tool.annotations is not None
        }
        self.assertEqual(set(annotations), ALL_TOOLS - STAFF_TOOLS)
        self.assertTrue(annotations["list_jobs"].read_only_hint)
        self.assertFalse(annotations["create_job"].read_only_hint)
        self.assertFalse(annotations["update_job"].destructive_hint)
        self.assertTrue(annotations["get_application_documents"].read_only_hint)
        self.assertTrue(annotations["get_resume_file"].read_only_hint)
        self.assertTrue(annotations["list_context_notes"].read_only_hint)
        self.assertTrue(annotations["get_context_note"].read_only_hint)
        for name in ("create_context_note", "update_context_note"):
            self.assertFalse(annotations[name].read_only_hint)
            self.assertFalse(annotations[name].destructive_hint)
        self.assertTrue(annotations["update_context_note"].idempotent_hint)
        self.assertEqual(tools["create_context_note"].title, "Add a context note")
        self.assertIn(
            "only when the user asks", tools["create_context_note"].description or ""
        )
        recording = annotations["record_application"]
        self.assertFalse(recording.read_only_hint)
        self.assertFalse(recording.destructive_hint)
        self.assertEqual(tools["record_application"].title, "Record an application")
        self.assertIn(
            "only after the person confirms",
            tools["record_application"].description or "",
        )
        description = tools["create_job"].description or ""
        self.assertIn("posting_url", description)
        # Docstrings are dedented.
        self.assertNotIn("\n    ", description)
        self.assertIsNotNone(tools["get_job"].output_schema)


class JobToolTests(McpTestCase):
    acme: ClassVar[Company]
    python: ClassVar[Skill]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.acme = Company.objects.create(name="Acme")
        cls.python = Skill.objects.create(name="Python")

    def create(self, **job: object) -> Json:
        return self.ok("create_job", job={"company": str(self.acme.id), **job})

    def test_create_a_job(self):
        job = self.create(
            title="Platform Engineer",
            posting_url="https://acme.example/jobs/1",
            skills=["python"],
            status="applied",
        )
        self.assertEqual(job["title"], "Platform Engineer")
        self.assertEqual(job["company"], {"id": str(self.acme.id), "name": "Acme"})
        self.assertEqual(job["skills"], [{"id": str(self.python.id), "name": "Python"}])
        self.assertEqual(job["status"], "applied")
        self.assertEqual(job["creation_source"], "mcp")
        saved = Job.objects.get(id=cast(str, job["id"]))
        self.assertEqual(saved.creation_source, "mcp")
        self.assertEqual(saved.title, "Platform Engineer")

    def test_a_company_named_for_a_job_must_exist_and_is_never_created(self):
        # An existing company is matched ignoring case.
        again = self.ok("create_job", job={"title": "Dev", "company_name": "acme"})
        self.assertEqual(cast(Json, again["company"])["id"], str(self.acme.id))
        self.assertEqual(
            Job.objects.get(id=cast(str, again["id"])).user_owner, self.user
        )
        for staff in (False, True):
            _ = User.objects.filter(id=self.user.id).update(is_staff=staff)
            message = self.error(
                "create_job", job={"title": "SRE", "company_name": "Globex"}
            )
            expected = (
                "- company_name: Unknown company: Globex. Only staff can add companies."
            )
            self.assertIn(expected, message)
        self.assertFalse(Company.objects.filter(name="Globex").exists())

    def test_invalid_fields_are_a_tool_error_listing_them(self):
        message = self.error(
            "create_job",
            job={"title": "SRE", "company": str(self.acme.id), "skills": ["Cobol"]},
        )
        self.assertIn("Some fields aren't valid.", message)
        self.assertIn(
            "- skills: Unknown skills: Cobol. Only staff can add skills.", message
        )
        message = self.error("create_job", job={"title": "SRE"})
        self.assertIn("- company: Give company", message)
        self.assertFalse(Job.objects.exists())

    def test_arguments_of_the_wrong_shape_are_a_tool_error(self):
        message = self.error("get_job", job_id="not-a-uuid")
        self.assertIn("job_id", message)
        message = self.error("list_jobs", limit=1000)
        self.assertIn("limit", message)

    def test_list_and_filter_jobs(self):
        first = self.create(title="Backend", posting_url="https://acme.example/jobs/7")
        _ = self.create(title="Frontend", status="interviewing")
        self.assertEqual(names(self.ok("list_jobs"), "title"), ["Frontend", "Backend"])
        self.assertEqual(
            names(self.ok("list_jobs", status="interviewing"), "title"), ["Frontend"]
        )
        self.assertEqual(names(self.ok("list_jobs", q="back"), "title"), ["Backend"])
        # The same posting, with tracking parameters added.
        found = self.ok(
            "list_jobs", posting_url="https://www.acme.example/jobs/7?utm_source=x"
        )
        self.assertEqual([job["id"] for job in items(found)], [first["id"]])
        page = self.ok("list_jobs", limit=1, offset=1)
        self.assertEqual(page["count"], 2)
        self.assertEqual(names(page, "title"), ["Backend"])

    def test_update_changes_only_the_fields_given(self):
        job = self.create(title="Backend", location_city="Denver", salary_min=100)
        changed = self.ok(
            "update_job", job_id=job["id"], changes={"title": "Senior Backend"}
        )
        self.assertEqual(changed["title"], "Senior Backend")
        self.assertEqual(changed["location_city"], "Denver")
        self.assertEqual(changed["salary_min"], 100)
        message = self.error("update_job", job_id=job["id"], changes={"status": None})
        self.assertIn("A job's status can't be removed.", message)

    def test_set_job_status_records_the_history(self):
        job = self.create(title="Backend")
        self.assertIsNone(job["status"])
        _ = self.ok("set_job_status", job_id=job["id"], status="applied")
        changed = self.ok("set_job_status", job_id=job["id"], status="interviewing")
        self.assertEqual(changed["status"], "interviewing")
        history = ApplicationStatusChange.objects.filter(
            application__job_id=cast(str, job["id"])
        ).order_by("changed_at")
        self.assertEqual(
            list(history.values_list("status", flat=True)), ["applied", "interviewing"]
        )
        message = self.error("set_job_status", job_id=job["id"], status="hired")
        self.assertIn("status", message)
        self.assertEqual(Application.objects.count(), 1)

    def test_other_users_jobs_are_not_found(self):
        other = User.objects.create_user("other@example.com", "x")
        theirs = Job.objects.create(
            user_owner=other,
            company=Company.objects.create(name="Initech"),
            title="Secret",
        )
        message = self.error("get_job", job_id=str(theirs.id))
        self.assertIn("No job with this ID.", message)
        message = self.error(
            "update_job", job_id=str(theirs.id), changes={"title": "Mine"}
        )
        self.assertIn("No job with this ID.", message)
        self.assertEqual(self.ok("list_jobs")["count"], 0)
        theirs.refresh_from_db()
        self.assertEqual(theirs.title, "Secret")
        # Companies are shared, though: theirs can be used for a job of my own.
        job = self.ok(
            "create_job", job={"title": "x", "company": str(theirs.company.id)}
        )
        self.assertEqual(Job.objects.get(id=cast(str, job["id"])).user_owner, self.user)

    def test_unknown_ids_are_not_found(self):
        message = self.error("get_job", job_id=str(uuid.uuid4()))
        self.assertIn("No job with this ID.", message)


class CompanyToolTests(McpTestCase):
    @override
    def setUp(self) -> None:
        super().setUp()
        # Staff: only staff add or change companies.
        _ = User.objects.filter(id=self.user.id).update(is_staff=True)

    def test_create_list_get_and_update_companies(self):
        created = self.ok(
            "create_company",
            company={"name": "Globex", "website": "https://globex.example"},
        )
        self.assertEqual(created["creation_source"], "mcp")
        self.assertEqual(created["job_count"], 0)
        _ = self.ok("create_company", company={"name": "Acme"})
        self.assertEqual(names(self.ok("list_companies")), ["Acme", "Globex"])
        self.assertEqual(names(self.ok("list_companies", q="glob")), ["Globex"])
        got = self.ok("get_company", company_id=created["id"])
        self.assertEqual(got["website"], "https://globex.example")
        changed = self.ok(
            "update_company",
            company_id=created["id"],
            changes={"is_staffing_agency": True},
        )
        self.assertTrue(changed["is_staffing_agency"])
        self.assertEqual(changed["website"], "https://globex.example")

    def test_company_names_are_unique_ignoring_case(self):
        _ = self.ok("create_company", company={"name": "Acme"})
        message = self.error("create_company", company={"name": "ACME"})
        self.assertIn("- name:", message)

    def test_deleted_companies_are_not_found(self):
        gone = Company.objects.create(name="Initech", is_deleted=True)
        message = self.error("get_company", company_id=str(gone.id))
        self.assertIn("No company with this ID.", message)
        self.assertEqual(self.ok("list_companies")["count"], 0)

    def test_everyone_reads_the_same_companies_and_job_counts_are_their_own(self):
        acme = Company.objects.create(name="Acme")
        other = User.objects.create_user("other@example.com", "x")
        _ = Job.objects.create(user_owner=other, company=acme, title="Theirs")
        _ = Job.objects.create(user_owner=self.user, company=acme, title="Mine")
        _ = User.objects.filter(id=self.user.id).update(is_staff=False)
        self.assertEqual(names(self.ok("list_companies")), ["Acme"])
        self.assertEqual(
            self.ok("get_company", company_id=str(acme.id))["job_count"], 1
        )

    def test_only_staff_can_add_or_change_companies(self):
        acme = Company.objects.create(name="Acme")
        _ = User.objects.filter(id=self.user.id).update(is_staff=False)
        # Hidden from the list, and refused if called anyway.
        message = self.error("create_company", company={"name": "Globex"})
        self.assertIn("Only staff can add or change companies.", message)
        message = self.error(
            "update_company", company_id=str(acme.id), changes={"name": "Changed"}
        )
        self.assertIn("Only staff can add or change companies.", message)
        self.assertEqual(list(Company.objects.values_list("name", flat=True)), ["Acme"])


class SkillToolTests(McpTestCase):
    python: ClassVar[Skill]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.python = Skill.objects.create(name="Python", description="A language")

    def test_anyone_can_read_skills(self):
        self.assertEqual(names(self.ok("list_skills")), ["Python"])
        self.assertEqual(names(self.ok("list_skills", q="language")), ["Python"])
        got = self.ok("get_skill", skill_id=str(self.python.id))
        self.assertEqual(got["description"], "A language")

    def test_only_staff_can_add_or_change_skills(self):
        # Hidden from the list, and refused if called anyway.
        message = self.error("create_skill", skill={"name": "Go"})
        self.assertIn("Only staff can add or change skills.", message)
        message = self.error(
            "update_skill", skill_id=str(self.python.id), changes={"name": "Py"}
        )
        self.assertIn("Only staff can add or change skills.", message)
        self.assertFalse(Skill.objects.filter(name="Go").exists())

        _ = User.objects.filter(id=self.user.id).update(is_staff=True)
        created = self.ok("create_skill", skill={"name": "Go"})
        self.assertEqual(created["creation_source"], "mcp")
        changed = self.ok(
            "update_skill", skill_id=str(self.python.id), changes={"name": "Python 3"}
        )
        self.assertEqual(changed["name"], "Python 3")
        self.assertEqual(changed["description"], "A language")


class ApplicationContextToolTests(McpTestCase):
    def test_the_users_profile_resume_and_context(self):
        _ = Resume.objects.create(user_owner=self.user, summary="Backend engineer.")
        _ = ContextNote.objects.create(
            user_owner=self.user, title="Work authorization", text="US citizen."
        )
        other = User.objects.create_user("someone@example.com", "x")
        _ = ContextNote.objects.create(user_owner=other, title="Secret", text="x")

        got = self.ok("get_application_context")
        self.assertEqual(cast(Json, got["profile"])["email"], self.user.email)
        self.assertEqual(cast(Json, got["resume"])["summary"], "Backend engineer.")
        notes = cast(list[Json], got["context"])
        self.assertEqual(
            [(note["title"], note["text"]) for note in notes],
            [("Work authorization", "US citizen.")],
        )
        self.assertIsNone(got["job"])

    def test_purpose_gives_only_the_notes_for_it(self):
        _ = ContextNote.objects.create(
            user_owner=self.user, title="Work authorization", text="US citizen."
        )
        _ = ContextNote.objects.create(
            user_owner=self.user,
            title="Resume Notes",
            text="One page.",
            use_for_application=False,
            use_for_cover_letter=False,
        )
        cases = {
            "application": ["Work authorization"],
            "resume": ["Work authorization", "Resume Notes"],
            "cover_letter": ["Work authorization"],
        }
        for purpose, titles in cases.items():
            with self.subTest(purpose=purpose):
                got = self.ok("get_application_context", purpose=purpose)
                notes = cast(list[Json], got["context"])
                self.assertEqual([note["title"] for note in notes], titles)
                self.assertEqual(got["purpose"], purpose)
        all_notes = cast(list[Json], self.ok("get_application_context")["context"])
        self.assertEqual(len(all_notes), 2)

        message = self.error("get_application_context", purpose="email")
        self.assertIn("purpose", message)

    def test_application_id_adds_one_of_the_users_jobs(self):
        company = Company.objects.create(name="Acme")
        job = Job.objects.create(user_owner=self.user, company=company, title="Lead")
        got = self.ok("get_application_context", application_id=str(job.id))
        self.assertEqual(cast(Json, got["job"])["title"], "Lead")

        other = User.objects.create_user("someone@example.com", "x")
        theirs = Job.objects.create(user_owner=other, company=company, title="X")
        message = self.error("get_application_context", application_id=str(theirs.id))
        self.assertIn("No job with this ID.", message)


class ContextNoteToolTests(McpTestCase):
    other: ClassVar[User]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other = User.objects.create_user("someone@example.com", "x")

    def note(self, title: str, text: str = "Text.", **fields: object) -> ContextNote:
        return ContextNote.objects.create(
            user_owner=self.user, title=title, text=text, **fields
        )

    def listed(self, **arguments: object) -> list[Json]:
        return cast(list[Json], self.ok("list_context_notes", **arguments)["result"])

    def test_list_the_users_live_notes_oldest_first(self):
        first = self.note("Resume Notes", "One page.")
        _ = self.note("Cover Letter Notes")
        _ = self.note("Deleted", is_deleted=True, deleted_at=timezone.now())
        _ = ContextNote.objects.create(user_owner=self.other, title="Theirs", text="x")

        notes = self.listed()
        self.assertEqual(
            [note["title"] for note in notes], ["Resume Notes", "Cover Letter Notes"]
        )
        self.assertEqual(notes[0]["id"], str(first.id))
        self.assertEqual(notes[0]["text"], "One page.")
        self.assertIn("updated_at", notes[0])
        self.assertTrue(notes[0]["use_for_resume"])

    def test_the_purpose_filter(self):
        everything = self.note("Salary")
        resume = self.note(
            "Resume Notes", use_for_application=False, use_for_cover_letter=False
        )
        self.assertEqual(
            [note["id"] for note in self.listed(purpose="resume")],
            [str(everything.id), str(resume.id)],
        )
        self.assertEqual(
            [note["id"] for note in self.listed(purpose="application")],
            [str(everything.id)],
        )

    def test_the_title_filter_is_exact(self):
        wanted = self.note("Resume Notes")
        _ = self.note("Resume Notes (old)")
        _ = self.note("resume notes")
        _ = self.note("Resume Notes", is_deleted=True, deleted_at=timezone.now())
        _ = ContextNote.objects.create(
            user_owner=self.other, title="Resume Notes", text="x"
        )

        notes = self.listed(title=" Resume Notes ")
        self.assertEqual([note["id"] for note in notes], [str(wanted.id)])
        self.assertEqual(self.listed(title="Resume"), [])

    def test_get_a_note(self):
        note = self.note("Resume Notes", "One page.")
        got = self.ok("get_context_note", note_id=str(note.id))
        self.assertEqual(
            (got["id"], got["title"], got["text"]),
            (str(note.id), "Resume Notes", "One page."),
        )

    def test_create_a_note(self):
        created = self.ok(
            "create_context_note",
            note={"title": "  Resume Notes ", "text": "\n Keep it to one page. \n"},
        )
        self.assertEqual(created["title"], "Resume Notes")
        self.assertEqual(created["text"], "Keep it to one page.")
        saved = ContextNote.objects.get(id=cast(str, created["id"]))
        self.assertEqual(saved.user_owner, self.user)
        self.assertEqual(saved.text, "Keep it to one page.")

        # It's part of the application context from then on.
        context = cast(list[Json], self.ok("get_application_context")["context"])
        self.assertEqual(
            [(note["title"], note["text"]) for note in context],
            [("Resume Notes", "Keep it to one page.")],
        )

    def test_create_a_note_for_one_document(self):
        created = self.ok(
            "create_context_note",
            note={
                "title": "Cover Letter Notes",
                "text": "Mention relocation.",
                "use_for_application": False,
                "use_for_resume": False,
            },
        )
        saved = ContextNote.objects.get(id=cast(str, created["id"]))
        self.assertEqual(
            (
                saved.use_for_application,
                saved.use_for_resume,
                saved.use_for_cover_letter,
            ),
            (False, False, True),
        )
        context = cast(
            list[Json],
            self.ok("get_application_context", purpose="application")["context"],
        )
        self.assertEqual(context, [])

    def test_invalid_notes_are_refused_with_the_forms_messages(self):
        message = self.error("create_context_note", note={"title": " ", "text": ""})
        self.assertIn("- title: This field is required.", message)
        self.assertIn("- text: This field is required.", message)

        message = self.error(
            "create_context_note", note={"title": "x" * 201, "text": "y" * 20_001}
        )
        self.assertIn(
            "- title: Ensure this value has at most 200 characters (it has 201).",
            message,
        )
        self.assertIn(
            "- text: Ensure this value has at most 20000 characters (it has 20001).",
            message,
        )
        self.assertFalse(ContextNote.objects.exists())

        # The longest allowed are fine.
        _ = self.ok(
            "create_context_note", note={"title": "x" * 200, "text": "y" * 20_000}
        )

    def test_update_changes_only_the_fields_given(self):
        note = self.note("Resume Notes", "Old.")
        before = note.updated_at
        changed = self.ok(
            "update_context_note",
            note_id=str(note.id),
            changes={"text": " New. "},
        )
        self.assertEqual(changed["title"], "Resume Notes")
        self.assertEqual(changed["text"], "New.")
        note.refresh_from_db()
        self.assertEqual((note.title, note.text), ("Resume Notes", "New."))
        self.assertGreater(note.updated_at, before)
        self.assertEqual(
            datetime.fromisoformat(cast(str, changed["updated_at"])), note.updated_at
        )

        message = self.error(
            "update_context_note", note_id=str(note.id), changes={"text": ""}
        )
        self.assertIn("- text: This field is required.", message)

    def test_update_the_flags(self):
        note = self.note("Resume Notes", "One page.")
        changed = self.ok(
            "update_context_note",
            note_id=str(note.id),
            changes={"use_for_application": False, "use_for_cover_letter": False},
        )
        self.assertEqual(
            (
                changed["use_for_application"],
                changed["use_for_resume"],
                changed["use_for_cover_letter"],
            ),
            (False, True, False),
        )
        note.refresh_from_db()
        self.assertEqual(note.text, "One page.")

    def test_other_users_and_deleted_notes_are_not_found(self):
        theirs = ContextNote.objects.create(
            user_owner=self.other, title="Theirs", text="x"
        )
        deleted = self.note("Gone", is_deleted=True, deleted_at=timezone.now())
        for note in (theirs, deleted, None):
            note_id = str(note.id if note else uuid.uuid4())
            message = self.error("get_context_note", note_id=note_id)
            self.assertIn("No such context note.", message)
            message = self.error(
                "update_context_note",
                note_id=str(note.id if note else uuid.uuid4()),
                changes={"text": "Mine now."},
            )
            self.assertIn("No such context note.", message)
        theirs.refresh_from_db()
        deleted.refresh_from_db()
        self.assertEqual((theirs.text, deleted.text), ("x", "Text."))


PDF = b"%PDF-1.7\n% a tiny test document\n%%EOF\n"


def b64(content: bytes) -> str:
    return base64.b64encode(content).decode("ascii")


class ApplicationDocumentToolTests(McpTestCase):
    job: ClassVar[Job]

    @classmethod
    @override
    def setUpClass(cls) -> None:
        _ = temporary_media(cls)
        super().setUpClass()

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        company = Company.objects.create(name="Acme")
        cls.job = Job.objects.create(user_owner=cls.user, company=company, title="Dev")

    def record(self, **arguments: object) -> Json:
        return self.ok("record_application", job_id=str(self.job.id), **arguments)

    def test_record_an_application_and_read_its_documents(self):
        recorded = self.record(
            resume={"name": "Jane - Resume.pdf", "content_base64": b64(PDF)},
            cover_letter={
                "name": "Jane - Letter",
                "content_base64": b64(PDF + b"letter"),
                "text": "Dear Acme",
            },
        )
        application = Application.objects.get(job=self.job)
        self.assertEqual(recorded["application_id"], str(application.id))
        self.assertEqual(recorded["job_id"], str(self.job.id))
        self.assertEqual(recorded["status"], "applied")
        self.assertIs(recorded["status_changed"], True)
        self.assertIs(recorded["created"], True)
        resume = cast(Json, recorded["resume"])
        letter = cast(Json, recorded["cover_letter"])
        self.assertEqual(resume["name"], "Jane - Resume.pdf")
        self.assertEqual(resume["size"], len(PDF))
        self.assertIsNone(resume["content_base64"])
        self.assertEqual(
            set(resume), {"id", "name", "size", "created_at", "content_base64"}
        )
        self.assertEqual(letter["name"], "Jane - Letter.pdf")
        self.assertEqual(
            File.objects.get(id=cast(str, resume["id"])).user_owner, self.user
        )
        assert application.resume_file is not None
        self.assertEqual(str(application.resume_file.id), resume["id"])

        got = self.ok("get_application_documents", job_id=str(self.job.id))
        self.assertEqual(got["application_id"], str(application.id))
        self.assertEqual(got["status"], "applied")
        self.assertEqual(got["cover_letter_text"], "Dear Acme")
        self.assertEqual(cast(Json, got["resume"])["id"], resume["id"])
        self.assertIsNone(cast(Json, got["resume"])["content_base64"])

        full = self.ok(
            "get_application_documents", job_id=str(self.job.id), include_content=True
        )
        self.assertEqual(cast(Json, full["resume"])["content_base64"], b64(PDF))
        self.assertEqual(
            cast(Json, full["cover_letter"])["content_base64"], b64(PDF + b"letter")
        )

    def test_empty_text_keeps_the_text_saved_before(self):
        letter = {"name": "Letter.pdf", "content_base64": b64(PDF), "text": "Hi"}
        _ = self.record(cover_letter=letter)
        again = self.record(cover_letter={**letter, "text": ""})
        self.assertIs(again["status_changed"], False)
        got = self.ok("get_application_documents", job_id=str(self.job.id))
        self.assertEqual(got["cover_letter_text"], "Hi")

    def test_a_job_not_applied_to_has_no_documents(self):
        got = self.ok("get_application_documents", job_id=str(self.job.id))
        self.assertEqual(
            got,
            {
                "application_id": None,
                "status": None,
                "resume": None,
                "cover_letter": None,
                "cover_letter_text": "",
            },
        )

    def test_failures_are_tool_errors(self):
        message = self.error(
            "record_application",
            job_id=str(self.job.id),
            resume={"name": "Resume.pdf", "content_base64": "not base64!"},
        )
        self.assertIn("The resume isn't valid base64.", message)
        message = self.error(
            "record_application",
            job_id=str(self.job.id),
            cover_letter={"name": "Letter.pdf", "content_base64": "@@@@"},
        )
        self.assertIn("The cover letter isn't valid base64.", message)
        message = self.error(
            "record_application",
            job_id=str(self.job.id),
            resume={"name": "Resume.pdf", "content_base64": b64(b"<html>")},
        )
        self.assertIn("The resume isn't a PDF.", message)
        self.assertFalse(Application.objects.exists())

        _ = Application.objects.create(job=self.job, status=Application.Status.CLOSED)
        message = self.error(
            "record_application",
            job_id=str(self.job.id),
            resume={"name": "Resume.pdf", "content_base64": b64(PDF)},
        )
        self.assertIn("This job is closed, so it can't be applied to.", message)
        self.assertFalse(File.objects.exists())

        for tool in ("record_application", "get_application_documents"):
            message = self.error(tool, job_id=str(uuid.uuid4()))
            self.assertIn("No job with this ID.", message)

    def test_other_users_jobs_are_not_found(self):
        other = User.objects.create_user("someone@example.com", "x")
        theirs = Job.objects.create(
            user_owner=other, company=self.job.company, title="X"
        )
        for tool in ("record_application", "get_application_documents"):
            self.assertIn(
                "No job with this ID.", self.error(tool, job_id=str(theirs.id))
            )
        self.assertFalse(Application.objects.exists())

    def test_a_request_over_4_mib_is_accepted(self):
        # A 4.5 MiB PDF is about 6 MiB of base64: over the SDK's default limit.
        large = PDF + b"0" * (4 * 1024 * 1024 + 512 * 1024)
        recorded = self.record(resume={"name": "Big.pdf", "content_base64": b64(large)})
        self.assertEqual(cast(Json, recorded["resume"])["size"], len(large))

    def test_get_resume_file(self):
        self.assertIsNone(self.resume_file())
        # A resume without an uploaded file has none either.
        resume = Resume.objects.get_or_create(user_owner=self.user)[0]
        resume.summary = "Engineer."
        resume.save()
        self.assertIsNone(self.resume_file())

        uploaded_at = timezone.now()
        resume.file.save("upload.pdf", ContentFile(PDF), save=False)
        resume.file_name = "Jane Doe.pdf"
        resume.file_uploaded_at = uploaded_at
        resume.save()
        got = self.resume_file()
        assert got is not None
        self.assertEqual(got["name"], "Jane Doe.pdf")
        self.assertEqual(got["size"], len(PDF))
        self.assertEqual(got["content_base64"], b64(PDF))
        self.assertEqual(
            datetime.fromisoformat(cast(str, got["uploaded_at"])), uploaded_at
        )

    def resume_file(self) -> Json | None:
        """get_resume_file's result: the SDK sends an optional result as
        {"result": ...}."""
        content = self.ok("get_resume_file")
        self.assertEqual(set(content), {"result"})
        return cast(Json | None, content["result"])


class ModernProtocolTests(McpTestCase):
    """The newest protocol revision (negotiated, no initialize handshake)."""

    mode: ConnectMode = "auto"

    def test_tools_work(self):
        self.assertEqual(self.tool_names(), ALL_TOOLS - STAFF_TOOLS)
        _ = User.objects.filter(id=self.user.id).update(is_staff=True)
        created = self.ok("create_company", company={"name": "Acme"})
        self.assertEqual(created["creation_source"], "mcp")
        self.assertIn(
            "No job with this ID.", self.error("get_job", job_id=str(uuid.uuid4()))
        )
