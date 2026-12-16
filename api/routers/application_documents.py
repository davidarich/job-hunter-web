"""Recording a job application with the documents sent, and reading them back."""

import uuid

from django.http import HttpRequest
from ninja import Query, Router, Schema

from ..auth import TokenAuth, api_user
from ..schemas import (
    ERRORS,
    ApplicationDocumentsOut,
    ApplicationRecordOut,
    CoverLetterIn,
    DocumentIn,
)
from ..services import application_documents

router = Router(tags=["Jobs"])


class ApplicationRecordIn(Schema):
    resume: DocumentIn | None = None
    cover_letter: CoverLetterIn | None = None


class ApplicationDocumentsParams(Schema):
    include_content: bool = False


@router.post(
    "/{job_id}/application/record",
    response={200: ApplicationRecordOut, **ERRORS},
    auth=TokenAuth("jobs:update"),
)
def record_application(
    request: HttpRequest, job_id: uuid.UUID, payload: ApplicationRecordIn
) -> ApplicationRecordOut:
    """Record that you applied to one of your jobs, after submitting the
    application: the resume and cover letter PDFs sent (base64, at most 5 MB
    each) are saved in your files and linked to the job's application, the
    cover letter's text is saved, and the job is marked applied.

    A job already further along (responded, interviewing, offer) keeps its
    status; a closed job is refused (422) and nothing is changed. A document
    left out, or empty cover letter text, keeps what was recorded before. It
    all happens or none of it does."""
    return application_documents.record_application(
        api_user(request), job_id, payload.resume, payload.cover_letter
    )


@router.get(
    "/{job_id}/application/documents",
    response={200: ApplicationDocumentsOut, **ERRORS},
    auth=TokenAuth("jobs:read"),
)
def get_application_documents(
    request: HttpRequest, job_id: uuid.UUID, params: Query[ApplicationDocumentsParams]
) -> ApplicationDocumentsOut:
    """The resume and cover letter recorded with the job's (latest)
    application, and the cover letter's text; null and empty if it hasn't
    been applied to. `include_content=true` adds each PDF as base64."""
    return application_documents.application_documents(
        api_user(request), job_id, params.include_content
    )
