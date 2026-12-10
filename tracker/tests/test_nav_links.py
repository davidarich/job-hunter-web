"""Side panel links and categories: management, the panel and the framed page."""

from typing import ClassVar, override

from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..models import NavCategory, NavLink

INTERNAL = NavLink.LinkType.INTERNAL


class NavTestCase(TestCase):
    staff: ClassVar[User]
    member: ClassVar[User]
    tools: ClassVar[NavCategory]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.staff = User.objects.create_user("staff@example.com", "x", is_staff=True)
        cls.member = User.objects.create_user("member@example.com", "x")
        cls.tools = NavCategory.objects.create(name="Tools")

    @override
    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def link(self, name: str = "Docs", **fields: object) -> NavLink:
        values: dict[str, object] = {
            "url": "https://docs.example.com",
            "category": self.tools,
        }
        return NavLink.objects.create(name=name, **(values | fields))

    def page(self, name: str = "dashboard") -> str:
        return self.client.get(reverse(f"tracker:{name}")).content.decode()


class ManagementTests(NavTestCase):
    def post_link(self, **fields: str) -> None:
        data = {
            "name": "Docs",
            "url": "https://docs.example.com",
            "category": str(self.tools.id),
            "link_type": "external",
            "order": "0",
        }
        _ = self.client.post(reverse("tracker:nav_link_add"), data | fields)

    def test_adds_a_category_and_a_link(self):
        _ = self.client.post(
            reverse("tracker:nav_category_add"),
            {"name": " Reading ", "order": "2", "enabled": "on"},
        )
        category = NavCategory.objects.get(name="Reading")
        self.assertEqual((category.order, category.enabled), (2, True))
        self.post_link(category=str(category.id), url="docs.example.com", order="3")
        link = NavLink.objects.get()
        self.assertEqual((link.url, link.order), ("https://docs.example.com", 3))

    def test_edits_a_link(self):
        link = self.link()
        _ = self.client.post(
            reverse("tracker:nav_link_edit", args=[link.id]),
            {
                "name": "Wiki",
                "url": link.url,
                "category": str(self.tools.id),
                "link_type": "internal",
                "order": "5",
            },
        )
        link.refresh_from_db()
        self.assertEqual((link.name, link.is_internal, link.order), ("Wiki", True, 5))

    def test_category_names_are_unique_ignoring_case(self):
        response = self.client.post(
            reverse("tracker:nav_category_add"), {"name": "tools", "order": "0"}
        )
        self.assertContains(response, "A category with this name already exists.")
        self.assertEqual(NavCategory.objects.count(), 1)

    def test_only_web_urls_are_accepted(self):
        for url in ["javascript:alert(1)", "ftp://example.com", "not a url"]:
            with self.subTest(url=url):
                self.post_link(url=url)
                self.assertFalse(NavLink.objects.exists())

    def test_an_internal_link_cannot_point_at_this_app(self):
        data = {
            "name": "Jobs",
            "url": "https://app.example.com/jobs/",
            "category": str(self.tools.id),
            "link_type": "internal",
            "order": "0",
        }
        url = reverse("tracker:nav_link_add")
        with self.settings(ALLOWED_HOSTS=["app.example.com"]):
            self.client.force_login(self.staff)
            response = self.client.post(url, data, headers={"host": "app.example.com"})
            self.assertContains(response, "can&#x27;t point back at this app")
            self.assertFalse(NavLink.objects.exists())
            _ = self.client.post(
                url,
                data | {"link_type": "external"},
                headers={"host": "app.example.com"},
            )
        self.assertTrue(NavLink.objects.exists())

    def test_lists_search(self):
        _ = self.link("Docs")
        _ = self.link("Blog", url="https://blog.example.com")
        url = reverse("tracker:nav_links")
        page = self.client.get(url, {"q": "blog"}).content.decode()
        self.assertIn('aria-label="Edit Blog"', page)
        self.assertNotIn('aria-label="Edit Docs"', page)
        page = self.client.get(reverse("tracker:nav_categories")).content.decode()
        self.assertIn('aria-label="Edit Tools"', page)

    def test_pages_are_staff_only(self):
        link = self.link()
        self.client.force_login(self.member)
        gets = [
            reverse("tracker:nav_links"),
            reverse("tracker:nav_link_add"),
            reverse("tracker:nav_link_edit", args=[link.id]),
            reverse("tracker:nav_categories"),
            reverse("tracker:nav_category_add"),
            reverse("tracker:nav_category_edit", args=[self.tools.id]),
        ]
        for url in gets:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        posts = [
            reverse("tracker:nav_link_delete", args=[link.id]),
            reverse("tracker:nav_category_delete", args=[self.tools.id]),
        ]
        for url in posts:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url).status_code, 403)


class DeleteTests(NavTestCase):
    def test_delete_then_undo(self):
        link = self.link()
        for kind, record in [("nav_link", link), ("nav_category", self.tools)]:
            with self.subTest(kind=kind):
                url = reverse(f"tracker:{kind}_delete", args=[record.id])
                _ = self.client.post(url)
                record.refresh_from_db()
                self.assertTrue(record.is_deleted)
                _ = self.client.post(reverse("tracker:undo_delete"))
                record.refresh_from_db()
                self.assertFalse(record.is_deleted)

    def test_restore_from_recently_deleted(self):
        link = self.link(is_deleted=True)
        gone = NavCategory.objects.create(name="Old", is_deleted=True)
        page = self.page("admin_recently_deleted")
        for kind, record in [("nav_link", link), ("nav_category", gone)]:
            with self.subTest(kind=kind):
                url = reverse(f"tracker:{kind}_restore", args=[record.id])
                self.assertIn(url, page)
                _ = self.client.post(url)
                record.refresh_from_db()
                self.assertFalse(record.is_deleted)


