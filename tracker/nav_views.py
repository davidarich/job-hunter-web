"""Side panel links and their categories: the staff management pages, and the
page that shows an internal link in a frame."""

import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.http import request_user, require_staff

from .advanced_search import search_context
from .forms import NavCategoryForm, NavLinkForm
from .match_criteria import NAV_CATEGORY_CATALOG, NAV_LINK_CATALOG
from .models import CreationSource, NavLink
from .nav import is_app_url
from .ownership import (
    active_nav_categories,
    active_nav_links,
    deleted_nav_categories,
    deleted_nav_links,
    visible_nav_links,
)
from .paging import paging_context, parse_per_page
from .undo import offer_undo


@login_required
def nav_link_view(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """An internal link's page, framed inside the app."""
    link = get_object_or_404(visible_nav_links(request_user(request)), pk=pk)
    if not link.is_internal or is_app_url(link.url, request.get_host()):
        raise Http404("This link isn't shown inside the app.")
    return render(request, "tracker/nav_link_view.html", {"link": link})


# --- Links -------------------------------------------------------------------------


@login_required
def nav_links(request: HttpRequest) -> HttpResponse:
    """The side panel links (staff only). The q parameter searches names and URLs."""
    _ = require_staff(request)
    query = request.GET.get("q", "").strip()[:200]
    advanced, search = search_context(request, NAV_LINK_CATALOG, anchor="links")
    link_list = active_nav_links()
    if advanced is not None:
        query = ""  # Advanced Search replaces the basic search
        if advanced.criteria is not None:
            link_list = link_list.filter(advanced.criteria)
    elif query:
        link_list = link_list.filter(Q(name__icontains=query) | Q(url__icontains=query))
    # The side panel's order.
    link_list = link_list.select_related("category").order_by(
        "category__order", "category__name", "order", "name", "id"
    )
    per_page = parse_per_page(request.GET)
    page = Paginator(link_list, per_page).get_page(request.GET.get("page"))
    return render(
        request,
        "tracker/nav_links.html",
        {
            **search,
            "links": page,
            "query": query,
            "total_links": active_nav_links().count(),
            **paging_context(page, per_page, anchor="links"),
        },
    )


@login_required
def nav_link_add(request: HttpRequest) -> HttpResponse:
    """Add a side panel link (staff only)."""
    _ = require_staff(request)
    form = NavLinkForm(request.POST or None, app_host=request.get_host())
    if request.method == "POST" and form.is_valid():
        link = form.save()
        messages.success(request, f"Added {link.name}.")
        return redirect("tracker:nav_links")
    return render(
        request,
        "tracker/nav_link_form.html",
        {
            "form": form,
            "heading": "Add link",
            "submit_label": "Add link",
            "action": reverse("tracker:nav_link_add"),
            "has_categories": active_nav_categories().exists(),
        },
    )


@login_required
def nav_link_edit(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """View and edit a side panel link (staff only)."""
    _ = require_staff(request)
    link = get_object_or_404(active_nav_links(), pk=pk)
    original_name = link.name
    form = NavLinkForm(request.POST or None, instance=link, app_host=request.get_host())
    if request.method == "POST" and form.is_valid():
        _ = form.save()
        messages.success(request, f"Saved {link.name}.")
        return redirect("tracker:nav_links")
    return render(
        request,
        "tracker/nav_link_form.html",
        {
            "form": form,
            "link_name": original_name,
            "creation_source": CreationSource(link.creation_source).label,
            "heading": f"Edit {original_name}",
            "submit_label": "Save changes",
            "action": reverse("tracker:nav_link_edit", args=[link.id]),
            "delete_action": reverse("tracker:nav_link_delete", args=[link.id]),
            "has_categories": True,
        },
    )


@login_required
@require_POST
def nav_link_delete(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Soft-delete a side panel link (staff only)."""
    _ = require_staff(request)
    link = get_object_or_404(active_nav_links(), pk=pk)
    link.is_deleted, link.deleted_at = True, timezone.now()
    link.save(update_fields=["is_deleted", "deleted_at"])
    offer_undo(request, "nav_link", link.id, link.name)
    return redirect("tracker:nav_links")


def restore_nav_link(record_id: uuid.UUID) -> str | None:
    """Undelete a link; return why not, if it can't be."""
    link = deleted_nav_links().filter(id=record_id).first()
    if link is None:
        return "it's no longer deleted, or doesn't exist."
    link.is_deleted, link.deleted_at = False, None
    link.save(update_fields=["is_deleted", "deleted_at"])
    return None


@login_required
@require_POST
def nav_link_restore(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Restore a deleted link (staff only)."""
    _ = require_staff(request)
    link: NavLink = get_object_or_404(
        deleted_nav_links().select_related("category"), pk=pk
    )
    error = restore_nav_link(link.id)
    if error:
        messages.error(request, f"Couldn't restore {link.name}: {error}")
    elif link.category.is_deleted:
        messages.success(
            request,
            f"Restored {link.name}, but it stays hidden until its category, "
            + f"{link.category.name}, is restored.",
        )
    else:
        messages.success(request, f"Restored {link.name}.")
    return redirect("tracker:admin_recently_deleted")


# --- Categories --------------------------------------------------------------------


@login_required
def nav_categories(request: HttpRequest) -> HttpResponse:
    """The side panel categories (staff only). The q parameter searches names."""
    _ = require_staff(request)
    query = request.GET.get("q", "").strip()[:200]
    advanced, search = search_context(
        request, NAV_CATEGORY_CATALOG, anchor="categories"
    )
    category_list = active_nav_categories()
    if advanced is None and query:
        category_list = category_list.filter(name__icontains=query)
    category_list = category_list.annotate(
        link_count=Count("links", filter=Q(links__is_deleted=False))
    )
    if advanced is not None:
        query = ""  # Advanced Search replaces the basic search
        if advanced.criteria is not None:
            category_list = category_list.filter(advanced.criteria)
    category_list = category_list.order_by("order", "name", "id")
    per_page = parse_per_page(request.GET)
    page = Paginator(category_list, per_page).get_page(request.GET.get("page"))
    return render(
        request,
        "tracker/nav_categories.html",
        {
            **search,
            "categories": page,
            "query": query,
            "total_categories": active_nav_categories().count(),
            **paging_context(page, per_page, anchor="categories"),
        },
    )


@login_required
def nav_category_add(request: HttpRequest) -> HttpResponse:
    """Add a side panel category (staff only)."""
    _ = require_staff(request)
    form = NavCategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        category = form.save()
        messages.success(request, f"Added {category.name}.")
        return redirect("tracker:nav_categories")
    return render(
        request,
        "tracker/nav_category_form.html",
        {
            "form": form,
            "heading": "Add category",
            "submit_label": "Add category",
            "action": reverse("tracker:nav_category_add"),
        },
    )


@login_required
def nav_category_edit(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """View and edit a side panel category (staff only)."""
    _ = require_staff(request)
    category = get_object_or_404(active_nav_categories(), pk=pk)
    original_name = category.name
    form = NavCategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        _ = form.save()
        messages.success(request, f"Saved {category.name}.")
        return redirect("tracker:nav_categories")
    return render(
        request,
        "tracker/nav_category_form.html",
        {
            "form": form,
            "category_name": original_name,
            "creation_source": CreationSource(category.creation_source).label,
            "links": active_nav_links().filter(category=category),
            "heading": f"Edit {original_name}",
            "submit_label": "Save changes",
            "action": reverse("tracker:nav_category_edit", args=[category.id]),
            "delete_action": reverse("tracker:nav_category_delete", args=[category.id]),
        },
    )


@login_required
@require_POST
def nav_category_delete(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Soft-delete a category, which hides its links (staff only)."""
    _ = require_staff(request)
    category = get_object_or_404(active_nav_categories(), pk=pk)
    category.is_deleted, category.deleted_at = True, timezone.now()
    category.save(update_fields=["is_deleted", "deleted_at"])
    offer_undo(request, "nav_category", category.id, category.name)
    return redirect("tracker:nav_categories")


def restore_nav_category(record_id: uuid.UUID) -> str | None:
    """Undelete a category; return why not, if it can't be."""
    category = deleted_nav_categories().filter(id=record_id).first()
    if category is None:
        return "it's no longer deleted, or doesn't exist."
    if active_nav_categories().filter(name__iexact=category.name).exists():
        return "a category with the same name has since been added."
    category.is_deleted, category.deleted_at = False, None
    category.save(update_fields=["is_deleted", "deleted_at"])
    return None


@login_required
@require_POST
def nav_category_restore(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Restore a deleted category, with its links (staff only)."""
    _ = require_staff(request)
    category = get_object_or_404(deleted_nav_categories(), pk=pk)
    error = restore_nav_category(category.id)
    if error:
        messages.error(request, f"Couldn't restore {category.name}: {error}")
    else:
        messages.success(request, f"Restored {category.name}.")
    return redirect("tracker:admin_recently_deleted")
