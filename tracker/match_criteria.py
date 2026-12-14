"""Criteria for narrowing a list: the best skill matches' saved criteria
(see matching.py) and every list's Advanced Search (advanced_search.py).

A criterion is a rule: a field, an operator and its value(s), optionally
negated ("doesn't contain"). A group is a set of rules a record must all
satisfy, and a record is included if it satisfies any group. Each list has a
Catalog of the fields its rules can use. This module is the single source of
truth for which fields and operators exist: the forms, their JavaScript, the
descriptions and the queries are all built from the catalogs and OPERATORS,
so a new field is one more entry here.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Self, TypedDict, cast

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, Q

from .models import Application, Job, NavLink, SkillMatchGroup, SkillMatchRule


class Kind(StrEnum):
    TEXT = "text"
    CHOICE = "choice"
    NUMBER = "number"
    DATE = "date"
    BOOLEAN = "boolean"
    SKILL = "skill"  # text compared with each of the job's skills


class Arity(StrEnum):
    NONE = "none"  # no value ("is blank")
    ONE = "one"
    LIST = "list"  # comma separated values, any of which may match
    RANGE = "range"  # two values: from and to


@dataclass(frozen=True)
class Operator:
    key: str
    label: str
    negated_label: str
    arity: Arity


OPERATORS: dict[str, Operator] = {
    op.key: op
    for op in (
        Operator("equals", "equals", "doesn't equal", Arity.ONE),
        Operator("contains", "contains", "doesn't contain", Arity.ONE),
        Operator("starts_with", "starts with", "doesn't start with", Arity.ONE),
        Operator("ends_with", "ends with", "doesn't end with", Arity.ONE),
        Operator("in", "is any of", "isn't any of", Arity.LIST),
        Operator("blank", "is blank", "isn't blank", Arity.NONE),
        Operator("gte", "is at least", "is below", Arity.ONE),
        Operator("lte", "is at most", "is above", Arity.ONE),
        Operator("between", "is between", "isn't between", Arity.RANGE),
        Operator("on", "is on", "isn't on", Arity.ONE),
        Operator("before", "is before", "isn't before", Arity.ONE),
        Operator("after", "is after", "isn't after", Arity.ONE),
        Operator("true", "is true", "isn't true", Arity.NONE),
        Operator("false", "is false", "isn't false", Arity.NONE),
    )
}

# Which operators each kind of field offers, in display order.
KIND_OPERATORS: dict[Kind, tuple[str, ...]] = {
    Kind.TEXT: ("contains", "equals", "starts_with", "ends_with", "in", "blank"),
    Kind.CHOICE: ("equals", "in", "blank"),
    Kind.NUMBER: ("gte", "lte", "equals", "between", "blank"),
    Kind.DATE: ("after", "before", "on", "between", "blank"),
    Kind.BOOLEAN: ("true", "false", "blank"),
    Kind.SKILL: ("equals", "contains", "starts_with", "ends_with", "in", "blank"),
}

# The largest number a rule can hold: that of an integer column.
MAX_NUMBER = 2**31 - 1

# Operators written with a "not:" prefix are the negated version.
NEGATION_PREFIX = "not:"

# How text operators match, ignoring case.
TEXT_LOOKUPS = {
    "equals": "iexact",
    "contains": "icontains",
    "starts_with": "istartswith",
    "ends_with": "iendswith",
}


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: Kind
    # Model lookups the value is compared with; a job matches if any does
    # (the combined location searches its city, state and posted text).
    lookups: tuple[str, ...] = ()
    choices: tuple[tuple[str, str], ...] = ()
    hint: str = ""
    # Whether the lookup can be NULL without Django knowing (an annotation).
    # SQL's NOT of a comparison with NULL isn't true, so negated rules need
    # to take such records in explicitly.
    nullable: bool = False


@dataclass(frozen=True, eq=False)  # compared (and cached) by identity
class Catalog:
    """The fields a list's rules can use."""

    key: str
    fields: dict[str, Field]


def _catalog(key: str, *fields: Field) -> Catalog:
    return Catalog(key, {field.key: field for field in fields})


