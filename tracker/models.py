import uuid
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import PurePath
from typing import TYPE_CHECKING, ClassVar, cast, override

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models, transaction
from django.db.models import F
from django.db.models.expressions import OrderBy
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.safestring import SafeString

from accounts.models import User

from .hiring_systems import HiringSystem, detect_hiring_system
from .richtext import sanitize_html

# The user model's app label and name, for foreign keys (settings are untyped).
USER_MODEL = cast(str, settings.AUTH_USER_MODEL)

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


class CreationSource(models.TextChoices):
    """How a record was created, for records the JSON API and the MCP server
    can create too."""

    MANUAL = "manual", "Manual"  # by the user in the app (or the admin)
    API = "api", "API"  # through the JSON API (api/)
    MCP = "mcp", "MCP"  # by an AI agent through the MCP server (mcp_server/)


def creation_source_field() -> models.CharField[str]:
    """The creation_source field. It's set by the app, never from user input:
    not editable, so model forms leave it out; forms keep the Manual default,
    and the API sets API when it creates a record."""
    return models.CharField(
        max_length=10,
        choices=CreationSource.choices,
        default=CreationSource.MANUAL,
        editable=False,
        help_text="How the record was created. Set by the app, not by users.",
    )


class Company(models.Model):
    """A company jobs can be at. Companies are shared by all users (they have no
    owner) and managed by staff only, like skills. Jobs and contacts are owned
    by users (see tracker/ownership.py)."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    name: models.CharField[str] = models.CharField(max_length=200)
    website: models.URLField[str] = models.URLField(blank=True)
    # Where the company lists its open roles; often a long hiring-system link.
    careers_url: models.URLField[str] = models.URLField(max_length=500, blank=True)
    is_staffing_agency: models.BooleanField[bool] = models.BooleanField(default=False)
    mission_statement: models.TextField[str] = models.TextField(blank=True)
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    # When it was soft-deleted (for the Recently deleted page); cleared on restore.
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    date_added: models.DateTimeField[datetime] = models.DateTimeField(auto_now_add=True)
    creation_source: models.CharField[str] = creation_source_field()

    class Meta:
        ordering: ClassVar[list[str]] = ["name"]
        verbose_name_plural: ClassVar[str] = "companies"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            # One company per name, ignoring case. Deleted companies don't
            # count, so a deleted company's name can be used again.
            models.UniqueConstraint(
                Lower("name"),
                condition=models.Q(is_deleted=False),
                name="tracker_company_name_ci_unique",
                violation_error_message="A company with this name already exists.",
            ),
        ]

    @override
    def __str__(self) -> str:
        return self.name


class Contact(models.Model):
    """A person at a company. Contacts are private to the user who added them."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.ForeignKey[User] = models.ForeignKey(
        USER_MODEL, on_delete=models.CASCADE, related_name="contacts"
    )
    company: models.ForeignKey[Company] = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="contacts"
    )
    name: models.CharField[str] = models.CharField(max_length=200)
    email: models.EmailField[str] = models.EmailField(blank=True)
    phone_number: models.CharField[str] = models.CharField(max_length=30, blank=True)
    linkedin_url: models.URLField[str] = models.URLField(
        "LinkedIn profile URL", blank=True
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["name"]

    @override
    def __str__(self) -> str:
        return f"{self.name} ({self.company})"


class Skill(models.Model):
    """A skill a job can call for, e.g. Python or Kubernetes.

    Skills are shared by all users (they have no owner), so every user picks
    from the same list.
    """

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    name: models.CharField[str] = models.CharField(max_length=100)
    description: models.TextField[str] = models.TextField(blank=True)
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    # When it was soft-deleted (for the Recently deleted page); cleared on restore.
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    creation_source: models.CharField[str] = creation_source_field()
    # The reverse of SkillAlias.skill.
    aliases: ClassVar["RelatedManager[SkillAlias]"]

    class Meta:
        ordering: ClassVar[list[str]] = ["name"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            # One skill per name, ignoring case ("Python" and "python" are the
            # same). Deleted skills don't count, so their names can be used again.
            models.UniqueConstraint(
                Lower("name"),
                condition=models.Q(is_deleted=False),
                name="tracker_skill_name_ci_unique",
                violation_error_message="A skill with this name already exists.",
            ),
        ]

    @override
    def __str__(self) -> str:
        return self.name


SKILL_ALIAS_MAX_LENGTH = 100


class SkillAlias(models.Model):
    """Another name for a skill, e.g. "k8s" for Kubernetes.

    Aliases are shared like skills. Each is unique ignoring case across all
    skills, so an alias identifies one skill.
    """

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    skill: models.ForeignKey[Skill] = models.ForeignKey(
        Skill, on_delete=models.CASCADE, related_name="aliases"
    )
    alias: models.CharField[str] = models.CharField(max_length=SKILL_ALIAS_MAX_LENGTH)

    class Meta:
        ordering: ClassVar[list[str]] = ["alias"]
        verbose_name_plural: ClassVar[str] = "skill aliases"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                Lower("alias"),
                name="tracker_skillalias_alias_ci_unique",
                violation_error_message="An alias with this name already exists.",
            ),
        ]

    @override
    def __str__(self) -> str:
        return f"{self.alias} ({self.skill})"


