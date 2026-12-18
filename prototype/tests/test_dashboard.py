"""The start page: totals, one to-do queue (#218, #366), projects (#404).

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
    MIN_CHART_MONTHS,
    PROGRESS_ROWS,
    SEGMENT_COLOURS,
    SHARE_SEGMENTS,
    attention_items,
    dashboard_callback,
    monthly_counts,
    my_orders,
    overview,
    project_progress,
    todo_queue,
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
        # Faults, not routine work: the only warm counts of the queue.
        self.assertTrue(all(i["warn"] for i in attention_items(admin)))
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
        self.assertEqual([row["label"] for row in own], ["2026-001"])
        self.assertEqual(own[0]["progress"], "1/2 done")

    def test_overdue_order_comes_first_and_is_marked(self) -> None:
        today = timezone.localdate()
        self.order("2026-LATER", due_date=today + timedelta(days=9))
        self.order("2026-LATE", due_date=today - timedelta(days=1))
        rows = my_orders(self.researcher)["own"]
        self.assertEqual(rows[0]["label"], "2026-LATE")
        self.assertTrue(rows[0]["overdue"])
        self.assertFalse(rows[1]["overdue"])

    def test_samples_at_the_external_lab_are_counted(self) -> None:
        away, home = self.sample("X-1"), self.sample("X-2")
        self.order("2026-OUT", away, home, direction=Order.OUTGOING_EXTERNAL)
        Sample.objects.filter(pk=away.pk).update(custody_status=AT_EXTERNAL)
        row = my_orders(self.researcher)["own"][0]
        self.assertEqual(row["progress"], "0/2 done · 1 at external lab")
        self.assertEqual(row["meta"], "Outgoing to an external lab")

    def test_pi_sees_orders_holding_samples_of_their_project(self) -> None:
        pi_researcher = Researcher.objects.create(
            family_name="Lead", user=self.pi
        )
        order = self.order("2026-PI", self.sample("P-1"))
        order.assignees.add(self.helper_researcher)
        self.order("2026-ELSE", self.sample("P-2", project=self.other))
        result = my_orders(self.pi)
        self.assertEqual(result["own"], [])
        rows = result["pi"]
        self.assertEqual([row["label"] for row in rows], ["2026-PI"])
        self.assertEqual(rows[0]["meta"], str(self.helper_researcher))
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
        self.assertEqual(result["own"], [])
        self.assertEqual(result["pi"], [])
        self.assertEqual(result["all_url"], "")

    def test_queue_puts_faults_first_and_later_orders_last(self) -> None:
        """Every rule of the queue fires once; the order is fixed (#404)."""
        admin = User.objects.create_superuser("dash_admin", password="pw")
        Researcher.objects.filter(pk=self.boss.pk).update(user=admin)
        today = timezone.localdate()
        self.order("2026-LATER", due_date=today + timedelta(days=9))
        self.order("2026-NODATE")
        self.order("2026-LATE", due_date=today - timedelta(days=1))
        MaintenanceRun.objects.create(job_type="backup", status="failed")
        self.sample("REVIEWED", status="reviewed")
        self.sample("DRAFT", created_by=admin)
        _dating(self.sample("PENDING"))
        queue = todo_queue(attention_items(admin), my_orders(admin))
        self.assertEqual(
            [(row["kind"], row["label"]) for row in queue],
            [
                ("order", "2026-LATE"),
                ("count", "Failed maintenance runs in the last 30 days"),
                ("count", "Reviewed samples waiting for acceptance"),
                ("count", "Radiocarbon ages pending review"),
                ("count", "Your draft samples"),
                ("count", "Samples without analysis"),
                ("order", "2026-LATER"),
                ("order", "2026-NODATE"),
            ],
        )
        counts = [row["count"] for row in queue if row["kind"] == "count"]
        self.assertEqual(counts, [1, 1, 1, 1, 2])


class ProjectProgressTest(_Setup):
    """One table row per active project of the user, most open work first."""

    def _labels(self, user: User) -> list[str]:
        progress = project_progress(user)
        assert progress is not None
        return [row["label"] for row in progress["rows"]]

    def test_each_sample_counts_once_at_its_furthest_stage(self) -> None:
        """Stages do not nest: "L" is accepted without an analysis (#404)."""
        _dating(self.sample("A", status="accepted"))
        self.sample("L", status="accepted")
        _dating(self.sample("R", status="reviewed"))
        _dating(self.sample("D"))
        self.sample("O")
        self.sample("X", status="rejected")
        self.sample("Z", status="archived")
        progress = project_progress(self.viewer)
        assert progress is not None
        (main,) = progress["rows"]
        self.assertEqual(main["label"], "MAIN")
        self.assertEqual(main["total"], 5)
        self.assertEqual(main["bar"]["total"], 5)
        self.assertEqual(
            [(s["label"], s["count"]) for s in main["bar"]["segments"]],
            [("Accepted", 2), ("Reviewed", 1), ("Measured", 1), ("Open", 1)],
        )

    def test_project_without_samples_has_empty_bar(self) -> None:
        progress = project_progress(self.viewer)
        assert progress is not None
        (main,) = progress["rows"]
        self.assertEqual(main["bar"]["total"], 0)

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
    """Totals with links, recent counts, history and location shares."""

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
        self.assertEqual(tiles["Measurements"]["recent"], "+1")

    def _days_ago(self, identifier: str, days: int) -> None:
        sample = self.sample(identifier)
        Sample.objects.filter(pk=sample.pk).update(
            created_at=timezone.now() - timedelta(days=days)
        )

    def test_new_records_against_the_span_before(self) -> None:
        """+1 in the last 30 days against 2 in the 30 days before (#404)."""
        for identifier, days in (("NOW", 0), ("B1", 35), ("B2", 59), ("OLD", 61)):
            self._days_ago(identifier, days)
        tiles = {t["title"]: t for t in overview(self.viewer)["tiles"]}
        self.assertEqual(tiles["Samples"]["metric"], "4")
        self.assertEqual(tiles["Samples"]["recent"], "+1")
        self.assertEqual(tiles["Samples"]["previous"], "2")

    def test_nothing_new_reads_zero(self) -> None:
        self._days_ago("OLD", 90)
        tiles = {t["title"]: t for t in overview(self.viewer)["tiles"]}
        self.assertEqual(tiles["Samples"]["recent"], "0")
        self.assertEqual(tiles["Samples"]["previous"], "0")

    def test_sparkline_ends_dashed_in_the_current_month(self) -> None:
        """Eleven finished months as a line, the current one apart (#404)."""
        sample = self.sample("M-5")
        Sample.objects.filter(pk=sample.pk).update(
            created_at=timezone.now() - relativedelta(months=5)
        )
        self.sample("M-0")
        self.sample("M-0B")
        spark = {t["title"]: t for t in overview(self.viewer)["tiles"]}[
            "Samples"
        ]["spark"]
        points = spark["points"].split()
        self.assertEqual(len(points), 11)
        # One sample five months ago: half the height of the two now.
        self.assertEqual(points[6], "60,12.0")
        self.assertEqual(spark["last"], "M100,22.0 L110,2.0")

    def test_sparkline_without_records_is_flat(self) -> None:
        spark = {t["title"]: t for t in overview(self.viewer)["tiles"]}[
            "Locations"
        ]["spark"]
        self.assertEqual(
            set(spark["points"].split()), {f"{i * 10},22.0" for i in range(11)}
        )

    def _months_ago(
        self, identifier: str, months: int, status: str = "draft"
    ) -> Sample:
        sample = self.sample(identifier, status=status)
        Sample.objects.filter(pk=sample.pk).update(
            created_at=timezone.now() - relativedelta(months=months)
        )
        return sample

    def test_samples_per_month_by_stage(self) -> None:
        """From the first month with data; each sample once (#404)."""
        self._months_ago("A", 5, "accepted")
        self._months_ago("R", 2, "reviewed")
        _dating(self._months_ago("M", 0))
        self._months_ago("O", 0)
        self._months_ago("X", 0, "rejected")
        chart = overview(self.viewer)["samples_per_month"]
        assert chart is not None
        months = chart["months"]
        first = timezone.now() - relativedelta(months=5)
        self.assertEqual(months[0]["label"], first.strftime("%b"))
        self.assertEqual([m["total"] for m in months], [1, 0, 0, 1, 0, 2])
        self.assertEqual([m["current"] for m in months], [False] * 5 + [True])
        # The fullest month is the tallest bar; heights are in rem.
        self.assertEqual(months[-1]["height"], "9.00")
        self.assertEqual(months[0]["height"], "4.50")
        self.assertEqual(
            months[-1]["title"],
            f"{timezone.now():%b %Y} (so far): 2 (Measured 1, Open 1)",
        )
        self.assertEqual(
            [(s["label"], s["count"]) for s in chart["legend"]["segments"]],
            [("Accepted", 1), ("Reviewed", 1), ("Measured", 1), ("Open", 1)],
        )

    def test_no_chart_with_fewer_than_three_months_of_data(self) -> None:
        """A new installation gets no lone bar in an empty box (#404)."""
        self.assertIsNone(overview(self.viewer)["samples_per_month"])
        for months in range(MIN_CHART_MONTHS - 1):
            self._months_ago(f"M-{months}", months * 4)
        self.assertIsNone(overview(self.viewer)["samples_per_month"])

    def test_measurement_types_most_first_with_their_list(self) -> None:
        for identifier in ("D1", "D2"):
            _dating(self.sample(identifier))
        _dating(self.sample("F-OTHER", project=self.other))
        (row,) = overview(self.viewer)["measurement_types"]
        self.assertEqual(
            (row["label"], row["name"], row["count"], row["share"]),
            ("14C", "Radiocarbon", "2", "100.0"),
        )
        self.client.force_login(self.viewer)
        response = self.client.get(row["url"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["cl"].result_count, 2)

    def test_no_measurements_no_types(self) -> None:
        self.assertEqual(overview(self.viewer)["measurement_types"], [])

    def _locations(self, *kinds: str) -> None:
        for i, kind in enumerate(kinds):
            Location.objects.create(
                identifier=f"L{i}",
                data_source="internal",
                project=self.project,
                location_type=kind,
            )

    def test_location_types_most_frequent_first(self) -> None:
        self._locations("camp", "observation", "observation", "observation")
        types = overview(self.viewer)["location_types"]
        self.assertEqual(types["total"], 4)
        self.assertEqual(
            [(t["label"], t["count"]) for t in types["segments"]],
            [("Observation", 3), ("Camp", 1)],
        )

    def test_rare_location_types_are_summed_as_other(self) -> None:
        """The type "other" joins the sum, so "Other" appears once."""
        self._locations(
            "camp", "camp", "observation", "observation", "observation",
            "survey_point", "weather_station", "other",
        )
        segments = overview(self.viewer)["location_types"]["segments"]
        self.assertEqual(len(segments), SHARE_SEGMENTS)
        self.assertEqual(
            [(t["label"], t["count"]) for t in segments],
            [("Observation", 3), ("Camp", 2), ("Survey point", 1), ("Other", 2)],
        )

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
                self.assertIn("To do", page)
                self.assertIn('aria-label="Totals"', page)
                self.assertNotIn("?period=", page)
                self.assertNotIn("About CGDB", page)

    def test_only_faults_are_warm(self) -> None:
        """Routine work stays neutral; a failed run is warm (#404)."""
        self.sample("MINE", created_by=self.researcher)
        page = self._page(self.researcher)
        self.assertIn("Your draft samples", page)
        self.assertNotIn("text-orange-700", page)
        MaintenanceRun.objects.create(job_type="backup", status="failed")
        admin = User.objects.create_superuser("dash_admin", password="pw")
        self.assertRegex(
            self._page(admin), r'class="[^"]*text-orange-700[^"]*">1</span>'
        )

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
        self.assertIn("todo", context)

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


# Measured once: permissions (2), to-do counts (3), orders (1), project
# progress (2), overview (22: per analysis type its totals and months, the
# totals and months of projects, locations and samples, samples per month
# and location types). The second half of the test above shows the number
# does not depend on how many projects there are.
_PI_QUERIES = 30


class TemplateClassesTest(TestCase):
    """Every CSS class on the start page and the sample's analysis summary
    (#219) exists in the served stylesheets.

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
            Path(settings.BASE_DIR)
            / "templates/admin/field_data/sample/analysis_summary.html",
            Path(settings.BASE_DIR) / "prototype/dashboard.py",
        ]
        def defined(name: str) -> bool:
            selector = "." + re.sub(r"([:/.\[\]!%])", r"\\\1", name)
            return bool(re.search(re.escape(selector) + r"(?![\w-])", css))

        # The share bar colours reach the template as variables.
        missing = {
            f"SEGMENT_COLOURS: {name}"
            for colours in SEGMENT_COLOURS
            for name in colours.split()
            if not defined(name)
        }
        for source in sources:
            # Join the implicitly concatenated string literals of
            # dashboard.py so each class attribute is one string.
            text = re.sub(
                r"['\"]\s*\n\s*['\"]", "", source.read_text("utf-8")
            )
            for attr in re.findall(r'class="([^"{}]*)"', text):
                missing |= {
                    f"{source.name}: {name}"
                    for name in attr.split()
                    if not defined(name)
                }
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
        self.assertEqual([t["count"] for t in types["segments"]], [1])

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
