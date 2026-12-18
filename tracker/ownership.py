"""Which user owns each tracker record, and querysets limited to one user.

Jobs, contacts and files have a user_owner. Applications belong to the owner of
their job, and cover letters and status changes to the owner of their
application's job. Owning only the roots means ownership can never disagree
between related records.

Views, reports and forms get tracker data only through the functions below, so
each user sees just their own records. Companies and skills are the exception:
they're shared by everyone and managed by staff (see SHARED_MODELS).
"""

from django.db.models import Model, Prefetch, QuerySet

from accounts.models import User

from .models import (
    CONTEXT_PURPOSES,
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
    SkillMatchGroup,
    SkillMatchRule,
    WorkExperience,
)

# Models shared by every user, with no owner: anyone can use any of them.
SHARED_MODELS: frozenset[type[Model]] = frozenset(
    {Company, NavCategory, NavLink, Skill, SkillAlias}
)

# Soft deletes: a record is hidden when it, its job or its company is
# deleted (so deleting a company hides its jobs, contacts and applications too).
ACTIVE_FILTERS: dict[type[Model], dict[str, bool]] = {
    Company: {"is_deleted": False},
    File: {},
    Resume: {},
    WorkExperience: {"is_deleted": False},
    Education: {"is_deleted": False},
    Certification: {"is_deleted": False},
    ContextNote: {"is_deleted": False},
    Contact: {"company__is_deleted": False},
    Job: {"is_deleted": False, "company__is_deleted": False},
    Application: {"job__is_deleted": False, "job__company__is_deleted": False},
    SkillMatchGroup: {},
    SkillMatchRule: {},
    CoverLetter: {
        "application__job__is_deleted": False,
        "application__job__company__is_deleted": False,
    },
    ApplicationStatusChange: {
        "application__job__is_deleted": False,
        "application__job__company__is_deleted": False,
    },
}

# The lookup from each owned tracker model to its owning user.
OWNER_PATHS: dict[type[Model], str] = {
    File: "user_owner",
    Resume: "user_owner",
    WorkExperience: "user_owner",
    Education: "user_owner",
    Certification: "user_owner",
    ContextNote: "user_owner",
    Contact: "user_owner",
    Job: "user_owner",
    Application: "job__user_owner",
    CoverLetter: "application__job__user_owner",
    ApplicationStatusChange: "application__job__user_owner",
    SkillMatchGroup: "user_owner",
    SkillMatchRule: "group__user_owner",
}


def active_companies() -> QuerySet[Company]:
    """The shared companies that haven't been (soft) deleted."""
    return Company.objects.filter(**ACTIVE_FILTERS[Company])


def contacts_for(user: User) -> QuerySet[Contact]:
    return Contact.objects.filter(
        **{OWNER_PATHS[Contact]: user}, **ACTIVE_FILTERS[Contact]
    )


def jobs_for(user: User) -> QuerySet[Job]:
    return Job.objects.filter(**{OWNER_PATHS[Job]: user}, **ACTIVE_FILTERS[Job])


def applications_for(user: User) -> QuerySet[Application]:
    return Application.objects.filter(
        **{OWNER_PATHS[Application]: user}, **ACTIVE_FILTERS[Application]
    )


def cover_letters_for(user: User) -> QuerySet[CoverLetter]:
    return CoverLetter.objects.filter(
        **{OWNER_PATHS[CoverLetter]: user}, **ACTIVE_FILTERS[CoverLetter]
    )


def status_changes_for(user: User) -> QuerySet[ApplicationStatusChange]:
    return ApplicationStatusChange.objects.filter(
        **{OWNER_PATHS[ApplicationStatusChange]: user},
        **ACTIVE_FILTERS[ApplicationStatusChange],
    )


def files_for(user: User) -> QuerySet[File]:
    return File.objects.filter(**{OWNER_PATHS[File]: user})


def skill_match_groups_for(user: User) -> QuerySet[SkillMatchGroup]:
    """`user`'s skill match groups in order, with their rules (in order) loaded."""
    return SkillMatchGroup.objects.filter(
        **{OWNER_PATHS[SkillMatchGroup]: user}, **ACTIVE_FILTERS[SkillMatchGroup]
    ).prefetch_related(
        Prefetch(
            "rules",
            queryset=SkillMatchRule.objects.filter(**ACTIVE_FILTERS[SkillMatchRule]),
        )
    )


