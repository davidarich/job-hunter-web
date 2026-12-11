"""Criteria that limit the best skill matches: groups of rules, any group
(all of its rules) letting a job through."""

import json
from datetime import UTC, datetime
from typing import ClassVar, override

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import User

from ..match_criteria import (
    JOB_CATALOG,
    KIND_OPERATORS,
    describe_group,
    frontend_config,
    read_rule,
)
from ..matching import best_skill_matches, resume_skill_ids
from ..models import Company, Job, Skill, SkillMatchGroup, SkillMatchRule
from ..ownership import resume_for, skill_match_groups_for
from .helpers import owner

SETTINGS = reverse("tracker:skill_match_settings")
DASHBOARD = reverse("tracker:dashboard")


def add_group(user: User, *rules: tuple[str, str, str] | tuple[str, str, str, str]):
    """A group of (field, operator, value[, value2]) rules; an operator may
    start with "not:"."""
    group = SkillMatchGroup.objects.create(
        user_owner=user,
        position=SkillMatchGroup.objects.filter(user_owner=user).count(),
    )
    for position, (field, operator, value, *rest) in enumerate(rules):
        _ = SkillMatchRule.objects.create(
            group=group,
            position=position,
            field=field,
            operator=operator.removeprefix("not:"),
            negate=operator.startswith("not:"),
            value=value,
            value2=rest[0] if rest else "",
        )
    return group


class CriteriaTestCase(TestCase):
    user: ClassVar[User]
    python: ClassVar[Skill]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.user = owner()
        cls.python = Skill.objects.create(name="Python")
        resume_for(cls.user).skills.set([cls.python])

    def job(self, title: str, **fields: object) -> Job:
        job = Job.objects.create(
            user_owner=self.user,
            company=Company.objects.get_or_create(name=fields.pop("company", "Acme"))[
                0
            ],
            title=title,
            **fields,
        )
        job.skills.set([self.python])
        return job

    def titles(self) -> set[str]:
        found = best_skill_matches(self.user, resume_skill_ids(self.user))
        return {match.job.title for match in found}


