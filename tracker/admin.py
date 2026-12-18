from typing import final, override

from django.contrib import admin
from django.db import models
from django.db.models import Model
from django.http import HttpRequest

from .admin_ownership import OwnedModelAdmin, OwnedStackedInline, OwnedTabularInline
from .forms import PostingURLField
from .models import (
    Application,
    ApplicationStatusChange,
    Certification,
    Company,
    Contact,
    ContextNote,
    CoverLetter,
    Education,
    File,
    Job,
    NavCategory,
    NavLink,
    Resume,
    Skill,
    SkillAlias,
    WorkExperience,
)


@admin.register(Company)
@final
class CompanyAdmin(admin.ModelAdmin[Company]):
    """Companies are shared by all users, so this isn't limited by owner."""

    list_display = ["name", "website", "is_staffing_agency", "is_deleted", "date_added"]
    list_filter = ["is_deleted", "is_staffing_agency"]
    search_fields = ["name"]
    readonly_fields = ["id", "date_added", "creation_source"]


@admin.register(Contact)
@final
class ContactAdmin(OwnedModelAdmin[Contact]):
    list_display = ["name", "company", "email", "phone_number", "linkedin_url"]
    # RelatedOnly lists just the companies that have contacts in the list.
    list_filter = [("company", admin.RelatedOnlyFieldListFilter)]
    search_fields = ["name", "email", "company__name"]
    autocomplete_fields = ["company"]
    readonly_fields = ["id"]


@final
class ApplicationInline(OwnedTabularInline[Application, Job]):
    model = Application
    extra = 0
    fields = ["status"]
    show_change_link = True


@admin.register(Job)
@final
class JobAdmin(OwnedModelAdmin[Job]):
    list_display = [
        "title",
        "company",
        "location",
        "workplace_type",
        "salary_min",
        "salary_max",
        "is_deleted",
        "date_added",
    ]
    list_filter = [
        "is_deleted",
        "workplace_type",
        "posting_active",
        ("company", admin.RelatedOnlyFieldListFilter),
    ]
    search_fields = [
        "title",
        "company__name",
        "location_city",
        "location_state",
        "location_text",
    ]
    autocomplete_fields = ["company", "skills"]
    readonly_fields = [
        "id",
        "date_added",
        "creation_source",
        "description_format",
        "posting_active",
        "posting_closed_at",
        "source_job_id",
        "source_synced_at",
    ]
    inlines = [ApplicationInline]
    # The posting link (Job's only URL field) is cleaned of tracking
    # parameters here too, as in the app's form.
    formfield_overrides = {models.URLField: {"form_class": PostingURLField}}


@final
class CoverLetterInline(OwnedStackedInline[CoverLetter, Application]):
    model = CoverLetter
    extra = 0
    fields = ["contents"]


@final
class StatusChangeInline(OwnedTabularInline[ApplicationStatusChange, Application]):
    """Read-only status history; entries are recorded by Application.save()."""

    model = ApplicationStatusChange
    extra = 0
    fields = ["status", "changed_at"]
    readonly_fields = ["status", "changed_at"]
    can_delete = False
    verbose_name_plural = "status history"

    @override
    def has_add_permission(
        self, request: HttpRequest, obj: Model | None = None
    ) -> bool:
        return False


@admin.register(Application)
@final
class ApplicationAdmin(OwnedModelAdmin[Application]):
    list_display = ["job", "status", "updated_at"]
    list_filter = ["status", ("job__company", admin.RelatedOnlyFieldListFilter)]
    search_fields = ["job__title", "job__company__name"]
    autocomplete_fields = ["job", "resume_file", "cover_letter_file"]
    readonly_fields = ["id", "created_at", "updated_at"]
    inlines = [CoverLetterInline, StatusChangeInline]


@admin.register(CoverLetter)
@final
class CoverLetterAdmin(OwnedModelAdmin[CoverLetter]):
    list_display = ["__str__", "application"]
    search_fields = [
        "contents",
        "application__job__title",
        "application__job__company__name",
    ]
    autocomplete_fields = ["application"]
    readonly_fields = ["id"]


@admin.register(File)
@final
class FileAdmin(OwnedModelAdmin[File]):
    list_display = ["name", "path", "size", "created_at"]
    search_fields = ["name"]
    readonly_fields = ["id", "size", "created_at"]


@admin.register(Resume)
@final
class ResumeAdmin(OwnedModelAdmin[Resume]):
    list_display = ["user_owner", "updated_at"]
    filter_horizontal = ["skills"]
    readonly_fields = ["id", "updated_at"]


@admin.register(WorkExperience)
@final
class WorkExperienceAdmin(OwnedModelAdmin[WorkExperience]):
    list_display = ["title", "employer", "start_date", "end_date", "is_deleted"]
    list_filter = ["is_deleted"]
    search_fields = ["title", "employer"]
    readonly_fields = ["id"]


@admin.register(Education)
@final
class EducationAdmin(OwnedModelAdmin[Education]):
    list_display = ["institution", "degree", "field_of_study", "end_date", "is_deleted"]
    list_filter = ["is_deleted"]
    search_fields = ["institution", "degree", "field_of_study"]
    readonly_fields = ["id"]


@admin.register(Certification)
@final
class CertificationAdmin(OwnedModelAdmin[Certification]):
    list_display = ["name", "issuer", "issued_on", "expires_on", "is_deleted"]
    list_filter = ["is_deleted"]
    search_fields = ["name", "issuer"]
    readonly_fields = ["id"]


@admin.register(ContextNote)
@final
class ContextNoteAdmin(OwnedModelAdmin[ContextNote]):
    list_display = [
        "title",
        "use_for_application",
        "use_for_resume",
        "use_for_cover_letter",
        "updated_at",
        "is_deleted",
    ]
    list_filter = [
        "use_for_application",
        "use_for_resume",
        "use_for_cover_letter",
        "is_deleted",
    ]
    search_fields = ["title", "text"]
    readonly_fields = ["id", "created_at", "updated_at"]


@final
class SkillAliasInline(admin.TabularInline[SkillAlias, Skill]):
    model = SkillAlias
    extra = 0


@admin.register(Skill)
@final
class SkillAdmin(admin.ModelAdmin[Skill]):
    """Skills are shared by all users, so this isn't limited by owner."""

    list_display = ["name", "description", "is_deleted"]
    list_filter = ["is_deleted"]
    search_fields = ["name", "description", "aliases__alias"]
    readonly_fields = ["id", "creation_source"]
    inlines = [SkillAliasInline]


@admin.register(NavCategory)
@final
class NavCategoryAdmin(admin.ModelAdmin[NavCategory]):
    list_display = ["name", "order", "enabled", "staff_only", "is_deleted"]
    list_filter = ["enabled", "staff_only", "is_deleted"]
    search_fields = ["name"]
    readonly_fields = ["id", "creation_source"]


@admin.register(NavLink)
@final
class NavLinkAdmin(admin.ModelAdmin[NavLink]):
    list_display = [
        "name",
        "category",
        "link_type",
        "order",
        "staff_only",
        "url",
        "is_deleted",
    ]
    list_filter = ["link_type", "staff_only", "is_deleted"]
    search_fields = ["name", "url"]
    readonly_fields = ["id", "creation_source"]
