"""Where uploaded files are kept: on local disk (DJANGO_MEDIA_ROOT) by default,
or in S3-compatible object storage when DJANGO_S3_BUCKET is set.

    DJANGO_S3_BUCKET             the bucket, which must exist
    DJANGO_S3_ENDPOINT_URL       the service, e.g. http://localhost:8333;
                                 leave unset for AWS S3
    DJANGO_S3_REGION             default us-east-1 with an endpoint
    DJANGO_S3_ADDRESSING_STYLE   path, virtual or auto; default path with an
                                 endpoint
    DJANGO_S3_ACCESS_KEY_ID      the credentials. Without them, boto3 looks in
    DJANGO_S3_SECRET_ACCESS_KEY  its usual places (AWS_* variables, an IAM role)

The bucket stays private: the app reads from it and serves the files itself
(job_hunter_web/s3.py).
"""

from collections.abc import Mapping

from botocore.config import Config
from django.core.exceptions import ImproperlyConfigured

ADDRESSING_STYLES = ("path", "virtual", "auto")
# Files up to this size are held in memory while read; larger ones go to /tmp.
MAX_MEMORY_SIZE = 5 * 1024 * 1024

type StorageSettings = dict[str, object]


def s3_settings(bucket: str, environ: Mapping[str, str]) -> StorageSettings:
    def value(name: str) -> str:
        return environ.get(f"DJANGO_S3_{name}", "").strip()

    endpoint = value("ENDPOINT_URL")
    style = value("ADDRESSING_STYLE") or ("path" if endpoint else "auto")
    if style not in ADDRESSING_STYLES:
        raise ImproperlyConfigured(
            f'DJANGO_S3_ADDRESSING_STYLE must be path, virtual or auto, not "{style}".'
        )
    access_key, secret_key = value("ACCESS_KEY_ID"), value("SECRET_ACCESS_KEY")
    if bool(access_key) != bool(secret_key):
        raise ImproperlyConfigured(
            "Set both DJANGO_S3_ACCESS_KEY_ID and DJANGO_S3_SECRET_ACCESS_KEY, "
            + "or neither."
        )
    # Some S3-compatible services reject the checksums boto3 adds by default,
    # so with an endpoint they're only sent where S3 requires them.
    checksums = "when_required" if endpoint else "when_supported"
    options: StorageSettings = {
        "bucket_name": bucket,
        "endpoint_url": endpoint or None,
        "region_name": value("REGION") or ("us-east-1" if endpoint else None),
        "client_config": Config(
            signature_version="s3v4",
            s3={"addressing_style": style},
            request_checksum_calculation=checksums,
            response_checksum_validation=checksums,
        ),
        "default_acl": None,
        "file_overwrite": False,
        "max_memory_size": MAX_MEMORY_SIZE,
    }
    if access_key:
        # Django's error reports hide settings with "key" in their name.
        options |= {"access_key": access_key, "secret_key": secret_key}
    return {"BACKEND": "job_hunter_web.s3.PrivateS3Storage", "OPTIONS": options}


def storage_settings(environ: Mapping[str, str]) -> dict[str, StorageSettings]:
    """settings.STORAGES for the given environment variables."""
    bucket = environ.get("DJANGO_S3_BUCKET", "").strip()
    return {
        "default": s3_settings(bucket, environ)
        if bucket
        else {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
