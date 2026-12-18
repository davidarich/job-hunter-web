"""Forms for users managing their own tracker data."""

import json
import uuid
from typing import ClassVar, cast, final, override

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import MaxLengthValidator
from django.db.models.functions import Lower
from django.http import QueryDict

from .models import (
    SKILL_ALIAS_MAX_LENGTH,
    Certification,
    Company,
    Contact,
    ContextNote,
    Education,
    Job,
    NavCategory,
    NavLink,
    Resume,
    Skill,
    SkillAlias,
    WorkExperience,
)
from .nav import is_app_url
from .ownership import active_companies, active_nav_categories, active_skills
from .posting_urls import clean_posting_url
from .richtext import sanitize_html


class PostingURLField(forms.URLField):
    """A job posting link, saved without tracking parameters
    (tracker/posting_urls.py). It's cleaned before the length is checked."""

    @override
    def to_python(self, value: object) -> str:
        url = cast(str, super().to_python(value))
        return clean_posting_url(url) if url else url


@final
class CompanyForm(forms.ModelForm[Company]):
    """A shared company (staff only)."""

    @final
    class Meta:
        model = Company
        fields: ClassVar[list[str]] = [
            "name",
            "website",
            "careers_url",
            "mission_statement",
            "is_staffing_agency",
        ]
        labels: ClassVar[dict[str, str]] = {
            "careers_url": "Careers page",
            "is_staffing_agency": "Staffing agency",
        }
        help_texts: ClassVar[dict[str, str]] = {
            "website": "For example, https://example.com",
            "careers_url": "Where the company lists its open roles.",
            "mission_statement": "What the company says it's about, e.g. from its About page.",
            "is_staffing_agency": "Tick this for recruiters who hire on behalf of other companies.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "name": forms.TextInput(
                attrs={"autofocus": True, "autocomplete": "organization"}
            ),
            "website": forms.URLInput(
                attrs={"placeholder": "https://", "autocomplete": "url"}
            ),
            "careers_url": forms.URLInput(attrs={"placeholder": "https://"}),
            "mission_statement": forms.Textarea(attrs={"rows": 6, "class": "resize-y"}),
        }

    def clean_name(self) -> str:
        """Company names are unique ignoring case (excluding the company being edited)."""
        name = cast(str, self.cleaned_data["name"]).strip()
        company = self.instance
        if active_companies().filter(name__iexact=name).exclude(id=company.id).exists():
            raise ValidationError("A company with this name already exists.")
        return name


@final
class SkillForm(forms.ModelForm[Skill]):
    """A shared skill (staff only)."""

    @final
    class Meta:
        model = Skill
        fields: ClassVar[list[str]] = ["name", "description"]
        help_texts: ClassVar[dict[str, str]] = {
            "description": "A sentence on what the skill covers.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "name": forms.TextInput(attrs={"autofocus": True}),
            "description": forms.Textarea(attrs={"rows": 4, "class": "resize-y"}),
        }

    def clean_name(self) -> str:
        """Skill names are unique ignoring case (excluding the skill being edited)."""
        name = cast(str, self.cleaned_data["name"]).strip()
        skill = self.instance
        if active_skills().filter(name__iexact=name).exclude(id=skill.id).exists():
            raise ValidationError("A skill with this name already exists.")
        return name


@final
class SkillSelect(forms.SelectMultiple):
    """The skills multi-select. Each option carries its skill's aliases (as
    JSON in data-aliases) so assets/js/skill-picker.js can search them too."""

    def __init__(self, attrs: dict[str, object] | None = None) -> None:
        super().__init__(attrs)
        self._aliases: dict[str, list[str]] = {}  # skill id → aliases, set on render

    @override
    def optgroups(
        self, name: str, value: list[str], attrs: dict[str, object] | None = None
    ) -> list[tuple[str | None, list[dict[str, object]], int | None]]:
        aliases: dict[str, list[str]] = {}
        rows = cast(
            list[tuple[uuid.UUID, str]],
            list(SkillAlias.objects.values_list("skill_id", "alias")),
        )
        for skill_id, alias in rows:
            aliases.setdefault(str(skill_id), []).append(alias)
        self._aliases = aliases
        return super().optgroups(name, value, attrs)

    @override
    def create_option(
        self,
        name: str,
        value: object,
        label: int | str,
        selected: bool,
        index: int,
        subindex: int | None = None,
        attrs: dict[str, object] | None = None,
    ) -> dict[str, object]:
        option = super().create_option(
            name, value, label, selected, index, subindex, attrs
        )
        found = self._aliases.get(str(getattr(value, "value", value)))
        if found:
            option["attrs"]["data-aliases"] = json.dumps(found)
        return option


