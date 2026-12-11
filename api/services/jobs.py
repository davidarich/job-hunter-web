"""A user's jobs: list, read, create and change, including their status, and
update from the posting they were imported from."""

import json
import uuid
from datetime import datetime
from typing import cast

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch, QuerySet
from django.db.models.functions import Lower
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from accounts.models import User
from tracker.forms import make_job_form
from tracker.jobs import (
    STATUS_ALL,
    JobFilters,
    job_list,
    latest_status_of,
    set_job_status,
)
from tracker.models import Company, CreationSource, Job
from tracker.ownership import active_companies, active_skills, jobs_for
from tracker.posting_urls import posting_url_key
from tracker.richtext import sanitize_html

from ..errors import FieldErrors, form_data, form_errors
from ..paging import page_of
from ..schemas import (
    MAX_SNAPSHOT_LENGTH,
    CompanyRef,
    CreationSourceValue,
    DescriptionFormatValue,
    JobIn,
    JobOut,
    JobParams,
    JobPatch,
    JobSync,
    Page,
    SkillRef,
    StatusValue,
    WorkplaceValue,
)

type FormValues = dict[str, str | list[str]]

NO_COMPANY = "Give company (a company ID) or company_name."
WRONG_POSTING = "This job didn't come from that posting."
# The job fields a sync replaces with the posting's value.
SYNCED_TEXT = (
    "title",
    "description",
    "location_text",
    "workplace_type",
    "employment_type",
    "department",
)
# The source fields only an import sets (the API's JobIn).
SOURCE_FIELDS = ("posting_active", "posting_closed_at", "source_job_id")


def with_skills(jobs: QuerySet[Job]) -> QuerySet[Job]:
    return jobs.select_related("company").prefetch_related(
        Prefetch("skills", queryset=active_skills().order_by(Lower("name")))
    )


def job_out(job: Job) -> JobOut:
    """A job from job_list(), which annotates its status and last update."""
    return JobOut(
        id=job.id,
        title=job.title,
        company=CompanyRef(id=job.company.id, name=job.company.name),
        posting_url=job.posting_url,
        location_city=job.location_city,
        location_state=job.location_state,
        workplace_type=cast(WorkplaceValue, job.workplace_type),
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        description=job.description,
        description_format=cast(DescriptionFormatValue, job.description_format),
        location_text=job.location_text,
        employment_type=job.employment_type,
        department=job.department,
        posted_at=job.posted_at,
        posting_active=job.posting_active,
        posting_closed_at=job.posting_closed_at,
        source_job_id=job.source_job_id,
        source_snapshot=job.source_snapshot,
        source_synced_at=job.source_synced_at,
        skills=[SkillRef(id=skill.id, name=skill.name) for skill in job.skills.all()],
        status=cast(StatusValue | None, latest_status_of(job)),
        date_added=job.date_added,
        updated_at=cast(datetime, vars(job)["last_updated"]),
        creation_source=cast(CreationSourceValue, job.creation_source),
        hiring_system=system.name if (system := job.hiring_system) else None,
    )


def get_job(user: User, job_id: uuid.UUID) -> Job:
    """One of `user`'s jobs (anyone else's is a 404, as if it didn't exist)."""
    jobs = with_skills(job_list(user, JobFilters(status=STATUS_ALL)))
    job = jobs.filter(id=job_id).first()
    if job is None:
        raise Http404("No job with this ID.")
    return job


def resolve_skills(entries: list[str], *, ignore_unknown: bool = False) -> list[str]:
    """The IDs of the skills named by ID or name (ignoring case), in order,
    without repeats; unknown skills are refused, since only staff add skills
    (or left out, with `ignore_unknown`)."""
    found: list[str] = []
    unknown: list[str] = []
    skills = active_skills()
    for entry in entries:
        text = entry.strip()
        try:
            skill = skills.filter(id=uuid.UUID(text)).first()
        except ValueError:
            skill = None
        skill = skill or skills.filter(name__iexact=text).first()
        if skill is None:
            unknown.append(text)
        elif str(skill.id) not in found:
            found.append(str(skill.id))
    if unknown and not ignore_unknown:
        raise FieldErrors(
            {
                "skills": [
                    "Unknown skills: "
                    + ", ".join(unknown)
                    + ". Only staff can add skills."
                ]
            }
        )
    return found


