"""The start page as a work queue (#218) with "My orders" (#366).

Each count on the page links to a changelist; the tests check that the
count and the list agree, that every user sees only what is theirs, and
that each role gets the blocks that concern it.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path
from typing import ClassVar

import unfold
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone
from guardian.shortcuts import assign_perm

from analysis.models import RadiocarbonDating
from bibliography.models import Author, Reference
from field_data.models import Location, Sample
from logistics.choices import AT_EXTERNAL
from logistics.models import Order, OrderItem
from orchestration.models import IntegrityIssue, MaintenanceRun
from prototype.dashboard import (
    PROGRESS_ROWS,
    attention_items,
    dashboard_callback,
    monthly_counts,
    my_orders,
    overview,
    project_progress,
)
from prototype.models import Organisation, Project, Researcher
from prototype.tests.roles import give_role


def _member(
    username: str, project: Project, role: str = "Researcher"
) -> User:
    """A staff user with *role* and the membership permissions of *role*."""
    user = give_role(
        User.objects.create_user(username=username, is_staff=True), role
    )
    perms = ["view_project"]
    if role != "Viewer":
        perms += ["add_project", "change_project"]
    for perm in perms:
        assign_perm(perm, user, project)
    return user


def _counts(user: User) -> dict[str, int]:
    return {item["label"]: item["count"] for item in attention_items(user)}


def _dating(sample: Sample, quality: str = "pending") -> RadiocarbonDating:
    return RadiocarbonDating.objects.create(
        sample=sample,
        lab="Lab",
        lab_id=f"L-{sample.identifier}",
        age=1,
        data_quality=quality,
    )


class _Setup(TestCase):
    """Two projects; a researcher, a PI and a viewer in the first one."""

    project: ClassVar[Project]
    other: ClassVar[Project]
    researcher: ClassVar[User]
    pi: ClassVar[User]
    viewer: ClassVar[User]
    stranger: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Main project", label="MAIN", status="ACTIVE"
        )
        cls.other = Project.objects.create(
            title="Other project", label="OTH", status="ACTIVE"
        )
        cls.researcher = _member("dash_researcher", cls.project)
        cls.pi = _member("dash_pi", cls.project, "Principal Investigator")
        cls.viewer = _member("dash_viewer", cls.project, "Viewer")
        cls.stranger = _member("dash_stranger", cls.other)

    def sample(
        self,
        identifier: str,
        project: Project | None = None,
        created_by: User | None = None,
        status: str = "draft",
    ) -> Sample:
        sample = Sample.objects.create(
            identifier=identifier,
            project=project or self.project,
            status=status,
        )
        if created_by is not None:
            Sample.objects.filter(pk=sample.pk).update(created_by=created_by)
        return sample


class NeedsAttentionTest(_Setup):
    """Counts of what waits for the user, each with a working link."""

    def test_researcher_sees_own_drafts_only(self) -> None:
        self.sample("MINE-1", created_by=self.researcher)
        self.sample("MINE-2", created_by=self.researcher)
        self.sample("THEIRS", created_by=self.pi)
        self.sample("DONE", created_by=self.researcher, status="accepted")
        self.assertEqual(_counts(self.researcher)["Your draft samples"], 2)

    def test_draft_link_lists_the_counted_samples(self) -> None:
        self.sample("MINE-1", created_by=self.researcher)
        self.sample("THEIRS", created_by=self.pi)
        item = next(
            i
            for i in attention_items(self.researcher)
            if i["label"] == "Your draft samples"
        )
        self.client.force_login(self.researcher)
        response = self.client.get(item["url"])
        self.assertEqual(response.status_code, 200)
        listed = [s.identifier for s in response.context["cl"].result_list]
        self.assertEqual(listed, ["MINE-1"])

    def test_pi_sees_reviewed_samples_of_their_projects(self) -> None:
        self.sample("R-1", status="reviewed")
        self.sample("R-OTHER", project=self.other, status="reviewed")
        counts = _counts(self.pi)
        self.assertEqual(
            counts["Reviewed samples waiting for acceptance"], 1
        )

    def test_researcher_and_viewer_get_no_acceptance_queue(self) -> None:
        self.sample("R-1", status="reviewed")
        for user in (self.researcher, self.viewer):
            self.assertNotIn(
                "Reviewed samples waiting for acceptance", _counts(user)
            )

    def test_other_projects_count_nowhere(self) -> None:
        self.sample("FOREIGN", project=self.other, created_by=self.researcher)
        _dating(self.sample("F-DATED", project=self.other))
        self.assertEqual(_counts(self.researcher), {})

    def test_samples_without_analysis_and_pending_ages(self) -> None:
        self.sample("BARE")
        _dating(self.sample("DATED"))
        _dating(self.sample("CHECKED"), quality="good")
        counts = _counts(self.viewer)
        self.assertEqual(counts["Samples without analysis"], 1)
        self.assertEqual(counts["Radiocarbon ages pending review"], 1)

    def test_pending_age_link_filters_by_quality(self) -> None:
        _dating(self.sample("DATED"))
        _dating(self.sample("CHECKED"), quality="good")
        item = next(
            i
            for i in attention_items(self.viewer)
            if i["label"] == "Radiocarbon ages pending review"
        )
        self.client.force_login(self.viewer)
        response = self.client.get(item["url"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["cl"].result_count, 1)

    def test_maintenance_items_for_superusers_only(self) -> None:
        run = MaintenanceRun.objects.create(
            job_type="integrity", status="success", finished_at=timezone.now()
        )
        IntegrityIssue.objects.create(
            run=run, check_type="orphan", description="x"
        )
        MaintenanceRun.objects.create(job_type="backup", status="failed")
        admin = User.objects.create_superuser("dash_admin", password="pw")
        counts = _counts(admin)
        self.assertEqual(counts["Findings of the last integrity check"], 1)
        actions = {i["label"]: i["action"] for i in attention_items(admin)}
        self.assertEqual(actions["Findings of the last integrity check"], "run")
        self.assertEqual(
            actions["Failed maintenance runs in the last 30 days"], "list"
        )
        self.assertEqual(
            counts["Failed maintenance runs in the last 30 days"], 1
        )
        self.assertNotIn(
            "Findings of the last integrity check", _counts(self.pi)
        )

    def test_failed_runs_link_lists_them(self) -> None:
        MaintenanceRun.objects.create(job_type="backup", status="failed")
        admin = User.objects.create_superuser("dash_admin", password="pw")
        item = next(
            i for i in attention_items(admin) if "Failed" in i["label"]
        )
        self.client.force_login(admin)
        response = self.client.get(item["url"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["cl"].result_count, 1)


class MyOrdersTest(_Setup):
    """Open orders of the user's researcher, and for PIs those of their samples."""

    lab: ClassVar[Organisation]
    boss: ClassVar[Researcher]
    helper: ClassVar[User]
    helper_researcher: ClassVar[Researcher]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.lab = Organisation.objects.create(name="Dating lab", kind="lab")
        cls.boss = Researcher.objects.create(
            family_name="Boss", user=cls.researcher
        )
        # A student assistant without project membership (#363).
        cls.helper = give_role(
            User.objects.create_user("dash_helper", is_staff=True),
            "Researcher",
        )
        cls.helper_researcher = Researcher.objects.create(
            family_name="Helper", user=cls.helper
        )

    def order(self, reference: str, *samples: Sample, **fields) -> Order:
        fields.setdefault("direction", Order.INTERNAL_HANDOVER)
        if fields["direction"] == Order.OUTGOING_EXTERNAL:
            fields.setdefault("organisation", self.lab)
        fields.setdefault("status", Order.OPEN)
        order = Order.objects.create(
            reference=reference, responsible=self.boss, **fields
        )
        for sample in samples:
            OrderItem.objects.create(order=order, sample=sample)
        return order

    def test_assignee_sees_open_order_with_progress(self) -> None:
        first, second = self.sample("O-1"), self.sample("O-2")
        order = self.order("2026-001", first, second)
        order.assignees.add(self.helper_researcher)
        OrderItem.objects.filter(order=order, sample=first).update(
            item_status=OrderItem.DONE
        )
        self.order("2026-002", self.sample("O-3"), status=Order.COMPLETED)
        own = my_orders(self.helper)["own"]
        self.assertEqual(len(own["rows"]), 1)
        self.assertIn("2026-001", own["rows"][0][0])
        self.assertEqual(own["rows"][0][3], "1 of 2 done")

    def test_overdue_order_comes_first_and_is_marked(self) -> None:
        today = timezone.localdate()
        self.order("2026-LATER", due_date=today + timedelta(days=9))
        self.order("2026-LATE", due_date=today - timedelta(days=1))
        rows = my_orders(self.researcher)["own"]["rows"]
        self.assertIn("2026-LATE", rows[0][0])
        self.assertIn("Overdue", rows[0][2])
        self.assertNotIn("Overdue", rows[1][2])

    def test_samples_at_the_external_lab_are_counted(self) -> None:
        away, home = self.sample("X-1"), self.sample("X-2")
        self.order("2026-OUT", away, home, direction=Order.OUTGOING_EXTERNAL)
        Sample.objects.filter(pk=away.pk).update(custody_status=AT_EXTERNAL)
        row = my_orders(self.researcher)["own"]["rows"][0]
        self.assertEqual(row[4], 1)

    def test_pi_sees_orders_holding_samples_of_their_project(self) -> None:
        pi_researcher = Researcher.objects.create(
            family_name="Lead", user=self.pi
        )
        order = self.order("2026-PI", self.sample("P-1"))
        order.assignees.add(self.helper_researcher)
        self.order("2026-ELSE", self.sample("P-2", project=self.other))
        result = my_orders(self.pi)
        self.assertIsNone(result["own"])
        rows = result["pi"]["rows"]
        self.assertEqual(len(rows), 1)
        self.assertIn("2026-PI", rows[0][0])
        self.assertEqual(rows[0][1], str(self.helper_researcher))
        self.assertIsNotNone(pi_researcher)

    def test_totals_count_the_samples_of_the_order(self) -> None:
        first = self.sample("T-1")
        _dating(first)
        self.sample("T-2")
        order = self.order("2026-T", first)
        order.assignees.add(self.helper_researcher)
        tiles = {t["title"]: t["metric"] for t in overview(self.helper)["tiles"]}
        self.assertEqual(tiles["Samples"], "1")
        self.assertEqual(tiles["Measurements"], "1")
        self.assertEqual(tiles["Projects"], "0")

    def test_user_without_researcher_gets_no_block(self) -> None:
        self.order("2026-X", self.sample("N-1"))
        result = my_orders(self.viewer)
        self.assertIsNone(result["own"])
        self.assertIsNone(result["pi"])


