"""Scopes: what an app connected through OAuth may do on the JSON API."""

from typing import ClassVar, cast, override

from accounts.api_tokens import issue_api_grant, refresh_tokens
from accounts.models import OAuthClient
from accounts.scopes import SCOPES
from tracker.models import Company, ContextNote, Job, Skill

from ..auth import TokenAuth
from ..urls import api
from .helpers import ApiTestCase, Json


class ScopeTests(ApiTestCase):
    app: ClassVar[OAuthClient]
    company: ClassVar[Company]
    skill: ClassVar[Skill]
    job: ClassVar[Job]
    note: ClassVar[ContextNote]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.user.is_staff = True
        cls.user.save()
        cls.app = OAuthClient.objects.create(
            client_id="importer",
            name="Importer",
            redirect_uris=["http://localhost:8010/connect/callback"],
            allowed_scopes=list(SCOPES),
        )
        cls.company = Company.objects.create(name="Acme")
        cls.skill = Skill.objects.create(name="Python")
        cls.job = Job.objects.create(
            user_owner=cls.user, company=cls.company, title="Engineer"
        )
        cls.note = ContextNote.objects.create(
            user_owner=cls.user, title="Resume Notes", text="One page."
        )

    def routes(self) -> list[tuple[str, str, str]]:
        """Each route with the scope it needs."""
        company, skill, job = self.company.id, self.skill.id, self.job.id
        note = self.note.id
        return [
            ("GET", "me", "profile:read"),
            ("GET", "application-context", "application-context:read"),
            ("GET", "context-notes", "context:read"),
            ("GET", f"context-notes/{note}", "context:read"),
            ("POST", "context-notes", "context:write"),
            ("PATCH", f"context-notes/{note}", "context:write"),
            ("GET", "jobs", "jobs:read"),
            ("GET", f"jobs/{job}", "jobs:read"),
            ("POST", "jobs", "jobs:create"),
            ("PATCH", f"jobs/{job}", "jobs:update"),
            ("POST", f"jobs/{job}/sync", "jobs:sync"),
            ("POST", f"jobs/{job}/application/record", "jobs:update"),
            ("GET", f"jobs/{job}/application/documents", "jobs:read"),
            ("GET", "companies", "companies:read"),
            ("GET", f"companies/{company}", "companies:read"),
            ("POST", "companies", "companies:write"),
            ("PATCH", f"companies/{company}", "companies:write"),
            ("GET", "skills", "skills:read"),
            ("GET", f"skills/{skill}", "skills:read"),
            ("POST", "skills", "skills:write"),
            ("PATCH", f"skills/{skill}", "skills:write"),
        ]

    def token_for(self, *scopes: str) -> str:
        _grant, pair = issue_api_grant(self.user, self.app, list(scopes))
        return pair.access_token

    def test_every_route_declares_a_known_scope(self):
        declared = 0
        for _prefix, router in api._routers:  # pyright: ignore[reportPrivateUsage]
            for path in router.path_operations.values():
                for operation in path.operations:
                    callbacks = cast(list[object], operation.auth_callbacks)
                    for auth in callbacks:
                        self.assertIsInstance(auth, TokenAuth)
                        self.assertIn(cast(TokenAuth, auth).scope, SCOPES)
                        declared += 1
        self.assertEqual(declared, len(self.routes()))

    def test_each_route_takes_its_own_scope_and_no_other(self):
        for method, path, needed in self.routes():
            body: Json | None = None if method == "GET" else {}
            with self.subTest(method=method, path=path):
                allowed = self.call(method, path, body, self.token_for(needed))
                self.assertNotIn(allowed.status_code, (401, 403))
                others = self.token_for(*(s for s in SCOPES if s != needed))
                refused = self.call(method, path, body, others)
                self.assertEqual(refused.status_code, 403)
                self.assertIn(f'scope="{needed}"', refused["WWW-Authenticate"])

    def test_tokens_from_the_tokens_page_are_not_limited(self):
        self.assertIsNone(self.grant.scopes)
        self.assertEqual(self.call("GET", "me").status_code, 200)

    def test_refreshing_keeps_the_scopes(self):
        _grant, pair = issue_api_grant(self.user, self.app, ["jobs:read"])
        again = refresh_tokens(pair.refresh_token, self.app.client_id)
        self.assertEqual(again.scope, "jobs:read")
        response = self.call("GET", "me", token=again.access_token)
        self.assertEqual(response.status_code, 403)

    def test_me_names_the_tokens_user(self):
        me = self.ok("GET", "me")
        self.assertEqual(me["id"], str(self.user.id))
        self.assertEqual(me["email"], "owner@example.com")