@final
class SkillAliasesForm(forms.Form):
    """The aliases of a skill, one per line. Used beside SkillForm on the edit
    page; save() makes the skill's aliases exactly these."""

    aliases = forms.CharField(
        required=False,
        help_text="Other names for this skill, one per line, e.g. k8s for Kubernetes.",
        widget=forms.Textarea(attrs={"rows": 4, "class": "resize-y"}),
    )

    def __init__(self, data: QueryDict | None = None, *, skill: Skill) -> None:
        initial = {"aliases": "\n".join(skill.aliases.values_list("alias", flat=True))}
        super().__init__(data, initial=initial)
        self.skill = skill

    def clean_aliases(self) -> list[str]:
        """The aliases, trimmed, without blanks or repeats (ignoring case)."""
        seen: set[str] = set()
        aliases: list[str] = []
        for line in cast(str, self.cleaned_data["aliases"]).splitlines():
            alias = " ".join(line.split())
            if not alias or alias.lower() in seen:
                continue
            if len(alias) > SKILL_ALIAS_MAX_LENGTH:
                raise ValidationError(f"“{alias[:30]}…” is too long for an alias.")
            seen.add(alias.lower())
            aliases.append(alias)
        for alias in aliases:
            if (
                SkillAlias.objects.filter(alias__iexact=alias)
                .exclude(skill=self.skill)
                .exists()
            ):
                raise ValidationError(
                    f"“{alias}” is already an alias of another skill."
                )
            if (
                active_skills()
                .filter(name__iexact=alias)
                .exclude(id=self.skill.id)
                .exists()
            ):
                raise ValidationError(f"“{alias}” is already the name of a skill.")
        return aliases

    def save(self) -> None:
        wanted = cast(list[str], self.cleaned_data["aliases"])
        keep = {alias.lower() for alias in wanted}
        for existing in self.skill.aliases.all():
            if existing.alias.lower() not in keep:
                _ = existing.delete()
        current = cast(
            list[str], list(self.skill.aliases.values_list("alias", flat=True))
        )
        have = {alias.lower(): alias for alias in current}
        for alias in wanted:
            if alias.lower() not in have:
                _ = SkillAlias.objects.create(skill=self.skill, alias=alias)
            elif have[alias.lower()] != alias:  # only the case changed
                _ = self.skill.aliases.filter(alias__iexact=alias).update(alias=alias)


MAX_CSV_UPLOAD_BYTES = 1024 * 1024


@final
class CSVUploadForm(forms.Form):
    """A CSV file to import. cleaned_data["file"] is its bytes."""

    file = forms.FileField(
        label="CSV file",
        widget=forms.FileInput(attrs={"accept": ".csv,text/csv"}),
    )

    def clean_file(self) -> bytes:
        upload = cast(UploadedFile, self.cleaned_data["file"])
        if (upload.size or 0) > MAX_CSV_UPLOAD_BYTES:
            raise ValidationError("This file is too big. Upload a CSV of up to 1 MB.")
        if not (upload.name or "").lower().endswith(".csv"):
            raise ValidationError("Upload a .csv file.")
        return b"".join(upload.chunks())


