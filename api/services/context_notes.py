"""A user's context notes: their standing instructions for AI writing their
application answers and documents (the Context page). Validated by the
page's own form; nothing here deletes a note (that's done on the page)."""

import uuid

from django.http import Http404

from accounts.models import User
from tracker.forms import ContextNoteForm
from tracker.models import ContextNote
from tracker.ownership import context_notes_for

from ..errors import FieldErrors, form_data, form_errors
from ..schemas import ContextNoteIn, ContextNoteOut, ContextNotePatch

NOT_FOUND = "No such context note."


def context_note_out(note: ContextNote) -> ContextNoteOut:
    return ContextNoteOut(
        id=note.id, title=note.title, text=note.text, updated_at=note.updated_at
    )


def get_context_note(user: User, note_id: uuid.UUID) -> ContextNote:
    """One of the user's live notes (another user's, or a deleted one, isn't
    found)."""
    note = context_notes_for(user).filter(id=note_id).first()
    if note is None:
        raise Http404(NOT_FOUND)
    return note


def save_context_note(data: dict[str, str], note: ContextNote) -> ContextNote:
    form = ContextNoteForm(form_data(data), instance=note)
    if not form.is_valid():
        raise FieldErrors(form_errors(form))
    return form.save()


def list_context_notes(user: User, title: str = "") -> list[ContextNoteOut]:
    """The user's live notes, oldest first; with `title`, only those whose
    title is exactly it (trimmed, case-sensitive)."""
    notes = context_notes_for(user)
    if title := title.strip():
        notes = notes.filter(title=title)
    return [context_note_out(note) for note in notes]


def context_note_detail(user: User, note_id: uuid.UUID) -> ContextNoteOut:
    return context_note_out(get_context_note(user, note_id))


def create_context_note(user: User, payload: ContextNoteIn) -> ContextNoteOut:
    note = save_context_note(
        {"title": payload.title, "text": payload.text}, ContextNote(user_owner=user)
    )
    return context_note_out(note)


def update_context_note(
    user: User, note_id: uuid.UUID, payload: ContextNotePatch
) -> ContextNoteOut:
    """Change one of the user's notes; only the fields sent are changed."""
    note = get_context_note(user, note_id)
    values = {"title": payload.title, "text": payload.text}
    data = {"title": note.title, "text": note.text} | {
        field: value
        for field, value in values.items()
        if field in payload.model_fields_set
    }
    return context_note_out(save_context_note(data, note))
