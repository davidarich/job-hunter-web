"""Importing skills from a CSV file.

Shared by `manage.py import_skills` and the Import skills pages
(tracker/csv_import_views.py), so both follow the same rules: names match
ignoring case, a skill that exists only has a blank description filled in,
deleted skills are left deleted, and every row passes SkillForm's checks.
"""

from collections.abc import Mapping

from .csv_import import Outcome, RowResult, save_row
from .forms import SkillForm
from .models import Skill
from .ownership import active_skills

# Column headings matched to each field automatically, as normalized().
HEADER_ALIASES: Mapping[str, tuple[str, ...]] = {
    "name": ("name", "skill", "skill name"),
    "description": ("description", "skill description"),
}


def import_skill(values: Mapping[str, str]) -> RowResult:
    """Add or complete one skill from a row's text, keyed by field name.
    Fields the file has no column for are left out."""
    name = values.get("name", "").strip()
    skill = active_skills().filter(name__iexact=name).first()
    if skill is None:
        if Skill.objects.filter(name__iexact=name, is_deleted=True).exists():
            return RowResult(Outcome.DELETED)
        outcome, instance = Outcome.ADDED, Skill()
        data: dict[str, str] = {**values, "name": name}
    else:
        description = values.get("description", "")
        if not description or skill.description:
            return RowResult(Outcome.UNCHANGED)
        outcome, instance = Outcome.UPDATED, skill
        data = {"name": skill.name, "description": description}
    return save_row(SkillForm(data, instance=instance), outcome)
