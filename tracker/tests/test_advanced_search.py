"""Advanced Search on every list: the same criteria builder as the best skill
matches, in the query string, replacing the list's basic search."""

from typing import ClassVar, override
from urllib.parse import urlencode

from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from ..matching import best_skill_matches, resume_skill_ids
from ..models import Company, Job, NavCategory, NavLink, Skill
from ..ownership import resume_for
from .helpers import Status, make_job_with_status, owner
from .test_skill_match_criteria import add_group, rule_post


def search(url_name: str, *rules: tuple[int, str, str, str, str], **extra: str) -> str:
    """The list's URL with an Advanced Search of (group, field, operator,
    value, value2) rules."""
    params = {"adv": "1", **extra}
    if rules:
        params |= rule_post(*rules)
    return f"{reverse(url_name)}?{urlencode(params)}"


class AdvancedSearchTestCase(TestCase):
    user: ClassVar[User]
    staff: ClassVar[User]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.user = owner()
        cls.staff = User.objects.create_user("staff@example.com", "x", is_staff=True)

    def get(self, url: str, user: User | None = None) -> HttpResponse:
        self.client.force_login(user or self.user)
        return self.client.get(url)

    def shown(self, url: str, names: list[str], user: User | None = None) -> set[str]:
        """Which of `names` the page at `url` lists."""
        page = self.get(url, user).content.decode()
        page = page[page.index("<h1") :]  # not the side panel, which lists links
        return {name for name in names if f">{name}<" in page}


class LinksTests(AdvancedSearchTestCase):
    def test_every_list_offers_advanced_search_and_basic_search_returns(self):
        _ = make_job_with_status("A job", "Acme", None, timezone.now())
        _ = Skill.objects.create(name="Python")
        category = NavCategory.objects.create(name="Tools")
        _ = NavLink.objects.create(
            name="Docs", url="https://x.example.com", category=category
        )
        pages = {
            "tracker:jobs": self.user,
            "tracker:companies": self.user,
            "tracker:skills": self.staff,
            "tracker:nav_links": self.staff,
            "tracker:nav_categories": self.staff,
        }
        for name, user in pages.items():
            with self.subTest(name):
                basic = self.get(reverse(name), user)
                self.assertContains(basic, "Advanced Search")
                self.assertContains(basic, 'name="q"')
                self.assertNotContains(basic, "Basic Search")
                advanced = self.get(f"{reverse(name)}?adv=1", user)
                self.assertContains(advanced, "Basic Search")
                self.assertContains(advanced, "data-match-settings")
                self.assertContains(advanced, 'name="rules-0-field"')
                self.assertNotContains(advanced, 'name="q"')
                self.assertNotContains(advanced, ">Advanced Search<")

    def test_jobs_views_and_sort_carry_over_but_the_search_does_not(self):
        _ = make_job_with_status("A job", "Acme", None, timezone.now())
        page = self.get(
            f"{reverse('tracker:jobs')}?view=list&per_page=50&q=zzz&status=all"
        )
        self.assertContains(
            page,
            f'href="{reverse("tracker:jobs")}?view=list&amp;per_page=50&amp;adv=1#jobs"',
        )
        url = search(
            "tracker:jobs",
            (0, "title", "contains", "A", ""),
            view="list",
            per_page="50",
        )
        page = self.get(url)
        self.assertContains(
            page, f'href="{reverse("tracker:jobs")}?view=list&amp;per_page=50#jobs"'
        )
        self.assertContains(
            page, '<input type="hidden" name="view" value="list">', html=True
        )

    def test_basic_search_is_ignored_while_advanced_search_is_on(self):
        _ = Company.objects.create(name="Acme")
        _ = Company.objects.create(name="Globex")
        url = search("tracker:companies", q="nomatch")
        self.assertEqual(self.shown(url, ["Acme", "Globex"]), {"Acme", "Globex"})


