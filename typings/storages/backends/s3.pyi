from collections.abc import Mapping
from typing import override

from django.core.files.storage import Storage

class S3Storage(Storage):
    def __init__(self, **settings: object) -> None: ...
    @override
    def url(
        self,
        name: str,
        parameters: Mapping[str, object] | None = None,
        expire: int | None = None,
        http_method: str | None = None,
    ) -> str: ...
