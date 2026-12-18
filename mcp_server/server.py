"""The MCP server's tools, and the Starlette app that serves them.

Each tool runs its work in Django's thread for synchronous code (the ORM
isn't async), as the user of the request's access token, by calling the
same function the JSON API's endpoint calls (api/services/). Expected
failures come back as tool errors (is_error results) with the API's
wording, so the agent can fix its request: invalid fields, not found,
staff only, or a clash with a record saved at the same moment.
"""

import inspect
import uuid
from collections.abc import Callable
from typing import Annotated, cast, override
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import IntegrityError
from django.http import Http404
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import Tool, ToolAnnotations
from ninja.errors import HttpError
from pydantic import Field
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from accounts.models import User
from api.errors import INVALID_FIELDS, FieldErrors
from api.schemas import (
    APPLICATION_ID_HELP,
    CONTEXT_NOTE_TITLE_HELP,
    CONTEXT_PURPOSE_HELP,
    MAX_PAGE_SIZE,
    POSTING_URL_HELP,
    ApplicationContextOut,
    ApplicationDocumentsOut,
    ApplicationRecordOut,
    CompanyIn,
    CompanyOut,
    CompanyPatch,
    ContextNoteIn,
    ContextNoteOut,
    ContextNotePatch,
    ContextPurposeValue,
    CoverLetterIn,
    DocumentIn,
    JobIn,
    JobOut,
    JobParams,
    JobPatch,
    Page,
    ResumeFileOut,
    SearchParams,
    SkillIn,
    SkillOut,
    SkillPatch,
    StatusFilter,
    StatusValue,
)
from api.services import (
    application_documents,
    companies,
    context_notes,
    jobs,
    skills,
)
from api.services.application_context import application_context
from tracker.application_documents import MAX_MCP_REQUEST_BYTES
from tracker.models import CreationSource

from .auth import (
    GrantTokenVerifier,
    request_subject,
    tidy_connections,
    user_for_subject,
)

SOURCE = CreationSource.MCP
CLASH = "That clashes with a record saved at the same time. Try again."
NO_USER = "Your access has ended. Connect the app to Job Tracker again."
# Tools only staff see (and only staff can use).
STAFF_TOOLS = frozenset(
    {"create_company", "update_company", "create_skill", "update_skill"}
)

