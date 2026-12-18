"""The JSON shapes the API accepts and returns.

The *In schemas are request bodies for creating records; the *Patch schemas
are the same fields, all optional: only the fields a PATCH sends are changed
(a field sent as null is refused unless null is a valid value, like a salary).
Rules beyond the JSON shape (lengths, URLs, unique names, salary order) are
checked by the web app's own forms, so the API and the site agree.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from tracker.application_documents import (
    MAX_COVER_LETTER_CHARS,
    MAX_DOCUMENT_BASE64_CHARS,
    MAX_NAME_LENGTH,
)

# Application.Status and Job.WorkplaceType values (tests keep these in step).
type StatusValue = Literal[
    "applied", "responded", "interviewing", "offer", "closed", "ignored"
]
type WorkplaceValue = Literal["", "in_office", "hybrid", "remote"]
# CreationSource values: how a record was created. Read-only: the API sets
# "api" on the records it creates (the MCP server "mcp"), and request bodies
# can't change it.
type CreationSourceValue = Literal["manual", "api", "mcp"]
# Job.DescriptionFormat values (tests keep these in step).
type DescriptionFormatValue = Literal["text", "html"]
# CONTEXT_PURPOSES keys: what a context note is used for (tests keep these in
# step).
type ContextPurposeValue = Literal["application", "resume", "cover_letter"]
# A status filter: a status, "none" (not applied yet), "open" (everything but
# closed and ignored) or "all".
type StatusFilter = Literal[
    "all",
    "open",
    "none",
    "applied",
    "responded",
    "interviewing",
    "offer",
    "closed",
    "ignored",
]

MAX_PAGE_SIZE = 100


class ErrorOut(Schema):
    detail: str
    # For 422s: each invalid field's messages, e.g. {"title": ["This field is required."]}.
    errors: dict[str, list[str]] | None = None


# The error responses every endpoint can give, for the OpenAPI docs.
ERRORS: dict[int, type[ErrorOut]] = {
    401: ErrorOut,  # no access token, or a wrong, expired or revoked one
    403: ErrorOut,  # staff only
    404: ErrorOut,
    409: ErrorOut,  # clashed with a record saved at the same moment
    422: ErrorOut,  # invalid fields: see `errors`
}


class Page[T](Schema):
    count: int  # all the matching records, not just this page
    items: list[T]


class PageParams(Schema):
    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = 25
    offset: Annotated[int, Field(ge=0)] = 0


class SearchParams(PageParams):
    q: Annotated[str, Field(max_length=200)] = ""


# --- Skills ------------------------------------------------------------------------


class SkillRef(Schema):
    id: uuid.UUID
    name: str


class SkillOut(SkillRef):
    description: str
    creation_source: CreationSourceValue


class SkillIn(Schema):
    name: str
    description: str = ""


class SkillPatch(Schema):
    name: str = ""
    description: str = ""


# --- Companies ---------------------------------------------------------------------


class CompanyRef(Schema):
    id: uuid.UUID
    name: str


class CompanyOut(CompanyRef):
    website: str
    careers_url: str
    mission_statement: str
    is_staffing_agency: bool
    job_count: int  # the caller's jobs at the company (not deleted)
    date_added: datetime
    creation_source: CreationSourceValue


class CompanyIn(Schema):
    name: str
    website: str = ""
    careers_url: str = ""
    mission_statement: str = ""
    is_staffing_agency: bool = False


class CompanyPatch(Schema):
    name: str = ""
    website: str = ""
    careers_url: str = ""
    mission_statement: str = ""
    is_staffing_agency: bool = False


# --- Jobs --------------------------------------------------------------------------

COMPANY_HELP = (
    "The ID of a company (see the companies list). Give this or company_name."
)
COMPANY_NAME_HELP = (
    "The name of an existing company, matched ignoring case. Unknown names "
    + "are refused: only staff add companies. Give this or company."
)
SKILLS_HELP = (
    "Skill IDs or names (names are matched ignoring case). Unknown skills are "
    + "refused: only staff can add skills. On PATCH, replaces the job's skills."
)
SYNC_SKILLS_HELP = (
    "Skill IDs or names (names are matched ignoring case) the posting calls "
    + "for. Replaces the job's skills, including ones you chose. Unknown skills "
    + "are left out, and if none are known, or the list is empty, the job's "
    + "skills are left as they are."
)
STATUS_HELP = (
    "The job's application status. On create, leave it out for a job you "
    + "haven't applied to yet. Every change is recorded in the status history."
)


DESCRIPTION_FORMAT_HELP = (
    'How `description` is written: "text" (the default) or "html" (formatting '
    + "tags only; anything else is removed). A description sent without this "
    + "is taken as plain text."
)
SOURCE_HELP = "Set by an external app on the jobs it imports."
# The largest posting ID the database holds, and snapshot (as JSON text) kept.
MAX_SOURCE_JOB_ID = 2**63 - 1
MAX_SNAPSHOT_LENGTH = 10_000

type SourceJobId = Annotated[int, Field(ge=1, le=MAX_SOURCE_JOB_ID)]


class JobOut(Schema):
    id: uuid.UUID
    title: str
    company: CompanyRef
    posting_url: str
    location_city: str
    location_state: str
    workplace_type: WorkplaceValue
    salary_min: int | None
    salary_max: int | None
    description: str
    description_format: DescriptionFormatValue
    # The place as the posting wrote it, for jobs without a city and state.
    location_text: str
    employment_type: str
    department: str
    posted_at: datetime | None
    # Only for jobs imported by an external app (else null).
    posting_active: bool | None
    posting_closed_at: datetime | None
    source_job_id: int | None
    source_snapshot: dict[str, object] | None
    source_synced_at: datetime | None
    skills: list[SkillRef]
    status: StatusValue | None  # None: not applied yet
    date_added: datetime
    updated_at: datetime  # the latest status change, else when it was added
    creation_source: CreationSourceValue
    # The hiring system the posting link belongs to, e.g. "Greenhouse"; None
    # if there's no link or it isn't recognised.
    hiring_system: str | None


class JobIn(Schema):
    company: uuid.UUID | None = Field(default=None, description=COMPANY_HELP)
    company_name: str | None = Field(default=None, description=COMPANY_NAME_HELP)
    title: str
    posting_url: str = ""
    location_city: str = ""
    location_state: str = ""
    workplace_type: WorkplaceValue = ""
    salary_min: int | None = None
    salary_max: int | None = None
    description: str = ""
    description_format: DescriptionFormatValue = Field(
        default="text", description=DESCRIPTION_FORMAT_HELP
    )
    location_text: str = ""
    employment_type: str = ""
    department: str = ""
    posted_at: datetime | None = None
    posting_active: bool | None = Field(default=None, description=SOURCE_HELP)
    posting_closed_at: datetime | None = Field(default=None, description=SOURCE_HELP)
    source_job_id: SourceJobId | None = Field(default=None, description=SOURCE_HELP)
    source_snapshot: dict[str, object] | None = Field(
        default=None, description=SOURCE_HELP
    )
    skills: list[str] = Field(default_factory=list, description=SKILLS_HELP)
    status: StatusValue | None = Field(default=None, description=STATUS_HELP)


class JobPatch(Schema):
    company: uuid.UUID | None = Field(default=None, description=COMPANY_HELP)
    company_name: str | None = Field(default=None, description=COMPANY_NAME_HELP)
    title: str = ""
    posting_url: str = ""
    location_city: str = ""
    location_state: str = ""
    workplace_type: WorkplaceValue = ""
    salary_min: int | None = None
    salary_max: int | None = None
    description: str = ""
    description_format: DescriptionFormatValue = Field(
        default="text", description=DESCRIPTION_FORMAT_HELP
    )
    location_text: str = ""
    employment_type: str = ""
    department: str = ""
    posted_at: datetime | None = None
    skills: list[str] = Field(default_factory=list, description=SKILLS_HELP)
    status: StatusValue | None = Field(default=None, description=STATUS_HELP)


class JobSync(Schema):
    """What the job's posting says now. Each value given replaces the job's,
    including one the user edited; an empty or missing value changes nothing."""

    # Which posting this is. The job must have been imported from it, or have
    # no source yet and the same posting link.
    source_job_id: SourceJobId
    posting_url: str = ""
    title: str = ""
    description: str = ""
    description_format: DescriptionFormatValue = "html"
    location_text: str = ""
    workplace_type: WorkplaceValue = ""
    employment_type: str = ""
    department: str = ""
    posted_at: datetime | None = None
    # With posting_active, posting_closed_at is taken as given (null while open).
    posting_active: bool | None = None
    posting_closed_at: datetime | None = None
    skills: list[str] = Field(default_factory=list, description=SYNC_SKILLS_HELP)


class MeOut(Schema):
    id: uuid.UUID
    email: str
    name: str


# --- Application context -----------------------------------------------------------
# Everything an AI needs to fill in a job application and answer its questions
# for the user, in one response. Resume dates are months ("2024-03"): the
# resume records them only to the month.

MONTH_HELP = "A month, as YYYY-MM."
type Month = Annotated[str, Field(description=MONTH_HELP)]


class ProfileOut(Schema):
    first_name: str
    middle_name: str
    last_name: str
    preferred_name: str
    full_name: str  # first, middle and last name
    display_name: str  # e.g. "Bill J. Smith"
    email: str
    phone_number: str


class WorkExperienceOut(Schema):
    title: str
    employer: str  # empty for a career break, such as a sabbatical
    location: str
    start_date: Month
    end_date: Month | None  # None: they still work there
    is_current: bool
    description: str


class EducationOut(Schema):
    institution: str
    degree: str
    field_of_study: str
    start_date: Month | None
    end_date: Month | None  # when they finished, or expect to if in_progress
    in_progress: bool
    description: str


class CertificationOut(Schema):
    name: str
    issuer: str
    issued_on: Month | None  # when expected, if in_progress
    expires_on: Month | None
    in_progress: bool
    credential_id: str
    credential_url: str


class ResumeOut(Schema):
    summary: str
    skills: list[SkillRef]
    work_history: list[
        WorkExperienceOut
    ]  # current positions first, then the most recent
    education: list[EducationOut]  # most recent first
    certifications: list[CertificationOut]  # most recent first
    updated_at: datetime | None  # the summary or skills; None if never saved


USE_FOR_APPLICATION_HELP = (
    "Whether the note is given to AI filling in application forms and "
    + "answering their questions."
)
USE_FOR_RESUME_HELP = "Whether the note is given to AI writing a resume."
USE_FOR_COVER_LETTER_HELP = "Whether the note is given to AI writing a cover letter."


class ContextNoteOut(Schema):
    id: uuid.UUID
    title: str
    text: str
    use_for_application: bool = Field(description=USE_FOR_APPLICATION_HELP)
    use_for_resume: bool = Field(description=USE_FOR_RESUME_HELP)
    use_for_cover_letter: bool = Field(description=USE_FOR_COVER_LETTER_HELP)
    updated_at: datetime


# Titles of at most 200 characters, and text of at most 20,000, both required
# (checked by the Context page's form, with its messages). A new note is used
# for everything unless told otherwise; with none of the three, it's kept but
# not used.
class ContextNoteIn(Schema):
    title: str
    text: str
    use_for_application: bool = Field(
        default=True, description=USE_FOR_APPLICATION_HELP
    )
    use_for_resume: bool = Field(default=True, description=USE_FOR_RESUME_HELP)
    use_for_cover_letter: bool = Field(
        default=True, description=USE_FOR_COVER_LETTER_HELP
    )


class ContextNotePatch(Schema):
    title: str = ""
    text: str = ""
    use_for_application: bool = Field(
        default=False, description=USE_FOR_APPLICATION_HELP
    )
    use_for_resume: bool = Field(default=False, description=USE_FOR_RESUME_HELP)
    use_for_cover_letter: bool = Field(
        default=False, description=USE_FOR_COVER_LETTER_HELP
    )


CONTEXT_NOTE_TITLE_HELP = (
    "Only the notes with exactly this title (case-sensitive), to look one up "
    + "by name."
)
CONTEXT_PURPOSE_HELP = (
    "Only the notes for this: application (filling in application forms and "
    + "answering their questions), resume or cover_letter. Leave it out for "
    + "all the notes."
)


class ContextNoteParams(Schema):
    title: str = Field(default="", max_length=200, description=CONTEXT_NOTE_TITLE_HELP)
    purpose: ContextPurposeValue | None = Field(
        default=None, description=CONTEXT_PURPOSE_HELP
    )


APPLICATION_ID_HELP = (
    "The ID of one of your jobs (see the jobs list), such as the one you're "
    + "applying to: its details come back as `job`. Leave it out for no job."
)


class ApplicationContextParams(Schema):
    application_id: uuid.UUID | None = Field(
        default=None, description=APPLICATION_ID_HELP
    )
    purpose: ContextPurposeValue | None = Field(
        default=None, description=CONTEXT_PURPOSE_HELP
    )


class ApplicationContextOut(Schema):
    profile: ProfileOut
    resume: ResumeOut
    # Notes the user wrote for AI to consider (the Context page), oldest
    # first: those for `purpose`, or all of them without one.
    context: list[ContextNoteOut]
    # The job given as application_id, else None.
    job: JobOut | None
    # The purpose the notes were chosen for, as asked; None: all the notes.
    purpose: ContextPurposeValue | None


POSTING_URL_HELP = (
    "Only jobs with this posting link. Copies of a link that differ only in "
    + "tracking parameters (utm_source and the like), http or https, www., "
    + "letter case, a trailing slash, the order of query parameters or an "
    + "#anchor match. Leave it out or empty to not filter by link."
)


class JobParams(SearchParams):
    status: StatusFilter = "all"
    company: uuid.UUID | None = None
    source_job_id: SourceJobId | None = None
    posting_url: Annotated[
        str, Field(max_length=2000, description=POSTING_URL_HELP)
    ] = ""


# --- Application documents ----------------------------------------------------------


class DocumentIn(Schema):
    name: Annotated[
        str,
        Field(
            max_length=MAX_NAME_LENGTH,
            description='The file name to show, e.g. "Jane Doe - Resume.pdf".',
        ),
    ]
    content_base64: Annotated[
        str,
        Field(
            max_length=MAX_DOCUMENT_BASE64_CHARS,
            description=(
                "The PDF, base64 encoded (standard alphabet, padding allowed), "
                + "at most 5 MB once decoded."
            ),
        ),
    ]


class CoverLetterIn(DocumentIn):
    text: Annotated[
        str,
        Field(
            max_length=MAX_COVER_LETTER_CHARS,
            description=(
                "The letter as plain text, saved as the application's cover "
                + "letter. Leave it out or empty to keep the text saved before."
            ),
        ),
    ] = ""


class DocumentOut(Schema):
    id: uuid.UUID
    name: str
    size: int  # bytes
    created_at: datetime
    # Only when asked for (get_application_documents with include_content).
    content_base64: str | None = None


class ApplicationRecordOut(Schema):
    application_id: uuid.UUID
    job_id: uuid.UUID
    status: StatusValue
    status_changed: bool
    created: bool  # the job's first application was created
    resume: DocumentOut | None
    cover_letter: DocumentOut | None


class ApplicationDocumentsOut(Schema):
    application_id: uuid.UUID | None  # None: not applied yet
    status: StatusValue | None
    resume: DocumentOut | None
    cover_letter: DocumentOut | None
    cover_letter_text: str  # "" if none


class ResumeFileOut(Schema):
    name: str
    uploaded_at: datetime | None
    size: int  # bytes
    content_base64: str