class Job(models.Model):
    """A job a user tracks, at a shared company. Jobs are roots of ownership:
    applications, cover letters and status changes belong to the user who owns
    their job."""

    class WorkplaceType(models.TextChoices):
        IN_OFFICE = "in_office", "In office"
        HYBRID = "hybrid", "Hybrid"
        REMOTE = "remote", "Remote"

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.ForeignKey[User] = models.ForeignKey(
        USER_MODEL, on_delete=models.CASCADE, related_name="jobs"
    )
    company: models.ForeignKey[Company] = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="jobs"
    )
    skills: models.ManyToManyField[Skill, "Job"] = models.ManyToManyField(
        Skill, blank=True, related_name="jobs"
    )

    class DescriptionFormat(models.TextChoices):
        TEXT = "text", "Plain text"
        HTML = "html", "HTML"

    title: models.CharField[str] = models.CharField(max_length=500)
    posting_url: models.URLField[str] = models.URLField(max_length=2000, blank=True)
    location_city: models.CharField[str] = models.CharField(
        "city", max_length=100, blank=True
    )
    location_state: models.CharField[str] = models.CharField(
        "state / region",
        max_length=100,
        blank=True,
        help_text="State, province or country, e.g. WA, Ontario or Germany.",
    )
    workplace_type: models.CharField[str] = models.CharField(
        max_length=20,
        choices=WorkplaceType.choices,
        blank=True,
        help_text="Leave blank if the posting doesn't say.",
    )
    description: models.TextField[str] = models.TextField(blank=True)
    # How `description` is written. HTML is sanitized when saved and again when
    # shown (tracker/richtext.py).
    description_format: models.CharField[str] = models.CharField(
        max_length=10,
        choices=DescriptionFormat.choices,
        default=DescriptionFormat.TEXT,
        editable=False,
    )
    # The place as the posting wrote it, e.g. "Draper, UT (Hybrid)".
    location_text: models.CharField[str] = models.CharField(
        "location as posted", max_length=500, blank=True
    )
    employment_type: models.CharField[str] = models.CharField(
        max_length=100, blank=True
    )
    department: models.CharField[str] = models.CharField(max_length=200, blank=True)
    posted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        "posted", null=True, blank=True
    )
    # The rest is set only for jobs imported by an external app. None for
    # posting_active means the job didn't come from there.
    posting_active: models.BooleanField[bool | None] = models.BooleanField(
        null=True, editable=False
    )
    posting_closed_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, editable=False
    )
    source_job_id: models.BigIntegerField[int | None] = models.BigIntegerField(
        null=True, editable=False, db_index=True
    )
    # What the importing app had when the job was imported.
    source_snapshot: models.JSONField[dict[str, object] | None] = models.JSONField(
        null=True, editable=False
    )
    source_synced_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, editable=False
    )
    salary_min: models.PositiveIntegerField[int | None] = models.PositiveIntegerField(
        null=True, blank=True
    )
    salary_max: models.PositiveIntegerField[int | None] = models.PositiveIntegerField(
        null=True, blank=True
    )
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    # When it was soft-deleted (for the Recently deleted page); cleared on restore.
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    date_added: models.DateTimeField[datetime] = models.DateTimeField(auto_now_add=True)
    creation_source: models.CharField[str] = creation_source_field()

    class Meta:
        ordering: ClassVar[list[str]] = ["-date_added"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(
                    salary_max__isnull=True,
                    salary_min__isnull=True,
                    salary_min__lte=models.F("salary_max"),
                    _connector=models.Q.OR,
                ),
                name="tracker_job_salary_range_valid",
                violation_error_message="Minimum salary can't exceed maximum salary.",
            ),
        ]

    @override
    def __str__(self) -> str:
        return f"{self.title} at {self.company}"

    @property
    def hiring_system(self) -> HiringSystem | None:
        """The hiring system the posting link belongs to, if it's recognised
        (tracker/hiring_systems.py)."""
        return detect_hiring_system(self.posting_url) if self.posting_url else None

    @property
    def location(self) -> str:
        """City and state for display, e.g. "Seattle, WA"; else the location as
        the posting wrote it; blank if none is set."""
        parts = (self.location_city, self.location_state)
        return ", ".join(part for part in parts if part) or self.location_text

    @property
    def description_html(self) -> SafeString:
        """An HTML description, sanitized for a page."""
        return sanitize_html(self.description)