_JOB_FIELDS = (
    Field("title", "Title", Kind.TEXT, ("title",)),
    Field("company", "Company", Kind.TEXT, ("company__name",)),
    Field(
        "location",
        "Location",
        Kind.TEXT,
        ("location_city", "location_state", "location_text"),
        hint="Searches the city, state and the location as posted.",
    ),
    Field("location_city", "City", Kind.TEXT, ("location_city",)),
    Field("location_state", "State / region", Kind.TEXT, ("location_state",)),
    Field("location_text", "Location as posted", Kind.TEXT, ("location_text",)),
    Field(
        "workplace_type",
        "Workplace type",
        Kind.CHOICE,
        ("workplace_type",),
        tuple((str(v), str(label)) for v, label in Job.WorkplaceType.choices),
    ),
    Field("employment_type", "Employment type", Kind.TEXT, ("employment_type",)),
    Field("department", "Department", Kind.TEXT, ("department",)),
    Field("description", "Description", Kind.TEXT, ("description",)),
    Field("posting_url", "Posting link", Kind.TEXT, ("posting_url",)),
    Field("skill", "Skill", Kind.SKILL, hint="Matches any one of the job's skills."),
    Field("salary_min", "Salary minimum", Kind.NUMBER, ("salary_min",)),
    Field("salary_max", "Salary maximum", Kind.NUMBER, ("salary_max",)),
    Field("posted_at", "Posted", Kind.DATE, ("posted_at",)),
    Field("date_added", "Date added", Kind.DATE, ("date_added",)),
    Field(
        "posting_active",
        "Posting is open",
        Kind.BOOLEAN,
        ("posting_active",),
        hint="Only known for imported jobs; blank for the others.",
    ),
)

# The jobs the best skill matches choose from (any job of the user's).
JOB_CATALOG = _catalog("jobs", *_JOB_FIELDS)

# The Jobs page, whose rows also have a status (from their latest application)
# and when that last changed (see tracker/jobs.py:job_list).
JOB_LIST_CATALOG = _catalog(
    "job-list",
    *_JOB_FIELDS,
    Field(
        "status",
        "Status",
        Kind.CHOICE,
        ("latest_status",),
        tuple((str(v), str(label)) for v, label in Application.Status.choices),
        hint="Blank means no application yet.",
        nullable=True,
    ),
    Field("last_updated", "Last updated", Kind.DATE, ("last_updated",)),
)

COMPANY_CATALOG = _catalog(
    "companies",
    Field("name", "Name", Kind.TEXT, ("name",)),
    Field("website", "Website", Kind.TEXT, ("website",)),
    Field("careers_url", "Careers page", Kind.TEXT, ("careers_url",)),
    Field("mission_statement", "Mission statement", Kind.TEXT, ("mission_statement",)),
    Field(
        "is_staffing_agency", "Staffing agency", Kind.BOOLEAN, ("is_staffing_agency",)
    ),
    Field("job_count", "Your jobs", Kind.NUMBER, ("job_count",)),
    Field("date_added", "Date added", Kind.DATE, ("date_added",)),
)

SKILL_CATALOG = _catalog(
    "skills",
    Field("name", "Name", Kind.TEXT, ("name",)),
    Field("description", "Description", Kind.TEXT, ("description",)),
)

NAV_LINK_CATALOG = _catalog(
    "nav-links",
    Field("name", "Name", Kind.TEXT, ("name",)),
    Field("url", "URL", Kind.TEXT, ("url",)),
    Field("category", "Category", Kind.TEXT, ("category__name",)),
    Field(
        "link_type",
        "Type",
        Kind.CHOICE,
        ("link_type",),
        tuple((str(v), str(label)) for v, label in NavLink.LinkType.choices),
    ),
    Field("staff_only", "Staff only", Kind.BOOLEAN, ("staff_only",)),
    Field("order", "Order", Kind.NUMBER, ("order",)),
)

