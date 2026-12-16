"""The Context page: notes for AI answering application questions."""

from typing import ClassVar, override

from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..models import ContextNote
from .helpers import owner

CONTEXT = reverse("tracker:context")
ADD = reverse("tracker:context_note_add")
UNDO = reverse("tracker:undo_delete")
RECENTLY_DELETED = reverse("tracker:recently_deleted")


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
        _ = self.client.post(edit_url(note), {"title": "Pay", "text": "$150k+"})
        note.refresh_from_db()
        self.assertEqual((note.title, note.text), ("Pay", "$150k+"))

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