class ProjectProgressTest(_Setup):
    """One table row per active project of the user, most open work first."""

    def _labels(self, user: User) -> list[str]:
        progress = project_progress(user)
        assert progress is not None
        return [row["label"] for row in progress["rows"]]

    def test_stages_count_cumulatively(self) -> None:
        _dating(self.sample("A", status="accepted"))
        self.sample("R", status="reviewed")
        _dating(self.sample("D"))
        self.sample("X", status="rejected")
        self.sample("Z", status="archived")
        progress = project_progress(self.viewer)
        assert progress is not None
        (main,) = progress["rows"]
        self.assertEqual(main["label"], "MAIN")
        self.assertEqual(main["total"], 3)
        self.assertEqual(
            [(s["title"], s["text"]) for s in main["stages"]],
            [("Measured", "2 of 3"), ("Reviewed", "2 of 3"), ("Accepted", "1 of 3")],
        )
        self.assertEqual(main["stages"][2]["value"], 33)

    def test_only_active_projects_of_the_user(self) -> None:
        done = Project.objects.create(
            title="Done", label="DONE", status="COMPLETED"
        )
        assign_perm("view_project", self.viewer, done)
        self.assertEqual(self._labels(self.viewer), ["MAIN"])

    def test_superuser_sees_only_projects_they_are_a_member_of(self) -> None:
        admin = User.objects.create_superuser("dash_admin", password="pw")
        self.assertIsNone(project_progress(admin))
        assign_perm("view_project", admin, self.other)
        self.assertEqual(self._labels(admin), ["OTH"])

    def test_most_open_work_first_and_rows_capped(self) -> None:
        for i in range(PROGRESS_ROWS + 2):
            project = Project.objects.create(
                title=f"P{i}", label=f"P{i:02}", status="ACTIVE"
            )
            assign_perm("view_project", self.viewer, project)
        self.sample("OPEN-1")
        self.sample("OPEN-2")
        self.sample("DONE", project=self.other, status="accepted")
        progress = project_progress(self.viewer)
        assert progress is not None
        self.assertEqual(progress["rows"][0]["label"], "MAIN")
        self.assertEqual(len(progress["rows"]), PROGRESS_ROWS)
        self.assertEqual(progress["count"], PROGRESS_ROWS + 3)
        self.assertEqual(progress["hidden"], 3)