class CriteriaQueryTests(CriteriaTestCase):
    def test_no_groups_lets_every_job_through(self):
        _ = self.job("A")
        _ = self.job("B", workplace_type="remote")
        self.assertEqual(self.titles(), {"A", "B"})

    def test_the_users_example_of_or_groups_of_and_rules(self):
        # (location contains Pittsburgh and hybrid) OR (location USA and remote)
        # OR (location contains United States and remote)
        _ = add_group(
            self.user,
            ("location", "contains", "Pittsburgh"),
            ("workplace_type", "equals", "hybrid"),
        )
        _ = add_group(
            self.user,
            ("location", "equals", "USA"),
            ("workplace_type", "equals", "remote"),
        )
        _ = add_group(
            self.user,
            ("location", "contains", "United States"),
            ("workplace_type", "equals", "remote"),
        )
        _ = self.job("Pitt hybrid", location_city="Pittsburgh", workplace_type="hybrid")
        _ = self.job("Pitt remote", location_city="Pittsburgh", workplace_type="remote")
        _ = self.job("Pitt office", location_text="Pittsburgh, PA (In office)")
        _ = self.job("USA remote", location_state="USA", workplace_type="remote")
        _ = self.job(
            "US remote", location_text="Remote, United States", workplace_type="remote"
        )
        _ = self.job("USA hybrid", location_state="USA", workplace_type="hybrid")
        _ = self.job("Berlin remote", location_city="Berlin", workplace_type="remote")
        self.assertEqual(self.titles(), {"Pitt hybrid", "USA remote", "US remote"})

    def test_in_matches_any_value_ignoring_case(self):
        _ = add_group(self.user, ("location", "in", "usa, United States"))
        _ = self.job("One", location_state="usa")
        _ = self.job("Two", location_state="United States")
        _ = self.job("Three", location_state="Canada")
        self.assertEqual(self.titles(), {"One", "Two"})

    def test_text_operators(self):
        _ = self.job("Senior Python Engineer")
        _ = self.job("Python Developer")
        _ = self.job("Manager")
        cases = {
            ("title", "contains", "python"): {
                "Senior Python Engineer",
                "Python Developer",
            },
            ("title", "starts_with", "python"): {"Python Developer"},
            ("title", "ends_with", "ENGINEER"): {"Senior Python Engineer"},
            ("title", "equals", "manager"): {"Manager"},
            ("title", "not:contains", "python"): {"Manager"},
            ("title", "in", "Manager, Python Developer"): {
                "Manager",
                "Python Developer",
            },
            ("title", "not:blank", ""): {
                "Senior Python Engineer",
                "Python Developer",
                "Manager",
            },
        }
        for rule, expected in cases.items():
            with self.subTest(rule):
                _ = SkillMatchGroup.objects.all().delete()
                _ = add_group(self.user, rule)
                self.assertEqual(self.titles(), expected)

    def test_blank_and_choice_rules(self):
        _ = self.job("Unsaid")
        _ = self.job("Remote", workplace_type="remote")
        _ = self.job("Hybrid", workplace_type="hybrid")
        _ = add_group(self.user, ("workplace_type", "blank", ""))
        self.assertEqual(self.titles(), {"Unsaid"})
        _ = SkillMatchGroup.objects.all().delete()
        _ = add_group(self.user, ("workplace_type", "not:in", "remote, hybrid"))
        self.assertEqual(self.titles(), {"Unsaid"})
        _ = SkillMatchGroup.objects.all().delete()
        _ = add_group(self.user, ("workplace_type", "in", "Remote, Hybrid"))
        self.assertEqual(self.titles(), {"Remote", "Hybrid"})

    def test_number_rules(self):
        _ = self.job("Low", salary_min=80_000, salary_max=100_000)
        _ = self.job("High", salary_min=150_000, salary_max=200_000)
        _ = self.job("Unstated")
        cases = {
            ("salary_min", "gte", "120000"): {"High"},
            ("salary_max", "lte", "100000"): {"Low"},
            ("salary_min", "equals", "80000"): {"Low"},
            ("salary_min", "between", "70000", "90000"): {"Low"},
            ("salary_min", "blank", ""): {"Unstated"},
            ("salary_min", "not:gte", "120000"): {"Low", "Unstated"},
        }
        for rule, expected in cases.items():
            with self.subTest(rule):
                _ = SkillMatchGroup.objects.all().delete()
                _ = add_group(self.user, rule)
                self.assertEqual(self.titles(), expected)

    def test_date_and_boolean_rules(self):
        old = self.job("Old", posted_at=datetime(2026, 1, 5, tzinfo=UTC))
        _ = self.job(
            "New", posted_at=datetime(2026, 11, 5, tzinfo=UTC), posting_active=True
        )
        _ = self.job("Undated", posting_active=False)
        self.assertEqual(old.title, "Old")
        cases = {
            ("posted_at", "after", "2026-06-01"): {"New"},
            ("posted_at", "before", "2026-06-01"): {"Old"},
            ("posted_at", "on", "2026-01-05"): {"Old"},
            ("posted_at", "between", "2026-01-01", "2026-12-31"): {"Old", "New"},
            ("posted_at", "blank", ""): {"Undated"},
            ("posting_active", "true", ""): {"New"},
            ("posting_active", "false", ""): {"Undated"},
        }
        for rule, expected in cases.items():
            with self.subTest(rule):
                _ = SkillMatchGroup.objects.all().delete()
                _ = add_group(self.user, rule)
                self.assertEqual(self.titles(), expected)

    def test_company_and_skill_rules(self):
        go = Skill.objects.create(name="Go")
        _ = self.job("At Globex", company="Globex").skills.add(go)
        _ = self.job("At Acme")
        _ = add_group(self.user, ("company", "equals", "globex"))
        self.assertEqual(self.titles(), {"At Globex"})
        _ = SkillMatchGroup.objects.all().delete()
        _ = add_group(self.user, ("skill", "equals", "go"))
        self.assertEqual(self.titles(), {"At Globex"})
        _ = SkillMatchGroup.objects.all().delete()
        _ = add_group(self.user, ("skill", "not:equals", "Go"))
        self.assertEqual(self.titles(), {"At Acme"})

    def test_skill_rules_leave_the_match_percent_alone(self):
        go = Skill.objects.create(name="Go")
        _ = self.job("Both").skills.add(go)
        _ = add_group(self.user, ("skill", "in", "Python, Go"))
        [match] = best_skill_matches(self.user, resume_skill_ids(self.user))
        self.assertEqual((match.percent, match.total), (50, 2))

    def test_rules_that_no_longer_make_sense_are_ignored(self):
        _ = self.job("A")
        _ = add_group(self.user, ("retired_field", "contains", "x"))
        _ = add_group(self.user, ("salary_min", "gte", "lots"))
        self.assertEqual(self.titles(), {"A"})

    def test_only_the_users_own_groups_apply(self):
        bob = User.objects.create_user("bob@example.com", "x")
        _ = add_group(bob, ("title", "equals", "Nothing"))
        _ = self.job("A")
        self.assertEqual(self.titles(), {"A"})
        self.assertEqual(list(skill_match_groups_for(self.user)), [])

    def test_describes_groups_in_words(self):
        group = add_group(
            self.user,
            ("location", "contains", "Pittsburgh"),
            ("workplace_type", "not:in", "remote, hybrid"),
            ("salary_min", "between", "100000", "150000"),
        )
        self.assertEqual(
            describe_group(skill_match_groups_for(self.user).get(id=group.id)),
            "Location contains “Pittsburgh” and Workplace type isn't any of "
            + "Remote or Hybrid and Salary minimum is between 100,000 and 150,000",
        )


