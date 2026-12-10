"""The side panel's staff-managed navigation links."""

from urllib.parse import SplitResult, urlsplit

from django.db.models import Prefetch
from django.http import HttpRequest
from django.utils.functional import SimpleLazyObject

from accounts.models import User

from .models import NavCategory
from .ownership import visible_nav_categories, visible_nav_links


def _address(url: SplitResult) -> tuple[str, int | None]:
    """A URL's host and port, with the default web ports left out."""
    port = None if url.port in {80, 443} else url.port
    return (url.hostname or "").rstrip("."), port


def is_app_url(url: str, app_host: str) -> bool:
    """Whether `url` is on this app's own host. Such a page mustn't be framed:
    the frame's sandbox can't contain a page from the app's own origin."""
    return _address(urlsplit(url)) == _address(urlsplit(f"//{app_host}"))


def panel_categories(user: User) -> list[NavCategory]:
    """The categories `user` may see that have links they may see, each with
    them in `panel_links`."""
    links = visible_nav_links(user).order_by("order", "name", "id")
    categories = (
        visible_nav_categories(user)
        .prefetch_related(Prefetch("links", queryset=links, to_attr="panel_links"))
        .order_by("order", "name", "id")
    )
    return [category for category in categories if vars(category)["panel_links"]]


def side_panel(request: HttpRequest) -> dict[str, object]:
    """Context processor: the categories to list in the side panel. Lazy, so
    pages without the panel don't query them."""

    def categories() -> list[NavCategory]:
        user = request.user
        return panel_categories(user) if isinstance(user, User) else []

    return {"nav_categories": SimpleLazyObject(categories)}