class OverviewTest(_Setup):
    """Totals with links and one activity chart."""

    def test_tiles_link_to_their_lists(self) -> None:
        tiles = {t["title"]: t for t in overview(self.viewer)["tiles"]}
        self.assertEqual(
            tiles["Samples"]["url"], reverse("admin:field_data_sample_changelist")
        )
        self.assertEqual(tiles["Projects"]["metric"], "1")

    def test_measurements_count_every_analysis_type(self) -> None:
        _dating(self.sample("D"))
        tiles = {t["title"]: t for t in overview(self.viewer)["tiles"]}
        self.assertEqual(tiles["Measurements"]["metric"], "1")
        self.assertIn("+1 new", tiles["Measurements"]["footer"])

    def test_monthly_counts_cover_twelve_months(self) -> None:
        self.sample("NEW")
        months = monthly_counts([Sample.objects.all()])
        self.assertEqual(len(months), 12)
        self.assertEqual(months[-1][1], 1)
        self.assertEqual(
            months[-1][0], timezone.now().strftime("%b %Y")
        )


class PageTest(_Setup):
    """The page renders for every role and shows the blocks that concern it."""

    def _page(self, user: User) -> str:
        self.client.force_login(user)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_every_role_gets_the_page(self) -> None:
        admin = User.objects.create_superuser("dash_admin", password="pw")
        helper = give_role(
            User.objects.create_user("dash_helper", is_staff=True),
            "Researcher",
        )
        for user in (admin, self.pi, self.viewer, helper):
            with self.subTest(user=user.username):
                page = self._page(user)
                self.assertIn("Needs attention", page)
                self.assertIn("Overview", page)
                self.assertNotIn("?period=", page)
                self.assertNotIn("About CGDB", page)

    def test_empty_queue_says_so(self) -> None:
        self.assertIn("Nothing needs attention.", self._page(self.viewer))

    def test_queue_links_to_the_records(self) -> None:
        self.sample("MINE", created_by=self.researcher)
        page = self._page(self.researcher)
        self.assertIn("Your draft samples", page)
        self.assertIn("status__exact=draft", page)

    def test_callback_keeps_the_context(self) -> None:
        request = RequestFactory().get("/")
        request.user = self.viewer
        context = {"existing": 1}
        self.assertIs(dashboard_callback(request, context), context)
        self.assertEqual(context["existing"], 1)
        self.assertIn("attention", context)

    def test_query_count_does_not_grow_with_projects(self) -> None:
        third = Project.objects.create(title="T", label="THIRD", status="ACTIVE")
        assign_perm("view_project", self.pi, third)
        for project in (self.project, third):
            _dating(self.sample(f"S-{project.label}", project=project))
        request = RequestFactory().get("/")
        request.user = self.pi
        dashboard_callback(request, {})  # fills Django's ContentType cache
        # A fresh user each time, so the permission cache starts empty.
        request.user = User.objects.get(pk=self.pi.pk)
        with self.assertNumQueries(_PI_QUERIES):
            dashboard_callback(request, {})
        for i in range(3):
            extra = Project.objects.create(
                title=f"E{i}", label=f"E{i}", status="ACTIVE"
            )
            assign_perm("view_project", self.pi, extra)
            self.sample(f"S-E{i}", project=extra)
        request.user = User.objects.get(pk=self.pi.pk)
        with self.assertNumQueries(_PI_QUERIES):
            dashboard_callback(request, {})


