"""A user's context notes: their standing instructions for AI writing their
application answers and documents (the Context page), each saying which of
those it's for. Validated by the page's own form; nothing here deletes a note
(that's done on the page)."""

import uuid
from collections.abc import Mapping

from django.http import Http404

from accounts.models import User
from tracker.forms import ContextNoteForm
from tracker.models import CONTEXT_PURPOSES, ContextNote
from tracker.ownership import context_notes_for

from ..errors import FieldErrors, form_data, form_errors
from ..schemas import (
    ContextNoteIn,
    ContextNoteOut,
    ContextNotePatch,
    ContextPurposeValue,
)

NOT_FOUND = "No such context note."
# The note's fields the API sets, in the form's order.
FIELDS = ("title", "text", *CONTEXT_PURPOSES.values())

type NoteValues = Mapping[str, str | bool]


def context_note_out(note: ContextNote) -> ContextNoteOut:
    return ContextNoteOut(
        id=note.id,
        title=note.title,
        text=note.text,
        use_for_application=note.use_for_application,
        use_for_resume=note.use_for_resume,
        use_for_cover_letter=note.use_for_cover_letter,
        updated_at=note.updated_at,
    )


def note_values(note: ContextNote) -> dict[str, str | bool]:
    return {field: getattr(note, field) for field in FIELDS}


def get_context_note(user: User, note_id: uuid.UUID) -> ContextNote:
    """One of the user's live notes (another user's, or a deleted one, isn't
    found)."""
    note = context_notes_for(user).filter(id=note_id).first()
    if note is None:
        raise Http404(NOT_FOUND)
    return note


def save_context_note(values: NoteValues, note: ContextNote) -> ContextNote:
    """Save `values` through the Context page's form: as a browser sends it, a
    ticked box is "on" and an unticked one isn't sent."""
    data: dict[str, str] = {}
    for field, value in values.items():
        if isinstance(value, str):
            data[field] = value
        elif value:
            data[field] = "on"
    form = ContextNoteForm(form_data(data), instance=note)
    if not form.is_valid():
        raise FieldErrors(form_errors(form))
    return form.save()


def list_context_notes(
    user: User, title: str = "", purpose: ContextPurposeValue | None = None
) -> list[ContextNoteOut]:
    """The user's live notes, oldest first; with `title`, only those whose
    title is exactly it (trimmed, case-sensitive); with `purpose`, only those
    for it."""
    notes = context_notes_for(user, purpose)
    if title := title.strip():
        notes = notes.filter(title=title)
    return [context_note_out(note) for note in notes]


def context_note_detail(user: User, note_id: uuid.UUID) -> ContextNoteOut:
    return context_note_out(get_context_note(user, note_id))


def create_context_note(user: User, payload: ContextNoteIn) -> ContextNoteOut:
    note = save_context_note(payload.model_dump(), ContextNote(user_owner=user))
    return context_note_out(note)


def update_context_note(
    user: User, note_id: uuid.UUID, payload: ContextNotePatch
) -> ContextNoteOut:
    """Change one of the user's notes; only the fields sent are changed."""
    note = get_context_note(user, note_id)
    changes = payload.model_dump(include=payload.model_fields_set)
    return context_note_out(save_context_note(note_values(note) | changes, note))
