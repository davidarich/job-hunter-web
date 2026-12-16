"""POST /jobs/{id}/application/record and GET /jobs/{id}/application/documents:
the same rules as the MCP tools (tracker/application_documents.py)."""

import base64
import uuid
from typing import ClassVar, cast, override

from django.conf import settings

from accounts.models import User
from tracker.application_documents import MAX_MCP_REQUEST_BYTES
from tracker.models import Application, Company, File, Job
from tracker.tests.helpers import temporary_media

from .helpers import ApiTestCase, Json

PDF = b"%PDF-1.7\n% a tiny test document\n%%EOF\n"


def b64(content: bytes) -> str:
    return base64.b64encode(content).decode("ascii")


class ApplicationDocumentsApiTests(ApiTestCase):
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

    def record_path(self, job: Job | None = None) -> str:
        return f"jobs/{(job or self.job).id}/application/record"

    def documents_path(self, job: Job | None = None) -> str:
        return f"jobs/{(job or self.job).id}/application/documents"

    def test_record_and_read_back(self):
        recorded = self.ok(
            "POST",
            self.record_path(),
            {
                "resume": {"name": "Jane - Resume.pdf", "content_base64": b64(PDF)},
                "cover_letter": {
                    "name": "Jane - Letter.pdf",
                    "content_base64": b64(PDF + b"letter"),
                    "text": "Dear Acme",
                },
            },
        )
        application = Application.objects.get(job=self.job)
        self.assertEqual(recorded["application_id"], str(application.id))
        self.assertEqual(recorded["status"], "applied")
        self.assertIs(recorded["created"], True)
        self.assertIs(recorded["status_changed"], True)
        resume = cast(Json, recorded["resume"])
        self.assertEqual(resume["name"], "Jane - Resume.pdf")
        self.assertEqual(resume["size"], len(PDF))
        self.assertIsNone(resume["content_base64"])

        got = self.ok("GET", self.documents_path())
        self.assertEqual(got["cover_letter_text"], "Dear Acme")
        self.assertIsNone(cast(Json, got["resume"])["content_base64"])
        full = self.ok("GET", f"{self.documents_path()}?include_content=true")
        self.assertEqual(cast(Json, full["resume"])["content_base64"], b64(PDF))
        self.assertEqual(
            cast(Json, full["cover_letter"])["content_base64"], b64(PDF + b"letter")
        )

    def test_without_documents_the_job_is_only_marked_applied(self):
        recorded = self.ok("POST", self.record_path(), {})
        self.assertEqual(recorded["status"], "applied")
        self.assertIsNone(recorded["resume"])
        self.assertFalse(File.objects.exists())

    def test_a_job_not_applied_to_has_no_documents(self):
        got = self.ok("GET", self.documents_path())
        self.assertIsNone(got["application_id"])
        self.assertIsNone(got["status"])
        self.assertEqual(got["cover_letter_text"], "")

    def refused(self, body: Json, status: int = 422) -> str:
        response = self.call("POST", self.record_path(), body)
        self.assertEqual(response.status_code, status, response.content.decode())
        return cast(str, cast(Json, response.json())["detail"])

    def test_failures(self):
        resume = {"name": "Resume.pdf", "content_base64": "not base64!"}
        self.assertEqual(
            self.refused({"resume": resume}), "The resume isn't valid base64."
        )
        resume = {"name": "Resume.pdf", "content_base64": b64(b"<html>")}
        self.assertEqual(self.refused({"resume": resume}), "The resume isn't a PDF.")
        self.assertFalse(Application.objects.exists())

        _ = Application.objects.create(job=self.job, status=Application.Status.CLOSED)
        resume = {"name": "Resume.pdf", "content_base64": b64(PDF)}
        self.assertEqual(
            self.refused({"resume": resume}),
            "This job is closed, so it can't be applied to.",
        )
        self.assertFalse(File.objects.exists())

    def test_other_users_and_unknown_jobs_are_404(self):
        other = User.objects.create_user("someone@example.com", "x")
        theirs = Job.objects.create(
            user_owner=other, company=self.job.company, title="X"
        )
        for job_id in (theirs.id, uuid.uuid4()):
            for method, path in (
                ("POST", f"jobs/{job_id}/application/record"),
                ("GET", f"jobs/{job_id}/application/documents"),
            ):
                with self.subTest(method=method, job_id=job_id):
                    response = self.call(method, path, {} if method == "POST" else None)
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(
                        cast(Json, response.json())["detail"], "No job with this ID."
                    )
        self.assertFalse(Application.objects.exists())

    def test_a_body_over_django_s_default_limit_is_accepted(self):
        # A 3 MiB PDF is about 4 MiB of base64: over Django's default 2.5 MB.
        large = PDF + b"0" * (3 * 1024 * 1024)
        recorded = self.ok(
            "POST",
            self.record_path(),
            {"resume": {"name": "Big.pdf", "content_base64": b64(large)}},
        )
        self.assertEqual(cast(Json, recorded["resume"])["size"], len(large))

    def test_the_body_limit_matches_the_mcp_servers(self):
        self.assertEqual(
            cast(int, settings.DATA_UPLOAD_MAX_MEMORY_SIZE), MAX_MCP_REQUEST_BYTES
        )