class CompanyTests(AdvancedSearchTestCase):
    def test_filters_by_fields_and_your_job_count(self):
        acme = Company.objects.create(name="Acme", website="https://acme.example.com")
        _ = Company.objects.create(name="Acorn", is_staffing_agency=True)
        _ = Company.objects.create(name="Globex", website="https://globex.example.com")
        _ = Job.objects.create(user_owner=self.user, company=acme, title="Engineer")
        names = ["Acme", "Acorn", "Globex"]
        cases = {
            ((0, "name", "starts_with", "ac", ""),): {"Acme", "Acorn"},
            (
                (0, "name", "starts_with", "ac", ""),
                (0, "is_staffing_agency", "true", "", ""),
            ): {"Acorn"},
            ((0, "job_count", "gte", "1", ""),): {"Acme"},
            ((0, "website", "blank", "", ""),): {"Acorn"},
            ((0, "name", "equals", "globex", ""), (1, "job_count", "gte", "1", "")): {
                "Acme",
                "Globex",
            },
            ((0, "name", "not:contains", "ac", ""),): {"Globex"},
        }
        for rules, expected in cases.items():
            with self.subTest(rules):
                self.assertEqual(
                    self.shown(search("tracker:companies", *rules), names), expected
                )

    def test_criteria_survive_paging(self):
        for number in range(30):
            _ = Company.objects.create(name=f"Firm {number:02}")
        url = search("tracker:companies", (0, "name", "starts_with", "Firm", ""))
        page = self.get(url)
        self.assertContains(page, "30 of 30 companies")
        self.assertContains(page, "rules-0-value=Firm")  # in the page 2 link
        self.assertContains(page, "page=2")

    def test_bad_criteria_are_reported_and_not_applied(self):
        _ = Company.objects.create(name="Acme")
        page = self.get(
            search("tracker:companies", (0, "job_count", "gte", "lots", ""))
        )
        self.assertContains(page, "the criteria aren't applied yet")
        self.assertContains(page, "isn&#x27;t a number")
        self.assertContains(page, ">Acme<")

    def test_numbers_too_large_to_store_are_reported(self):
        _ = Company.objects.create(name="Acme")
        for number in ("2147483648", "9" * 400):
            with self.subTest(digits=len(number)):
                page = self.get(
                    search("tracker:companies", (0, "job_count", "gte", number, ""))
                )
                self.assertContains(page, "is too large")
                self.assertContains(page, ">Acme<")

    def test_inputs_are_hidden_by_attribute_so_the_script_can_show_them(self):
        _ = Company.objects.create(name="Acme")
        url = search("tracker:companies", (0, "name", "contains", "a", ""))
        page = self.get(url).content.decode()
        self.assertIn('data-role="value2-box"', page)
        self.assertRegex(page, r'data-role="value2-box" class="[^"]*" hidden>')
        self.assertNotRegex(page, r'class="[^"]*[ "]hidden[ "][^>]*data-role="value')

    def test_no_matches(self):
        _ = Company.objects.create(name="Acme")
        page = self.get(
            search("tracker:companies", (0, "name", "equals", "Nothing", ""))
        )
        self.assertContains(page, "No companies match these criteria")


class SkillAndNavTests(AdvancedSearchTestCase):
    def test_skills(self):
        _ = Skill.objects.create(name="Python", description="A language")
        _ = Skill.objects.create(name="Docker")
        names = ["Python", "Docker"]
        url = search("tracker:skills", (0, "name", "in", "python, rust", ""))
        self.assertEqual(self.shown(url, names, self.staff), {"Python"})
        url = search("tracker:skills", (0, "description", "blank", "", ""))
        self.assertEqual(self.shown(url, names, self.staff), {"Docker"})

    def test_nav_links(self):
        tools = NavCategory.objects.create(name="Tools")
        docs = NavCategory.objects.create(name="Docs")
        _ = NavLink.objects.create(
            name="Wiki", url="https://w.example.com", category=docs
        )
        _ = NavLink.objects.create(
            name="Grafana",
            url="https://g.example.com",
            category=tools,
            link_type=NavLink.LinkType.INTERNAL,
            staff_only=True,
            order=5,
        )
        names = ["Wiki", "Grafana"]
        cases = {
            ((0, "category", "equals", "tools", ""),): {"Grafana"},
            ((0, "link_type", "equals", "Internal (shown inside the app)", ""),): {
                "Grafana"
            },
            ((0, "staff_only", "false", "", ""),): {"Wiki"},
            ((0, "order", "between", "1", "9"),): {"Grafana"},
            ((0, "name", "equals", "wiki", ""), (1, "order", "gte", "5", "")): {
                "Wiki",
                "Grafana",
            },
        }
        for rules, expected in cases.items():
            with self.subTest(rules):
                url = search("tracker:nav_links", *rules)
                self.assertEqual(self.shown(url, names, self.staff), expected)

    def test_nav_categories_by_link_count(self):
        busy = NavCategory.objects.create(name="Busy")
        _ = NavCategory.objects.create(name="Quiet")
        _ = NavLink.objects.create(
            name="One", url="https://o.example.com", category=busy
        )
        url = search("tracker:nav_categories", (0, "link_count", "gte", "1", ""))
        self.assertEqual(self.shown(url, ["Busy", "Quiet"], self.staff), {"Busy"})
        url = search("tracker:nav_categories", (0, "link_count", "equals", "0", ""))
        self.assertEqual(self.shown(url, ["Busy", "Quiet"], self.staff), {"Quiet"})

    def test_staff_only_lists_stay_staff_only(self):
        self.assertEqual(
            self.get(f"{reverse('tracker:skills')}?adv=1").status_code, 403
        )