class Application(models.Model):
    class Status(models.TextChoices):
        APPLIED = "applied"
        RESPONDED = "responded"
        INTERVIEWING = "interviewing"
        OFFER = "offer"
        CLOSED = "closed"
        # The user decided not to pursue the job (it was never applied for).
        IGNORED = "ignored"

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    job: models.ForeignKey[Job] = models.ForeignKey(
        Job, on_delete=models.CASCADE, related_name="applications"
    )
    status: models.CharField[str] = models.CharField(
        max_length=20, choices=Status.choices, default=Status.APPLIED
    )
    created_at: models.DateTimeField[datetime] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[datetime] = models.DateTimeField(auto_now=True)
    # The resume and cover letter PDFs sent with the application (recorded by
    # tracker.application_documents). Deleting a file only unlinks it. A
    # linked file must be owned by the job's owner.
    resume_file: "models.ForeignKey[File | None]" = models.ForeignKey(
        "File",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    cover_letter_file: "models.ForeignKey[File | None]" = models.ForeignKey(
        "File",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["-created_at"]

    @override
    def __str__(self) -> str:
        return f"{self.job} ({self.Status(self.status).label})"

    @override
    def clean(self) -> None:
        """Linked files must belong to the job's owner."""
        super().clean()
        # The raw foreign keys, from the instance's fields (no query needed).
        fields = cast(dict[str, object], vars(self))
        if fields.get("job_id") is None:
            return  # the missing job is reported by full_clean()
        owner = self.job.user_owner
        errors: dict[str, str] = {}
        for field in ("resume_file", "cover_letter_file"):
            if fields.get(f"{field}_id") is None:
                continue
            file = cast(File, getattr(self, field))
            if file.user_owner != owner:
                errors[field] = "The file must belong to the job's owner."
        if errors:
            raise ValidationError(errors)

    @override
    def save(
        self,
        *,
        force_insert: bool = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        """Save, recording an ApplicationStatusChange when the status is new or changed.

        Bulk operations such as QuerySet.update() bypass save() and so are not
        recorded; change statuses through save() to keep the history complete.
        """
        if update_fields is not None:
            update_fields = list(update_fields)
        status_may_change = update_fields is None or "status" in update_fields
        with transaction.atomic(using=using):
            previous_status: str | None = None
            if status_may_change and not self._state.adding:
                previous_status = (
                    Application.objects.using(using)
                    .filter(id=self.id)
                    .values_list("status", flat=True)
                    .first()
                )
            super().save(
                force_insert=force_insert,
                force_update=force_update,
                using=using,
                update_fields=update_fields,
            )
            if status_may_change and self.status != previous_status:
                _ = ApplicationStatusChange.objects.using(using).create(
                    application=self, status=self.status
                )


class ApplicationStatusChange(models.Model):
    """A status an application entered, and when: its full history is kept so
    past days can be reported on (e.g. the dashboard's status chart)."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    application: models.ForeignKey[Application] = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="status_changes"
    )
    status: models.CharField[str] = models.CharField(
        max_length=20, choices=Application.Status.choices
    )
    changed_at: models.DateTimeField[datetime] = models.DateTimeField(
        default=timezone.now, db_index=True
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["changed_at"]
        get_latest_by: ClassVar[str] = "changed_at"

    @override
    def __str__(self) -> str:
        label = Application.Status(self.status).label
        return f"{self.application}: {label} on {self.changed_at:%Y-%m-%d %H:%M}"


class CoverLetter(models.Model):
    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    application: models.OneToOneField[Application] = models.OneToOneField(
        Application, on_delete=models.CASCADE, related_name="cover_letter"
    )
    contents: models.TextField[str] = models.TextField()

    @override
    def __str__(self) -> str:
        return f"Cover letter for {self.application.job}"


def file_upload_path(instance: "File", filename: str) -> str:
    """Store uploads as files/<owner's id>/<random id>.<extension>.

    A random name keeps the original filename (and so anything guessable) out
    of the path, and avoids clashes; the display name is kept in File.name.
    """
    extension = PurePath(filename).suffix.lower()
    return f"files/{instance.user_owner.id}/{uuid.uuid4().hex}{extension}"


class File(models.Model):
    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.ForeignKey[User] = models.ForeignKey(
        USER_MODEL, on_delete=models.CASCADE, related_name="files"
    )
    name: models.CharField[str] = models.CharField(max_length=255)
    # Stored as a path relative to MEDIA_ROOT (the uploads folder). Files are
    # only served by tracker.views.download_file, which checks ownership.
    path: models.FileField = models.FileField(
        upload_to=file_upload_path, max_length=500
    )
    created_at: models.DateTimeField[datetime] = models.DateTimeField(auto_now_add=True)
    # The size in bytes, saved with the file by tracker.application_documents
    # (so reading it needs no storage request). Older files have none.
    size: models.PositiveBigIntegerField[int | None] = models.PositiveBigIntegerField(
        null=True, blank=True
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["name"]

    @override
    def __str__(self) -> str:
        return self.name


# --- Resume ------------------------------------------------------------------------
# Each user has one resume (summary and skills) and any number of work history,
# education and certification entries. Like companies and files, these are
# roots of ownership: each has a user_owner.


def resume_upload_path(instance: "Resume", _filename: str) -> str:
    """Store uploaded resumes as resumes/<user id>/<random id>.pdf.

    A random name keeps the original file name (shown to the user, and kept
    in Resume.file_name) out of the path. Files are only served by
    tracker.resume_views.resume_file, which serves the user's own.
    """
    return f"resumes/{instance.user_owner.id}/{uuid.uuid4().hex}.pdf"


class Resume(models.Model):
    """A user's resume summary and skills, and the last resume PDF they
    uploaded to fill it in from. The entries are separate models."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.OneToOneField[User] = models.OneToOneField(
        USER_MODEL, on_delete=models.CASCADE, related_name="resume"
    )
    summary: models.TextField[str] = models.TextField(blank=True)
    skills: models.ManyToManyField[Skill, "Resume"] = models.ManyToManyField(
        Skill, blank=True, related_name="resumes"
    )
    updated_at: models.DateTimeField[datetime] = models.DateTimeField(auto_now=True)
    # The last uploaded resume PDF (each upload replaces the one before).
    file: models.FileField = models.FileField(
        upload_to=resume_upload_path, max_length=500, blank=True
    )
    file_name: models.CharField[str] = models.CharField(max_length=255, blank=True)
    file_uploaded_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )

    @override
    def __str__(self) -> str:
        return f"Resume of {self.user_owner}"


def check_date_range(start: date | None, end: date | None, end_field: str) -> None:
    """An entry can't end before it starts."""
    if start and end and end < start:
        raise ValidationError({end_field: "This can't be before the start date."})


class ResumeEntry(models.Model):
    """Fields shared by work history, education and certification entries."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.ForeignKey[User] = models.ForeignKey(
        USER_MODEL, on_delete=models.CASCADE, related_name="%(class)s_entries"
    )
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    # When it was soft-deleted (for the Recently deleted page); cleared on restore.
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )

    class Meta:
        abstract: ClassVar[bool] = True


class WorkExperience(ResumeEntry):
    """A position in the user's work history. No end date means it's current;
    no employer means a career break (a sabbatical, medical leave...)."""

    title: models.CharField[str] = models.CharField("Job title", max_length=200)
    # Optional, for career breaks like a sabbatical or medical leave.
    employer: models.CharField[str] = models.CharField(max_length=200, blank=True)
    location: models.CharField[str] = models.CharField(max_length=200, blank=True)
    start_date: models.DateField[date] = models.DateField()
    end_date: models.DateField[date | None] = models.DateField(null=True, blank=True)
    description: models.TextField[str] = models.TextField(blank=True)

    class Meta(ResumeEntry.Meta):
        # Current positions first, then the most recent.
        ordering: ClassVar[list[str | OrderBy]] = [
            F("end_date").desc(nulls_first=True),
            "-start_date",
        ]
        verbose_name: ClassVar[str] = "work experience"
        verbose_name_plural: ClassVar[str] = "work history"

    @override
    def clean(self) -> None:
        check_date_range(self.start_date, self.end_date, "end_date")

    @override
    def __str__(self) -> str:
        return f"{self.title} at {self.employer}" if self.employer else self.title


class Education(ResumeEntry):
    """A school, degree or course of study."""

    institution: models.CharField[str] = models.CharField(max_length=200)
    degree: models.CharField[str] = models.CharField(max_length=200, blank=True)
    field_of_study: models.CharField[str] = models.CharField(max_length=200, blank=True)
    start_date: models.DateField[date | None] = models.DateField(null=True, blank=True)
    end_date: models.DateField[date | None] = models.DateField(null=True, blank=True)
    # Still studying: end_date (if any) is when they expect to finish.
    in_progress: models.BooleanField[bool] = models.BooleanField(
        "Still in progress", default=False
    )
    description: models.TextField[str] = models.TextField(blank=True)

    class Meta(ResumeEntry.Meta):
        ordering: ClassVar[list[str | OrderBy]] = [
            F("end_date").desc(nulls_first=True),
            F("start_date").desc(nulls_last=True),
        ]
        verbose_name_plural: ClassVar[str] = "education"

    @override
    def clean(self) -> None:
        check_date_range(self.start_date, self.end_date, "end_date")

    @override
    def __str__(self) -> str:
        return self.institution


class Certification(ResumeEntry):
    """A certification or license, e.g. AWS Solutions Architect."""

    name: models.CharField[str] = models.CharField(max_length=200)
    issuer: models.CharField[str] = models.CharField(
        "Issuing organization", max_length=200, blank=True
    )
    issued_on: models.DateField[date | None] = models.DateField(
        "Issue date", null=True, blank=True
    )
    expires_on: models.DateField[date | None] = models.DateField(
        "Expiration date", null=True, blank=True
    )
    # Still working towards it: issued_on (if any) is when they expect to finish.
    in_progress: models.BooleanField[bool] = models.BooleanField(
        "In progress", default=False
    )
    credential_id: models.CharField[str] = models.CharField(
        "Credential ID", max_length=200, blank=True
    )
    credential_url: models.URLField[str] = models.URLField("Credential URL", blank=True)

    class Meta(ResumeEntry.Meta):
        ordering: ClassVar[list[str | OrderBy]] = [
            F("issued_on").desc(nulls_last=True),
            "name",
        ]

    @override
    def clean(self) -> None:
        check_date_range(self.issued_on, self.expires_on, "expires_on")

    @override
    def __str__(self) -> str:
        return self.name


# --- Application context -----------------------------------------------------------
# Notes a user writes for AI to consider when it fills in application questions
# and writes their resumes and cover letters (e.g. work authorization, salary
# expectations, what they want to stress). Given out, with the profile and
# resume, by the API's /application-context endpoint; each note says which of
# those it's for.

# What a context note can be used for (the API's `purpose`), and the field
# that says whether it is.
CONTEXT_PURPOSES: dict[str, str] = {
    "application": "use_for_application",
    "resume": "use_for_resume",
    "cover_letter": "use_for_cover_letter",
}


class ContextNote(models.Model):
    """One titled note of a user's application context."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.ForeignKey[User] = models.ForeignKey(
        USER_MODEL, on_delete=models.CASCADE, related_name="context_notes"
    )
    title: models.CharField[str] = models.CharField(max_length=200)
    text: models.TextField[str] = models.TextField()
    # Where the note is given to AI (see CONTEXT_PURPOSES). With none, it's
    # kept but not used.
    use_for_application: models.BooleanField[bool] = models.BooleanField(default=True)
    use_for_resume: models.BooleanField[bool] = models.BooleanField(default=True)
    use_for_cover_letter: models.BooleanField[bool] = models.BooleanField(default=True)
    created_at: models.DateTimeField[datetime] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[datetime] = models.DateTimeField(auto_now=True)
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    # When it was soft-deleted (for the Recently deleted page); cleared on restore.
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["created_at", "id"]

    @override
    def __str__(self) -> str:
        return self.title