def resolve_company(company_id: uuid.UUID | None, company_name: str | None) -> Company:
    """The company a request names, by ID or by name (ignoring case). Companies
    are shared and added by staff only, so an unknown one is refused, never
    created."""
    if company_id is not None and company_name is not None:
        raise FieldErrors({"company": ["Give company or company_name, not both."]})
    companies = active_companies()
    if company_id is not None:
        company = companies.filter(id=company_id).first()
        if company is None:
            raise FieldErrors({"company": ["There is no company with this ID."]})
        return company
    name = (company_name or "").strip()
    if not name:
        raise FieldErrors({"company": [NO_COMPANY]})
    company = companies.filter(name__iexact=name).first()
    if company is None:
        raise FieldErrors(
            {
                "company_name": [
                    f"Unknown company: {name}. Only staff can add companies."
                ]
            }
        )
    return company


def job_values(payload: JobIn | JobPatch) -> FormValues:
    """The job form values a request sends (for a PATCH, only the fields it
    sent). The company, skills and status are handled separately."""
    values: FormValues = {
        "title": payload.title,
        "posting_url": payload.posting_url,
        "location_city": payload.location_city,
        "location_state": payload.location_state,
        "workplace_type": payload.workplace_type,
        "salary_min": "" if payload.salary_min is None else str(payload.salary_min),
        "salary_max": "" if payload.salary_max is None else str(payload.salary_max),
        "description": payload.description,
        "location_text": payload.location_text,
        "employment_type": payload.employment_type,
        "department": payload.department,
        "posted_at": "" if payload.posted_at is None else payload.posted_at.isoformat(),
    }
    if isinstance(payload, JobIn):
        return values
    return {k: v for k, v in values.items() if k in payload.model_fields_set}


def current_values(job: Job) -> FormValues:
    """`job` as job form values, the starting point for a PATCH."""
    return {
        "company": str(job.company.id),
        "title": job.title,
        "posting_url": job.posting_url,
        "location_city": job.location_city,
        "location_state": job.location_state,
        "workplace_type": job.workplace_type,
        "salary_min": "" if job.salary_min is None else str(job.salary_min),
        "salary_max": "" if job.salary_max is None else str(job.salary_max),
        "description": job.description,
        "location_text": job.location_text,
        "employment_type": job.employment_type,
        "department": job.department,
        "posted_at": "" if job.posted_at is None else job.posted_at.isoformat(),
        "skills": [str(skill.id) for skill in job.skills.all()],
    }


def with_posting_url(jobs: QuerySet[Job], url: str) -> QuerySet[Job]:
    """The `jobs` whose posting link is the same posting as `url`, comparing
    posting_url_key()s, so tracking parameters, a trailing slash, www. and
    the like don't matter."""
    key = posting_url_key(url)
    if not key:
        return jobs.none()
    # Only links on the same site can match; narrow to those in the database.
    host = key.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    candidates = (
        jobs.filter(posting_url__icontains=host)
        .select_related(None)  # job_list() joins the company; not needed here
        .only("id", "posting_url")
    )
    matches = [job.id for job in candidates if posting_url_key(job.posting_url) == key]
    return jobs.filter(id__in=matches)


def save_job(
    user: User,
    data: FormValues,
    job: Job | None = None,
    source: CreationSource | None = None,
    extra: dict[str, object] | None = None,
) -> Job:
    """Validate and save a job with the web app's form; a new job is owned by
    `user` and marked with `source`. `extra` sets fields the form doesn't have."""
    form = make_job_form(form_data(data), job)
    if job is None:
        form.instance.user_owner = user
        if source is not None:
            form.instance.creation_source = source
    for name, value in (extra or {}).items():
        setattr(form.instance, name, value)
    if not form.is_valid():
        raise FieldErrors(form_errors(form))
    return form.save()


def list_jobs(user: User, params: JobParams) -> Page[JobOut]:
    """`user`'s jobs, most recently updated first, filtered by `params`."""
    filters = JobFilters(
        query=params.q.strip(), status=params.status, company=params.company
    )
    jobs = job_list(user, filters)
    if params.source_job_id is not None:
        jobs = jobs.filter(source_job_id=params.source_job_id)
    if posting_url := params.posting_url.strip():
        jobs = with_posting_url(jobs, posting_url)
    return page_of(with_skills(jobs), params, job_out)


def job_detail(user: User, job_id: uuid.UUID) -> JobOut:
    return job_out(get_job(user, job_id))