class JobTests(AdvancedSearchTestCase):
    fresh: ClassVar[Job]
    names: ClassVar[list[str]] = ["Fresh", "Pitched", "Wrapped"]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        now = timezone.now()
        cls.fresh = make_job_with_status("Fresh", "Acme", None, now)
        pitched = make_job_with_status("Pitched", "Acme", Status.APPLIED, now)
        wrapped = make_job_with_status("Wrapped", "Globex", Status.CLOSED, now)
        for job, city, kind in (
            (cls.fresh, "Pittsburgh", "hybrid"),
            (pitched, "Boston", "remote"),
            (wrapped, "Pittsburgh", "remote"),
        ):
            _ = Job.objects.filter(id=job.id).update(
                location_city=city, workplace_type=kind
            )

    def test_no_rules_shows_every_status_unlike_the_default_basic_filter(self):
        basic = self.shown(reverse("tracker:jobs"), self.names)
        self.assertEqual(basic, {"Fresh", "Pitched"})
        self.assertEqual(
            self.shown(f"{reverse('tracker:jobs')}?adv=1", self.names), set(self.names)
        )

    def test_the_example_of_or_groups_in_the_jobs_table(self):
        url = search(
            "tracker:jobs",
            (0, "location", "contains", "Pittsburgh", ""),
            (0, "workplace_type", "equals", "hybrid", ""),
            (1, "workplace_type", "equals", "remote", ""),
            (1, "status", "not:equals", "closed", ""),
        )
        self.assertEqual(self.shown(url, self.names), {"Fresh", "Pitched"})

    def test_status_rules_cover_jobs_without_an_application(self):
        cases = {
            ((0, "status", "blank", "", ""),): {"Fresh"},
            ((0, "status", "not:blank", "", ""),): {"Pitched", "Wrapped"},
            ((0, "status", "equals", "applied", ""),): {"Pitched"},
            ((0, "status", "not:equals", "applied", ""),): {"Fresh", "Wrapped"},
            ((0, "status", "in", "Applied, Closed", ""),): {"Pitched", "Wrapped"},
        }
        for rules, expected in cases.items():
            with self.subTest(rules):
                self.assertEqual(
                    self.shown(search("tracker:jobs", *rules), self.names), expected
                )

    def test_other_views(self):
        rules = ((0, "title", "starts_with", "P", ""),)
        listed = search("tracker:jobs", *rules, view="list")
        self.assertEqual(self.shown(listed, self.names), {"Pitched"})
        self.assertContains(self.get(listed), "Pitched")
        self.assertNotContains(self.get(listed), "Fresh")
        board = self.get(search("tracker:jobs", *rules, view="kanban")).content.decode()
        self.assertIn("Pitched", board)
        self.assertNotIn("Fresh", board)

    def test_job_skill_and_dates(self):
        python = Skill.objects.create(name="Python")
        self.fresh.skills.add(python)
        url = search("tracker:jobs", (0, "skill", "equals", "python", ""))
        self.assertEqual(self.shown(url, self.names), {"Fresh"})
        url = search("tracker:jobs", (0, "last_updated", "after", "2000-01-01", ""))
        self.assertEqual(self.shown(url, self.names), set(self.names))
        url = search("tracker:jobs", (0, "last_updated", "before", "2000-01-01", ""))
        self.assertEqual(self.shown(url, self.names), set())
        self.assertContains(self.get(url), "No jobs match these criteria")

    def test_only_the_users_own_jobs(self):
        bob = User.objects.create_user("bob@example.com", "x")
        _ = Job.objects.create(
            user_owner=bob,
            company=Company.objects.get_or_create(name="Acme")[0],
            title="Bobs",
        )
        url = search("tracker:jobs", (0, "title", "not:blank", "", ""))
        self.assertEqual(self.shown(url, [*self.names, "Bobs"]), set(self.names))


