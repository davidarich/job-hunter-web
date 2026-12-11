"""The forms for building criteria: the best skill matches' saved settings and
every list's Advanced Search (tracker/advanced_search.py).

A page edits every rule as one flat formset. Each row says which group it
belongs to (a number; JavaScript adds rows and groups, and hides deleted ones),
so no nested formsets are needed. Saving the settings replaces the user's groups.
"""

from collections.abc import Mapping
from functools import cache
from typing import ClassVar, cast, override

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.forms import BaseFormSet, formset_factory

from accounts.models import User

from .match_criteria import (
    JOB_CATALOG,
    KIND_OPERATORS,
    OPERATORS,
    Arity,
    Catalog,
    Kind,
    RuleSpec,
    all_operator_choices,
    join_operator,
    operator_choices,
    read_rule,
)
from .models import SkillMatchGroup, SkillMatchRule
from .ownership import skill_match_groups_for

MAX_RULES = 100
FORMSET_PREFIX = "rules"
VALUE_LENGTH = 500
VALUE2_LENGTH = 200


class RuleForm(forms.Form):
    """One rule: field, operator and value(s), in the group `group`. Use
    rule_form_class() for the fields of a catalog other than the jobs'."""

    catalog: ClassVar[Catalog] = JOB_CATALOG

    group: forms.IntegerField = forms.IntegerField(
        min_value=0, initial=0, widget=forms.HiddenInput()
    )
    field: forms.ChoiceField = forms.ChoiceField(
        label="Field",
        widget=forms.Select(attrs={"data-role": "field"}),
        error_messages={"required": "Choose a field."},
    )
    operator: forms.ChoiceField = forms.ChoiceField(
        label="Operator",
        choices=all_operator_choices(),
        widget=forms.Select(attrs={"data-role": "operator"}),
        error_messages={"required": "Choose how to compare."},
    )
    value: forms.CharField = forms.CharField(
        label="Value", required=False, max_length=VALUE_LENGTH
    )
    value2: forms.CharField = forms.CharField(
        label="To", required=False, max_length=VALUE2_LENGTH
    )

    @override
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # pyright: ignore[reportArgumentType]
        field = cast(forms.ChoiceField, self.fields["field"])
        field.choices = [
            (key, field.label) for key, field in self.catalog.fields.items()
        ]
        # Offer only the operators that suit the chosen field (JavaScript keeps
        # this up to date); the field itself still accepts any, then clean() checks.
        self.fields["operator"].widget = forms.Select(
            attrs={"data-role": "operator"}, choices=operator_choices(self.kind)
        )

    @property
    def field_key(self) -> str:
        value = cast(object, self["field"].value())
        fields = self.catalog.fields
        return (
            value if isinstance(value, str) and value in fields else next(iter(fields))
        )

    @property
    def kind(self) -> Kind:
        return self.catalog.fields[self.field_key].kind

    @property
    def arity(self) -> Arity:
        operator = cast(object, self["operator"].value())
        if isinstance(operator, str):
            key = operator.removeprefix("not:")
            if key in OPERATORS and key in KIND_OPERATORS[self.kind]:
                return OPERATORS[key].arity
        return Arity.ONE

    @property
    def group_number(self) -> int:
        try:
            return max(0, int(cast(str, self["group"].value())))
        except (TypeError, ValueError):
            return 0

    @property
    def is_deleted(self) -> bool:
        return bool(self.fields.get("DELETE") and self["DELETE"].value())

    @property
    def choices(self) -> tuple[tuple[str, str], ...]:
        return self.catalog.fields[self.field_key].choices

    @property
    def hint(self) -> str:
        return self.catalog.fields[self.field_key].hint

    @property
    def value_type(self) -> str:
        return {Kind.DATE: "date"}.get(self.kind, "text")

    @override
    def clean(self) -> dict[str, object]:
        cleaned = cast(dict[str, object], super().clean() or self.cleaned_data)
        field = cleaned.get("field")
        operator = cleaned.get("operator")
        if not isinstance(field, str) or not isinstance(operator, str):
            return cleaned
        try:
            read = read_rule(
                field,
                operator,
                cast(str, cleaned.get("value", "")),
                cast(str, cleaned.get("value2", "")),
                self.catalog,
            )
        except ValidationError as error:
            if (
                operator.removeprefix("not:")
                not in KIND_OPERATORS[self.catalog.fields[field].kind]
            ):
                self.add_error("operator", error)
            elif (
                OPERATORS[operator.removeprefix("not:")].arity is Arity.RANGE
                and cleaned.get("value")
                and not cleaned.get("value2")
            ):
                self.add_error("value2", error)
            else:
                self.add_error("value", error)
            return cleaned
        cleaned["operator"] = read.operator
        cleaned["negate"] = read.negate
        cleaned["value"] = read.value
        cleaned["value2"] = read.value2
        return cleaned


