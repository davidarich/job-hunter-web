"""Staff-only checks for the shared, staff-managed records (skills, companies)."""

from ninja.errors import HttpError

from accounts.models import User


def require_staff(user: User, message: str) -> None:
    """Refuse (403, with `message`) a change by anyone but staff."""
    if not user.is_staff:
        raise HttpError(403, message)