@final
class CSVMappingForm(forms.Form):
    """Which column of an uploaded CSV file fills each field of `model_form`.
    Only the name is required."""

    def __init__(
        self,
        data: QueryDict | None = None,
        *,
        headers: list[str],
        model_form: type[CompanyForm | SkillForm],
        initial: dict[str, int] | None = None,
    ) -> None:
        super().__init__(data, initial=initial)
        choices = [
            (
                str(index),
                # Tell apart columns with the same heading, or none.
                f"{header} (column {index + 1})"
                if header and headers.count(header) > 1
                else header or f"Column {index + 1}",
            )
            for index, header in enumerate(headers)
        ]
        noun = model_form._meta.model._meta.verbose_name
        for name, form_field in model_form.base_fields.items():
            required = name == "name"
            blank = "Choose a column" if required else "Don't import"
            self.fields[name] = forms.ChoiceField(
                label=form_field.label,
                choices=[("", blank), *choices],
                required=required,
                error_messages={
                    "required": f"Choose the column that holds the {noun} name."
                },
            )

    @override
    def clean(self) -> dict[str, object]:
        data = cast(dict[str, object], super().clean())
        used: set[object] = set()
        for name in list(data):
            column = data[name]
            if column and column in used:
                self.add_error(name, "This column is already used for another field.")
            used.add(column)
        return data

    def columns(self) -> dict[str, int]:
        """The chosen column of each mapped field, once valid."""
        return {
            name: int(column)
            for name, column in cast(dict[str, str], self.cleaned_data).items()
            if column
        }


@final
class ContactForm(forms.ModelForm[Contact]):
    """A contact at a company; the company and owner are set by the view."""

    @final
    class Meta:
        model = Contact
        fields: ClassVar[list[str]] = ["name", "email", "phone_number", "linkedin_url"]
        labels: ClassVar[dict[str, str]] = {"linkedin_url": "LinkedIn profile"}
        help_texts: ClassVar[dict[str, str]] = {
            "linkedin_url": "For example, https://www.linkedin.com/in/their-name",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "name": forms.TextInput(attrs={"autofocus": True, "autocomplete": "off"}),
            "email": forms.EmailInput(attrs={"autocomplete": "off"}),
            "phone_number": forms.TextInput(
                attrs={"type": "tel", "autocomplete": "off"}
            ),
            "linkedin_url": forms.URLInput(attrs={"placeholder": "https://"}),
        }


@final
class JobForm(forms.ModelForm[Job]):
    """A job at a company; make it with make_job_form()."""

    @final
    class Meta:
        model = Job
        fields: ClassVar[list[str]] = [
            "company",
            "title",
            "posting_url",
            "location_city",
            "location_state",
            "location_text",
            "workplace_type",
            "employment_type",
            "department",
            "posted_at",
            "salary_min",
            "salary_max",
            "description",
            "skills",
        ]
        field_classes: ClassVar[dict[str, type[forms.Field]]] = {
            "posting_url": PostingURLField,
        }
        labels: ClassVar[dict[str, str]] = {
            "title": "Job title",
            "posting_url": "Job posting",
            "location_city": "City",
            "location_state": "State / region",
            "location_text": "Location as posted",
            "salary_min": "Minimum salary",
            "salary_max": "Maximum salary",
        }
        help_texts: ClassVar[dict[str, str]] = {
            "posting_url": "A link to the job ad, e.g. https://example.com/jobs/123",
            "workplace_type": "Choose Not specified if the posting doesn't say.",
            "salary_min": "Yearly, as a whole number, e.g. 120000",
            "salary_max": "Yearly, as a whole number, e.g. 150000",
            "location_text": "Shown when city and state are blank.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "title": forms.TextInput(attrs={"autofocus": True}),
            "posting_url": forms.URLInput(attrs={"placeholder": "https://"}),
            "salary_min": forms.NumberInput(attrs={"min": 0, "step": 1000}),
            "salary_max": forms.NumberInput(attrs={"min": 0, "step": 1000}),
            "description": forms.Textarea(attrs={"rows": 6, "class": "resize-y"}),
            "posted_at": forms.DateTimeInput(
                attrs={"type": "datetime-local", "step": 1}, format="%Y-%m-%dT%H:%M:%S"
            ),
            # Enhanced by assets/js/skill-picker.js into a search box with
            # removable labels; a plain multi-select without JavaScript.
            "skills": SkillSelect(
                attrs={
                    "size": 8,
                    "class": "w-full rounded-xl border border-line bg-raised px-2 py-1.5 text-sm text-ink",
                }
            ),
        }

    def clean_description(self) -> str:
        description = cast(str, self.cleaned_data["description"])
        if self.instance.description_format == "html":
            return str(sanitize_html(description))
        return description


