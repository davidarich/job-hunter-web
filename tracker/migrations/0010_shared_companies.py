"""Companies become shared and staff-managed (no owner); jobs and contacts get
their own owner, copied from their company's owner."""

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


def copy_company_owner(apps, schema_editor):
    for name in ("Job", "Contact"):
        model = apps.get_model("tracker", name)
        for row in model.objects.select_related("company"):
            row.user_owner_id = row.company.user_owner_id
            row.save(update_fields=["user_owner"])


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("tracker", "0009_creation_source_mcp"),
    ]

    operations = [
        migrations.AddField(
            model_name="job",
            name="user_owner",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="jobs", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="contact",
            name="user_owner",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="contacts", to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(copy_company_owner, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="job",
            name="user_owner",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="jobs", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name="contact",
            name="user_owner",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="contacts", to=settings.AUTH_USER_MODEL),
        ),
        migrations.RemoveConstraint(
            model_name="company",
            name="tracker_company_owner_name_ci_unique",
        ),
        migrations.RemoveField(
            model_name="company",
            name="user_owner",
        ),
        migrations.AddConstraint(
            model_name="company",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                condition=models.Q(("is_deleted", False)),
                name="tracker_company_name_ci_unique",
                violation_error_message="A company with this name already exists.",
            ),
        ),
    ]