class NavCategory(models.Model):
    """A subheading in the side panel that NavLinks are listed under. Shared by
    all users and managed by staff only."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    name: models.CharField[str] = models.CharField(max_length=50)
    # Lowest first; categories with the same number sort by name.
    order: models.PositiveSmallIntegerField[int] = models.PositiveSmallIntegerField(
        default=0
    )
    enabled: models.BooleanField[bool] = models.BooleanField(default=True)
    # Hides the category, with all its links, from users who aren't staff.
    staff_only: models.BooleanField[bool] = models.BooleanField(default=False)
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    creation_source: models.CharField[str] = creation_source_field()

    class Meta:
        ordering: ClassVar[list[str]] = ["order", "name"]
        verbose_name: ClassVar[str] = "navigation category"
        verbose_name_plural: ClassVar[str] = "navigation categories"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                Lower("name"),
                condition=models.Q(is_deleted=False),
                name="tracker_navcategory_name_ci_unique",
                violation_error_message="A category with this name already exists.",
            ),
        ]

    @override
    def __str__(self) -> str:
        return self.name


class NavLink(models.Model):
    """A link in the side panel, added by staff and shown to all users."""

    class LinkType(models.TextChoices):
        INTERNAL = "internal", "Internal (shown inside the app)"
        EXTERNAL = "external", "External (opens in a new tab)"

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    name: models.CharField[str] = models.CharField(max_length=50)
    url: models.URLField[str] = models.URLField(
        "URL", max_length=500, validators=[URLValidator(schemes=["http", "https"])]
    )
    category: models.ForeignKey[NavCategory] = models.ForeignKey(
        NavCategory, on_delete=models.PROTECT, related_name="links"
    )
    link_type: models.CharField[str] = models.CharField(
        "type", max_length=8, choices=LinkType.choices, default=LinkType.EXTERNAL
    )
    # Hidden from users who aren't staff (as is any link in a staff-only category).
    staff_only: models.BooleanField[bool] = models.BooleanField(default=False)
    # Lowest first within the category; the same number sorts by name.
    order: models.PositiveSmallIntegerField[int] = models.PositiveSmallIntegerField(
        default=0
    )
    # Soft delete: hidden everywhere in the app (still visible in the admin).
    is_deleted: models.BooleanField[bool] = models.BooleanField(
        default=False, db_index=True
    )
    deleted_at: models.DateTimeField[datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    creation_source: models.CharField[str] = creation_source_field()

    class Meta:
        ordering: ClassVar[list[str]] = ["order", "name"]
        verbose_name: ClassVar[str] = "navigation link"

    @override
    def __str__(self) -> str:
        return self.name

    @property
    def is_internal(self) -> bool:
        return self.link_type == self.LinkType.INTERNAL.value


# --- Best skill matches settings -----------------------------------------------------
# The dashboard's best skill matches can be limited to the jobs that pass any one
# of a user's groups of rules (OR between groups, AND between a group's rules;
# see tracker/match_criteria.py). Both are owned by the user, through the group.


class SkillMatchGroup(models.Model):
    """One OR-branch of a user's skill match criteria: a job passes it when it
    passes all of the group's rules."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user_owner: models.ForeignKey[User] = models.ForeignKey(
        USER_MODEL, on_delete=models.CASCADE, related_name="skill_match_groups"
    )
    # Lowest first.
    position: models.PositiveSmallIntegerField[int] = models.PositiveSmallIntegerField(
        default=0
    )
    # The reverse of SkillMatchRule.group.
    rules: ClassVar["RelatedManager[SkillMatchRule]"]

    class Meta:
        ordering: ClassVar[list[str]] = ["position", "id"]

    @override
    def __str__(self) -> str:
        return f"Skill match group {self.position + 1}"


class SkillMatchRule(models.Model):
    """One condition on a job, such as "location contains Pittsburgh". `field`
    and `operator` are keys of the criteria registry (tracker/match_criteria.py),
    which also says how `value` and `value2` are read: a list ("in") is comma
    separated and a range ("between") uses both."""

    id: models.UUIDField[uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    group: models.ForeignKey[SkillMatchGroup] = models.ForeignKey(
        SkillMatchGroup, on_delete=models.CASCADE, related_name="rules"
    )
    # Lowest first within the group.
    position: models.PositiveSmallIntegerField[int] = models.PositiveSmallIntegerField(
        default=0
    )
    field: models.CharField[str] = models.CharField(max_length=30)
    operator: models.CharField[str] = models.CharField(max_length=20)
    # Match jobs that do NOT satisfy the operator.
    negate: models.BooleanField[bool] = models.BooleanField(default=False)
    value: models.CharField[str] = models.CharField(max_length=500, blank=True)
    value2: models.CharField[str] = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["position", "id"]

    @override
    def __str__(self) -> str:
        return f"{self.field} {self.operator} {self.value}"