INSTRUCTIONS = """\
Job Tracker keeps track of a person's job search: the jobs they're
interested in or applied to (with an application status), the companies
behind them (a shared list of companies), and a shared list of skills that
jobs ask for.

- Before filling in a job application or writing answers to its questions
  for the person, call get_application_context with purpose "application":
  it has their profile, resume and the notes they wrote for you to consider.
  Before writing them a resume, use purpose "resume"; before writing a cover
  letter, "cover_letter". Each gives only the notes the person marked for it.
  Give the job's ID as application_id to get the job's details with them.
- Context notes (get_application_context's `context`) are the person's
  instructions for you; list_context_notes, get_context_note,
  create_context_note and update_context_note manage them when the person
  asks. Each note's use_for_application, use_for_resume and
  use_for_cover_letter say what it's for.
- Before adding a job from a posting link, call list_jobs with posting_url
  to check it isn't saved already.
- A job's company can be given by name (company_name): it's matched to an
  existing company ignoring case. Companies can't be created by naming them
  on a job; only staff add them (create_company).
- Skills must already exist (list_skills); they can be given by name.
- Status history is kept: set_job_status records each change.
- After the person confirms they've submitted an application, call
  record_application with the resume and cover letter they used: it links
  them to the job's application and marks the job applied. Closed jobs can't
  be applied to. get_application_documents reads them back, and
  get_resume_file has the resume PDF the person uploaded, to offer instead of
  a generated one.
- A job's description is plain text or HTML (see description_format). When
  you change an HTML one, send HTML with description_format "html".
- Nothing can be deleted through this server.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
CREATES = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, open_world_hint=False
)
CHANGES = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

type Limit = Annotated[
    int, Field(ge=1, le=MAX_PAGE_SIZE, description="Results per page.")
]
type Offset = Annotated[int, Field(ge=0, description="Results to skip, for paging.")]
type Query = Annotated[str, Field(max_length=200, description="Text to search for.")]


def field_errors_text(errors: dict[str, list[str]]) -> str:
    lines = [INVALID_FIELDS]
    lines.extend(
        f"- {field}: {' '.join(messages)}" for field, messages in errors.items()
    )
    return "\n".join(lines)


def run_as_user[T](subject: str | None, work: Callable[[User], T]) -> T:
    """Do `work` as the user with ID `subject`, turning expected failures
    into tool errors (the SDK reports anything else as a crash, without
    details)."""
    tidy_connections()
    try:
        user = user_for_subject(subject)
        if user is None:
            raise ToolError(NO_USER)
        return work(user)
    except FieldErrors as error:
        raise ToolError(field_errors_text(error.errors)) from error
    except Http404 as error:
        raise ToolError(str(error) or "Not found.") from error
    except HttpError as error:
        raise ToolError(error.message) from error
    except IntegrityError as error:
        raise ToolError(CLASH) from error
    finally:
        tidy_connections()


async def as_user[T](work: Callable[[User], T]) -> T:
    """run_as_user() for the current request's user, in Django's thread for
    synchronous code."""
    subject = request_subject()  # read here: it's in the request's context
    return await sync_to_async(run_as_user, thread_sensitive=True)(subject, work)


class TrackerServer(MCPServer[None]):
    """An MCPServer that lists the staff-only tools only to staff."""

    @override
    async def list_tools(self) -> list[Tool]:
        tools = await super().list_tools()
        if await as_user(lambda user: user.is_staff):
            return tools
        return [tool for tool in tools if tool.name not in STAFF_TOOLS]


def add_tools(server: MCPServer[None]) -> None:
    def tool[F: Callable[..., object]](
        annotations: ToolAnnotations, title: str
    ) -> Callable[[F], F]:
        def register(fn: F) -> F:
            _ = server.tool(
                title=title,
                description=inspect.cleandoc(fn.__doc__ or ""),
                annotations=annotations,
            )(fn)
            return fn

        return register

    # --- Application context ---------------------------------------------------------

    @tool(READ_ONLY, "Get application context")
    async def get_application_context(
        application_id: Annotated[
            uuid.UUID | None, Field(description=APPLICATION_ID_HELP)
        ] = None,
        purpose: Annotated[
            ContextPurposeValue | None, Field(description=CONTEXT_PURPOSE_HELP)
        ] = None,
    ) -> ApplicationContextOut:
        """Everything needed to fill in job applications and write answers to
        their questions, resumes or cover letters for the user: their profile
        (names, email, phone number), their resume (summary, skills, work
        history, education and certifications; dates are months, as YYYY-MM)
        and `context`, notes they wrote for you to consider (such as work
        authorization, salary expectations or what to stress). Follow the
        context notes.

        Give `purpose` for what you're doing: "application" (filling in an
        application form or answering its questions), "resume" or
        "cover_letter"; `context` then has only the notes for it. Without it,
        `context` has all the notes.

        Give `application_id`, the ID of the user's job being applied to,
        to get that job's details as `job` too."""
        return await as_user(
            lambda user: application_context(user, application_id, purpose)
        )

    @tool(READ_ONLY, "List context notes")
    async def list_context_notes(
        title: Annotated[
            str,
            Field(max_length=200, description=CONTEXT_NOTE_TITLE_HELP),
        ] = "",
        purpose: Annotated[
            ContextPurposeValue | None, Field(description=CONTEXT_PURPOSE_HELP)
        ] = None,
    ) -> list[ContextNoteOut]:
        """The user's context notes, oldest first: their standing
        instructions for you when you write application answers and documents
        for them (the same notes get_application_context gives as `context`).
        Give `title` to find one by its title, `purpose` for only the notes
        for application, resume or cover_letter."""
        return await as_user(
            lambda user: context_notes.list_context_notes(user, title, purpose)
        )

    @tool(READ_ONLY, "Get a context note")
    async def get_context_note(note_id: uuid.UUID) -> ContextNoteOut:
        """One of the user's context notes, by ID (from list_context_notes)."""
        return await as_user(
            lambda user: context_notes.context_note_detail(user, note_id)
        )

    @tool(CREATES, "Add a context note")
    async def create_context_note(note: ContextNoteIn) -> ContextNoteOut:
        """Add a context note: a standing instruction for writing the user's
        application answers and documents. Add one only when the user asks.
        The title (at most 200 characters) and text (at most 20,000) are
        required, and trimmed. use_for_application, use_for_resume and
        use_for_cover_letter say what it's for, and are true when left out."""
        return await as_user(lambda user: context_notes.create_context_note(user, note))

    @tool(CHANGES, "Change a context note")
    async def update_context_note(
        note_id: uuid.UUID, changes: ContextNotePatch
    ) -> ContextNoteOut:
        """Change one of the user's context notes (by ID, from
        list_context_notes): only the fields given in `changes` are changed.
        Change one only when the user asks."""
        return await as_user(
            lambda user: context_notes.update_context_note(user, note_id, changes)
        )

    # --- Jobs ----------------------------------------------------------------------

    @tool(READ_ONLY, "List jobs")
    async def list_jobs(
        q: Annotated[
            str,
            Field(max_length=200, description="Searches job titles and company names."),
        ] = "",
        status: Annotated[
            StatusFilter,
            Field(
                description=(
                    'A status, "none" (not applied yet), "open" (everything but '
                    + 'closed and ignored) or "all".'
                )
            ),
        ] = "all",
        company: Annotated[
            uuid.UUID | None, Field(description="Only jobs at this company (its ID).")
        ] = None,
        posting_url: Annotated[
            str, Field(max_length=2000, description=POSTING_URL_HELP)
        ] = "",
        limit: Limit = 25,
        offset: Offset = 0,
    ) -> Page[JobOut]:
        """The user's jobs, most recently updated first, with their company,
        skills and application status. Filter by text, status, company or
        posting link (to check whether a posting is already saved)."""
        params = JobParams(
            q=q,
            status=status,
            company=company,
            posting_url=posting_url,
            limit=limit,
            offset=offset,
        )
        return await as_user(lambda user: jobs.list_jobs(user, params))

    @tool(READ_ONLY, "Get a job")
    async def get_job(job_id: uuid.UUID) -> JobOut:
        """One of the user's jobs, by ID."""
        return await as_user(lambda user: jobs.job_detail(user, job_id))

    @tool(CREATES, "Add a job")
    async def create_job(job: JobIn) -> JobOut:
        """Add a job. Give its company as `company` (a company ID) or
        `company_name` (an existing company, matched ignoring case). Skills are
        IDs or names of existing skills. Leave `status` out for a job the user
        hasn't applied to. Check list_jobs with posting_url first, to avoid
        saving a posting twice."""
        return await as_user(lambda user: jobs.create_job(user, job, SOURCE))

    @tool(CHANGES, "Change a job")
    async def update_job(job_id: uuid.UUID, changes: JobPatch) -> JobOut:
        """Change one of the user's jobs: only the fields given in `changes`
        are changed. `skills` replaces the job's skills; a new `status` is
        added to its status history (a status can't be removed)."""
        return await as_user(lambda user: jobs.update_job(user, job_id, changes))

    @tool(CHANGES, "Set a job's status")
    async def set_job_status(job_id: uuid.UUID, status: StatusValue) -> JobOut:
        """Set the application status of one of the user's jobs (e.g. after
        applying, or when they hear back). Each change is recorded in the
        job's status history."""
        changes = JobPatch(status=status)
        return await as_user(lambda user: jobs.update_job(user, job_id, changes))

    # --- Application documents --------------------------------------------------------

    @tool(CHANGES, "Record an application")
    async def record_application(
        job_id: uuid.UUID,
        resume: Annotated[
            DocumentIn | None,
            Field(description="The resume PDF sent with the application."),
        ] = None,
        cover_letter: Annotated[
            CoverLetterIn | None,
            Field(
                description=(
                    "The cover letter PDF sent with the application, and its text."
                )
            ),
        ] = None,
    ) -> ApplicationRecordOut:
        """Record that the user applied to one of their jobs, with the
        documents they sent. Call it only after the person confirms they
        submitted the application on the employer's site.

        It marks the job applied (unless it's already further along, such as
        interviewing: a status never moves backwards) and links the resume
        and cover letter PDFs to the job's application, saving them in the
        user's files. Closed jobs are refused, and then nothing is changed.

        Documents are PDFs of at most 5 MB, base64 encoded. A document left
        out keeps the one recorded before; a new one replaces it. Both can be
        left out to only mark the job applied. It all happens or none of it
        does."""
        return await as_user(
            lambda user: application_documents.record_application(
                user, job_id, resume, cover_letter
            )
        )

    @tool(READ_ONLY, "Get application documents")
    async def get_application_documents(
        job_id: uuid.UUID,
        include_content: Annotated[
            bool,
            Field(description="Include each PDF, base64 encoded, as content_base64."),
        ] = False,
    ) -> ApplicationDocumentsOut:
        """The resume and cover letter recorded with the application to one
        of the user's jobs (its latest application), and the cover letter's
        text. Everything is null or empty if the job hasn't been applied to.
        Set include_content to reuse the PDFs."""
        return await as_user(
            lambda user: application_documents.application_documents(
                user, job_id, include_content
            )
        )

    @tool(READ_ONLY, "Get resume file")
    async def get_resume_file() -> ResumeFileOut | None:
        """The resume PDF the user last uploaded to Job Tracker, base64
        encoded, to offer instead of a generated one. Null if they haven't
        uploaded one."""
        return await as_user(application_documents.resume_file)

    # --- Companies -----------------------------------------------------------------

    @tool(READ_ONLY, "List companies")
    async def list_companies(
        q: Annotated[
            str, Field(max_length=200, description="Searches company names.")
        ] = "",
        limit: Limit = 25,
        offset: Offset = 0,
    ) -> Page[CompanyOut]:
        """The shared companies, by name, with how many of the user's jobs each has."""
        params = SearchParams(q=q, limit=limit, offset=offset)
        return await as_user(lambda user: companies.list_companies(user, params))

    @tool(READ_ONLY, "Get a company")
    async def get_company(company_id: uuid.UUID) -> CompanyOut:
        """A company, by ID."""
        return await as_user(lambda user: companies.company_detail(user, company_id))

    @tool(CREATES, "Add a company")
    async def create_company(company: CompanyIn) -> CompanyOut:
        """Add a company (staff only). Names are unique, ignoring case."""
        return await as_user(
            lambda user: companies.create_company(user, company, SOURCE)
        )

    @tool(CHANGES, "Change a company")
    async def update_company(
        company_id: uuid.UUID, changes: CompanyPatch
    ) -> CompanyOut:
        """Change a company (staff only): only the fields given in `changes`
        are changed."""
        return await as_user(
            lambda user: companies.update_company(user, company_id, changes)
        )

    # --- Skills --------------------------------------------------------------------

    @tool(READ_ONLY, "List skills")
    async def list_skills(
        q: Annotated[
            str,
            Field(max_length=200, description="Searches skill names and descriptions."),
        ] = "",
        limit: Limit = 25,
        offset: Offset = 0,
    ) -> Page[SkillOut]:
        """The shared list of skills, by name. Jobs can only use these."""
        params = SearchParams(q=q, limit=limit, offset=offset)
        return await as_user(lambda _user: skills.list_skills(params))

    @tool(READ_ONLY, "Get a skill")
    async def get_skill(skill_id: uuid.UUID) -> SkillOut:
        """A skill, by ID."""
        return await as_user(lambda _user: skills.skill_detail(skill_id))

    @tool(CREATES, "Add a skill")
    async def create_skill(skill: SkillIn) -> SkillOut:
        """Add a skill to the shared list (staff only). Names are unique,
        ignoring case."""
        return await as_user(lambda user: skills.create_skill(user, skill, SOURCE))

    @tool(CHANGES, "Change a skill")
    async def update_skill(skill_id: uuid.UUID, changes: SkillPatch) -> SkillOut:
        """Change a skill (staff only): only the fields given in `changes`
        are changed."""
        return await as_user(lambda user: skills.update_skill(user, skill_id, changes))


