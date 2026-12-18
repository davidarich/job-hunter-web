"""Everything an AI needs to fill in job applications, or write a resume or
cover letter, for a user: their profile, their resume, the context notes they
wrote for it (all of them, or only those for one purpose) and, if asked for,
the job they're applying to."""

import uuid
from datetime import date

from django.db.models.functions import Lower

from accounts.models import User
from tracker.models import Resume
from tracker.ownership import (
    OWNER_PATHS,
    certifications_for,
    context_notes_for,
    education_for,
    work_history_for,
)

from ..schemas import (
    ApplicationContextOut,
    CertificationOut,
    ContextPurposeValue,
    EducationOut,
    ProfileOut,
    ResumeOut,
    SkillRef,
    WorkExperienceOut,
)
from . import jobs
from .context_notes import context_note_out


def month(day: date | None) -> str | None:
    """A resume date as YYYY-MM: resumes record only the month."""
    return day.strftime("%Y-%m") if day else None


def profile_out(user: User) -> ProfileOut:
    return ProfileOut(
        first_name=user.first_name,
        middle_name=user.middle_name,
        last_name=user.last_name,
        preferred_name=user.preferred_name,
        full_name=user.get_full_name(),
        display_name=user.get_display_name(),
        email=user.email,
        phone_number=user.phone_number,
    )


def resume_out(user: User) -> ResumeOut:
    """The user's resume. One they never saved reads as empty (and isn't
    created: this is only a read)."""
    resume = Resume.objects.filter(**{OWNER_PATHS[Resume]: user}).first()
    skills = (
        [
            SkillRef(id=skill.id, name=skill.name)
            for skill in resume.skills.filter(is_deleted=False).order_by(
                Lower("name"), "id"
            )
        ]
        if resume
        else []
    )
    return ResumeOut(
        summary=resume.summary if resume else "",
        skills=skills,
        work_history=[
            WorkExperienceOut(
                title=job.title,
                employer=job.employer,
                location=job.location,
                start_date=job.start_date.strftime("%Y-%m"),
                end_date=month(job.end_date),
                is_current=job.end_date is None,
                description=job.description,
            )
            for job in work_history_for(user)
        ],
        education=[
            EducationOut(
                institution=school.institution,
                degree=school.degree,
                field_of_study=school.field_of_study,
                start_date=month(school.start_date),
                end_date=month(school.end_date),
                in_progress=school.in_progress,
                description=school.description,
            )
            for school in education_for(user)
        ],
        certifications=[
            CertificationOut(
                name=cert.name,
                issuer=cert.issuer,
                issued_on=month(cert.issued_on),
                expires_on=month(cert.expires_on),
                in_progress=cert.in_progress,
                credential_id=cert.credential_id,
                credential_url=cert.credential_url,
            )
            for cert in certifications_for(user)
        ],
        updated_at=resume.updated_at if resume else None,
    )


def application_context(
    user: User,
    application_id: uuid.UUID | None = None,
    purpose: ContextPurposeValue | None = None,
) -> ApplicationContextOut:
    """The user's context, with the job `application_id` if given: one of
    their own jobs (not deleted), else a 404. With `purpose`, only the context
    notes for it; without, all of them."""
    job = jobs.job_detail(user, application_id) if application_id else None
    return ApplicationContextOut(
        profile=profile_out(user),
        resume=resume_out(user),
        context=[context_note_out(note) for note in context_notes_for(user, purpose)],
        job=job,
        purpose=purpose,
    )
