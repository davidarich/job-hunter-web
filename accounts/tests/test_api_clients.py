"""Apps an administrator registers for the JSON API: registering them, the
consent page, tokens with scopes, replacing and revoking their access."""

import secrets
from datetime import timedelta
from io import StringIO
from typing import ClassVar, cast, override
from urllib.parse import parse_qs, urlencode, urlsplit

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..api_tokens import Audience, user_for_access_token
from ..models import ApiGrant, OAuthClient, User
from ..oauth import s256

REDIRECT = "http://localhost:8010/connect/callback"
RESOURCE = "http://localhost:8000/api/v1"
SCOPES = "jobs:read jobs:create"
AUTHORIZE = reverse("accounts:oauth_authorize")
FORM = "application/x-www-form-urlencoded"
VERIFIER = secrets.token_urlsafe(48)


def query_of(url: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


class ApiClientTests(TestCase):
    user: ClassVar[User]
    app: ClassVar[OAuthClient]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user("ada@example.com", "x")
        cls.register_app()
        cls.app = OAuthClient.objects.get(client_id="importer")

    @override
    def setUp(self) -> None:
        self.client.force_login(self.user)

    @staticmethod
    def register_app(client_id: str = "importer") -> None:
        _ = call_command(
            "register_api_client",
            "--name=Job importer",
            f"--redirect-uri={REDIRECT}",
            "--scope=jobs:read",
            "--scope=jobs:create",
            f"--client-id={client_id}",
            stdout=StringIO(),
        )

    def params(self, **changes: str) -> dict[str, str]:
        return {
            "response_type": "code",
            "client_id": "importer",
            "redirect_uri": REDIRECT,
            "state": "xyz",
            "code_challenge": s256(VERIFIER),
            "code_challenge_method": "S256",
            "resource": RESOURCE,
            "scope": SCOPES,
            **changes,
        }

    def answer(self, **changes: str) -> dict[str, str]:
        response = self.client.post(
            AUTHORIZE, {**self.params(**changes), "decision": "allow"}
        )
        self.assertEqual(response.status_code, 302)
        return query_of(response["Location"])

    def token(self, **fields: str) -> dict[str, object]:
        response = self.client.post(
            "/api/v1/oauth/token", urlencode(fields), content_type=FORM
        )
        return cast(dict[str, object], response.json())

    def connect(self) -> dict[str, object]:
        return self.token(
            grant_type="authorization_code",
            code=self.answer()["code"],
            redirect_uri=REDIRECT,
            client_id="importer",
            code_verifier=VERIFIER,
        )

    def test_the_consent_page_lists_the_permissions(self):
        response = self.client.get(AUTHORIZE + "?" + urlencode(self.params()))
        self.assertContains(response, "JSON API")
        self.assertContains(response, "add jobs")
        self.assertNotContains(response, "add and change skills")

    def test_connecting_gives_scoped_api_tokens(self):
        tokens = self.connect()
        self.assertEqual(tokens["scope"], SCOPES)
        access = cast(str, tokens["access_token"])
        self.assertEqual(user_for_access_token(access), self.user)
        self.assertIsNone(user_for_access_token(access, Audience.MCP))

    def test_only_allowed_scopes_can_be_asked_for(self):
        for scope in ("", "jobs:update", "jobs:read nonsense"):
            with self.subTest(scope=scope):
                self.assertEqual(self.answer(scope=scope)["error"], "invalid_scope")

    def test_a_self_registered_app_cannot_use_the_api(self):
        _ = OAuthClient.objects.create(
            client_id="agent", name="Agent", redirect_uris=[REDIRECT]
        )
        self.assertEqual(self.answer(client_id="agent")["error"], "invalid_target")

    def test_connecting_again_replaces_the_old_access(self):
        first = self.connect()
        second = self.connect()
        self.assertIsNone(user_for_access_token(cast(str, first["access_token"])))
        self.assertIsNotNone(user_for_access_token(cast(str, second["access_token"])))
        self.assertEqual(ApiGrant.objects.filter(revoked_at=None).count(), 1)

    def test_revoking(self):
        tokens = self.connect()
        access = cast(str, tokens["access_token"])
        refresh = cast(str, tokens["refresh_token"])
        for client_id, live in (("someone-else", True), ("importer", False)):
            response = self.client.post(
                "/api/v1/oauth/revoke",
                urlencode({"token": refresh, "client_id": client_id}),
                content_type=FORM,
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(user_for_access_token(access) is not None, live)

    def test_the_api_tokens_page(self):
        _ = self.connect()
        page = self.client.get(reverse("accounts:api_tokens"))
        self.assertContains(page, "Can see your jobs; add jobs.")
        self.assertContains(page, "have any API tokens")

    def test_registration_cleanup_keeps_the_app(self):
        _ = OAuthClient.objects.update(created_at=timezone.now() - timedelta(days=30))
        response = self.client.post(
            "/api/v1/oauth/register",
            {"redirect_uris": [REDIRECT]},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertTrue(OAuthClient.objects.filter(client_id="importer").exists())

    def test_a_self_registered_app_cannot_be_given_access(self):
        _ = OAuthClient.objects.create(
            client_id="agent", name="Agent", redirect_uris=[REDIRECT]
        )
        with self.assertRaises(CommandError):
            self.register_app("agent")