class SidePanelTests(NavTestCase):
    def test_lists_categories_and_links_in_order(self):
        first = NavCategory.objects.create(name="Zeta", order=0)
        self.tools.order = 1
        self.tools.save()
        _ = self.link("Second link", order=2)
        _ = self.link("First link", order=1)
        _ = self.link("Top link", category=first)
        self.client.force_login(self.member)
        page = self.page()
        positions = [
            page.index(text)
            for text in ["Zeta", "Top link", "Tools", "First link", "Second link"]
        ]
        self.assertEqual(positions, sorted(positions))

    def test_hides_disabled_empty_and_deleted(self):
        _ = NavCategory.objects.create(name="Empty category")
        off = NavCategory.objects.create(name="Disabled category", enabled=False)
        gone = NavCategory.objects.create(name="Deleted category", is_deleted=True)
        _ = self.link("Hidden one", category=off)
        _ = self.link("Hidden two", category=gone)
        _ = self.link("Hidden three", is_deleted=True)
        page = self.page()
        for text in ["Empty category", "Disabled category", "Deleted category"]:
            self.assertNotIn(text, page)
        self.assertNotIn("Hidden", page)

    def test_internal_and_external_links(self):
        inside = self.link("Inside", link_type=INTERNAL)
        _ = self.link("Outside", url="https://outside.example.com")
        page = self.page()
        self.assertIn(f'href="{reverse("tracker:nav_link", args=[inside.id])}"', page)
        self.assertIn('href="https://outside.example.com" target="_blank"', page)


class StaffOnlyTests(NavTestCase):
    shared: ClassVar[NavLink]
    secret: ClassVar[NavLink]
    inside_secret: ClassVar[NavLink]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        private = NavCategory.objects.create(name="Staff room", staff_only=True)
        values = {"url": "https://example.com", "link_type": INTERNAL}
        cls.shared = NavLink.objects.create(name="Shared", category=cls.tools, **values)
        cls.secret = NavLink.objects.create(
            name="Secret", category=cls.tools, staff_only=True, **values
        )
        cls.inside_secret = NavLink.objects.create(
            name="Rota", category=private, **values
        )

    def test_staff_see_everything(self):
        page = self.page()
        for text in ["Shared", "Secret", "Staff room", "Rota"]:
            self.assertIn(text, page)
        for link in [self.shared, self.secret, self.inside_secret]:
            url = reverse("tracker:nav_link", args=[link.id])
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_users_see_and_open_only_what_is_not_staff_only(self):
        self.client.force_login(self.member)
        page = self.page()
        self.assertIn("Shared", page)
        for text in ["Secret", "Staff room", "Rota"]:
            self.assertNotIn(text, page)
        for link, status in [
            (self.shared, 200),
            (self.secret, 404),
            (self.inside_secret, 404),
        ]:
            with self.subTest(link=link.name):
                url = reverse("tracker:nav_link", args=[link.id])
                self.assertEqual(self.client.get(url).status_code, status)

    def test_a_category_with_only_staff_links_is_hidden_from_users(self):
        _ = NavLink.objects.filter(id=self.shared.id).update(staff_only=True)
        self.client.force_login(self.member)
        self.assertNotIn("Tools", self.page())

    def test_the_forms_save_staff_only(self):
        _ = self.client.post(
            reverse("tracker:nav_category_add"),
            {"name": "Ops", "order": "0", "enabled": "on", "staff_only": "on"},
        )
        category = NavCategory.objects.get(name="Ops")
        self.assertTrue(category.staff_only)
        _ = self.client.post(
            reverse("tracker:nav_link_add"),
            {
                "name": "Logs",
                "url": "https://logs.example.com",
                "category": str(category.id),
                "link_type": "external",
                "order": "0",
                "staff_only": "on",
            },
        )
        self.assertTrue(NavLink.objects.get(name="Logs").staff_only)


class FramePageTests(NavTestCase):
    def status(self, link: NavLink) -> int:
        url = reverse("tracker:nav_link", args=[link.id])
        return self.client.get(url).status_code

    def test_frames_an_internal_link_for_any_user(self):
        link = self.link(link_type=INTERNAL)
        self.client.force_login(self.member)
        response = self.client.get(reverse("tracker:nav_link", args=[link.id]))
        self.assertContains(response, '<iframe src="https://docs.example.com"')
        self.assertNotContains(response, "allow-top-navigation")

    def test_other_links_are_not_framed(self):
        off = NavCategory.objects.create(name="Off", enabled=False)
        gone = NavCategory.objects.create(name="Gone", is_deleted=True)
        links = {
            "external": self.link(),
            "deleted": self.link(link_type=INTERNAL, is_deleted=True),
            "disabled category": self.link(link_type=INTERNAL, category=off),
            "deleted category": self.link(link_type=INTERNAL, category=gone),
            "this app": self.link(link_type=INTERNAL, url="http://testserver/jobs/"),
        }
        for case, link in links.items():
            with self.subTest(case=case):
                self.assertEqual(self.status(link), 404)

    def test_needs_a_login(self):
        link = self.link(link_type=INTERNAL)
        self.client.logout()
        self.assertEqual(self.status(link), 302)
