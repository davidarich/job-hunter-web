"""Context notes say what they're for: applications, resumes, cover letters.

Every note is for all three, except the notes the desktop app saves for one
document ("Resume Notes", "Cover Letter Notes"), which it used to tell apart by
title: they're now for that document only."""

from django.db import migrations, models

# The desktop app's notes for one document, and the field of that document.
DOCUMENT_NOTES = {
    "Resume Notes": "use_for_resume",
    "Cover Letter Notes": "use_for_cover_letter",
}
FLAGS = ("use_for_application", "use_for_resume", "use_for_cover_letter")


def limit_document_notes(apps, schema_editor):
    context_note = apps.get_model("tracker", "ContextNote")
    for title, keep in DOCUMENT_NOTES.items():
        # update(), not save(): the notes' updated_at stays as it was.
        context_note.objects.filter(title=title).update(
            **{flag: False for flag in FLAGS if flag != keep}
        )


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0017_skill_aliases"),
    ]

    operations = [
        migrations.AddField(
            model_name="contextnote",
            name="use_for_application",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="contextnote",
            name="use_for_cover_letter",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="contextnote",
            name="use_for_resume",
            field=models.BooleanField(default=True),
        ),
        migrations.RunPython(limit_document_notes, migrations.RunPython.noop),
    ]
