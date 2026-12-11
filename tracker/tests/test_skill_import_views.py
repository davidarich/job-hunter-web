from typing import cast, final, override

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..models import Skill

UPLOAD = reverse("tracker:skill_import")
REVIEW = reverse("tracker:skill_import_review")
RESULT = reverse("tracker:skill_import_result")


@final
class SkillImportViewTests(TestCase):
    @override
    def setUp(self) -> None:
        self.client.force_login(
            User.objects.create(email="staff@example.com", is_staff=True)
        )

    def upload(self, content: str, name: str = "skills.csv"):
        file = SimpleUploadedFile(name, content.encode())
        return self.client.post(UPLOAD, {"file": file})

    def upload_id(self) -> str:
        stored = cast(dict[str, str], self.client.session["skill_import"])
        return stored["id"]

    def submit(self, **columns: str):
        return self.client.post(REVIEW, {"upload": self.upload_id(), **columns})

    def totals(self) -> dict[str, int]:
        response = self.client.get(RESULT)
        return dict(cast(list[tuple[str, int]], response.context["totals"]))

    def test_the_skills_page_links_to_the_import(self):
        # Both when the list is empty and when it isn't.
        self.assertContains(self.client.get(reverse("tracker:skills")), UPLOAD, 2)
        _ = Skill.objects.create(name="Python")
        self.assertContains(self.client.get(reverse("tracker:skills")), UPLOAD, 1)

    def test_only_staff_can_import(self):
        self.client.force_login(User.objects.create(email="user@example.com"))
        for url in (UPLOAD, REVIEW, RESULT):
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url).status_code, 403, url)

    def test_the_pages_are_about_skills(self):
        self.assertContains(self.client.get(UPLOAD), "Import skills")
        _ = self.upload("Skill Name,Description\nPython,A language\n")
        response = self.client.get(REVIEW)
        self.assertContains(response, '<option value="0" selected>Skill Name')
        self.assertContains(response, '<option value="1" selected>Description')
        self.assertContains(response, "Skills that already exist")
        self.assertFalse(Skill.objects.exists())

    def test_refuses_a_file_with_no_rows(self):
        self.assertContains(self.upload("name\n"), "header row but no skills")

    def test_only_the_name_is_required(self):
        _ = self.upload("Org,About\nPython,A language\n")
        response = self.submit(name="", description="1")
        self.assertContains(response, "Choose the column that holds the skill name.")
        self.assertFalse(Skill.objects.exists())
        self.assertRedirects(self.submit(name="0"), RESULT)
        self.assertEqual(Skill.objects.get().description, "")

    def test_existing_deleted_duplicate_and_invalid_rows(self):
        blank = Skill.objects.create(name="Python")
        described = Skill.objects.create(name="Go", description="Kept")
        _ = Skill.objects.create(name="Gone", is_deleted=True)
        _ = self.upload(
            "name,description\n"
            + "PYTHON,A language\n"
            + "go,Replaced\n"
            + "Gone,\n"
            + "Rust,Systems\n"
            + "rust,\n"
            + ",No name\n"
            + "x" * 101
            + ",\n"
        )
        _ = self.submit(name="0", description="1")
        blank.refresh_from_db()
        described.refresh_from_db()
        self.assertEqual((blank.name, blank.description), ("Python", "A language"))
        self.assertEqual(described.description, "Kept")
        self.assertEqual(Skill.objects.get(name="Rust").description, "Systems")
        self.assertEqual(
            self.totals(),
            {
                "Added": 1,
                "Blank fields filled in": 1,
                "Unchanged": 2,
                "Skipped as deleted": 1,
                "Invalid": 2,
            },
        )

    def test_cannot_import_twice(self):
        _ = self.upload("name\nPython\n")
        upload_id = self.upload_id()
        _ = self.submit(name="0")
        response = self.client.post(REVIEW, {"upload": upload_id, "name": "0"})
        self.assertRedirects(response, UPLOAD)