NAV_CATEGORY_CATALOG = _catalog(
    "nav-categories",
    Field("name", "Name", Kind.TEXT, ("name",)),
    Field("enabled", "Enabled", Kind.BOOLEAN, ("enabled",)),
    Field("staff_only", "Staff only", Kind.BOOLEAN, ("staff_only",)),
    Field("order", "Order", Kind.NUMBER, ("order",)),
    Field("link_count", "Links", Kind.NUMBER, ("link_count",)),
)


@dataclass(frozen=True)
class RuleSpec:
    """A rule as the queries and descriptions read it: a saved one (see
    of()) or an Advanced Search's, which isn't saved."""

    field: str
    operator: str
    negate: bool
    value: str
    value2: str

    @classmethod
    def of(cls, rule: SkillMatchRule) -> Self:
        return cls(rule.field, rule.operator, rule.negate, rule.value, rule.value2)


def operator_choices(kind: Kind) -> list[tuple[str, str]]:
    """(value, label) for each operator `kind` offers, each followed by its
    negation: ("contains", "contains"), ("not:contains", "doesn't contain")."""
    choices: list[tuple[str, str]] = []
    for key in KIND_OPERATORS[kind]:
        operator = OPERATORS[key]
        choices.append((key, operator.label))
        choices.append((NEGATION_PREFIX + key, operator.negated_label))
    return choices


def all_operator_choices() -> list[tuple[str, str]]:
    """Every operator choice, for validating whichever field was picked."""
    seen: dict[str, str] = {}
    for kind in Kind:
        seen.update(operator_choices(kind))
    return list(seen.items())


def split_operator(choice: str) -> tuple[str, bool]:
    """("not:contains") -> ("contains", True)."""
    if choice.startswith(NEGATION_PREFIX):
        return choice.removeprefix(NEGATION_PREFIX), True
    return choice, False


def join_operator(operator: str, negate: bool) -> str:
    return (NEGATION_PREFIX if negate else "") + operator


class FrontendConfig(TypedDict):
    fields: dict[str, dict[str, object]]
    operators: dict[str, list[dict[str, str]]]


def frontend_config(catalog: Catalog = JOB_CATALOG) -> FrontendConfig:
    """What the criteria page's JavaScript needs to adapt each rule's inputs
    to the chosen field."""
    return {
        "fields": {
            field.key: {
                "kind": field.kind.value,
                "choices": [{"value": v, "label": label} for v, label in field.choices],
                "hint": field.hint,
            }
            for field in catalog.fields.values()
        },
        "operators": {
            kind.value: [
                {
                    "value": value,
                    "label": label,
                    "arity": OPERATORS[split_operator(value)[0]].arity.value,
                }
                for value, label in operator_choices(kind)
            ]
            for kind in Kind
        },
    }


# --- Reading values ------------------------------------------------------------------


@dataclass(frozen=True)
class RuleValues:
    """A rule's validated, normalized values, as they're saved."""

    operator: str
    negate: bool
    value: str
    value2: str


def _all(filters: Iterable[Q]) -> Q:
    """The filters combined with AND (they must be a non-empty collection)."""
    combined = Q()
    for item in filters:
        combined &= item
    return combined


def _any(filters: Iterable[Q]) -> Q:
    """The filters combined with OR (they must be a non-empty collection)."""
    combined = Q()
    for item in filters:
        combined |= item
    return combined


def _split_list(text: str) -> list[str]:
    seen: dict[str, str] = {}
    for part in text.split(","):
        part = part.strip()
        if part:
            _ = seen.setdefault(part.casefold(), part)
    return list(seen.values())


def _parse_number(text: str) -> int:
    """A whole number, allowing $, commas and a k suffix: "$150,000", "150k"."""
    cleaned = re.sub(r"[\s$,]", "", text).lower()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(k?)", cleaned)
    if not match:
        raise ValidationError(f"“{text}” isn't a number.")
    number = float(match.group(1)) * (1000 if match.group(2) else 1)
    if number > MAX_NUMBER:  # including infinity, from hundreds of digits
        raise ValidationError(f"“{text}” is too large.")
    return round(number)


def _parse_date(text: str) -> date:
    try:
        return cast(date, forms.DateField().clean(text))
    except ValidationError:
        raise ValidationError(f"“{text}” isn't a date (use YYYY-MM-DD).") from None


