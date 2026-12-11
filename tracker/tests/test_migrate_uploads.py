from io import StringIO
from typing import final, override

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from ..models import File
from .helpers import owner, temporary_media

# Memory stands in for the bucket.
BUCKET = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
DISK = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}


@final
class MigrateUploadsTests(TestCase):
    @classmethod
    @override
    def setUpClass(cls) -> None:
        cls.media = temporary_media(cls)
        super().setUpClass()

    def add_file(self, name: str, content: bytes | None = b"resume") -> None:
        _ = File.objects.create(user_owner=owner(), name=name, path=name)
        if content is not None:
            _ = FileSystemStorage(location=str(self.media)).save(
                name, ContentFile(content)
            )

    def migrate(self, *args: str) -> tuple[str, str]:
        out, err = StringIO(), StringIO()
        _ = call_command("migrate_uploads", *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    @override_settings(STORAGES=BUCKET)
    def test_copies_files_once_and_keeps_the_originals(self):
        self.add_file("files/a.pdf")
        out, _ = self.migrate()
        self.assertIn("1 copied", out)
        with default_storage.open("files/a.pdf") as copy:
            self.assertEqual(b"".join(copy.chunks()), b"resume")
        self.assertTrue((self.media / "files/a.pdf").exists())
        out, _ = self.migrate()
        self.assertIn("0 copied, 1 already there", out)

    @override_settings(STORAGES=BUCKET)
    def test_replaces_a_partial_copy(self):
        self.add_file("files/b.pdf")
        _ = default_storage.save("files/b.pdf", ContentFile(b"res"))
        _ = self.migrate()
        with default_storage.open("files/b.pdf") as copy:
            self.assertEqual(b"".join(copy.chunks()), b"resume")

    @override_settings(STORAGES=BUCKET)
    def test_dry_run_and_missing_files(self):
        self.add_file("files/c.pdf")
        self.add_file("files/gone.pdf", None)
        out, err = self.migrate("--dry-run")
        self.assertIn("Dry run", out)
        self.assertIn("1 copied, 0 already there, 1 missing", out)
        self.assertIn("files/gone.pdf", err)
        self.assertFalse(default_storage.exists("files/c.pdf"))

    @override_settings(STORAGES=DISK)
    def test_needs_s3(self):
        with self.assertRaises(CommandError):
            _ = self.migrate()
