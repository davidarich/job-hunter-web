"""Recording an application with its documents (tracker/application_documents.py):
the status rules, validation, ownership, and all or nothing."""

import uuid
from typing import ClassVar, override
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..application_documents import (
    MAX_COVER_LETTER_CHARS,
    MAX_DOCUMENT_BYTES,
    Document,
    NoSuchJob,
    RecordError,
    application_documents,
    clean_document_name,
    file_size,
    read_file,
    record_application,
)
from ..models import (
    Application,
    ApplicationStatusChange,
    Company,
    CoverLetter,
    File,
    Job,
)
from .helpers import owner, temporary_media

Status = Application.Status

PDF = b"%PDF-1.7\n% a tiny test document\n%%EOF\n"


def pdf(name: str = "Resume.pdf", content: bytes = PDF) -> Document:
    return Document(name=name, content=content)


def history(application: Application) -> list[str]:
    """The statuses in `application`'s status history."""
    return list(
        ApplicationStatusChange.objects.filter(application=application).values_list(
            "status", flat=True
        )
    )


def stored_files(user: User) -> list[str]:
    """The names in storage under `user`'s files folder (any storage backend)."""
    try:
        _folders, names = default_storage.listdir(f"files/{user.id}")
    except FileNotFoundError:
        return []
    return sorted(names)


class RecordTestCase(TestCase):
    user: ClassVar[User]
    job: ClassVar[Job]

    @classmethod
    @override
    def setUpClass(cls) -> None:
        _ = temporary_media(cls)
        super().setUpClass()

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.user = owner()
        company = Company.objects.create(name="Acme")
        cls.job = Job.objects.create(user_owner=cls.user, company=company, title="Dev")

    def record(
        self,
        resume: Document | None = None,
        cover_letter: Document | None = None,
        cover_letter_text: str | None = None,
        job: Job | None = None,
        user: User | None = None,
    ):
        return record_application(
            user or self.user,
            (job or self.job).id,
            resume=resume,
            cover_letter=cover_letter,
            cover_letter_text=cover_letter_text,
        )

    def apply(self, status: str) -> Application:
        """Give the job an application with `status`."""
        return Application.objects.create(job=self.job, status=status)


class StatusRuleTests(RecordTestCase):
    def test_a_job_not_applied_to_gets_its_first_application(self):
        result = self.record(resume=pdf())
        self.assertTrue(result.created)
        self.assertTrue(result.status_changed)
        self.assertEqual(result.status, Status.APPLIED)
        application = Application.objects.get(job=self.job)
        self.assertEqual(result.application_id, application.id)
        self.assertEqual(result.job_id, self.job.id)
        self.assertEqual(application.status, Status.APPLIED)
        self.assertEqual(application.resume_file, result.resume)
        self.assertEqual(
            history(application),
            [Status.APPLIED],
        )

    def test_an_ignored_job_is_marked_applied(self):
        application = self.apply(Status.IGNORED)
        result = self.record(resume=pdf())
        self.assertFalse(result.created)
        self.assertTrue(result.status_changed)
        self.assertEqual(result.application_id, application.id)
        application.refresh_from_db()
        self.assertEqual(application.status, Status.APPLIED)
        # Entries can share a timestamp, so their order isn't checked.
        self.assertCountEqual(history(application), [Status.IGNORED, Status.APPLIED])

    def test_a_job_further_along_keeps_its_status_and_gets_the_documents(self):
        for status in (
            Status.APPLIED,
            Status.RESPONDED,
            Status.INTERVIEWING,
            Status.OFFER,
        ):
            with self.subTest(status=status):
                _ = Application.objects.filter(job=self.job).delete()
                application = self.apply(status)
                result = self.record(resume=pdf(), cover_letter=pdf("Letter.pdf"))
                self.assertFalse(result.created)
                self.assertFalse(result.status_changed)
                self.assertEqual(result.status, status)
                application.refresh_from_db()
                self.assertEqual(application.status, status)
                self.assertIsNotNone(application.resume_file)
                self.assertIsNotNone(application.cover_letter_file)
                # Linking documents adds no status history.
                self.assertEqual(len(history(application)), 1)

    def test_a_closed_job_is_refused_and_nothing_is_stored(self):
        application = self.apply(Status.CLOSED)
        _ = CoverLetter.objects.create(application=application, contents="Before")
        before = stored_files(self.user)
        with self.assertRaisesMessage(
            RecordError, "This job is closed, so it can't be applied to."
        ):
            _ = self.record(
                resume=pdf(), cover_letter=pdf("Letter.pdf"), cover_letter_text="New"
            )
        self.assertFalse(File.objects.exists())
        self.assertEqual(stored_files(self.user), before)
        self.assertEqual(CoverLetter.objects.get().contents, "Before")
        application.refresh_from_db()
        self.assertEqual(application.status, Status.CLOSED)
        self.assertIsNone(application.resume_file)
        self.assertEqual(ApplicationStatusChange.objects.count(), 1)

    def test_the_latest_application_is_used(self):
        _ = self.apply(Status.CLOSED)
        latest = self.apply(Status.INTERVIEWING)
        result = self.record(resume=pdf())
        self.assertEqual(result.application_id, latest.id)

    def test_without_documents_the_job_is_only_marked_applied(self):
        result = self.record()
        self.assertTrue(result.created)
        self.assertIsNone(result.resume)
        self.assertIsNone(result.cover_letter)
        self.assertFalse(File.objects.exists())
        self.assertFalse(CoverLetter.objects.exists())

    def test_recording_twice_changes_the_status_once(self):
        _ = self.record(resume=pdf())
        again = self.record(resume=pdf())
        self.assertFalse(again.created)
        self.assertFalse(again.status_changed)
        self.assertEqual(Application.objects.filter(job=self.job).count(), 1)
        self.assertEqual(ApplicationStatusChange.objects.count(), 1)