def _parse_choice(field: Field, text: str) -> str:
    """The stored value for a choice typed as its value or its label."""
    for value, label in field.choices:
        if text.strip().casefold() in (value.casefold(), label.casefold()):
            return value
    options = ", ".join(label for _, label in field.choices)
    raise ValidationError(f"“{text}” isn't one of: {options}.")


def read_rule(
    field_key: str,
    operator_choice: str,
    value: str,
    value2: str,
    catalog: Catalog = JOB_CATALOG,
) -> RuleValues:
    """Validate and normalize one rule's inputs. Raises ValidationError."""
    field = catalog.fields.get(field_key)
    if field is None:
        raise ValidationError("Choose a field.")
    key, negate = split_operator(operator_choice)
    if key not in KIND_OPERATORS[field.kind]:
        raise ValidationError(f"“{field.label}” can't be compared that way.")
    arity = OPERATORS[key].arity
    value, value2 = value.strip(), value2.strip()

    if arity is Arity.NONE:
        return RuleValues(key, negate, "", "")

    parse = _value_parser(field)
    if arity is Arity.LIST:
        parts = _split_list(value)
        if not parts:
            raise ValidationError("Enter at least one value, separated by commas.")
        return RuleValues(key, negate, ", ".join(parse(part) for part in parts), "")

    if not value:
        raise ValidationError("Enter a value.")
    first = parse(value)
    if arity is Arity.ONE:
        return RuleValues(key, negate, first, "")

    if not value2:
        raise ValidationError("Enter the end of the range too.")
    second = parse(value2)
    starts_after_end = (
        int(first) > int(second)
        if field.kind is Kind.NUMBER
        else field.kind is Kind.DATE and first > second  # ISO dates sort as text
    )
    if starts_after_end:
        raise ValidationError("The range starts after it ends.")
    return RuleValues(key, negate, first, second)


def _value_parser(field: Field) -> Callable[[str], str]:
    match field.kind:
        case Kind.NUMBER:
            return lambda text: str(_parse_number(text))
        case Kind.DATE:
            return lambda text: _parse_date(text).isoformat()
        case Kind.CHOICE:
            return lambda text: _parse_choice(field, text)
        case _:
            return lambda text: text


# --- Querying ------------------------------------------------------------------------


def _text_q(lookups: Iterable[str], operator: str, values: list[str]) -> Q:
    """A job matches if any lookup matches any of the values (every lookup
    blank, for "is blank")."""
    lookups = tuple(lookups)
    if operator == "blank":
        return _all(
            Q(**{lookup: ""}) | Q(**{f"{lookup}__isnull": True}) for lookup in lookups
        )
    suffix = TEXT_LOOKUPS["equals" if operator == "in" else operator]
    return _any(
        Q(**{f"{lookup}__{suffix}": value}) for lookup in lookups for value in values
    )


def _skill_q(operator: str, values: list[str]) -> Q:
    """A job matches if one of its (not deleted) skills does."""
    skills = Job.skills.through.objects.filter(
        job_id=OuterRef("pk"), skill__is_deleted=False
    )
    if operator == "blank":
        return Q(~Exists(skills))
    return Q(Exists(skills.filter(_text_q(("skill__name",), operator, values))))


def _number_q(lookup: str, operator: str, value: str, value2: str) -> Q:
    match operator:
        case "blank":
            return Q(**{f"{lookup}__isnull": True})
        case "equals":
            return Q(**{lookup: int(value)})
        case "between":
            return Q(**{f"{lookup}__range": (int(value), int(value2))})
        case _:
            return Q(**{f"{lookup}__{operator}": int(value)})


def _date_q(lookup: str, operator: str, value: str, value2: str) -> Q:
    day = f"{lookup}__date"
    match operator:
        case "blank":
            return Q(**{f"{lookup}__isnull": True})
        case "on":
            return Q(**{day: date.fromisoformat(value)})
        case "before":
            return Q(**{f"{day}__lt": date.fromisoformat(value)})
        case "after":
            return Q(**{f"{day}__gt": date.fromisoformat(value)})
        case _:  # between
            return Q(
                **{
                    f"{day}__range": (
                        date.fromisoformat(value),
                        date.fromisoformat(value2),
                    )
                }
            )


