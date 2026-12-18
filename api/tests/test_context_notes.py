"""The context notes endpoints: the user's own notes, with the Context page's
rules, the same as the MCP server's context note tools."""

import uuid
from datetime import datetime
from typing import ClassVar, cast, get_args, override

from django.utils import timezone

from accounts.models import User
from tracker.models import CONTEXT_PURPOSES, ContextNote

from ..schemas import ContextPurposeValue
from .helpers import ApiTestCase, Json


class ContextNoteApiTests(ApiTestCase):
    other: ClassVar[User]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other = User.objects.create_user("someone@example.com", "x")

    def note(self, title: str, text: str = "Text.", **fields: object) -> ContextNote:
        return ContextNote.objects.create(
            user_owner=self.user, title=title, text=text, **fields
        )

    def listed(self, query: str = "") -> list[Json]:
        response = self.call("GET", f"context-notes{query}")
        self.assertEqual(response.status_code, 200, response.content.decode())
        return cast(list[Json], response.json())

    def test_list_the_users_live_notes_oldest_first(self):
        first = self.note(
            "Resume Notes",
            "One page.",
            use_for_application=False,
            use_for_cover_letter=False,
        )
        _ = self.note("Cover Letter Notes")
        _ = self.note("Deleted", is_deleted=True, deleted_at=timezone.now())
        _ = ContextNote.objects.create(user_owner=self.other, title="Theirs", text="x")

        notes = self.listed()
        self.assertEqual(
            [note["title"] for note in notes], ["Resume Notes", "Cover Letter Notes"]
        )
        self.assertEqual(
            notes[0],
            {
                "id": str(first.id),
                "title": "Resume Notes",
                "text": "One page.",
                "use_for_application": False,
                "use_for_resume": True,
                "use_for_cover_letter": False,
                "updated_at": notes[0]["updated_at"],
            },
        )
        # JSON times are to the millisecond.
        updated_at = datetime.fromisoformat(cast(str, notes[0]["updated_at"]))
        self.assertLess(abs(updated_at - first.updated_at).total_seconds(), 0.001)

    def test_the_title_filter_is_exact(self):
        wanted = self.note("Resume Notes")
        _ = self.note("Resume Notes (old)")
        _ = self.note("resume notes")
        _ = self.note("Resume Notes", is_deleted=True, deleted_at=timezone.now())
        _ = ContextNote.objects.create(
            user_owner=self.other, title="Resume Notes", text="x"
        )

        notes = self.listed("?title=%20Resume%20Notes%20")
        self.assertEqual([note["id"] for note in notes], [str(wanted.id)])
        self.assertEqual(self.listed("?title=Resume"), [])

    def test_schema_purposes_match_the_models(self):
        self.assertEqual(
            set(get_args(cast(object, ContextPurposeValue.__value__))),
            set(CONTEXT_PURPOSES),
        )

    def test_the_purpose_filter(self):
        everything = self.note("Salary")
        resume = self.note(
            "Resume Notes", use_for_application=False, use_for_cover_letter=False
        )
        letter = self.note(
            "Cover Letter Notes", use_for_application=False, use_for_resume=False
        )
        _ = self.note(
            "Parked",
            use_for_application=False,
            use_for_resume=False,
            use_for_cover_letter=False,
        )

        def ids(query: str) -> list[str]:
            return [cast(str, note["id"]) for note in self.listed(query)]

        self.assertEqual(ids("?purpose=application"), [str(everything.id)])
        self.assertEqual(ids("?purpose=resume"), [str(everything.id), str(resume.id)])
        self.assertEqual(
            ids("?purpose=cover_letter"), [str(everything.id), str(letter.id)]
        )
        self.assertEqual(len(ids("")), 4)  # all, the parked one too
        self.assertEqual(ids("?purpose=resume&title=Salary"), [str(everything.id)])
        self.assertIn("purpose", self.errors("GET", "context-notes?purpose=email"))

    def test_get_a_note(self):
        note = self.note("Resume Notes", "One page.")
        got = self.ok("GET", f"context-notes/{note.id}")
        self.assertEqual(
            (got["id"], got["title"], got["text"]),
            (str(note.id), "Resume Notes", "One page."),
        )

    def test_create_a_note(self):
        created = self.ok(
            "POST",
            "context-notes",
            {"title": "  Resume Notes ", "text": "\n Keep it to one page. \n"},
            status=201,
        )
        self.assertEqual(created["title"], "Resume Notes")
        self.assertEqual(created["text"], "Keep it to one page.")
        saved = ContextNote.objects.get(id=cast(str, created["id"]))
        self.assertEqual(saved.user_owner, self.user)
        # Used for everything, unless told otherwise.
        self.assertEqual(
            (
                created["use_for_application"],
                created["use_for_resume"],
                created["use_for_cover_letter"],
            ),
            (True, True, True),
        )

        # It's part of the application context from then on.
        context = cast(list[Json], self.ok("GET", "application-context")["context"])
        self.assertEqual(
            [(note["title"], note["text"]) for note in context],
            [("Resume Notes", "Keep it to one page.")],
        )

    def test_create_a_note_for_some_purposes(self):
        created = self.ok(
            "POST",
            "context-notes",
            {
                "title": "Resume Notes",
                "text": "One page.",
                "use_for_application": False,
                "use_for_cover_letter": False,
            },
            status=201,
        )
        saved = ContextNote.objects.get(id=cast(str, created["id"]))
        self.assertEqual(
            (
                saved.use_for_application,
                saved.use_for_resume,
                saved.use_for_cover_letter,
            ),
            (False, True, False),
        )
        # None at all is allowed: the note is kept but not used.
        parked = self.ok(
            "POST",
            "context-notes",
            {
                "title": "Parked",
                "text": "Not now.",
                "use_for_application": False,
                "use_for_resume": False,
                "use_for_cover_letter": False,
            },
            status=201,
        )
        self.assertFalse(parked["use_for_resume"])
        self.assertIn(
            "use_for_resume",
            self.errors(
                "POST",
                "context-notes",
                {"title": "x", "text": "y", "use_for_resume": None},
            ),
        )

    def test_invalid_notes_are_refused_with_the_forms_messages(self):
        self.assertEqual(
            self.errors("POST", "context-notes", {"title": " ", "text": ""}),
            {
                "title": ["This field is required."],
                "text": ["This field is required."],
            },
        )
        self.assertEqual(
            self.errors(
                "POST", "context-notes", {"title": "x" * 201, "text": "y" * 20_001}
            ),
            {
                "title": ["Ensure this value has at most 200 characters (it has 201)."],
                "text": [
                    "Ensure this value has at most 20000 characters (it has 20001)."
                ],
            },
        )
        self.assertIn("text", self.errors("POST", "context-notes", {"title": "x"}))
        self.assertFalse(ContextNote.objects.exists())

        _ = self.ok(
            "POST",
            "context-notes",
            {"title": "x" * 200, "text": "y" * 20_000},
            status=201,
        )

    def test_patch_changes_only_the_fields_sent(self):
        note = self.note("Resume Notes", "Old.")
        before = note.updated_at
        changed = self.ok("PATCH", f"context-notes/{note.id}", {"text": " New. "})
        self.assertEqual((changed["title"], changed["text"]), ("Resume Notes", "New."))
        note.refresh_from_db()
        self.assertEqual((note.title, note.text), ("Resume Notes", "New."))
        self.assertGreater(note.updated_at, before)

        self.assertEqual(
            self.errors("PATCH", f"context-notes/{note.id}", {"text": ""}),
            {"text": ["This field is required."]},
        )

    def test_patch_changes_only_the_flags_sent(self):
        note = self.note("Resume Notes", "One page.", use_for_cover_letter=False)
        changed = self.ok(
            "PATCH", f"context-notes/{note.id}", {"use_for_application": False}
        )
        self.assertEqual(
            (
                changed["use_for_application"],
                changed["use_for_resume"],
                changed["use_for_cover_letter"],
            ),
            (False, True, False),
        )
        # Changing the text leaves the flags as they are.
        _ = self.ok("PATCH", f"context-notes/{note.id}", {"text": "Two pages."})
        note.refresh_from_db()
        self.assertEqual(
            (
                note.text,
                note.use_for_application,
                note.use_for_resume,
                note.use_for_cover_letter,
            ),
            ("Two pages.", False, True, False),
        )
        _ = self.ok("PATCH", f"context-notes/{note.id}", {"use_for_cover_letter": True})
        note.refresh_from_db()
        self.assertTrue(note.use_for_cover_letter)

    def test_other_users_and_deleted_notes_are_not_found(self):
        theirs = ContextNote.objects.create(
            user_owner=self.other, title="Theirs", text="x"
        )
        deleted = self.note("Gone", is_deleted=True, deleted_at=timezone.now())
        for note_id in (theirs.id, deleted.id, uuid.uuid4()):
            response = self.call("GET", f"context-notes/{note_id}")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"detail": "No such context note."})
            response = self.call(
                "PATCH", f"context-notes/{note_id}", {"text": "Mine now."}
            )
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"detail": "No such context note."})
        theirs.refresh_from_db()
        deleted.refresh_from_db()
        self.assertEqual((theirs.text, deleted.text), ("x", "Text."))

    def test_there_is_no_delete(self):
        note = self.note("Resume Notes")
        response = self.call("DELETE", f"context-notes/{note.id}")
        self.assertEqual(response.status_code, 405)
        self.assertTrue(ContextNote.objects.filter(id=note.id).exists())