class ValidationTests(RecordTestCase):
    def test_documents_must_be_pdfs(self):
        with self.assertRaisesMessage(RecordError, "The resume isn't a PDF."):
            _ = self.record(resume=pdf(content=b"<html>"))
        with self.assertRaisesMessage(RecordError, "The cover letter isn't a PDF."):
            _ = self.record(cover_letter=pdf(content=b""))
        self.assertFalse(Application.objects.exists())

    def test_documents_may_be_up_to_5_mb(self):
        largest = PDF + b"0" * (MAX_DOCUMENT_BYTES - len(PDF))
        result = self.record(resume=pdf(content=largest))
        assert result.resume is not None
        self.assertEqual(result.resume.size, MAX_DOCUMENT_BYTES)
        with self.assertRaisesMessage(RecordError, "The resume is larger than 5 MB."):
            _ = self.record(resume=pdf(content=largest + b"0"))
        with self.assertRaisesMessage(
            RecordError, "The cover letter is larger than 5 MB."
        ):
            _ = self.record(cover_letter=pdf(content=largest + b"0"))

    def test_the_cover_letter_text_has_a_limit(self):
        text = "x" * MAX_COVER_LETTER_CHARS
        _ = self.record(cover_letter_text=text)
        self.assertEqual(CoverLetter.objects.get().contents, text)
        with self.assertRaisesMessage(
            RecordError, "The cover letter text is longer than 20,000 characters."
        ):
            _ = self.record(cover_letter_text=text + "x")

    def test_names_are_cleaned(self):
        cases = {
            "Jane Doe - Resume.pdf": "Jane Doe - Resume.pdf",
            "../../etc/passwd": ".. .. etc passwd.pdf",
            "C:\\Users\\jane\\Resume.pdf": "C: Users jane Resume.pdf",
            "Resume\x00\x1b\n\tfinal.pdf": "Resume final.pdf",
            "  Lots   of   space  .pdf ": "Lots of space.pdf",
            "Resume": "Resume.pdf",
            "Resume.PDF": "Resume.PDF",
            "": "Resume.pdf",
            " \x00/\\ ": "Resume.pdf",
            ".pdf": "Resume.pdf",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(clean_document_name(name, "Resume.pdf"), expected)

    def test_long_names_are_cut_keeping_the_extension(self):
        cleaned = clean_document_name("a" * 300 + ".pdf", "Resume.pdf")
        self.assertEqual(len(cleaned), 255)
        self.assertTrue(cleaned.endswith("a.pdf"))
        no_extension = clean_document_name("b" * 300, "Resume.pdf")
        self.assertEqual(no_extension, "b" * 251 + ".pdf")

    def test_stored_documents_get_the_cleaned_name_and_a_default(self):
        result = self.record(resume=pdf("a/b.pdf"), cover_letter=pdf("\x00"))
        assert result.resume is not None and result.cover_letter is not None
        self.assertEqual(result.resume.name, "a b.pdf")
        self.assertEqual(result.cover_letter.name, "Cover letter.pdf")


class OwnershipTests(RecordTestCase):
    def test_other_users_jobs_are_not_found(self):
        someone = User.objects.create_user("someone@example.com", "x")
        with self.assertRaisesMessage(NoSuchJob, "No job with this ID."):
            _ = self.record(resume=pdf(), user=someone)
        with self.assertRaisesMessage(NoSuchJob, "No job with this ID."):
            _ = record_application(
                self.user,
                uuid.uuid4(),
                resume=None,
                cover_letter=None,
                cover_letter_text=None,
            )
        with self.assertRaises(NoSuchJob):
            _ = application_documents(someone, self.job.id)
        self.assertFalse(Application.objects.exists())
        self.assertFalse(File.objects.exists())

    def test_deleted_jobs_are_not_found(self):
        _ = Job.objects.filter(id=self.job.id).update(is_deleted=True)
        with self.assertRaises(NoSuchJob):
            _ = self.record(resume=pdf())

    def test_documents_are_owned_by_the_jobs_owner(self):
        result = self.record(resume=pdf(), cover_letter=pdf("Letter.pdf"))
        self.assertEqual(
            set(File.objects.values_list("user_owner", flat=True)), {self.user.id}
        )
        assert result.resume is not None
        self.assertTrue(result.resume.path.name.startswith(f"files/{self.user.id}/"))
        self.assertTrue(result.resume.path.name.endswith(".pdf"))
        self.assertEqual(read_file(result.resume), PDF)

    def test_the_admin_refuses_another_users_file(self):
        someone = User.objects.create_user("someone@example.com", "x")
        theirs = File.objects.create(user_owner=someone, name="x.pdf", path="x.pdf")
        application = self.apply(Status.APPLIED)
        application.resume_file = theirs
        with self.assertRaises(ValidationError) as caught:
            application.full_clean()
        self.assertIn("resume_file", caught.exception.message_dict)
        mine = File.objects.create(user_owner=self.user, name="y.pdf", path="y.pdf")
        application.resume_file = mine
        application.full_clean()


class AllOrNothingTests(RecordTestCase):
    def test_a_failure_after_storing_leaves_nothing_behind(self):
        application = self.apply(Status.IGNORED)
        before = stored_files(self.user)
        with (
            mock.patch.object(CoverLetter, "save", side_effect=RuntimeError("boom")),
            self.assertRaisesMessage(RuntimeError, "boom"),
        ):
            _ = self.record(
                resume=pdf(), cover_letter=pdf("Letter.pdf"), cover_letter_text="Hi"
            )
        self.assertFalse(File.objects.exists())
        self.assertEqual(stored_files(self.user), before)
        application.refresh_from_db()
        self.assertEqual(application.status, Status.IGNORED)
        self.assertIsNone(application.resume_file)
        self.assertFalse(CoverLetter.objects.exists())
        self.assertEqual(len(history(application)), 1)

    def test_a_failure_saving_the_second_file_deletes_the_first(self):
        real_save = File.save
        calls: list[int] = []

        def save_once(file: File, *args: object, **kwargs: object) -> None:
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError("storage row failed")
            real_save(file, *args, **kwargs)

        before = stored_files(self.user)
        with (
            mock.patch.object(File, "save", save_once),
            self.assertRaises(RuntimeError),
        ):
            _ = self.record(resume=pdf(), cover_letter=pdf("Letter.pdf"))
        self.assertEqual(len(calls), 2)  # the first file was stored
        self.assertFalse(File.objects.exists())
        self.assertEqual(stored_files(self.user), before)
        self.assertFalse(Application.objects.exists())


class ReplacingTests(RecordTestCase):
    def test_a_new_resume_replaces_the_link_and_keeps_the_old_file(self):
        before = stored_files(self.user)
        first = self.record(resume=pdf("One.pdf"))
        second = self.record(resume=pdf("Two.pdf"))
        assert first.resume is not None and second.resume is not None
        self.assertNotEqual(first.resume.id, second.resume.id)
        application = Application.objects.get(job=self.job)
        self.assertEqual(application.resume_file, second.resume)
        self.assertTrue(File.objects.filter(id=first.resume.id).exists())
        self.assertEqual(len(stored_files(self.user)), len(before) + 2)

    def test_a_document_left_out_keeps_its_link_and_text(self):
        first = self.record(
            resume=pdf(), cover_letter=pdf("Letter.pdf"), cover_letter_text="Dear Acme"
        )
        second = self.record(resume=pdf("New.pdf"))
        self.assertEqual(second.cover_letter, first.cover_letter)
        self.assertEqual(CoverLetter.objects.get().contents, "Dear Acme")

    def test_new_text_replaces_the_old(self):
        _ = self.record(cover_letter_text="Dear Acme")
        _ = self.record(cover_letter_text="Dear Acme team")
        self.assertEqual(CoverLetter.objects.get().contents, "Dear Acme team")

    def test_deleting_a_linked_file_only_unlinks_it(self):
        result = self.record(resume=pdf())
        assert result.resume is not None
        _ = result.resume.delete()
        application = Application.objects.get(job=self.job)
        self.assertIsNone(application.resume_file)
        self.assertEqual(application.status, Status.APPLIED)


class FileSizeTests(RecordTestCase):
    def test_stored_documents_record_their_size(self):
        result = self.record(resume=pdf())
        assert result.resume is not None
        self.assertEqual(File.objects.get(id=result.resume.id).size, len(PDF))
        self.assertEqual(file_size(result.resume), len(PDF))

    def test_older_files_fall_back_to_storage(self):
        file = File(user_owner=self.user, name="Old.pdf")
        file.path.save("old.pdf", ContentFile(b"12345"), save=False)
        file.save()
        self.assertIsNone(file.size)
        self.assertEqual(file_size(file), 5)


class ApplicationDocumentsTests(RecordTestCase):
    def test_before_and_after_recording(self):
        before = application_documents(self.user, self.job.id)
        self.assertIsNone(before.application_id)
        self.assertIsNone(before.status)
        self.assertIsNone(before.resume)
        self.assertIsNone(before.cover_letter)
        self.assertEqual(before.cover_letter_text, "")

        result = self.record(
            resume=pdf(), cover_letter=pdf("Letter.pdf"), cover_letter_text="Dear Acme"
        )
        after = application_documents(self.user, self.job.id)
        self.assertEqual(after.application_id, result.application_id)
        self.assertEqual(after.status, Status.APPLIED)
        self.assertEqual(after.resume, result.resume)
        self.assertEqual(after.cover_letter, result.cover_letter)
        self.assertEqual(after.cover_letter_text, "Dear Acme")

    def test_an_application_without_documents(self):
        application = self.apply(Status.INTERVIEWING)
        got = application_documents(self.user, self.job.id)
        self.assertEqual(got.application_id, application.id)
        self.assertEqual(got.status, Status.INTERVIEWING)
        self.assertIsNone(got.resume)
        self.assertEqual(got.cover_letter_text, "")

    def test_unknown_jobs_are_not_found(self):
        with self.assertRaisesMessage(RecordError, "No job with this ID."):
            _ = application_documents(self.user, uuid.uuid4())


class JobPageTests(RecordTestCase):
    @override
    def setUp(self) -> None:
        self.client.force_login(self.user)

    def page(self) -> str:
        url = reverse("tracker:job_detail", args=[self.job.id])
        return self.client.get(url).content.decode()

    def test_the_section_is_hidden_when_nothing_is_linked(self):
        self.assertNotIn("Application documents", self.page())
        _ = self.apply(Status.APPLIED)
        self.assertNotIn("Application documents", self.page())

    def test_the_documents_link_to_their_downloads(self):
        result = self.record(
            resume=pdf("Jane - Resume.pdf"),
            cover_letter=pdf("Jane - Letter.pdf"),
            cover_letter_text="Dear Acme,\nI'd like the job.",
        )
        assert result.resume is not None and result.cover_letter is not None
        page = self.page()
        self.assertIn("Application documents", page)
        for file in (result.resume, result.cover_letter):
            self.assertIn(file.name, page)
            download = reverse("download_file", args=[file.path.name])
            self.assertIn(f'href="{download}"', page)
            response = self.client.get(download)
            self.assertEqual(response.status_code, 200)
            # Read the download to the end: that closes the file, so the temporary
            # media folder can be deleted after the test when tests run on Windows
            # (it won't delete an open file). Don't call response.close() instead:
            # it sends request_finished, which closes the test's database connection
            # on PostgreSQL (as in CI); in-memory SQLite never really closes it.
            self.assertEqual(response.getvalue(), PDF)
        self.assertIn("I&#x27;d like the job.", page)
        self.assertNotIn("Show all", page)

    def test_a_long_letter_is_shortened_with_show_all(self):
        text = "word " * 300
        _ = self.record(cover_letter_text=text)
        page = self.page()
        self.assertIn("Show all", page)
        self.assertIn(text.strip(), page)