class ReadRuleTests(SimpleTestCase):
    def test_normalizes_values(self):
        cases = {
            ("salary_min", "gte", "$150k", ""): ("gte", False, "150000", ""),
            ("salary_min", "not:between", "100,000", "150k"): (
                "between",
                True,
                "100000",
                "150000",
            ),
            ("location", "in", " USA , usa,United States", ""): (
                "in",
                False,
                "USA, United States",
                "",
            ),
            ("workplace_type", "equals", "Hybrid", ""): ("equals", False, "hybrid", ""),
            ("title", "blank", "ignored", "ignored"): ("blank", False, "", ""),
            ("posted_at", "after", "2026-02-03", ""): (
                "after",
                False,
                "2026-02-03",
                "",
            ),
        }
        for args, expected in cases.items():
            with self.subTest(args):
                read = read_rule(*args)
                self.assertEqual(
                    (read.operator, read.negate, read.value, read.value2), expected
                )

    def test_rejects_bad_input(self):
        for args in (
            ("nope", "equals", "x", ""),
            ("title", "gte", "5", ""),  # not a text operator
            ("title", "contains", "  ", ""),
            ("title", "in", " , ", ""),
            ("salary_min", "gte", "lots", ""),
            ("salary_min", "between", "9", ""),
            ("salary_min", "between", "9", "1"),
            ("posted_at", "after", "soon", ""),
            ("workplace_type", "equals", "moon base", ""),
        ):
            with self.subTest(args), self.assertRaises(ValidationError):
                _ = read_rule(*args)

    def test_every_field_has_operators_and_the_page_config_covers_them(self):
        config = frontend_config()
        self.assertEqual(set(config["fields"]), set(JOB_CATALOG.fields))
        for field in JOB_CATALOG.fields.values():
            self.assertTrue(KIND_OPERATORS[field.kind])
        _ = json.dumps(config)


def rule_post(*rules: tuple[int, str, str, str, str], deleted: tuple[int, ...] = ()):
    """A settings form post of (group, field, operator, value, value2) rules."""
    data = {
        "rules-TOTAL_FORMS": str(len(rules)),
        "rules-INITIAL_FORMS": "0",
        "rules-MIN_NUM_FORMS": "0",
        "rules-MAX_NUM_FORMS": "100",
    }
    for index, (group, field, operator, value, value2) in enumerate(rules):
        prefix = f"rules-{index}"
        data |= {
            f"{prefix}-group": str(group),
            f"{prefix}-field": field,
            f"{prefix}-operator": operator,
            f"{prefix}-value": value,
            f"{prefix}-value2": value2,
        }
        if index in deleted:
            data[f"{prefix}-DELETE"] = "on"
    return data