def active_skills() -> QuerySet[Skill]:
    """The shared skills that haven't been (soft) deleted."""
    return Skill.objects.filter(is_deleted=False)


def deleted_companies() -> QuerySet[Company]:
    """The shared companies that have been (soft) deleted."""
    return Company.objects.filter(is_deleted=True)


def deleted_jobs_for(user: User) -> QuerySet[Job]:
    """`user`'s soft-deleted jobs (whether or not their company is deleted too)."""
    return Job.objects.filter(**{OWNER_PATHS[Job]: user}, is_deleted=True)


def deleted_skills() -> QuerySet[Skill]:
    """The shared skills that have been (soft) deleted."""
    return Skill.objects.filter(is_deleted=True)


def resume_for(user: User) -> Resume:
    """`user`'s resume (summary and skills), created empty on first use."""
    return Resume.objects.get_or_create(user_owner=user)[0]


def work_history_for(user: User) -> QuerySet[WorkExperience]:
    return WorkExperience.objects.filter(
        **{OWNER_PATHS[WorkExperience]: user}, **ACTIVE_FILTERS[WorkExperience]
    )


def education_for(user: User) -> QuerySet[Education]:
    return Education.objects.filter(
        **{OWNER_PATHS[Education]: user}, **ACTIVE_FILTERS[Education]
    )


def certifications_for(user: User) -> QuerySet[Certification]:
    return Certification.objects.filter(
        **{OWNER_PATHS[Certification]: user}, **ACTIVE_FILTERS[Certification]
    )


def deleted_work_history_for(user: User) -> QuerySet[WorkExperience]:
    """`user`'s soft-deleted positions (for Recently deleted and restoring)."""
    return WorkExperience.objects.filter(
        **{OWNER_PATHS[WorkExperience]: user}, is_deleted=True
    )


def deleted_education_for(user: User) -> QuerySet[Education]:
    return Education.objects.filter(**{OWNER_PATHS[Education]: user}, is_deleted=True)


def deleted_certifications_for(user: User) -> QuerySet[Certification]:
    return Certification.objects.filter(
        **{OWNER_PATHS[Certification]: user}, is_deleted=True
    )


def context_notes_for(user: User, purpose: str | None = None) -> QuerySet[ContextNote]:
    """`user`'s application context notes, oldest first; with `purpose` (a
    key of CONTEXT_PURPOSES), only the notes for it."""
    notes = ContextNote.objects.filter(
        **{OWNER_PATHS[ContextNote]: user}, **ACTIVE_FILTERS[ContextNote]
    )
    if purpose is not None:
        notes = notes.filter(**{CONTEXT_PURPOSES[purpose]: True})
    return notes


def deleted_context_notes_for(user: User) -> QuerySet[ContextNote]:
    """`user`'s soft-deleted context notes (for Recently deleted and restoring)."""
    return ContextNote.objects.filter(
        **{OWNER_PATHS[ContextNote]: user}, is_deleted=True
    )


def active_nav_categories() -> QuerySet[NavCategory]:
    """The navigation categories that haven't been (soft) deleted, enabled or not."""
    return NavCategory.objects.filter(is_deleted=False)


def active_nav_links() -> QuerySet[NavLink]:
    """The navigation links that aren't (soft) deleted, nor in a deleted category."""
    return NavLink.objects.filter(is_deleted=False, category__is_deleted=False)


def visible_nav_categories(user: User) -> QuerySet[NavCategory]:
    """The categories `user` may see in the side panel: enabled, and not staff
    only unless they're staff."""
    categories = active_nav_categories().filter(enabled=True)
    return categories if user.is_staff else categories.filter(staff_only=False)


def visible_nav_links(user: User) -> QuerySet[NavLink]:
    """The links `user` may see: in a category they may see, and not staff only
    unless they're staff."""
    links = active_nav_links().filter(category__in=visible_nav_categories(user))
    return links if user.is_staff else links.filter(staff_only=False)


def deleted_nav_categories() -> QuerySet[NavCategory]:
    return NavCategory.objects.filter(is_deleted=True)


def deleted_nav_links() -> QuerySet[NavLink]:
    return NavLink.objects.filter(is_deleted=True)