def make_job_form(data: QueryDict | None, job: Job | None = None) -> JobForm:
    """A job form (for a new job, or editing `job`) whose company choices are
    the active shared companies. The owner isn't a form field: callers set
    `user_owner` on new jobs."""
    form = JobForm(data, instance=job)
    company = cast(forms.ModelChoiceField[Company], form.fields["company"])
    company.queryset = active_companies().order_by("name")
    company.empty_label = "Choose a company"
    skills = cast(forms.ModelMultipleChoiceField[Skill], form.fields["skills"])
    skills.queryset = active_skills().order_by(Lower("name"))  # ignoring case
    workplace = cast(forms.ChoiceField, form.fields["workplace_type"])
    workplace.choices = [("", "Not specified"), *Job.WorkplaceType.choices]
    return form


# --- Navigation --------------------------------------------------------------------


@final
class NavCategoryForm(forms.ModelForm[NavCategory]):
    """A side panel category (staff only)."""

    @final
    class Meta:
        model = NavCategory
        fields: ClassVar[list[str]] = ["name", "order", "enabled", "staff_only"]
        help_texts: ClassVar[dict[str, str]] = {
            "name": "Shown as a subheading in the side panel.",
            "order": "Lower numbers are listed first.",
            "enabled": "Untick to hide this category and its links from the side panel.",
            "staff_only": "Tick to show this category and its links to staff only.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "name": forms.TextInput(attrs={"autofocus": True}),
        }

    def clean_name(self) -> str:
        """Category names are unique ignoring case (excluding the one being edited)."""
        name = cast(str, self.cleaned_data["name"]).strip()
        others = active_nav_categories().exclude(id=self.instance.id)
        if others.filter(name__iexact=name).exists():
            raise ValidationError("A category with this name already exists.")
        return name


@final
class NavLinkForm(forms.ModelForm[NavLink]):
    """A side panel link (staff only). `app_host` is the request's host, so a
    link back to this app can't be shown in a frame."""

    @final
    class Meta:
        model = NavLink
        fields: ClassVar[list[str]] = [
            "name",
            "url",
            "category",
            "link_type",
            "order",
            "staff_only",
        ]
        help_texts: ClassVar[dict[str, str]] = {
            "url": "For example, https://example.com",
            "link_type": "Many sites refuse to be shown inside another app; use External for those.",
            "order": "Lower numbers are listed first within the category.",
            "staff_only": "Tick to show this link to staff only.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "name": forms.TextInput(attrs={"autofocus": True}),
            "url": forms.URLInput(attrs={"placeholder": "https://"}),
        }

    def __init__(
        self,
        data: QueryDict | None = None,
        *,
        instance: NavLink | None = None,
        app_host: str,
    ) -> None:
        super().__init__(data, instance=instance)
        self.app_host = app_host
        category = cast("forms.ModelChoiceField[NavCategory]", self.fields["category"])
        category.queryset = active_nav_categories()

    @override
    def clean(self) -> dict[str, object]:
        data = cast(dict[str, object], super().clean())
        url = data.get("url")
        internal = data.get("link_type") == NavLink.LinkType.INTERNAL
        if internal and isinstance(url, str) and is_app_url(url, self.app_host):
            self.add_error(
                "url", "An internal link can't point back at this app. Use External."
            )
        return data


# --- Resume ------------------------------------------------------------------------

MAX_RESUME_UPLOAD_BYTES = 5 * 1024 * 1024