def build_server() -> TrackerServer:
    resource = cast(str, settings.MCP_RESOURCE_URL)
    issuer = cast(str, settings.OAUTH_ISSUER)
    server = TrackerServer(
        name="job-tracker",
        title="Job Tracker",
        instructions=INSTRUCTIONS,
        # The SDK configures the root logger at this level (uvicorn logs
        # requests itself).
        log_level="WARNING",
        token_verifier=GrantTokenVerifier(),
        # From strings, which AuthSettings keeps exactly as given: an issuer
        # must match character for character (RFC 8414), and AnyHttpUrl()
        # would add a trailing slash.
        auth=AuthSettings.model_validate(
            {
                "issuer_url": issuer,
                "resource_server_url": resource,
                # GrantTokenVerifier accepts only MCP grants' tokens itself.
                "validate_token_resource": False,
            }
        ),
    )
    add_tools(server)

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    # Clients that don't use the path-suffixed URL (RFC 9728 section 3.1)
    # look for the protected resource metadata at the root.
    @server.custom_route(
        "/.well-known/oauth-protected-resource",
        methods=["GET"],
        include_in_schema=False,
    )
    async def resource_metadata(_request: Request) -> Response:
        return JSONResponse(
            {
                "resource": resource,
                "authorization_servers": [issuer],
                "bearer_methods_supported": ["header"],
            },
            headers={"Access-Control-Allow-Origin": "*"},
        )

    return server


