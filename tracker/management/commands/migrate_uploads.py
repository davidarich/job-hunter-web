"""`manage.py migrate_uploads`: copy uploaded files from local disk to S3."""

from pathlib import Path
from typing import cast, final, override

from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.management.base import BaseCommand, CommandError, CommandParser

from accounts.models import User

from ...models import File, Resume


def upload_names() -> list[str]:
    """Every uploaded file the database refers to."""
    return [
        *File.objects.exclude(path="").values_list("path", flat=True),
        *Resume.objects.exclude(file="").values_list("file", flat=True),
        *User.objects.exclude(avatar="").values_list("avatar", flat=True),
    ]


@final
class Command(BaseCommand):
    help = (
        "Copy uploaded files from DJANGO_MEDIA_ROOT to the configured S3 bucket, "
        "keeping their names. Safe to run again; the originals are kept."
    )

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        _ = parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be copied without copying it.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        if isinstance(default_storage, FileSystemStorage):
            raise CommandError("S3 isn't configured: set DJANGO_S3_BUCKET.")
        disk = FileSystemStorage(location=str(cast(Path, settings.MEDIA_ROOT)))
        copied = present = missing = 0
        for name in upload_names():
            if not disk.exists(name):
                if default_storage.exists(name):
                    present += 1
                else:
                    missing += 1
                    self.stderr.write(f"Missing from disk and the bucket: {name}")
                continue
            if default_storage.exists(name) and default_storage.size(name) == disk.size(
                name
            ):
                present += 1
                continue
            if not options["dry_run"]:
                default_storage.delete(name)  # a partial copy would force a new name
                with disk.open(name) as source:
                    saved = default_storage.save(name, source)
                if saved != name or default_storage.size(saved) != disk.size(name):
                    raise CommandError(f"{name} wasn't copied correctly.")
            copied += 1

        summary = f"{copied} copied, {present} already there, {missing} missing."
        if options["dry_run"]:
            summary = f"Dry run, nothing copied: {summary}"
        self.stdout.write(self.style.SUCCESS(summary))