@final
class ResumeUploadForm(forms.Form):
    """A resume PDF to fill in the resume from. cleaned_data["file"] is its bytes."""

    file = forms.FileField(
        label="Resume (PDF)",
        widget=forms.FileInput(attrs={"accept": ".pdf,application/pdf"}),
    )

    def clean_file(self) -> bytes:
        upload = cast(UploadedFile, self.cleaned_data["file"])
        if (upload.size or 0) > MAX_RESUME_UPLOAD_BYTES:
            raise ValidationError("This file is too big. Upload a PDF of up to 5 MB.")
        data = b"".join(upload.chunks())
        if not (upload.name or "").lower().endswith(".pdf") or not data.startswith(
            b"%PDF"
        ):
            raise ValidationError("Upload a PDF file.")
        return data


class MonthInput(forms.DateInput):
    """A month picker (<input type="month">); a YYYY-MM text box where unsupported."""

    input_type: str = "month"

    def __init__(self) -> None:
        super().__init__(format="%Y-%m", attrs={"placeholder": "YYYY-MM"})


class MonthField(forms.DateField):
    """A date entered as a month (YYYY-MM), stored as the first of that month."""

    widget: type[forms.Widget] | forms.Widget = MonthInput
    input_formats: tuple[str, ...] = ("%Y-%m", "%Y-%m-%d")


def textarea(rows: int = 5) -> forms.Textarea:
    return forms.Textarea(attrs={"rows": rows, "class": "resize-y"})


@final
class ResumeSummaryForm(forms.ModelForm[Resume]):
    @final
    class Meta:
        model = Resume
        fields: ClassVar[list[str]] = ["summary"]
        help_texts: ClassVar[dict[str, str]] = {
            "summary": "A few sentences on who you are, what you do and what you're looking for.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {"summary": textarea(6)}


@final
class ResumeSkillsForm(forms.ModelForm[Resume]):
    """The resume's skills, picked from the shared list."""

    @final
    class Meta:
        model = Resume
        fields: ClassVar[list[str]] = ["skills"]
        widgets: ClassVar[dict[str, forms.Widget]] = {
            # Enhanced by assets/js/skill-picker.js, as on the job form.
            "skills": SkillSelect(
                attrs={
                    "size": 8,
                    "class": "w-full rounded-xl border border-line bg-raised px-2 py-1.5 text-sm text-ink",
                }
            ),
        }

    def __init__(
        self, data: QueryDict | None = None, instance: Resume | None = None
    ) -> None:
        super().__init__(data, instance=instance)
        skills = cast(forms.ModelMultipleChoiceField[Skill], self.fields["skills"])
        skills.queryset = active_skills().order_by(Lower("name"))  # ignoring case


@final
class WorkExperienceForm(forms.ModelForm[WorkExperience]):
    # Shown full width on the entry form (text areas always are).
    wide_fields: ClassVar[frozenset[str]] = frozenset({"location"})

    @final
    class Meta:
        model = WorkExperience
        fields: ClassVar[list[str]] = [
            "title",
            "employer",
            "start_date",
            "end_date",
            "location",
            "description",
        ]
        field_classes: ClassVar[dict[str, type[forms.Field]]] = {
            "start_date": MonthField,
            "end_date": MonthField,
        }
        labels: ClassVar[dict[str, str]] = {"description": "What you did"}
        help_texts: ClassVar[dict[str, str]] = {
            "location": "For example, Austin, TX or Remote",
            "employer": "Leave empty for a career break, like a sabbatical or medical leave.",
            "end_date": "Leave empty if you still work here.",
            "description": "Responsibilities and achievements, one per line, each starting with “- ”.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "title": forms.TextInput(attrs={"autofocus": True}),
            "description": textarea(),
        }


@final
class EducationForm(forms.ModelForm[Education]):
    wide_fields: ClassVar[frozenset[str]] = frozenset({"institution", "in_progress"})

    @final
    class Meta:
        model = Education
        fields: ClassVar[list[str]] = [
            "institution",
            "degree",
            "field_of_study",
            "start_date",
            "end_date",
            "in_progress",
            "description",
        ]
        field_classes: ClassVar[dict[str, type[forms.Field]]] = {
            "start_date": MonthField,
            "end_date": MonthField,
        }
        labels: ClassVar[dict[str, str]] = {
            "institution": "School",
            "end_date": "End date (or expected)",
            "description": "Details",
        }
        help_texts: ClassVar[dict[str, str]] = {
            "degree": "For example, Bachelor of Science",
            "field_of_study": "For example, Computer Science",
            "in_progress": "Tick if you're still studying. The end date is when you expect to finish.",
            "description": "Honors, activities or coursework.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "institution": forms.TextInput(attrs={"autofocus": True}),
            "in_progress": forms.CheckboxInput(
                attrs={
                    "class": "mt-0.5 size-4 shrink-0 cursor-pointer rounded accent-accent"
                }
            ),
            "description": textarea(),
        }


@final
class CertificationForm(forms.ModelForm[Certification]):
    wide_fields: ClassVar[frozenset[str]] = frozenset({"in_progress"})

    @final
    class Meta:
        model = Certification
        fields: ClassVar[list[str]] = [
            "name",
            "issuer",
            "issued_on",
            "expires_on",
            "in_progress",
            "credential_id",
            "credential_url",
        ]
        field_classes: ClassVar[dict[str, type[forms.Field]]] = {
            "issued_on": MonthField,
            "expires_on": MonthField,
        }
        help_texts: ClassVar[dict[str, str]] = {
            "name": "For example, AWS Certified Solutions Architect",
            "expires_on": "Leave empty if it doesn't expire.",
            "in_progress": "Tick if you're still working towards it. The issue date is when you expect to finish.",
            "credential_url": "A link where others can verify it.",
        }
        labels: ClassVar[dict[str, str]] = {"issued_on": "Issue date (or expected)"}
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "name": forms.TextInput(attrs={"autofocus": True}),
            "in_progress": forms.CheckboxInput(
                attrs={
                    "class": "mt-0.5 size-4 shrink-0 cursor-pointer rounded accent-accent"
                }
            ),
            "credential_url": forms.URLInput(attrs={"placeholder": "https://"}),
        }


