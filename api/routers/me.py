"""Who an access token belongs to."""

from django.http import HttpRequest
from ninja import Router

from ..auth import TokenAuth, api_user
from ..schemas import ERRORS, MeOut

router = Router(tags=["Me"])


@router.get("", response={200: MeOut, **ERRORS}, auth=TokenAuth("profile:read"))
def me(request: HttpRequest) -> MeOut:
    """The user your access token belongs to."""
    user = api_user(request)
    return MeOut(id=user.id, email=user.email, name=user.get_display_name())
