from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import final, override

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from ..models import Skill

HEADER = "Skill Name,Description\n"


@final
class ImportSkillsTests(TestCase):
    path: Path  # pyright: ignore[reportUninitializedInstanceVariable]

    @override
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "skills.csv"

    def run_import(self, text: str, *args: str) -> tuple[str, str]:
        _ = self.path.write_text(text, encoding="utf-8-sig")
        out, err = StringIO(), StringIO()
        _ = call_command("import_skills", str(self.path), *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_adds_skills_and_running_again_changes_nothing(self):
        text = HEADER + " Python , A language \n"
        out, _ = self.run_import(text)
        self.assertIn("1 added", out)
        skill = Skill.objects.get()
        self.assertEqual((skill.name, skill.description), ("Python", "A language"))
        out, _ = self.run_import(text)
        self.assertIn("1 unchanged", out)

    def test_fills_a_blank_description(self):
        skill = Skill.objects.create(name="Python")
        out, _ = self.run_import(HEADER + "python,A language\n")
        skill.refresh_from_db()
        self.assertEqual(skill.description, "A language")
        self.assertIn("1 given a description", out)

    def test_reports_invalid_rows(self):
        out, err = self.run_import(HEADER + ",No name\n")
        self.assertIn("1 invalid", out)
        self.assertIn("Line 2", err)

    def test_dry_run_saves_nothing(self):
        out, _ = self.run_import(HEADER + "Python,\n", "--dry-run")
        self.assertIn("Dry run", out)
        self.assertFalse(Skill.objects.exists())

    def test_refuses_a_file_without_the_columns(self):
        with self.assertRaises(CommandError):
            _ = self.run_import("Name\nPython\n")
