"""The documents sent with a job application, and recording the application.

When the person has submitted an application on the employer's site, an MCP
client records it in one call: the resume and cover letter PDFs they sent are
stored as the user's files and linked to the job's application, the cover
letter's text is saved, and the job is marked applied. It all happens or none
of it does: rows are written in one transaction, and files written to storage
are deleted again if anything fails.

The application is the job's latest one, as for set_job_status().
"""

import contextlib
import re
import unicodedata
import uuid
from dataclasses import dataclass

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models.fields.files import FieldFile

from accounts.models import User

from .jobs import set_job_status
from .models import Application, CoverLetter, File, Job
from .ownership import jobs_for

Status = Application.Status

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024  # 5 MiB per PDF
MAX_COVER_LETTER_CHARS = 20_000
# base64 of MAX_DOCUMENT_BYTES is 4 * ceil(5_242_880 / 3) = 6_990_508 characters.
MAX_DOCUMENT_BASE64_CHARS = 7_000_000
MAX_MCP_REQUEST_BYTES = 16 * 1024 * 1024  # both documents + JSON overhead

MAX_NAME_LENGTH = 255  # File.name's max_length
PDF_SIGNATURE = b"%PDF-"
PDF_EXTENSION = ".pdf"

NO_SUCH_JOB = "No job with this ID."
CLOSED_JOB = "This job is closed, so it can't be applied to."
TEXT_TOO_LONG = (
    f"The cover letter text is longer than {MAX_COVER_LETTER_CHARS:,} characters."
)

# Statuses recording an application moves to applied; any other status but
# closed is left as it is (a status never moves backwards).
TO_APPLIED: frozenset[str | None] = frozenset({None, Status.IGNORED})


class RecordError(Exception):
    """Why an application couldn't be recorded (shown to the user as is)."""


class NoSuchJob(RecordError):
    """The job doesn't exist, is deleted or isn't the user's."""

    def __init__(self) -> None:
        super().__init__(NO_SUCH_JOB)


@dataclass(frozen=True)
class Document:
    name: str  # display name, e.g. "Jane Doe - Resume.pdf"
    content: bytes  # the PDF


@dataclass(frozen=True)
class RecordResult:
    application_id: uuid.UUID
    job_id: uuid.UUID
    status: str
    status_changed: bool
    created: bool  # the job's first application was created
    resume: File | None  # the linked files, including links kept from before
    cover_letter: File | None


@dataclass(frozen=True)
class DocumentsResult:
    """The job's latest application's documents (all None or empty if the
    job hasn't been applied to)."""

    application_id: uuid.UUID | None
    status: str | None
    resume: File | None
    cover_letter: File | None
    cover_letter_text: str


@dataclass(frozen=True)
class CheckedDocument:
    name: str  # cleaned
    content: bytes


def clean_document_name(name: str, default: str) -> str:
    """`name` as a safe display name ending in .pdf: no path separators or
    control characters, whitespace collapsed, at most MAX_NAME_LENGTH
    characters (the extension kept); `default` if nothing is left."""
    name = "".join(
        " " if char in "/\\" or unicodedata.category(char) == "Cc" else char
        for char in name
    )
    name = re.sub(r"\s+", " ", name).strip()
    if not name.lower().endswith(PDF_EXTENSION):
        name += PDF_EXTENSION
    stem, extension = name[: -len(PDF_EXTENSION)], name[-len(PDF_EXTENSION) :]
    stem = stem[: MAX_NAME_LENGTH - len(extension)].rstrip()
    if not stem:
        return default
    return stem + extension


def check_document(
    document: Document, label: str, default_name: str
) -> CheckedDocument:
    """`document`, checked and with its name cleaned; `label` names it in
    errors ("resume" or "cover letter")."""
    if not document.content.startswith(PDF_SIGNATURE):
        raise RecordError(f"The {label} isn't a PDF.")
    if len(document.content) > MAX_DOCUMENT_BYTES:
        raise RecordError(f"The {label} is larger than 5 MB.")
    return CheckedDocument(
        clean_document_name(document.name, default_name), document.content
    )


def latest_application(job: Job) -> Application | None:
    """The job's latest application: the one its status is read from."""
    return Application.objects.filter(job=job).order_by("-created_at").first()


