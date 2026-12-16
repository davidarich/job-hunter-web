"""Recording an application with its documents, and reading them back.

The documents travel as base64 (see DocumentIn); the rules are in
tracker/application_documents.py. A job that isn't the user's is a 404, and
any other reason the application can't be recorded (a closed job, a file
that isn't a PDF or is too large) a 422 with the reason as its message.
"""

import base64
import binascii
import uuid
from typing import cast

from django.http import Http404
from ninja.errors import HttpError

from accounts.models import User
from api.schemas import (
    ApplicationDocumentsOut,
    ApplicationRecordOut,
    CoverLetterIn,
    DocumentIn,
    DocumentOut,
    ResumeFileOut,
    StatusValue,
)
from tracker import application_documents as documents
from tracker.models import File
from tracker.ownership import resume_for


def decode(document: DocumentIn, label: str) -> documents.Document:
    """`document` with its content decoded; `label` names it in errors."""
    try:
        content = base64.b64decode(document.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HttpError(422, f"The {label} isn't valid base64.") from None
    return documents.Document(name=document.name, content=content)


def encode(content: bytes) -> str:
    return base64.b64encode(content).decode("ascii")


def document_out(
    file: File | None, include_content: bool = False
) -> DocumentOut | None:
    if file is None:
        return None
    return DocumentOut(
        id=file.id,
        name=file.name,
        size=documents.file_size(file),
        created_at=file.created_at,
        content_base64=encode(documents.read_file(file)) if include_content else None,
    )


def record_application(
    user: User,
    job_id: uuid.UUID,
    resume: DocumentIn | None,
    cover_letter: CoverLetterIn | None,
) -> ApplicationRecordOut:
    resume_document = decode(resume, "resume") if resume else None
    letter_document = decode(cover_letter, "cover letter") if cover_letter else None
    # Empty text (or no cover letter) keeps the text saved before.
    text = cover_letter.text if cover_letter and cover_letter.text else None
    try:
        result = documents.record_application(
            user,
            job_id,
            resume=resume_document,
            cover_letter=letter_document,
            cover_letter_text=text,
        )
    except documents.NoSuchJob as error:
        raise Http404(str(error)) from None
    except documents.RecordError as error:
        raise HttpError(422, str(error)) from None
    return ApplicationRecordOut(
        application_id=result.application_id,
        job_id=result.job_id,
        status=cast(StatusValue, result.status),
        status_changed=result.status_changed,
        created=result.created,
        resume=document_out(result.resume),
        cover_letter=document_out(result.cover_letter),
    )


def application_documents(
    user: User, job_id: uuid.UUID, include_content: bool = False
) -> ApplicationDocumentsOut:
    try:
        result = documents.application_documents(user, job_id)
    except documents.NoSuchJob as error:
        raise Http404(str(error)) from None
    return ApplicationDocumentsOut(
        application_id=result.application_id,
        status=cast(StatusValue | None, result.status),
        resume=document_out(result.resume, include_content),
        cover_letter=document_out(result.cover_letter, include_content),
        cover_letter_text=result.cover_letter_text,
    )


def resume_file(user: User) -> ResumeFileOut | None:
    """The resume PDF `user` last uploaded, or None if they haven't."""
    resume = resume_for(user)
    if not resume.file:
        return None
    content = documents.read_stored(resume.file)
    return ResumeFileOut(
        name=resume.file_name or "Resume.pdf",
        uploaded_at=resume.file_uploaded_at,
        size=len(content),
        content_base64=encode(content),
    )