type ResumeEntryForm = WorkExperienceForm | EducationForm | CertificationForm


# The most a context note's text can hold (the site, the API and the MCP server).
MAX_CONTEXT_NOTE_CHARS = 20_000


@final
class ContextNoteForm(forms.ModelForm[ContextNote]):
    """A note of the user's application context, for AI writing their
    application answers, resumes and cover letters (whichever it's for)."""

    def __init__(
        self, data: QueryDict | None = None, instance: ContextNote | None = None
    ) -> None:
        super().__init__(data, instance=instance)
        text = cast(forms.CharField, self.fields["text"])
        text.max_length = MAX_CONTEXT_NOTE_CHARS
        text.validators.append(MaxLengthValidator(MAX_CONTEXT_NOTE_CHARS))
        cast(forms.Textarea, text.widget).attrs["maxlength"] = str(
            MAX_CONTEXT_NOTE_CHARS
        )

    @final
    class Meta:
        model = ContextNote
        fields: ClassVar[list[str]] = [
            "title",
            "text",
            "use_for_application",
            "use_for_resume",
            "use_for_cover_letter",
        ]
        labels: ClassVar[dict[str, str]] = {
            "text": "Context",
            "use_for_application": "Applications",
            "use_for_resume": "Resumes",
            "use_for_cover_letter": "Cover letters",
        }
        help_texts: ClassVar[dict[str, str]] = {
            "title": "What it's about, for example Work authorization or Salary expectations.",
            "text": "What AI should know or keep in mind when it writes for you.",
            "use_for_application": "Given to AI when it fills in application forms and answers their questions.",
            "use_for_resume": "Given to AI when it writes a resume for a job.",
            "use_for_cover_letter": "Given to AI when it writes a cover letter for a job.",
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            "title": forms.TextInput(attrs={"autofocus": True}),
            "text": textarea(8),
        }