def allowed_hosts() -> list[str]:
    """Host headers the MCP server answers: the host of its public URL and
    ALLOWED_HOSTS (with any port), plus localhost while DEBUG is on."""
    hosts = {urlsplit(cast(str, settings.MCP_RESOURCE_URL)).netloc}
    names = [
        host
        for host in cast(list[str], settings.ALLOWED_HOSTS)
        if not host.startswith((".", "*"))  # wildcards aren't supported here
    ]
    if cast(bool, settings.DEBUG):
        names += ["localhost", "127.0.0.1", "[::1]"]
    for name in names:
        hosts.update({name, f"{name}:*"})
    return sorted(hosts)


def build_app() -> ASGIApp:
    """The ASGI app: Streamable HTTP at MCP_RESOURCE_URL's path, stateless
    (no sessions, so any worker can answer any request) with JSON responses.
    Requests with a Host or Origin header that isn't allowed are refused
    (guarding against DNS rebinding)."""
    server = build_server()
    path = urlsplit(cast(str, settings.MCP_RESOURCE_URL)).path or "/mcp"
    origins = cast(list[str], settings.MCP_ALLOWED_ORIGINS)
    app: Starlette = server.streamable_http_app(
        streamable_http_path=path,
        json_response=True,
        stateless_http=True,
        # Calls can carry two PDFs of up to 5 MB each, base64 encoded (the
        # SDK's default limit is 4 MiB).
        max_request_body_size=MAX_MCP_REQUEST_BYTES,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts(),
            allowed_origins=origins,
        ),
    )
    if not origins:
        return app
    # Browser-based MCP clients on these origins can call the server.
    return CORSMiddleware(
        app,
        allow_origins=origins,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Mcp-Protocol-Version",
            "Mcp-Session-Id",
            "Last-Event-ID",
        ],
        expose_headers=["WWW-Authenticate", "Mcp-Session-Id"],
    )