class InjectionTests(AdvancedSearchTestCase):
    """User input only ever becomes query parameters or catalog lookups."""

    payloads: ClassVar[list[str]] = [
        "' OR '1'='1",
        "'; DROP TABLE tracker_company; --",
        '" OR 1=1 --',
        "x%' OR title LIKE '%",
        "1; SELECT 1",
        "name__regex",
        "company__user_owner__password",
    ]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        _ = Company.objects.create(name="Acme")
        _ = Company.objects.create(name="Globex")

    def listed(self, *rules: tuple[int, str, str, str, str]) -> set[str]:
        return self.shown(search("tracker:companies", *rules), ["Acme", "Globex"])

    def test_values_are_data_not_sql(self):
        for payload in self.payloads:
            for operator in ("contains", "equals", "starts_with", "ends_with", "in"):
                with self.subTest(payload=payload, operator=operator):
                    self.assertEqual(
                        self.listed((0, "name", operator, payload, "")), set()
                    )
                    self.assertEqual(
                        self.listed((0, "name", f"not:{operator}", payload, "")),
                        {"Acme", "Globex"},
                    )
        self.assertEqual(Company.objects.count(), 2)  # nothing was dropped

    def test_range_and_typed_values_reject_payloads(self):
        for payload in self.payloads:
            for rule in (
                (0, "job_count", "gte", payload, ""),
                (0, "job_count", "between", "1", payload),
                (0, "date_added", "after", payload, ""),
                (0, "is_staffing_agency", "true", payload, payload),
            ):
                with self.subTest(payload=payload, rule=rule):
                    page = self.get(search("tracker:companies", rule))
                    self.assertEqual(page.status_code, 200)
                    self.assertLess(Company.objects.count(), 3)

    def test_field_and_operator_names_must_be_in_the_catalog(self):
        for payload in self.payloads:
            for field, operator in (
                (payload, "contains"),
                ("name", payload),
                ("name", f"not:{payload}"),
                ("name__regex", "contains"),
                ("website", "gte"),  # a real field, but not a text operator
            ):
                with self.subTest(field=field, operator=operator):
                    page = self.get(
                        search("tracker:companies", (0, field, operator, "x", ""))
                    )
                    self.assertEqual(page.status_code, 200)
                    # Rejected as invalid, so the criteria aren't applied.
                    self.assertContains(page, "criteria aren't applied")

    def test_hostile_values_are_escaped_in_the_page(self):
        payload = '"><script>alert(1)</script>'
        page = self.get(
            search(
                "tracker:companies",
                (0, "name", "contains", payload, ""),
                per_page=payload,
                sort=payload,
            )
        ).content.decode()
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)

    def test_saved_rules_edited_outside_the_form_are_still_safe(self):
        python = Skill.objects.create(name="Python")
        resume_for(self.user).skills.set([python])
        job = make_job_with_status("Job", "Acme", None, timezone.now())
        job.skills.set([python])
        _ = add_group(self.user, ("title__regex", "contains", "'; DROP TABLE x; --"))
        _ = add_group(self.user, ("title", "equals; DROP TABLE x", "x"))
        found = best_skill_matches(self.user, resume_skill_ids(self.user))
        self.assertEqual([match.job.title for match in found], ["Job"])
        self.assertTrue(Job.objects.exists())
