"""The admin start page: what needs doing, my orders, progress, overview.

Unfold calls dashboard_callback() for templates/admin/index.html. The page
answers "what do I have to do?" first (#218, #366) and shows totals
below. Each count links to the changelist that lists the same records, so
every query here uses the visibility rules of that changelist.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from dateutil.relativedelta import relativedelta
from django.apps import apps
from django.contrib.humanize.templatetags.humanize import intcomma
from django.db.models import Count, F, Q, QuerySet
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.timezone import make_aware
from guardian.shortcuts import get_objects_for_user

from analysis.models import LuminescenceDating, RadiocarbonDating
from field_data.analyses import (
    ANALYSIS_TYPES,
    annotate_analyses,
    without_analyses,
)
from field_data.models import Location, Sample
from logistics.choices import AT_EXTERNAL
from logistics.models import Order, OrderItem
from orchestration.models import MaintenanceRun
from prototype.access import (
    accessible_projects,
    accessible_samples,
    is_superuser,
    order_sample_ids,
    scope_to_accessible_samples,
)
from prototype.models import Project, Researcher

if TYPE_CHECKING:
    from django.db.models import Model
    from django.http import HttpRequest
    from django.utils.safestring import SafeString

# Tiles count what was added in this many days; failed maintenance runs
# older than this no longer need attention.
RECENT_DAYS = 30
# Rows per order table.
MAX_ROWS = 10
# Projects in the progress block; the rest are a link away.
PROGRESS_ROWS = 5

_LOCATION_TYPE_LABELS = {
    "sampling_location": "Sampling location",
    "camp": "Camp",
    "road_access": "Road access",
    "infrastructure": "Infrastructure",
    "weather_station": "Weather station",
    "survey_point": "Survey point",
    "observation": "Observation",
    "other": "Other",
}


def dashboard_callback(request: HttpRequest | None, context: dict) -> dict:
    """Add the four blocks of the start page to *context*."""
    user = getattr(request, "user", None)
    context.update(
        {
            "attention": attention_items(user),
            "orders": my_orders(user),
            "progress": project_progress(user),
            **overview(user),
        }
    )
    return context


def _changelist(admin_name: str, **params: object) -> str:
    """URL of a changelist, e.g. "field_data_sample", with filter parameters."""
    url = reverse(f"admin:{admin_name}_changelist")
    return f"{url}?{urlencode(params)}" if params else url


def _has_pi_role(user: object) -> bool:
    """Whether *user* has the role that lets them lead projects.

    The role grants change_project as a model permission; see
    prototype.access.is_principal_investigator_of.
    """
    if is_superuser(user):
        return True
    has_perm = getattr(user, "has_perm", None)
    return bool(has_perm and has_perm("prototype.change_project"))


def _pi_project_ids(user: object) -> QuerySet | None:
    """IDs of the projects *user* leads as principal investigator.

    Only for users with _has_pi_role(). None means every project
    (superusers). Membership grants change_project on the project.
    """
    if is_superuser(user):
        return None
    return get_objects_for_user(
        user,
        "prototype.change_project",
        klass=Project,
        use_groups=True,
        with_superuser=False,
        accept_global_perms=False,
    ).values_list("id", flat=True)


def _in_projects(project_ids: QuerySet | None, prefix: str = "") -> Q:
    """Rows whose sample belongs to one of *project_ids* (all if None)."""
    if project_ids is None:
        return Q()
    return Q(**{f"{prefix}project_id__in": project_ids}) | Q(
        **{f"{prefix}location__project_id__in": project_ids}
    )


# ---------------------------------------------------------------------------
# Needs attention (#218)
# ---------------------------------------------------------------------------


def attention_items(user: object) -> list[dict[str, Any]]:
    """Counts of records that wait for *user*, each with its changelist link.

    Only counts above zero are returned. Samples are those of the sample
    changelist (prototype.access.accessible_samples).
    """
    if getattr(user, "pk", None) is None:
        return []
    items: list[dict[str, Any]] = []

    def add(label: str, count: int, url: str) -> None:
        if count:
            items.append(
                {"label": label, "count": count, "url": url, "action": "list"}
            )

    aggregates = {
        "drafts": Count("pk", filter=Q(status="draft", created_by=user)),
        "unanalysed": Count("pk", filter=without_analyses()),
    }
    # Only for PIs: an empty project list in a Count filter would make the
    # whole aggregate come back empty.
    if _has_pi_role(user):
        aggregates["reviewed"] = Count(
            "pk",
            filter=Q(status="reviewed") & _in_projects(_pi_project_ids(user)),
        )
    counts = annotate_analyses(accessible_samples(user)).aggregate(
        **aggregates
    )
    sample_list = "field_data_sample"
    add(
        "Your draft samples",
        counts["drafts"],
        _changelist(
            sample_list,
            status__exact="draft",
            created_by__id__exact=getattr(user, "pk", ""),
        ),
    )
    add(
        "Reviewed samples waiting for acceptance",
        counts.get("reviewed", 0),
        _changelist(sample_list, status__exact="reviewed"),
    )
    add(
        "Samples without analysis",
        counts["unanalysed"],
        _changelist(sample_list, analysis="none"),
    )
    for model, label in (
        (LuminescenceDating, "Luminescence ages pending review"),
        (RadiocarbonDating, "Radiocarbon ages pending review"),
    ):
        pending = scope_to_accessible_samples(
            user, model.objects.filter(data_quality="pending")
        )
        add(
            label,
            pending.count(),
            _changelist(
                f"analysis_{model._meta.model_name}",
                data_quality__exact="pending",
            ),
        )
    if is_superuser(user):
        items.extend(_maintenance_items())
    return items


def _maintenance_items() -> list[dict[str, Any]]:
    """Findings of the last integrity check and recently failed runs."""
    items = []
    last_check = (
        MaintenanceRun.objects.filter(job_type="integrity", status="success")
        .annotate(n=Count("issues"))
        .order_by(F("finished_at").desc(nulls_last=True), "-created_at")
        .first()
    )
    if last_check is not None and last_check.n:  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
        items.append(
            {
                "label": "Findings of the last integrity check",
                "count": last_check.n,  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
                "url": reverse(
                    "admin:orchestration_maintenancerun_change",
                    args=[last_check.pk],
                ),
                # The findings are on the run's page, not in a list.
                "action": "run",
            }
        )
    since = timezone.localdate() - timedelta(days=RECENT_DAYS)
    failed = MaintenanceRun.objects.filter(
        status="failed", created_at__date__gte=since
    ).count()
    if failed:
        items.append(
            {
                "label": f"Failed maintenance runs in the last {RECENT_DAYS} days",
                "count": failed,
                "url": _changelist(
                    "orchestration_maintenancerun",
                    status__exact="failed",
                    created_at__date__gte=since.isoformat(),
                ),
                "action": "list",
            }
        )
    return items


# ---------------------------------------------------------------------------
# My orders (#366)
# ---------------------------------------------------------------------------


def _open_orders() -> QuerySet[Order]:
    """Open orders with their item counts, the earliest due date first."""
    return (
        Order.objects.filter(status=Order.OPEN)
        .annotate(
            total=Count("items", distinct=True),
            finished=Count(
                "items",
                filter=~Q(items__item_status=OrderItem.OPEN),
                distinct=True,
            ),
            external=Count(
                "items",
                filter=Q(items__sample__custody_status=AT_EXTERNAL),
                distinct=True,
            ),
        )
        .order_by(F("due_date").asc(nulls_last=True), "reference")
    )


def _order_link(order: Order) -> SafeString:
    url = reverse("admin:logistics_order_change", args=[order.pk])
    return format_html(
        '<a href="{}" class="text-primary-600 dark:text-primary-500 underline">'
        "{}</a>",
        url,
        order.reference,
    )


def _due(order: Order, today: date) -> SafeString | str:
    if order.due_date is None:
        return "–"
    if order.due_date < today:
        return format_html(
            '{} <span class="bg-red-100 text-red-700 dark:bg-red-500/20'
            " dark:text-red-400 font-semibold px-1.5 py-0.5 rounded-default"
            ' text-xs">Overdue</span>',
            order.due_date.isoformat(),
        )
    return order.due_date.isoformat()


def _progress(order: Order) -> str:
    return f"{order.finished} of {order.total} done"  # pyright: ignore[reportAttributeAccessIssue]  # annotated counts


def _own_orders_table(mine: QuerySet, today: date) -> dict[str, Any] | None:
    """Table of the open orders in *mine*; None if there are none."""
    orders = list(_open_orders().filter(pk__in=mine)[:MAX_ROWS])
    if not orders:
        return None
    return {
        "headers": [
            "Order",
            "Direction",
            "Due",
            "Progress",
            "At external lab",
        ],
        "rows": [
            [
                _order_link(order),
                order.get_direction_display(),  # pyright: ignore[reportAttributeAccessIssue]  # Django choices accessor
                _due(order, today),
                _progress(order),
                order.external  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
                if order.direction == Order.OUTGOING_EXTERNAL
                else "–",
            ]
            for order in orders
        ],
    }


def _pi_orders_table(
    user: object, mine: QuerySet, today: date
) -> dict[str, Any] | None:
    """Table of other open orders with samples of the projects *user* leads.

    None for users without the PI role, and for superusers, who would get
    every open order here and have the order list for that.
    """
    if not _has_pi_role(user) or is_superuser(user):
        return None
    with_my_samples = OrderItem.objects.filter(
        _in_projects(_pi_project_ids(user), "sample__")
    ).values("order_id")
    orders = list(
        _open_orders()
        .filter(pk__in=with_my_samples)
        .exclude(pk__in=mine)
        .prefetch_related("assignees")[:MAX_ROWS]
    )
    if not orders:
        return None
    return {
        "headers": ["Order", "Assignees", "Due", "Progress"],
        "rows": [
            [
                _order_link(order),
                "; ".join(str(r) for r in order.assignees.all()) or "–",
                _due(order, today),
                _progress(order),
            ]
            for order in orders
        ],
    }


def my_orders(user: object) -> dict[str, Any]:
    """Open orders *user* runs or works on, and those holding their samples.

    "own" lists the orders whose responsible person or assignee is the
    user's researcher, "pi" the other open orders with samples of projects
    the user leads. Both are None without a researcher.
    """
    user_pk = getattr(user, "pk", None)
    researcher = (
        Researcher.objects.filter(user_id=user_pk).first()
        if user_pk is not None
        else None
    )
    if researcher is None:
        return {"own": None, "pi": None, "all_url": ""}
    today = timezone.localdate()
    mine = Order.objects.filter(
        Q(responsible=researcher) | Q(assignees=researcher)
    ).values("pk")
    own = _own_orders_table(mine, today)
    pi = _pi_orders_table(user, mine, today)
    return {
        "own": own,
        "pi": pi,
        "all_url": _changelist("logistics_order", status__exact="open")
        if own or pi
        else "",
    }


# ---------------------------------------------------------------------------
# Project progress (#218)
# ---------------------------------------------------------------------------

_STAGES = (
    ("measured", "Measured"),
    ("reviewed", "Reviewed"),
    ("accepted", "Accepted"),
)


def _stage(title: str, count: int, total: int) -> dict[str, Any]:
    """One stage of a project: "Measured", "12 of 40" and the bar width."""
    return {
        "title": title,
        "text": f"{count} of {total}",
        "value": round(count / total * 100) if total else 0,
    }


def project_progress(user: object) -> dict[str, Any] | None:
    """How far the samples of the user's active projects got.

    Only projects the user is a member of, superusers included: a
    superuser sees every project, and a row for each would bury the ones
    they work on. Projects with the most samples not yet accepted come
    first, at most PROGRESS_ROWS of them; "hidden" counts the rest. Rejected
    and archived samples are left out. "Reviewed" includes the accepted
    ones, so each stage reads as "got at least this far". None if the
    user is a member of no active project.
    """
    if getattr(user, "pk", None) is None:
        return None
    projects = {
        project.pk: project
        for project in accessible_projects(user).filter(status="ACTIVE")
    }
    if not projects:
        return None
    counts = {
        row["project_id"]: row
        for row in annotate_analyses(
            Sample.objects.filter(project_id__in=projects).exclude(
                status__in=["rejected", "archived"]
            )
        )
        .values("project_id")
        .annotate(
            total=Count("pk"),
            measured=Count("pk", filter=~without_analyses()),
            reviewed=Count(
                "pk", filter=Q(status__in=["reviewed", "accepted"])
            ),
            accepted=Count("pk", filter=Q(status="accepted")),
        )
        .order_by()
    }
    empty = {"total": 0, "measured": 0, "reviewed": 0, "accepted": 0}

    def not_accepted(project: Project) -> int:
        row = counts.get(project.pk, empty)
        return row["total"] - row["accepted"]

    ordered = sorted(
        projects.values(), key=lambda p: (-not_accepted(p), p.label)
    )
    rows = []
    for project in ordered[:PROGRESS_ROWS]:
        row = counts.get(project.pk, empty)
        rows.append(
            {
                "label": project.label,
                "title": project.title,
                "url": _changelist(
                    "field_data_sample", project__id__exact=project.pk
                ),
                "total": row["total"],
                "stages": [
                    _stage(title, row[key], row["total"])
                    for key, title in _STAGES
                ],
            }
        )
    return {
        "rows": rows,
        "count": len(ordered),
        "hidden": max(len(ordered) - PROGRESS_ROWS, 0),
        "all_url": _changelist("prototype_project", status__exact="ACTIVE"),
    }


# ---------------------------------------------------------------------------
# Overview: totals, one activity chart, location types, data source
# ---------------------------------------------------------------------------


def _measurement_models() -> list[type[Model]]:
    """Every analysis model that refers to a sample."""
    return [apps.get_model(analysis.model) for analysis in ANALYSIS_TYPES]


def _scope(
    queryset: QuerySet, project_lookup: str, project_ids: QuerySet | None
) -> QuerySet:
    """Restrict *queryset* to *project_ids*, unless it is None (unscoped)."""
    if project_ids is None:
        return queryset
    return queryset.filter(**{f"{project_lookup}__in": project_ids})


def _scoped_location_qs(project_ids: QuerySet | None) -> QuerySet:
    """Locations of the projects; literature locations are visible to all."""
    qs = Location.objects.all()
    if project_ids is not None:
        qs = qs.filter(
            Q(project_id__in=project_ids) | Q(data_source="literature")
        )
    return qs


def _scoped_sample_qs(user: object, project_ids: QuerySet | None) -> QuerySet:
    """Samples of the projects and of the user's open orders.

    Samples of literature locations stay visible to everyone.
    """
    qs = Sample.objects.all()
    if project_ids is not None:
        qs = qs.filter(
            Q(project_id__in=project_ids)
            | Q(location__data_source="literature")
            | Q(pk__in=order_sample_ids(user))
        )
    return qs


def _footer(count: int) -> SafeString:
    """The "+24 new in the last 30 days" line under a tile.

    An absolute count, not a percentage of the total: "+100.0" without a
    unit read as a count (#212).
    """
    if count == 0:
        return format_html(
            '<span class="text-font-subtle-light dark:text-font-subtle-dark">'
            "None new in the last {} days</span>",
            RECENT_DAYS,
        )
    return format_html(
        '<span class="text-font-subtle-light dark:text-font-subtle-dark">'
        '<strong class="text-font-important-light dark:text-font-important-dark'
        ' font-semibold">+{} new</strong> in the last {} days</span>',
        intcomma(count),
        RECENT_DAYS,
    )


def _total_and_recent(queryset: QuerySet, since: datetime) -> tuple[int, int]:
    """Return (total count, count created since *since*) in one query."""
    result = queryset.aggregate(
        total=Count("id"), recent=Count("id", filter=Q(created_at__gte=since))
    )
    return result["total"], result["recent"]


def monthly_counts(querysets: list[QuerySet]) -> list[tuple[str, int]]:
    """(label, count) for each of the last 12 months, summed over *querysets*.

    One TruncMonth-grouped query per queryset, not one per month. Labels
    read "Mar 2026".
    """
    today = timezone.now()
    months = [
        (
            (today - relativedelta(months=i)).year,
            (today - relativedelta(months=i)).month,
        )
        for i in range(11, -1, -1)
    ]
    counts = dict.fromkeys(months, 0)
    start = make_aware(datetime(months[0][0], months[0][1], 1))  # noqa: DTZ001  # made aware right away
    for queryset in querysets:
        rows = (
            queryset.filter(created_at__gte=start)
            .annotate(month=TruncMonth("created_at"))
            .values("month")
            .annotate(n=Count("id"))
            .order_by()
        )
        for row in rows:
            key = (row["month"].year, row["month"].month)
            if key in counts:
                counts[key] += row["n"]
    return [
        (datetime(year, month, 1).strftime("%b %Y"), counts[(year, month)])  # noqa: DTZ001  # only formats the month
        for year, month in months
    ]


def _tiles(
    project_ids: QuerySet | None,
    location_qs: QuerySet,
    sample_qs: QuerySet,
    measurement_qs: list[QuerySet],
) -> list[dict[str, Any]]:
    """The four totals with the records of the last RECENT_DAYS and a link."""
    since = timezone.now() - timedelta(days=RECENT_DAYS)
    measured = [_total_and_recent(qs, since) for qs in measurement_qs]
    totals = [
        (
            "Projects",
            _total_and_recent(
                _scope(Project.objects.all(), "id", project_ids), since
            ),
            _changelist("prototype_project"),
        ),
        (
            "Locations",
            _total_and_recent(location_qs, since),
            _changelist("field_data_location"),
        ),
        (
            "Samples",
            _total_and_recent(sample_qs, since),
            _changelist("field_data_sample"),
        ),
        (
            "Measurements",
            (sum(t for t, _ in measured), sum(r for _, r in measured)),
            "",
        ),
    ]
    return [
        {
            "title": title,
            "metric": intcomma(total),
            "footer": _footer(recent),
            "url": url,
        }
        for title, (total, recent), url in totals
    ]


def _activity_chart(
    sample_qs: QuerySet, measurement_qs: list[QuerySet]
) -> str:
    """Chart.js data: new samples and measurements in each of 12 months."""
    samples = monthly_counts([sample_qs])
    measurements = monthly_counts(measurement_qs)
    return json.dumps(
        {
            "labels": [label for label, _ in samples],
            "datasets": [
                {
                    "label": "Samples",
                    "data": [n for _, n in samples],
                    "borderColor": "var(--color-primary-500)",
                },
                {
                    "label": "Measurements",
                    "data": [n for _, n in measurements],
                    "borderColor": "var(--color-primary-300)",
                    # Dashed, so the lines differ in more than colour.
                    "borderDash": [6, 4],
                },
            ],
        }
    )


def _location_types(location_qs: QuerySet) -> list[dict[str, Any]]:
    """Locations per type, as bars relative to the most frequent type."""
    by_type = list(
        location_qs.values("location_type")
        .annotate(n=Count("id"))
        .order_by("-n")
    )
    largest = max((row["n"] for row in by_type), default=1)
    return [
        {
            "title": _LOCATION_TYPE_LABELS.get(
                row["location_type"],
                row["location_type"].replace("_", " ").capitalize(),
            ),
            "description": intcomma(row["n"]),
            "value": round(row["n"] / largest * 100),
        }
        for row in by_type
    ]


def overview(user: object) -> dict[str, Any]:
    """Totals with links, the activity chart, location types and data source.

    Scoped to the projects *user* may view; superusers and user=None see
    everything. Literature data has no project and is visible to all.
    """
    project_ids = (
        accessible_projects(user).values_list("id", flat=True)
        if user is not None and not is_superuser(user)
        else None
    )
    location_qs = _scoped_location_qs(project_ids)
    sample_qs = _scoped_sample_qs(user, project_ids)
    # The measurement lists show the samples of projects and of open orders.
    measurement_qs = [
        model._default_manager.all()
        if project_ids is None
        else scope_to_accessible_samples(user, model._default_manager.all())
        for model in _measurement_models()
    ]
    internal = _scope(
        Location.objects.filter(data_source="internal"), "project", project_ids
    )
    return {
        "tiles": _tiles(project_ids, location_qs, sample_qs, measurement_qs),
        "activity_chart": _activity_chart(sample_qs, measurement_qs),
        "location_types": _location_types(location_qs),
        # Literature locations are visible to everyone, so their count is
        # not scoped; internal ones are.
        "data_source": [
            ("Internal", internal.count()),
            (
                "Literature",
                Location.objects.filter(data_source="literature").count(),
            ),
        ],
    }
