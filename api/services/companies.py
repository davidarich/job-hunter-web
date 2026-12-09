"""The shared companies list: anyone can read it; only staff add or change companies."""

import uuid
from typing import cast

from django.db.models import Count, Q, QuerySet
from django.db.models.functions import Lower
from django.http import Http404

from accounts.models import User
from tracker.forms import CompanyForm
from tracker.models import Company, CreationSource
from tracker.ownership import active_companies

from ..errors import FieldErrors, form_data, form_errors
from ..paging import page_of
from ..schemas import (
    CompanyIn,
    CompanyOut,
    CompanyPatch,
    CreationSourceValue,
    Page,
    SearchParams,
)
from .permissions import require_staff

STAFF_ONLY = "Only staff can add or change companies."


def companies_with_counts(user: User) -> QuerySet[Company]:
    """The companies, each annotated with job_count (`user`'s jobs there, not deleted)."""
    return active_companies().annotate(
        job_count=Count("jobs", filter=Q(jobs__is_deleted=False, jobs__user_owner=user))
    )


def company_out(company: Company) -> CompanyOut:
    return CompanyOut(
        id=company.id,
        name=company.name,
        website=company.website,
        careers_url=company.careers_url,
        mission_statement=company.mission_statement,
        is_staffing_agency=company.is_staffing_agency,
        job_count=cast(int, vars(company).get("job_count", 0)),
        date_added=company.date_added,
        creation_source=cast(CreationSourceValue, company.creation_source),
    )


def get_company(user: User, company_id: uuid.UUID) -> Company:
    """A company (a deleted or unknown one is a 404)."""
    company = companies_with_counts(user).filter(id=company_id).first()
    if company is None:
        raise Http404("No company with this ID.")
    return company


def company_values(payload: CompanyIn | CompanyPatch) -> dict[str, str]:
    """The form values a request sends (for a PATCH, only the fields it sent)."""
    values = {
        "name": payload.name,
        "website": payload.website,
        "careers_url": payload.careers_url,
        "mission_statement": payload.mission_statement,
        "is_staffing_agency": "true" if payload.is_staffing_agency else "false",
    }
    if isinstance(payload, CompanyIn):
        return values
    return {k: v for k, v in values.items() if k in payload.model_fields_set}


def save_company(company: Company, data: dict[str, str]) -> Company:
    """Validate and save `company` with the web app's form (including its
    check that company names are unique)."""
    form = CompanyForm(form_data(data), instance=company)
    if not form.is_valid():
        raise FieldErrors(form_errors(form))
    return form.save()


def list_companies(user: User, params: SearchParams) -> Page[CompanyOut]:
    """The companies (not deleted), by name; `q` searches names."""
    companies = companies_with_counts(user)
    if query := params.q.strip():
        companies = companies.filter(name__icontains=query)
    return page_of(companies.order_by(Lower("name"), "id"), params, company_out)


def company_detail(user: User, company_id: uuid.UUID) -> CompanyOut:
    return company_out(get_company(user, company_id))


def create_company(
    user: User, payload: CompanyIn, source: CreationSource
) -> CompanyOut:
    """Add a company (staff only). Names are unique, ignoring case."""
    require_staff(user, STAFF_ONLY)
    new = Company(creation_source=source)
    company = save_company(new, company_values(payload))
    return company_detail(user, company.id)


def update_company(
    user: User, company_id: uuid.UUID, payload: CompanyPatch
) -> CompanyOut:
    """Change a company (staff only); only the fields sent are changed."""
    require_staff(user, STAFF_ONLY)
    company = get_company(user, company_id)
    current = {
        "name": company.name,
        "website": company.website,
        "careers_url": company.careers_url,
        "mission_statement": company.mission_statement,
        "is_staffing_agency": "true" if company.is_staffing_agency else "false",
    }
    _ = save_company(company, current | company_values(payload))
    return company_detail(user, company_id)