def _boolean_q(lookup: str, operator: str) -> Q:
    if operator == "blank":
        return Q(**{f"{lookup}__isnull": True})
    return Q(**{lookup: operator == "true"})


def rule_q(rule: RuleSpec, catalog: Catalog = JOB_CATALOG) -> Q | None:
    """The filter for jobs that satisfy `rule`, or None if the rule no longer
    makes sense (an unknown field or operator, or a value that won't read)."""
    field = catalog.fields.get(rule.field)
    if field is None or rule.operator not in KIND_OPERATORS[field.kind]:
        return None
    try:
        # Read again so a rule edited outside the form can't break the dashboard.
        read = read_rule(
            field.key,
            join_operator(rule.operator, rule.negate),
            rule.value,
            rule.value2,
            catalog,
        )
        q = _kind_q(field, read)
    except (ValidationError, ValueError):
        return None
    if not read.negate:
        return q
    if field.nullable and read.operator != "blank":
        return ~q | Q(**{f"{field.lookups[0]}__isnull": True})
    return ~q


def _kind_q(field: Field, read: RuleValues) -> Q:
    match field.kind:
        case Kind.TEXT | Kind.CHOICE:
            return _text_q(field.lookups, read.operator, _split_list(read.value))
        case Kind.SKILL:
            return _skill_q(read.operator, _split_list(read.value))
        case Kind.NUMBER:
            return _number_q(field.lookups[0], read.operator, read.value, read.value2)
        case Kind.DATE:
            return _date_q(field.lookups[0], read.operator, read.value, read.value2)
        case Kind.BOOLEAN:
            return _boolean_q(field.lookups[0], read.operator)


def groups_q(
    groups: Iterable[Iterable[RuleSpec]], catalog: Catalog = JOB_CATALOG
) -> Q | None:
    """The filter for records that satisfy any group (all of its rules). None
    means no filtering: there are no groups, or none with a usable rule."""
    group_filters: list[Q] = []
    for group in groups:
        rules = [q for rule in group if (q := rule_q(rule, catalog)) is not None]
        if rules:
            group_filters.append(_all(rules))
    return _any(group_filters) if group_filters else None


def saved_rule_specs(groups: Iterable[SkillMatchGroup]) -> list[list[RuleSpec]]:
    """Saved groups as lists of rules, for groups_q()."""
    return [[RuleSpec.of(rule) for rule in group.rules.all()] for group in groups]


# --- Describing ----------------------------------------------------------------------


def describe_rule(rule: RuleSpec, catalog: Catalog = JOB_CATALOG) -> str:
    """The rule in words: `Location contains “Pittsburgh”`."""
    field = catalog.fields.get(rule.field)
    operator = OPERATORS.get(rule.operator)
    if field is None or operator is None:
        return "(unknown rule)"
    verb = operator.negated_label if rule.negate else operator.label
    label = dict(field.choices)
    match operator.arity:
        case Arity.NONE:
            tail = ""
        case Arity.RANGE:
            tail = f" {_show(field, rule.value, label)} and {_show(field, rule.value2, label)}"
        case Arity.LIST:
            tail = " " + " or ".join(
                _show(field, value, label) for value in _split_list(rule.value)
            )
        case Arity.ONE:
            tail = f" {_show(field, rule.value, label)}"
    return f"{field.label} {verb}{tail}"


def _show(field: Field, value: str, choice_labels: dict[str, str]) -> str:
    if field.kind is Kind.CHOICE:
        return choice_labels.get(value, value)
    if field.kind is Kind.NUMBER:
        return f"{int(value):,}" if value.isdigit() else value
    return f"“{value}”"


def describe_group(group: SkillMatchGroup) -> str:
    """The group's rules in words, joined by "and"."""
    return " and ".join(describe_rule(RuleSpec.of(rule)) for rule in group.rules.all())