def store_document(owner: User, document: CheckedDocument, stored: list[str]) -> File:
    """Save `document` as one of `owner`'s files, adding its storage name to
    `stored` as soon as it's written (before the row is)."""
    file = File(user_owner=owner, name=document.name, size=len(document.content))
    # file_upload_path() picks a random name; only the extension is kept.
    file.path.save("document.pdf", ContentFile(document.content), save=False)
    stored.append(file.path.name)
    file.save()
    return file


def delete_stored(names: list[str]) -> None:
    """Delete files written to storage, ignoring failures (best effort)."""
    for name in names:
        # The error that caused the cleanup matters more than this one.
        with contextlib.suppress(Exception):
            default_storage.delete(name)


def record_application(
    user: User,
    job_id: uuid.UUID,
    *,
    resume: Document | None,
    cover_letter: Document | None,
    cover_letter_text: str | None,
) -> RecordResult:
    """Record that `user` applied to one of their jobs, with the documents
    they sent.

    The job is marked applied if it hasn't been applied to or was ignored; a
    job further along keeps its status, and a closed one is refused. A
    document that's sent replaces the application's link to the one before
    (which stays in the user's files); one that isn't keeps its link. Text of
    None keeps the cover letter's text.
    """
    checked_resume = check_document(resume, "resume", "Resume.pdf") if resume else None
    checked_letter = (
        check_document(cover_letter, "cover letter", "Cover letter.pdf")
        if cover_letter
        else None
    )
    if (
        cover_letter_text is not None
        and len(cover_letter_text) > MAX_COVER_LETTER_CHARS
    ):
        raise RecordError(TEXT_TOO_LONG)

    stored: list[str] = []
    try:
        with transaction.atomic():
            # Locking the job serialises two recordings of it (a double
            # click), so they can't both create its first application.
            job = (
                jobs_for(user).select_for_update(of=("self",)).filter(id=job_id).first()
            )
            if job is None:
                raise NoSuchJob
            application = latest_application(job)
            previous_status = application.status if application else None
            if previous_status == Status.CLOSED:
                raise RecordError(CLOSED_JOB)

            status_changed = previous_status in TO_APPLIED
            created = application is None
            if status_changed:
                _ = set_job_status(job, Status.APPLIED)
                application = latest_application(job)
            assert application is not None

            if checked_resume is not None:
                application.resume_file = store_document(
                    job.user_owner, checked_resume, stored
                )
            if checked_letter is not None:
                application.cover_letter_file = store_document(
                    job.user_owner, checked_letter, stored
                )
            if checked_resume is not None or checked_letter is not None:
                # Not the status: no status history entry.
                application.save(
                    update_fields=["resume_file", "cover_letter_file", "updated_at"]
                )
            if cover_letter_text is not None:
                _ = CoverLetter.objects.update_or_create(
                    application=application,
                    defaults={"contents": cover_letter_text},
                )
    except BaseException:
        delete_stored(stored)
        raise

    return RecordResult(
        application_id=application.id,
        job_id=job.id,
        status=application.status,
        status_changed=status_changed,
        created=created,
        resume=application.resume_file,
        cover_letter=application.cover_letter_file,
    )


def application_documents(user: User, job_id: uuid.UUID) -> DocumentsResult:
    """The documents recorded with the latest application to one of `user`'s
    jobs."""
    job = jobs_for(user).filter(id=job_id).first()
    if job is None:
        raise NoSuchJob
    application = (
        Application.objects.filter(job=job)
        .select_related("resume_file", "cover_letter_file")
        .order_by("-created_at")
        .first()
    )
    if application is None:
        return DocumentsResult(None, None, None, None, "")
    letter = CoverLetter.objects.filter(application=application).first()
    return DocumentsResult(
        application_id=application.id,
        status=application.status,
        resume=application.resume_file,
        cover_letter=application.cover_letter_file,
        cover_letter_text=letter.contents if letter else "",
    )


def read_stored(field: FieldFile) -> bytes:
    """A file field's contents, read through storage."""
    with field.open("rb") as handle:
        return b"".join(handle.chunks())


def read_file(file: File) -> bytes:
    """A file's contents, read through storage."""
    return read_stored(file.path)


def file_size(file: File) -> int:
    """A file's size in bytes: the saved size, or storage's for older files."""
    return file.size if file.size is not None else file.path.size