# Measured once: permissions (2), needs attention (3), my orders (1), project
# progress (2), overview (21: two per analysis type, plus totals, location
# types and data source). The second half of the test above shows the
# number does not depend on how many projects there are.
_PI_QUERIES = 29


class TemplateClassesTest(TestCase):
    """Every CSS class on the start page exists in the served stylesheets.

    Unfold ships a compiled Tailwind bundle; a class it does not contain has
    no effect unless static/css/styles.css defines it.
    """

    def test_dashboard_classes_exist(self) -> None:
        css = (
            Path(unfold.__file__).parent / "static/unfold/css/styles.css"
        ).read_text("utf-8") + (
            Path(settings.BASE_DIR) / "static/css/styles.css"
        ).read_text("utf-8")
        sources = [
            *(Path(settings.BASE_DIR) / "templates/admin/dashboard").glob(
                "*.html"
            ),
            Path(settings.BASE_DIR) / "templates/admin/index.html",
            Path(settings.BASE_DIR) / "prototype/dashboard.py",
        ]
        missing = set()
        for source in sources:
            # Join the implicitly concatenated string literals of
            # dashboard.py so each class attribute is one string.
            text = re.sub(
                r"['\"]\s*\n\s*['\"]", "", source.read_text("utf-8")
            )
            for attr in re.findall(r'class="([^"{}]*)"', text):
                for name in attr.split():
                    selector = "." + re.sub(r"([:/.\[\]!%])", r"\\\1", name)
                    if not re.search(re.escape(selector) + r"(?![\w-])", css):
                        missing.add(f"{source.name}: {name}")
        self.assertEqual(missing, set())