@cache
def rule_form_class(catalog: Catalog) -> type[RuleForm]:
    """The rule form for `catalog`'s fields."""

    class CatalogRuleForm(RuleForm):
        pass

    CatalogRuleForm.catalog = catalog
    return CatalogRuleForm


@cache
def rule_formset_class(catalog: Catalog, extra: int) -> type[BaseFormSet[RuleForm]]:
    """The formset of rules for `catalog`, with `extra` blank rows."""
    return formset_factory(
        rule_form_class(catalog),
        formset=BaseFormSet,
        extra=extra,
        can_delete=True,
        max_num=MAX_RULES,
        validate_max=True,
    )


def saved_rule_initial(user: User) -> list[dict[str, object]]:
    """The user's saved rules as formset rows, in group order."""
    rows: list[dict[str, object]] = []
    for number, group in enumerate(skill_match_groups_for(user)):
        rows.extend(
            {
                "group": number,
                "field": rule.field,
                "operator": join_operator(rule.operator, rule.negate),
                "value": rule.value,
                "value2": rule.value2,
            }
            for rule in group.rules.all()
        )
    return rows


def rule_formset(
    user: User, data: Mapping[str, str] | None = None
) -> BaseFormSet[RuleForm]:
    """The settings formset: the user's saved rules, or `data` as posted. With
    no rules yet there's one blank row to start from."""
    initial = saved_rule_initial(user)
    # One blank row to start from if there are no rules yet.
    formset_class = rule_formset_class(JOB_CATALOG, 0 if initial else 1)
    return formset_class(data, initial=initial, prefix=FORMSET_PREFIX)


def grouped_forms(formset: BaseFormSet[RuleForm]) -> list[tuple[int, list[RuleForm]]]:
    """The formset's rows by group, in group order (deleted rows included, for
    redisplaying a form with errors)."""
    groups: dict[int, list[RuleForm]] = {}
    for form in formset.forms:
        groups.setdefault(form.group_number, []).append(form)
    return sorted(groups.items())


@transaction.atomic
def save_rules(user: User, formset: BaseFormSet[RuleForm]) -> int:
    """Replace the user's groups with the formset's rules. Rows are grouped by
    their group number, the numbers only mattering for order. Returns the
    number of groups saved."""
    by_group: dict[int, list[RuleForm]] = {}
    for form in formset.forms:
        # Skip untouched blank rows (no cleaned data) and the ones removed.
        if not form.cleaned_data or form.cleaned_data.get("DELETE"):
            continue
        by_group.setdefault(cast(int, form.cleaned_data["group"]), []).append(form)

    _ = SkillMatchGroup.objects.filter(user_owner=user).delete()
    for position, (_number, forms_in_group) in enumerate(sorted(by_group.items())):
        group = SkillMatchGroup.objects.create(user_owner=user, position=position)
        _ = SkillMatchRule.objects.bulk_create(
            SkillMatchRule(
                group=group,
                position=index,
                field=cast(str, form.cleaned_data["field"]),
                operator=cast(str, form.cleaned_data["operator"]),
                negate=cast(bool, form.cleaned_data["negate"]),
                value=cast(str, form.cleaned_data["value"]),
                value2=cast(str, form.cleaned_data["value2"]),
            )
            for index, form in enumerate(forms_in_group)
        )
    return len(by_group)


def entered_groups(formset: BaseFormSet[RuleForm]) -> list[list[RuleSpec]]:
    """The rules of a valid formset as groups, in group order, leaving out
    removed and blank rows and any group left with no rules."""
    by_group: dict[int, list[RuleSpec]] = {}
    for form in formset.forms:
        data = form.cleaned_data
        if not data or data.get("DELETE"):
            continue
        by_group.setdefault(cast(int, data["group"]), []).append(
            RuleSpec(
                field=cast(str, data["field"]),
                operator=cast(str, data["operator"]),
                negate=cast(bool, data["negate"]),
                value=cast(str, data["value"]),
                value2=cast(str, data["value2"]),
            )
        )
    return [rules for _number, rules in sorted(by_group.items())]
