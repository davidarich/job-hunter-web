from typing import ClassVar, final, override

from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from ..models import Skill, SkillAlias


@final
class SkillAliasTests(TestCase):
    staff: ClassVar[User]
    k8s: ClassVar[Skill]
    python: ClassVar[Skill]
    url: ClassVar[str]

    @classmethod
    @override
    def setUpTestData(cls) -> None:
        cls.staff = User.objects.create(email="staff@example.com", is_staff=True)
        cls.k8s = Skill.objects.create(name="Kubernetes")
        cls.python = Skill.objects.create(name="Python")
        cls.url = reverse("tracker:skill_edit", args=[cls.k8s.id])

    @override
    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def save(self, aliases: str, url: str | None = None):
        return self.client.post(
            url or self.url,
            {"name": "Kubernetes", "description": "", "aliases": aliases},
        )

    def names(self, skill: Skill) -> list[str]:
        return list(skill.aliases.values_list("alias", flat=True))

    def test_the_edit_page_lists_the_aliases(self):
        _ = SkillAlias.objects.create(skill=self.k8s, alias="k8s")
        self.assertContains(self.client.get(self.url), "k8s")

    def test_aliases_are_added(self):
        response = self.save("k8s\n  kube  \n\nK8S\n")
        self.assertRedirects(response, reverse("tracker:skills"))
        self.assertEqual(self.names(self.k8s), ["k8s", "kube"])

    def test_aliases_are_changed_and_removed(self):
        _ = self.save("k8s\nkube")
        _ = self.save("K8s")
        self.assertEqual(self.names(self.k8s), ["K8s"])
        _ = self.save("")
        self.assertEqual(self.names(self.k8s), [])

    def test_an_alias_of_another_skill_is_refused(self):
        _ = SkillAlias.objects.create(skill=self.python, alias="py")
        response = self.save("PY")
        self.assertContains(response, "already an alias of another skill")
        self.assertEqual(self.names(self.k8s), [])

    def test_a_skill_name_is_refused(self):
        response = self.save("python")
        self.assertContains(response, "already the name of a skill")

    def test_a_refused_alias_saves_nothing_else(self):
        _ = self.client.post(
            self.url, {"name": "Renamed", "description": "", "aliases": "python"}
        )
        self.k8s.refresh_from_db()
        self.assertEqual(self.k8s.name, "Kubernetes")

    def test_aliases_go_with_the_skill_edit_only_for_staff(self):
        self.client.force_login(User.objects.create(email="user@example.com"))
        _ = self.save("k8s")
        self.assertEqual(self.names(self.k8s), [])
