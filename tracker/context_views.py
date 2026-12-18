"""The Context page: titled notes a user writes for AI to consider when it
fills in application questions and writes answers, resumes and cover letters
for them. Each note says which of those it's used for.

The notes are given out with the user's profile and resume by the API's
/application-context endpoint (api/routers/application_context.py), all of
them or only those for one purpose. Each
note has add and edit pages; deleting one is a soft delete, with Undo and
Recently deleted, as for resume entries.
"""

import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.http import request_user
from accounts.models import User

from .forms import ContextNoteForm
from .models import ContextNote
from .ownership import context_notes_for, deleted_context_notes_for
from .undo import offer_undo

# How a deleted note's undo is remembered (see tracker/undo.py).
UNDO_KIND = "context_note"


def note_or_404(request: HttpRequest, pk: uuid.UUID) -> ContextNote:
    """One of the user's notes; anyone else's is a 404."""
    note = context_notes_for(request_user(request)).filter(pk=pk).first()
    if note is None:
        raise Http404("No such note.")
    return note


@login_required
def context(request: HttpRequest) -> HttpResponse:
    """The user's context notes, oldest first."""
    return render(
        request,
        "tracker/context.html",
        {"notes": context_notes_for(request_user(request))},
    )


def note_form_page(request: HttpRequest, note: ContextNote | None) -> HttpResponse:
    """Add (note is None) or edit one of the user's notes."""
    form = ContextNoteForm(request.POST or None, instance=note)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        saved.user_owner = request_user(request)
        saved.save()
        messages.success(request, f"Saved {saved}.")
        return redirect(f"{reverse('tracker:context')}#note-{saved.id}")
    page: dict[str, object] = {"form": form}
    if note is None:
        page |= {
            "heading": "Add context",
            "submit_label": "Add context",
            "action": reverse("tracker:context_note_add"),
        }
    else:
        page |= {
            "heading": f"Edit {note}",
            "note_name": str(note),
            "submit_label": "Save changes",
            "action": reverse("tracker:context_note_edit", args=[note.id]),
            "delete_action": reverse("tracker:context_note_delete", args=[note.id]),
        }
    return render(request, "tracker/context_note_form.html", page)


@login_required
def context_note_add(request: HttpRequest) -> HttpResponse:
    return note_form_page(request, None)


@login_required
def context_note_edit(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Edit one of the user's notes; anyone else's is a 404."""
    return note_form_page(request, note_or_404(request, pk))


@login_required
@require_POST
def context_note_delete(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Soft-delete one of the user's notes (with an Undo button); anyone
    else's is a 404."""
    note = note_or_404(request, pk)
    note.is_deleted, note.deleted_at = True, timezone.now()
    note.save(update_fields=["is_deleted", "deleted_at"])
    offer_undo(request, UNDO_KIND, note.id, str(note))
    return redirect("tracker:context")


def restore_note(user: User, record_id: uuid.UUID) -> str | None:
    """Undelete one of the user's notes; return why not, if it can't be."""
    note = deleted_context_notes_for(user).filter(id=record_id).first()
    if note is None:
        return "it's no longer deleted, or doesn't exist."
    note.is_deleted, note.deleted_at = False, None
    note.save(update_fields=["is_deleted", "deleted_at"])
    return None


@login_required
@require_POST
def context_note_restore(request: HttpRequest, pk: uuid.UUID) -> HttpResponse:
    """Restore one of the user's deleted notes (from Recently deleted)."""
    user = request_user(request)
    note = deleted_context_notes_for(user).filter(pk=pk).first()
    if note is None:
        raise Http404("No such deleted note.")
    error = restore_note(user, note.id)
    if error:
        messages.error(request, f"Couldn't restore {note}: {error}")
    else:
        messages.success(request, f"Restored {note} to your context.")
    return redirect("tracker:recently_deleted")
