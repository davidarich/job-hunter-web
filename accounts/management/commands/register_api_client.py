"""Register an app that may connect to the JSON API through OAuth, such as
a job importer. Apps that register themselves can only use the MCP server.

    python manage.py register_api_client --name "Job importer" \\
        --redirect-uri https://importer.example.com/connect/callback \\
        --scope profile:read --scope jobs:read --scope jobs:create \\
        --scope jobs:sync

Prints the client ID to configure the app with. Give --client-id to choose it,
or to change an app registered before.
"""

import secrets
from typing import cast, final, override

from django.core.management.base import BaseCommand, CommandError, CommandParser

from accounts.models import OAuthClient
from accounts.oauth import redirect_uri_problem
from accounts.scopes import SCOPES


@final
class Command(BaseCommand):
    help = "Register (or change) an app that may connect to the JSON API."

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        _ = parser.add_argument("--name", required=True, help="Shown to users.")
        _ = parser.add_argument(
            "--redirect-uri",
            required=True,
            help="Where users are sent back to: https, or http on localhost.",
        )
        _ = parser.add_argument(
            "--scope",
            action="append",
            required=True,
            choices=list(SCOPES),
            help="What it may ask for. Repeat for more than one.",
        )
        _ = parser.add_argument("--client-id", default="")

    @override
    def handle(self, *args: object, **options: object) -> None:
        name = " ".join(str(options["name"]).split())
        uri = str(options["redirect_uri"])
        scopes = list(dict.fromkeys(cast(list[str], options["scope"])))
        if not name:
            raise CommandError("The name can't be empty.")
        if problem := redirect_uri_problem(uri):
            raise CommandError(problem)
        client_id = str(options["client_id"]) or secrets.token_urlsafe(24)
        existing = OAuthClient.objects.filter(client_id=client_id).first()
        if existing is not None and not existing.allowed_scopes:
            raise CommandError(
                "That client registered itself, so it can't be given API access."
            )
        _ = OAuthClient.objects.update_or_create(
            client_id=client_id,
            defaults={"name": name, "redirect_uris": [uri], "allowed_scopes": scopes},
        )
        self.stdout.write(client_id)
