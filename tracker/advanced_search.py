"""Advanced Search for the app's lists.

A list's Advanced Search link replaces its search and filters with the same
criteria builder as the dashboard's best skill matches (match_criteria.py):
groups of rules, where a record must satisfy every rule of at least one
group. Nothing is saved. The criteria live in the page's query string, so a
search survives paging and sorting, and can be bookmarked or shared:

    adv                  present while Advanced Search is on
    rules-<n>-<field>    the n-th rule's group, field, operator and value(s),
                         with the formset's management fields (match_settings.py)

The Basic Search link leaves Advanced Search, dropping the criteria (and the
basic search, which Advanced Search ignores) while keeping the rest, such as
the sort, the page size and the Jobs page's view.
"""

from dataclasses import dataclass
from urllib.parse import urlencode

from django.db.models import Q
from django.forms import BaseFormSet
from django.http import HttpRequest

from .match_criteria import Catalog, frontend_config, groups_q
from .match_settings import (
    FORMSET_PREFIX,
    RuleForm,
    entered_groups,
    grouped_forms,
    rule_formset_class,
)

ADVANCED_PARAM = "adv"
# The basic search and filters, which Advanced Search replaces.
BASIC_PARAMS = ("q", "status", "company")


@dataclass(frozen=True)
class AdvancedSearch:
    """An Advanced Search as the page shows it."""

    formset: BaseFormSet[RuleForm]
    # Nothing narrows the list while the criteria have errors.
    criteria: Q | None
    basic_url: str
    # The query parameters the form carries along (sort, page size, ...).
    hidden: list[tuple[str, str]]
    config: dict[str, object]

    @property
    def groups(self) -> list[tuple[int, list[RuleForm]]]:
        return grouped_forms(self.formset)

    @property
    def next_group(self) -> int:
        return max((number for number, _ in self.groups), default=-1) + 1

    @property
    def empty_form(self) -> RuleForm:
        return self.formset.empty_form

    @property
    def has_errors(self) -> bool:
        return self.formset.is_bound and not self.formset.is_valid()

    @property
    def applied(self) -> bool:
        """Whether the criteria narrow the list."""
        return self.criteria is not None


def _kept_params(request: HttpRequest) -> list[tuple[str, str]]:
    """The query parameters that carry over between basic and advanced search."""
    dropped = {ADVANCED_PARAM, "page", *BASIC_PARAMS}
    return [
        (key, value)
        for key, values in request.GET.lists()
        if key not in dropped and not key.startswith(f"{FORMSET_PREFIX}-")
        for value in values
    ]


def _url(request: HttpRequest, params: list[tuple[str, str]], anchor: str) -> str:
    query = f"?{urlencode(params)}" if params else ""
    return f"{request.path}{query}#{anchor}"


def advanced_url(request: HttpRequest, anchor: str) -> str:
    """The link to a list's Advanced Search."""
    return _url(request, [*_kept_params(request), (ADVANCED_PARAM, "1")], anchor)


def advanced_search(
    request: HttpRequest, catalog: Catalog, anchor: str
) -> AdvancedSearch | None:
    """The request's Advanced Search, or None for the basic search."""
    if ADVANCED_PARAM not in request.GET:
        return None
    kept = _kept_params(request)
    entered = f"{FORMSET_PREFIX}-TOTAL_FORMS" in request.GET
    formset_class = rule_formset_class(catalog, 0 if entered else 1)
    formset = formset_class(request.GET if entered else None, prefix=FORMSET_PREFIX)
    criteria = (
        groups_q(entered_groups(formset), catalog)
        if entered and formset.is_valid()
        else None
    )
    return AdvancedSearch(
        formset=formset,
        criteria=criteria,
        basic_url=_url(request, kept, anchor),
        hidden=kept,
        config=dict(frontend_config(catalog)),
    )


def search_context(
    request: HttpRequest, catalog: Catalog, anchor: str
) -> tuple[AdvancedSearch | None, dict[str, object]]:
    """The Advanced Search (if on) and the template context every list needs:
    `advanced` (it or None), `advanced_url` and `search_filtered` (whether the
    criteria narrow the list)."""
    advanced = advanced_search(request, catalog, anchor)
    return advanced, {
        "advanced": advanced,
        "advanced_url": advanced_url(request, anchor),
        "advanced_filtered": advanced is not None and advanced.applied,
    }