class SettingsPageTests(CriteriaTestCase):
    @override
    def setUp(self) -> None:
        self.client.force_login(self.user)

    def test_requires_login(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(SETTINGS),
            "/login/?next=%2Fdashboard%2Fskill-matches%2F",
            fetch_redirect_response=False,
        )

    def test_a_new_user_gets_one_blank_rule(self):
        page = self.client.get(SETTINGS)
        self.assertContains(page, 'name="rules-0-field"')
        self.assertNotContains(page, 'name="rules-1-field"')
        self.assertContains(page, "data-group=", count=2)  # the group, and the template

    def test_saves_groups_in_order_and_replaces_the_old_ones(self):
        _ = add_group(self.user, ("title", "equals", "Old"))
        response = self.client.post(
            SETTINGS,
            rule_post(
                (4, "location", "contains", "Pittsburgh", ""),
                (4, "workplace_type", "equals", "Hybrid", ""),
                (9, "location", "in", "USA, United States", ""),
                (9, "workplace_type", "equals", "remote", ""),
            ),
        )
        self.assertRedirects(response, DASHBOARD)
        groups = list(skill_match_groups_for(self.user))
        self.assertEqual(
            [[(r.field, r.operator, r.value) for r in g.rules.all()] for g in groups],
            [
                [
                    ("location", "contains", "Pittsburgh"),
                    ("workplace_type", "equals", "hybrid"),
                ],
                [
                    ("location", "in", "USA, United States"),
                    ("workplace_type", "equals", "remote"),
                ],
            ],
        )

    def test_saved_negation_is_reloaded_on_the_page(self):
        _ = add_group(self.user, ("title", "not:contains", "intern"))
        page = self.client.get(SETTINGS)
        self.assertContains(page, '<option value="not:contains" selected>')
        self.assertContains(page, 'value="intern"')

    def test_deleted_rules_and_groups_are_dropped(self):
        _ = self.client.post(
            SETTINGS,
            rule_post(
                (0, "title", "contains", "a", ""),
                (0, "title", "contains", "b", ""),
                (1, "title", "contains", "c", ""),
                deleted=(1, 2),
            ),
        )
        [group] = skill_match_groups_for(self.user)
        self.assertEqual([r.value for r in group.rules.all()], ["a"])

    def test_clearing_every_rule_removes_the_criteria(self):
        _ = add_group(self.user, ("title", "equals", "x"))
        _ = self.client.post(
            SETTINGS, rule_post((0, "title", "equals", "x", ""), deleted=(0,))
        )
        self.assertFalse(SkillMatchGroup.objects.exists())

    def test_invalid_rules_save_nothing_and_show_errors(self):
        _ = add_group(self.user, ("title", "equals", "Keep"))
        page = self.client.post(
            SETTINGS,
            rule_post(
                (0, "title", "contains", "ok", ""),
                (0, "salary_min", "gte", "lots", ""),
                (1, "title", "contains", "", ""),
            ),
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "isn&#x27;t a number")
        self.assertContains(page, "Enter a value.")
        self.assertEqual(SkillMatchRule.objects.get().value, "Keep")

    def test_other_users_data_is_never_touched(self):
        bob = User.objects.create_user("bob@example.com", "x")
        _ = add_group(bob, ("title", "equals", "Bob"))
        _ = self.client.post(SETTINGS, rule_post((0, "title", "equals", "mine", "")))
        [bobs] = skill_match_groups_for(bob)
        [mine] = skill_match_groups_for(self.user)
        self.assertEqual([r.value for r in bobs.rules.all()], ["Bob"])
        self.assertEqual([r.value for r in mine.rules.all()], ["mine"])

    def test_page_offers_the_javascript_what_it_needs(self):
        page = self.client.get(SETTINGS)
        self.assertContains(page, 'id="match-criteria-config"')
        self.assertContains(page, "js/match-settings.js")
        self.assertContains(page, '<datalist id="match-choices-workplace_type">')


class DashboardCriteriaTests(CriteriaTestCase):
    @override
    def setUp(self) -> None:
        self.client.force_login(self.user)

    def test_card_links_to_the_settings_and_lists_active_criteria(self):
        _ = self.job("Hybrid", workplace_type="hybrid")
        _ = self.job("Remote", workplace_type="remote")
        page = self.client.get(DASHBOARD)
        self.assertContains(page, f'href="{SETTINGS}"')
        self.assertNotContains(page, "data-skill-match-criteria")
        _ = add_group(self.user, ("workplace_type", "equals", "hybrid"))
        _ = add_group(self.user, ("location", "contains", "Pittsburgh"))
        page = self.client.get(DASHBOARD)
        self.assertContains(page, "data-skill-match-criteria")
        self.assertContains(page, "Workplace type equals Hybrid")
        self.assertContains(page, "Only jobs that match any of:")
        self.assertEqual(self.titles(), {"Hybrid"})

    def test_empty_state_names_the_criteria(self):
        _ = self.job("Remote", workplace_type="remote")
        _ = add_group(self.user, ("workplace_type", "equals", "hybrid"))
        self.assertContains(self.client.get(DASHBOARD), "that fit your criteria")