class OverviewScopingTest(TestCase):
    """Totals count only the projects the user may view (F14).

    Literature data has no project and stays visible to everyone; user=None
    keeps the unscoped behaviour.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        visible = Project.objects.create(
            title="Visible", label="VIS01", status="ACTIVE"
        )
        hidden = Project.objects.create(
            title="Hidden", label="HID01", status="ACTIVE"
        )
        cls.staff = User.objects.create_user("scope_staff", is_staff=True)
        assign_perm("view_project", cls.staff, visible)
        for identifier, project in (("VIS", visible), ("HID", hidden)):
            Location.objects.create(
                identifier=identifier, project=project, data_source="internal"
            )

    def _metric(self, user: User | None, title: str) -> int:
        tiles = {t["title"]: t for t in overview(user)["tiles"]}
        return int(tiles[title]["metric"])

    def test_superuser_and_none_see_everything(self) -> None:
        admin = User.objects.create_superuser("scope_admin", password="pw")
        for user in (admin, None):
            self.assertEqual(self._metric(user, "Projects"), 2)
            self.assertEqual(self._metric(user, "Locations"), 2)

    def test_staff_sees_only_their_project(self) -> None:
        self.assertEqual(self._metric(self.staff, "Projects"), 1)
        self.assertEqual(self._metric(self.staff, "Locations"), 1)
        types = overview(self.staff)["location_types"]
        self.assertEqual([t["description"] for t in types], ["1"])

    def test_user_without_projects_sees_zero(self) -> None:
        nobody = User.objects.create_user("scope_nobody", is_staff=True)
        self.assertEqual(self._metric(nobody, "Projects"), 0)
        self.assertEqual(self._metric(nobody, "Locations"), 0)

    def test_literature_locations_stay_visible(self) -> None:
        author = Author.objects.create(last_name="Geo", first_name="Test")
        reference = Reference.objects.create(
            title="Lit Ref", lead_author=author, abstract="x", type="Paper"
        )
        Location.objects.create(
            identifier="LIT", data_source="literature", reference=reference
        )
        self.assertEqual(self._metric(self.staff, "Locations"), 2)
        self.assertEqual(
            dict(overview(self.staff)["data_source"]),
            {"Internal": 1, "Literature": 1},
        )


class MonthlyCountsTest(TestCase):
    """Twelve months, oldest first, summed over every queryset given."""

    def test_months_run_up_to_the_current_one(self) -> None:
        months = monthly_counts([Project.objects.all()])
        self.assertEqual(len(months), 12)
        now = timezone.now()
        self.assertEqual(months[-1][0], now.strftime("%b %Y"))
        oldest = now - relativedelta(months=11)
        self.assertEqual(months[0][0], oldest.strftime("%b %Y"))
        self.assertTrue(all(n == 0 for _, n in months))

    def test_querysets_are_summed(self) -> None:
        project = Project.objects.create(
            title="Sum", label="SUM", status="ACTIVE"
        )
        location = Location.objects.create(
            identifier="SUM_LOC", data_source="internal", project=project
        )
        Sample.objects.create(
            identifier="SUM_S", project=project, location=location
        )
        months = monthly_counts(
            [Location.objects.all(), Sample.objects.all()]
        )
        self.assertEqual(months[-1][1], 2)
