"""Your context notes (the Context page): standing instructions for AI writing
your application answers and documents, each saying which of those it's for
(`use_for_application`, `use_for_resume`, `use_for_cover_letter`). The same as
the MCP server's list_context_notes, get_context_note, create_context_note and
update_context_note. Notes are deleted only on the Context page."""

import uuid

from django.http import HttpRequest
from ninja import Query, Router

from ..auth import TokenAuth, api_user
from ..schemas import (
    ERRORS,
    ContextNoteIn,
    ContextNoteOut,
    ContextNoteParams,
    ContextNotePatch,
)
from ..services import context_notes

router = Router(tags=["Context notes"])


@router.get(
    "",
    response={200: list[ContextNoteOut], **ERRORS},
    auth=TokenAuth("context:read"),
)
def list_context_notes(
    request: HttpRequest, params: Query[ContextNoteParams]
) -> list[ContextNoteOut]:
    """Your context notes (not deleted), oldest first; not paged. `title`
    gives only the notes with exactly that title (trimmed, case-sensitive);
    `purpose` (application, resume or cover_letter) only the notes for it."""
    return context_notes.list_context_notes(
        api_user(request), params.title, params.purpose
    )


@router.get(
    "/{note_id}",
    response={200: ContextNoteOut, **ERRORS},
    auth=TokenAuth("context:read"),
)
def get_context_note(request: HttpRequest, note_id: uuid.UUID) -> ContextNoteOut:
    """One of your context notes (not deleted), by ID."""
    return context_notes.context_note_detail(api_user(request), note_id)


@router.post(
    "", response={201: ContextNoteOut, **ERRORS}, auth=TokenAuth("context:write")
)
def create_context_note(
    request: HttpRequest, payload: ContextNoteIn
) -> tuple[int, ContextNoteOut]:
    """Add a context note. `title` (at most 200 characters) and `text` (at
    most 20,000) are required, and trimmed. `use_for_application`,
    `use_for_resume` and `use_for_cover_letter` say what it's for, and are
    true when left out; with none true, it's kept but not used."""
    return 201, context_notes.create_context_note(api_user(request), payload)


@router.patch(
    "/{note_id}",
    response={200: ContextNoteOut, **ERRORS},
    auth=TokenAuth("context:write"),
)
def update_context_note(
    request: HttpRequest, note_id: uuid.UUID, payload: ContextNotePatch
) -> ContextNoteOut:
    """Change one of your context notes; only the fields sent are changed."""
    return context_notes.update_context_note(api_user(request), note_id, payload)
