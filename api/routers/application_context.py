"""Everything an AI needs to fill in job applications for the user, in one call."""

from django.http import HttpRequest
from ninja import Query, Router

from ..auth import TokenAuth, api_user
from ..schemas import ERRORS, ApplicationContextOut, ApplicationContextParams
from ..services.application_context import application_context

router = Router(tags=["Application context"])


@router.get(
    "",
    response={200: ApplicationContextOut, **ERRORS},
    auth=TokenAuth("application-context:read"),
)
def get_application_context(
    request: HttpRequest, params: Query[ApplicationContextParams]
) -> ApplicationContextOut:
    """Your profile, resume and context notes: what an AI needs to fill in job
    applications and write answers to their questions, resumes and cover
    letters for you.

    `context` holds the notes you wrote on the Context page for AI to
    consider (work authorization, salary expectations, what to stress...).
    Each note says what it's for; with `purpose` (application, resume or
    cover_letter), only the notes for that come back, and `purpose` echoes
    it. Without `purpose`, all your notes come back. Resume dates are months,
    as YYYY-MM.

    With `application_id` (one of your jobs' IDs), `job` holds that job's
    details, as `GET /jobs/{id}` gives them; without it, `job` is null.
    """
    return application_context(api_user(request), params.application_id, params.purpose)
