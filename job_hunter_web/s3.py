"""The S3 storage for uploaded files. Imported only when S3 is configured."""

from typing import cast, override
from urllib.parse import urljoin

from django.conf import settings
from django.utils.encoding import filepath_to_uri
from storages.backends.s3 import S3Storage


class PrivateS3Storage(S3Storage):
    """Uploads are private. A file's URL is the app's own, as with local disk,
    so it's served only after an ownership check: never a link to the bucket,
    which would let anyone holding it skip that check."""

    @override
    def url(self, name: str, *args: object, **kwargs: object) -> str:
        return urljoin(cast(str, settings.MEDIA_URL), filepath_to_uri(name))
