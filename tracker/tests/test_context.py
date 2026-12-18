"""The Context page: notes for AI answering application questions and writing
resumes and cover letters, each saying which of those it's for."""

import importlib
from collections.abc import Callable
from typing import ClassVar, cast, override

from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..models import ContextNote
from ..ownership import context_notes_for
from .helpers import owner

CONTEXT = reverse("tracker:context")
ADD = reverse("tracker:context_note_add")
UNDO = reverse("tracker:undo_delete")
RECENTLY_DELETED = reverse("tracker:recently_deleted")
FLAGS = ("use_for_application", "use_for_resume", "use_for_cover_letter")


def flags(note: ContextNote) -> tuple[bool, bool, bool]:
    return (note.use_for_application, note.use_for_resume, note.use_for_cover_letter)


def edit_url(note: ContextNote) -> str:
    return reverse("tracker:context_note_edit", args=[note.id])


def delete_url(note: ContextNote) -> str:
    return reverse("tracker:context_note_delete", args=[note.id])


def restore_url(note: ContextNote) -> str:
    return reverse("tracker:context_note_restore", args=[note.id])


class ContextPageTests(TestCase):
    user: ClassVar[User]
    other: ClassVar[User]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.user = owner()
        cls.other = User.objects.create_user("other@example.com", "x")

    @override
    def setUp(self) -> None:
        self.client.force_login(self.user)

    def note(self, title: str = "Salary", user: User | None = None) -> ContextNote:
        return ContextNote.objects.create(
            user_owner=user or self.user, title=title, text=f"About {title}."
        )

    def test_requires_login(self):
        self.client.logout()
        for url in (CONTEXT, ADD):
            with self.subTest(url):
                self.assertRedirects(
                    self.client.get(url), f"{reverse('tracker:login')}?next={url}"
                )

    def test_empty_state_and_sidebar_link(self):
        page = self.client.get(CONTEXT).content.decode()
        self.assertIn("No context yet.", page)
        self.assertIn(f'href="{ADD}"', page)
        self.assertIn(f'href="{CONTEXT}"\n           aria-current="page"', page)

    def test_lists_only_the_users_notes_oldest_first(self):
        first, second = self.note("Work authorization"), self.note("Salary")
        _ = self.note("Someone else's", user=self.other)
        page = self.client.get(CONTEXT).content.decode()
        self.assertLess(page.index(first.title), page.index(second.title))
        self.assertIn("About Salary.", page)
        self.assertNotIn("Someone else", page)

    def test_add(self):
        response = self.client.post(
            ADD, {"title": "Relocation", "text": "Open to moving to Denver."}
        )
        note = ContextNote.objects.get()
        self.assertRedirects(response, f"{CONTEXT}#note-{note.id}")
        self.assertEqual(note.user_owner, self.user)
        self.assertEqual(note.text, "Open to moving to Denver.")

    def test_add_page_ticks_every_purpose(self):
        page = self.client.get(ADD).content.decode()
        self.assertIn("Use for", page)
        for field in FLAGS:
            with self.subTest(field):
                self.assertIn(f'name="{field}" id="id_{field}"\n         checked', page)

    def test_add_for_some_purposes(self):
        # A browser sends only the ticked boxes.
        _ = self.client.post(
            ADD, {"title": "Resume Notes", "text": "One page.", "use_for_resume": "on"}
        )
        self.assertEqual(flags(ContextNote.objects.get()), (False, True, False))

    def test_add_for_nothing_keeps_the_note(self):
        response = self.client.post(ADD, {"title": "Parked", "text": "Not now."})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(flags(ContextNote.objects.get()), (False, False, False))

    def test_list_shows_what_each_note_is_for(self):
        _ = ContextNote.objects.create(
            user_owner=self.user,
            title="Resume Notes",
            text="One page.",
            use_for_application=False,
            use_for_cover_letter=False,
        )
        page = self.client.get(CONTEXT).content.decode()
        self.assertIn(">Resumes</li>", page)
        self.assertNotIn(">Applications</li>", page)
        self.assertNotIn(">Not used</li>", page)

        _ = ContextNote.objects.update(use_for_resume=False)
        page = self.client.get(CONTEXT).content.decode()
        self.assertIn(">Not used</li>", page)
        self.assertNotIn(">Resumes</li>", page)

        _ = ContextNote.objects.update(
            use_for_application=True, use_for_resume=True, use_for_cover_letter=True
        )
        page = self.client.get(CONTEXT).content.decode()
        for label in ("Applications", "Resumes", "Cover letters"):
            self.assertIn(f">{label}</li>", page)

    def test_add_requires_title_and_text(self):
        response = self.client.post(ADD, {"title": "", "text": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode().count("This field is required."), 2)
        self.assertFalse(ContextNote.objects.exists())

    def test_edit(self):
        note = self.note()
        page = self.client.get(edit_url(note)).content.decode()
        self.assertIn("About Salary.", page)
        self.assertIn(f'action="{delete_url(note)}"', page)
        _ = self.client.post(
            edit_url(note),
            {"title": "Pay", "text": "$150k+", "use_for_application": "on"},
        )
        note.refresh_from_db()
        self.assertEqual((note.title, note.text), ("Pay", "$150k+"))
        self.assertEqual(flags(note), (True, False, False))
        # The edit page shows the note's own boxes.
        page = self.client.get(edit_url(note)).content.decode()
        self.assertIn(
            'name="use_for_application" id="id_use_for_application"\n         checked',
            page,
        )
        self.assertNotIn(
            'name="use_for_resume" id="id_use_for_resume"\n         checked', page
        )

    def test_other_users_notes_are_404(self):
        theirs = self.note(user=self.other)
        self.assertEqual(self.client.get(edit_url(theirs)).status_code, 404)
        self.assertEqual(self.client.post(delete_url(theirs)).status_code, 404)
        self.assertEqual(self.client.post(restore_url(theirs)).status_code, 404)

    def test_delete_hides_the_note_and_undo_restores_it(self):
        note = self.note()
        response = self.client.post(delete_url(note), follow=True)
        self.assertRedirects(response, CONTEXT)
        page = response.content.decode()
        self.assertIn("Deleted Salary.", page)
        self.assertIn(f'action="{UNDO}"', page)
        self.assertNotIn("About Salary.", page)
        self.assertEqual(self.client.get(edit_url(note)).status_code, 404)

        response = self.client.post(UNDO, follow=True)
        self.assertRedirects(response, CONTEXT)
        self.assertIn("Restored Salary.", response.content.decode())
        note.refresh_from_db()
        self.assertFalse(note.is_deleted)
        self.assertIsNone(note.deleted_at)

    def test_recently_deleted_lists_and_restores_the_note(self):
        note = self.note()
        _ = self.note("Someone else's", user=self.other)
        _ = ContextNote.objects.update(is_deleted=True)
        page = self.client.get(RECENTLY_DELETED).content.decode()
        self.assertIn(f'action="{restore_url(note)}"', page)
        self.assertNotIn("Someone else", page)

        response = self.client.post(restore_url(note), follow=True)
        self.assertRedirects(response, RECENTLY_DELETED)
        self.assertIn("Restored Salary to your context.", response.content.decode())
        note.refresh_from_db()
        self.assertFalse(note.is_deleted)


class ContextPurposeTests(TestCase):
    user: ClassVar[User]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.user = owner()

    def note(self, title: str, **fields: bool) -> ContextNote:
        return ContextNote.objects.create(
            user_owner=self.user, title=title, text="x", **fields
        )

    def test_new_notes_are_for_everything(self):
        self.assertEqual(flags(self.note("Salary")), (True, True, True))

    def test_notes_for_a_purpose(self):
        everything = self.note("Salary")
        resume = self.note(
            "Resume Notes", use_for_application=False, use_for_cover_letter=False
        )
        parked = self.note(
            "Parked",
            use_for_application=False,
            use_for_resume=False,
            use_for_cover_letter=False,
        )
        self.assertEqual(
            list(context_notes_for(self.user, "application")), [everything]
        )
        self.assertEqual(
            list(context_notes_for(self.user, "resume")), [everything, resume]
        )
        self.assertEqual(
            list(context_notes_for(self.user, "cover_letter")), [everything]
        )
        self.assertEqual(
            list(context_notes_for(self.user)), [everything, resume, parked]
        )

    def test_migration_keeps_the_desktop_document_notes_to_their_document(self):
        migration = importlib.import_module(
            "tracker.migrations.0018_context_note_purposes"
        )
        salary = self.note("Salary")
        resume = self.note("Resume Notes")
        letter = self.note("Cover Letter Notes")
        lookalike = self.note("Resume Notes (old)")
        before = resume.updated_at

        limit_document_notes = cast(
            Callable[[object, object], None], vars(migration)["limit_document_notes"]
        )
        limit_document_notes(apps, None)

        for note in (salary, resume, letter, lookalike):
            note.refresh_from_db()
        self.assertEqual(flags(salary), (True, True, True))
        self.assertEqual(flags(resume), (False, True, False))
        self.assertEqual(flags(letter), (False, False, True))
        self.assertEqual(flags(lookalike), (True, True, True))
        self.assertEqual(resume.updated_at, before)
