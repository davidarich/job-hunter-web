"""Choosing the database: SQLite by default, PostgreSQL by DJANGO_DATABASE_URL."""

from pathlib import Path
from typing import cast

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from .database import database_settings
from .s3 import PrivateS3Storage
from .storage import storage_settings

BASE = Path("/srv/app")


class DatabaseSettingsTests(SimpleTestCase):
    def test_sqlite_by_default(self):
        default = database_settings({}, BASE)["default"]
        self.assertEqual(default["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(default["NAME"], BASE / "db.sqlite3")
        self.assertEqual(
            database_settings({"DJANGO_DB_PATH": "/data/app.db"}, BASE)["default"][
                "NAME"
            ],
            "/data/app.db",
        )
        # An empty or blank URL (e.g. passed through by Compose) means SQLite too.
        for url in ("", "   "):
            settings = database_settings({"DJANGO_DATABASE_URL": url}, BASE)
            self.assertEqual(
                settings["default"]["ENGINE"], "django.db.backends.sqlite3"
            )

    def test_postgres_from_the_url(self):
        url = "postgres://tracker:s3cret@db.example.com:5433/tracker?sslmode=require"
        default = database_settings({"DJANGO_DATABASE_URL": url}, BASE)["default"]
        self.assertEqual(
            {
                k: default[k]
                for k in ("ENGINE", "NAME", "USER", "PASSWORD", "HOST", "PORT")
            },
            {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": "tracker",
                "USER": "tracker",
                "PASSWORD": "s3cret",
                "HOST": "db.example.com",
                "PORT": 5433,
            },
        )
        self.assertEqual(default["OPTIONS"], {"sslmode": "require"})
        self.assertEqual(
            (default["CONN_MAX_AGE"], default["CONN_HEALTH_CHECKS"]), (60, True)
        )
        # postgresql:// is the same.
        other = database_settings({"DJANGO_DATABASE_URL": "postgresql://a:b@h/n"}, BASE)
        self.assertEqual(other["default"]["ENGINE"], "django.db.backends.postgresql")

    def test_connection_reuse_can_be_set(self):
        environ = {
            "DJANGO_DATABASE_URL": "postgres://a:b@h/n",
            "DJANGO_DB_CONN_MAX_AGE": "0",
        }
        self.assertEqual(database_settings(environ, BASE)["default"]["CONN_MAX_AGE"], 0)
        for bad in ("soon", "-5", "1.5"):
            with self.assertRaisesMessage(
                ImproperlyConfigured, "DJANGO_DB_CONN_MAX_AGE"
            ):
                _ = database_settings({**environ, "DJANGO_DB_CONN_MAX_AGE": bad}, BASE)

    def test_only_postgres_urls_are_accepted(self):
        for url in (
            "mysql://a:secret@h/n",
            "sqlite:///tmp/db.sqlite3",
            "oracle://a:secret@h/n",
            "nonsense://a:secret@h/n",
        ):
            with self.assertRaises(ImproperlyConfigured) as caught:
                _ = database_settings({"DJANGO_DATABASE_URL": url}, BASE)
            self.assertNotIn("secret", str(caught.exception))  # never echo the password


class StorageSettingsTests(SimpleTestCase):
    def options(self, **environ: str) -> dict[str, object]:
        default = storage_settings({"DJANGO_S3_BUCKET": "uploads", **environ})
        return cast(dict[str, object], default["default"]["OPTIONS"])

    def test_local_disk_without_a_bucket(self):
        for environ in ({}, {"DJANGO_S3_BUCKET": "  "}):
            self.assertEqual(
                storage_settings(environ)["default"]["BACKEND"],
                "django.core.files.storage.FileSystemStorage",
            )

    def test_aws_uses_boto3s_own_credentials(self):
        options = self.options()
        self.assertIsNone(options["endpoint_url"])
        self.assertIsNone(options["region_name"])
        self.assertNotIn("access_key", options)

    def test_another_service(self):
        options = self.options(
            DJANGO_S3_ENDPOINT_URL="http://s3:8333",
            DJANGO_S3_ACCESS_KEY_ID="id",
            DJANGO_S3_SECRET_ACCESS_KEY="secret",
        )
        self.assertEqual(options["endpoint_url"], "http://s3:8333")
        self.assertEqual(options["region_name"], "us-east-1")
        self.assertEqual(
            (options["access_key"], options["secret_key"]), ("id", "secret")
        )

    def test_mistakes_are_refused(self):
        for environ in (
            {"DJANGO_S3_ACCESS_KEY_ID": "id"},
            {"DJANGO_S3_ADDRESSING_STYLE": "sideways"},
        ):
            with self.subTest(environ), self.assertRaises(ImproperlyConfigured):
                _ = self.options(**environ)

    @override_settings(MEDIA_URL="uploads/")
    def test_file_urls_are_the_apps_own_never_the_buckets(self):
        storage = PrivateS3Storage(bucket_name="uploads")
        self.assertEqual(storage.url("files/a b.pdf"), "/uploads/files/a%20b.pdf")