def create_job(user: User, payload: JobIn, source: CreationSource) -> JobOut:
    """Add a job at a company, given by ID or by (existing) `company_name`."""
    snapshot = payload.source_snapshot
    if snapshot is not None and len(json.dumps(snapshot)) > MAX_SNAPSHOT_LENGTH:
        raise FieldErrors(
            {
                "source_snapshot": [
                    f"Send at most {MAX_SNAPSHOT_LENGTH} characters of JSON."
                ]
            }
        )
    extra: dict[str, object] = {
        "description_format": payload.description_format,
        "source_snapshot": snapshot,
        **{name: getattr(payload, name) for name in SOURCE_FIELDS},
    }
    with transaction.atomic():
        company = resolve_company(payload.company, payload.company_name)
        data: FormValues = {
            **job_values(payload),
            "company": str(company.id),
            "skills": resolve_skills(payload.skills),
        }
        job = save_job(user, data, source=source, extra=extra)
        if payload.status is not None:
            _ = set_job_status(job, payload.status)
    return job_detail(user, job.id)


def update_job(user: User, job_id: uuid.UUID, payload: JobPatch) -> JobOut:
    """Change one of `user`'s jobs; only the fields sent are changed.
    `skills` replaces the job's skills; a new `status` is added to its
    history."""
    job = get_job(user, job_id)
    sent = payload.model_fields_set
    if "status" in sent and payload.status is None:
        raise FieldErrors({"status": ["A job's status can't be removed."]})
    with transaction.atomic():
        data = current_values(job) | job_values(payload)
        if sent & {"company", "company_name"}:
            company = resolve_company(
                payload.company if "company" in sent else None,
                payload.company_name if "company_name" in sent else None,
            )
            data["company"] = str(company.id)
        if "skills" in sent:
            data["skills"] = resolve_skills(payload.skills)
        extra: dict[str, object] = {}
        if sent & {"description", "description_format"}:
            extra["description_format"] = payload.description_format
        _ = save_job(user, data, job, extra=extra)
        if payload.status is not None:
            _ = set_job_status(job, payload.status)
    return job_detail(user, job_id)


def sync_values(payload: JobSync) -> dict[str, object]:
    """The job fields a sync changes: those the posting gives a value for."""
    values: dict[str, object] = {}
    for name in SYNCED_TEXT:
        text = cast(str, getattr(payload, name)).strip()
        if name == "description" and payload.description_format == "html":
            text = str(sanitize_html(text)).strip()
        if text:
            values[name] = text
    if "description" in values:
        values["description_format"] = payload.description_format
    if payload.posted_at is not None:
        values["posted_at"] = payload.posted_at
    if payload.posting_active is not None:
        values["posting_active"] = payload.posting_active
        values["posting_closed_at"] = (
            None if payload.posting_active else payload.posting_closed_at
        )
    return values


def sync_job(user: User, job_id: uuid.UUID, payload: JobSync) -> JobOut:
    """Replace one of `user`'s jobs' posting details with the posting's current
    ones, including any the user edited. A job with no source yet (added by
    hand) is linked to the posting first, if it has the same posting link.
    The posting's skills replace the job's, if it gives any that are known."""
    job = jobs_for(user).filter(id=job_id).first()
    if job is None:
        raise Http404("No job with this ID.")
    values = sync_values(payload)
    if job.source_job_id is None:
        key = posting_url_key(payload.posting_url)
        if not key or posting_url_key(job.posting_url) != key:
            raise HttpError(409, WRONG_POSTING)
        values["source_job_id"] = payload.source_job_id
    elif job.source_job_id != payload.source_job_id:
        raise HttpError(409, WRONG_POSTING)
    values["source_synced_at"] = timezone.now()
    for name, value in values.items():
        setattr(job, name, value)
    try:
        # Only what changes: the rest of the job isn't this request's concern.
        job.clean_fields(
            exclude={f.name for f in Job._meta.fields if f.name not in values}
        )
    except ValidationError as error:
        raise FieldErrors(error.message_dict) from None
    # Skills the web app doesn't know (or has since deleted) are left out: a
    # posting's skills come from another app's list, and one missing shouldn't
    # fail the sync. With none known, the job keeps its skills.
    skills = resolve_skills(payload.skills, ignore_unknown=True)
    with transaction.atomic():
        job.save(update_fields=list(values))
        if skills:
            job.skills.set(active_skills().filter(id__in=skills))
    return job_detail(user, job.id)
