"""The user's jobs: list, read, create and change, including their status."""

import uuid

from django.http import HttpRequest
from ninja import Query, Router

from tracker.models import CreationSource

from ..auth import TokenAuth, api_user
from ..schemas import ERRORS, JobIn, JobOut, JobParams, JobPatch, JobSync, Page
from ..services import jobs

router = Router(tags=["Jobs"])


@router.get("", response={200: Page[JobOut], **ERRORS}, auth=TokenAuth("jobs:read"))
def list_jobs(request: HttpRequest, params: Query[JobParams]) -> Page[JobOut]:
    """Your jobs, most recently updated first. `q` searches job titles and
    company names; `status`, `company` and `posting_url` (the same posting
    as this link, e.g. to check whether a posting is already saved) filter."""
    return jobs.list_jobs(api_user(request), params)


@router.get("/{job_id}", response={200: JobOut, **ERRORS}, auth=TokenAuth("jobs:read"))
def get_job_detail(request: HttpRequest, job_id: uuid.UUID) -> JobOut:
    return jobs.job_detail(api_user(request), job_id)


@router.post("", response={201: JobOut, **ERRORS}, auth=TokenAuth("jobs:create"))
def create_job(request: HttpRequest, payload: JobIn) -> tuple[int, JobOut]:
    """Add a job at a company, given by `company` (its ID) or `company_name`
    (an existing company; only staff can add companies)."""
    return 201, jobs.create_job(api_user(request), payload, CreationSource.API)


@router.patch(
    "/{job_id}", response={200: JobOut, **ERRORS}, auth=TokenAuth("jobs:update")
)
def update_job(request: HttpRequest, job_id: uuid.UUID, payload: JobPatch) -> JobOut:
    """Change one of your jobs; only the fields sent are changed. `skills`
    replaces the job's skills; a new `status` is added to its history."""
    return jobs.update_job(api_user(request), job_id, payload)


@router.post(
    "/{job_id}/sync",
    response={200: JobOut, **ERRORS},
    auth=TokenAuth("jobs:sync"),
)
def sync_job(request: HttpRequest, job_id: uuid.UUID, payload: JobSync) -> JobOut:
    """Update a job from the posting it was imported from. Each value sent
    replaces the job's, including one you edited; empty ones change nothing."""
    return jobs.sync_job(api_user(request), job_id, payload)
