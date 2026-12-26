"""The admin start page: totals, the to-do queue, projects, locations.

Unfold calls dashboard_callback() for templates/admin/index.html. The page
answers "what waits for me, and where do my projects stand?" (#218, #366,
#404): a strip of totals, one queue of what to do (counts and open
orders), and the progress of the user's projects beside it. Each count
links to the changelist that lists the same records, so every query here
uses the visibility rules of that changelist.
"""

from __future__ import annotations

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
from django.utils.timezone import make_aware
from guardian.shortcuts import get_objects_for_user

from analysis.models import LuminescenceDating, RadiocarbonDating
from field_data.analyses import (
    ANALYSIS_TYPES,
    AnalysisType,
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

# Tiles count what was added in this many days against the same span
# before; failed maintenance runs older than this no longer need attention.
RECENT_DAYS = 30
# Orders per group (own, of the PI's projects) in the queue.
MAX_ROWS = 10
# Projects in the progress block; the rest are a link away.
PROGRESS_ROWS = 5
# Location types in the share bar; the rest are summed as "Other".
SHARE_SEGMENTS = 4
# The samples-per-month chart needs this many months with data; on a new or
# quiet installation it would otherwise be one bar in a wide empty box.
MIN_CHART_MONTHS = 3
# Height of the tallest bar of that chart in rem; the template's plot area
# is one rem taller for the count above the bar.
BAR_REM = 9

# Colours of the segments of a share bar, strongest first: the tokens
# stage-1 to stage-3 and stage-rest of design/tokens.json (#477), as the
# palette steps that have their values. One hue, so the bars stay quiet; the
# order of the segments says which is which. Kept here, not in the
# templates, so TemplateClassesTest and SegmentColoursTest can check them.
SEGMENT_COLOURS = (
    "bg-primary-800 dark:bg-primary-100",
    "bg-primary-600 dark:bg-primary-300",
    "bg-primary-400 dark:bg-primary-500",
    "bg-base-300 dark:bg-base-700",
)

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
    """Add the blocks of the start page to *context*."""
    user = getattr(request, "user", None)
    orders = my_orders(user)
    context.update(
        {
            "todo": todo_queue(attention_items(user), orders),
            "orders_url": orders["all_url"],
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
# To do: counts that need attention (#218) and open orders (#366)
# ---------------------------------------------------------------------------


def attention_items(user: object) -> list[dict[str, Any]]:
    """Counts of records that wait for *user*, each with its changelist link.

    Only counts above zero are returned, in the order of the queue: failed
    maintenance first, then the decisions others wait for (acceptance,
    ages to review), then the user's own drafts and samples without
    analysis. "warn" marks a fault rather than routine work. Samples are
    those of the sample changelist (prototype.access.accessible_samples).
    """
    if getattr(user, "pk", None) is None:
        return []
    items: list[dict[str, Any]] = (
        _maintenance_items() if is_superuser(user) else []
    )

    def add(label: str, count: int, url: str) -> None:
        if count:
            items.append(
                {
                    "kind": "count",
                    "label": label,
                    "count": count,
                    "url": url,
                    "warn": False,
                }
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
        "Reviewed samples waiting for acceptance",
        counts.get("reviewed", 0),
        _changelist(sample_list, status__exact="reviewed"),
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
        "Samples without analysis",
        counts["unanalysed"],
        _changelist(sample_list, analysis="none"),
    )
    return items


def _maintenance_items() -> list[dict[str, Any]]:
    """Recently failed runs and findings of the last integrity check."""
    items = []
    since = timezone.localdate() - timedelta(days=RECENT_DAYS)
    failed = MaintenanceRun.objects.filter(
        status="failed", created_at__date__gte=since
    ).count()
    if failed:
        items.append(
            {
                "kind": "count",
                "label": f"Failed maintenance runs in the last {RECENT_DAYS} days",
                "count": failed,
                "url": _changelist(
                    "orchestration_maintenancerun",
                    status__exact="failed",
                    created_at__date__gte=since.isoformat(),
                ),
                "warn": True,
            }
        )
    last_check = (
        MaintenanceRun.objects.filter(job_type="integrity", status="success")
        .annotate(n=Count("issues"))
        .order_by(F("finished_at").desc(nulls_last=True), "-created_at")
        .first()
    )
    if last_check is not None and last_check.n:  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
        items.append(
            {
                "kind": "count",
                "label": "Findings of the last integrity check",
                "count": last_check.n,  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
                "url": reverse(
                    "admin:orchestration_maintenancerun_change",
                    args=[last_check.pk],
                ),
                # The findings are on the run's page, not in a list.
                "warn": True,
            }
        )
    return items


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


def _progress(order: Order) -> str:
    """Done items of all, for outgoing orders also the samples at the lab."""
    text = f"{order.finished}/{order.total} done"  # pyright: ignore[reportAttributeAccessIssue]  # annotated counts
    if order.direction == Order.OUTGOING_EXTERNAL and order.external:  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
        text += f" · {order.external} at external lab"  # pyright: ignore[reportAttributeAccessIssue]  # annotated count
    return text


def _order_row(order: Order, meta: str, today: date) -> dict[str, Any]:
    """One order of the queue; *meta* is the grey text beside its reference."""
    return {
        "kind": "order",
        "label": order.reference,
        "url": reverse("admin:logistics_order_change", args=[order.pk]),
        "meta": meta,
        "due": order.due_date.isoformat() if order.due_date else "",
        "overdue": order.due_date is not None and order.due_date < today,
        "progress": _progress(order),
    }


def _own_orders(mine: QuerySet, today: date) -> list[dict[str, Any]]:
    """The open orders in *mine*, with their direction beside them."""
    return [
        _order_row(order, order.get_direction_display(), today)  # pyright: ignore[reportAttributeAccessIssue]  # Django choices accessor
        for order in _open_orders().filter(pk__in=mine)[:MAX_ROWS]
    ]


def _pi_orders(
    user: object, mine: QuerySet, today: date
) -> list[dict[str, Any]]:
    """Other open orders with samples of the projects *user* leads.

    Empty for users without the PI role, and for superusers, who would get
    every open order here and have the order list for that. The assignees
    stand beside each order.
    """
    if not _has_pi_role(user) or is_superuser(user):
        return []
    with_my_samples = OrderItem.objects.filter(
        _in_projects(_pi_project_ids(user), "sample__")
    ).values("order_id")
    orders = (
        _open_orders()
        .filter(pk__in=with_my_samples)
        .exclude(pk__in=mine)
        .prefetch_related("assignees")[:MAX_ROWS]
    )
    return [
        _order_row(
            order,
            "; ".join(str(r) for r in order.assignees.all()) or "–",
            today,
        )
        for order in orders
    ]


def my_orders(user: object) -> dict[str, Any]:
    """Open orders *user* runs or works on, and those holding their samples.

    "own" lists the orders whose responsible person or assignee is the
    user's researcher, "pi" the other open orders with samples of projects
    the user leads. Both are empty without a researcher.
    """
    user_pk = getattr(user, "pk", None)
    researcher = (
        Researcher.objects.filter(user_id=user_pk).first()
        if user_pk is not None
        else None
    )
    if researcher is None:
        return {"own": [], "pi": [], "all_url": ""}
    today = timezone.localdate()
    mine = Order.objects.filter(
        Q(responsible=researcher) | Q(assignees=researcher)
    ).values("pk")
    own = _own_orders(mine, today)
    pi = _pi_orders(user, mine, today)
    return {
        "own": own,
        "pi": pi,
        "all_url": _changelist("logistics_order", status__exact="open")
        if own or pi
        else "",
    }


def _split(
    rows: list[dict[str, Any]], key: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The rows where *key* is true, and the others, each in their order."""
    return [r for r in rows if r[key]], [r for r in rows if not r[key]]


def todo_queue(
    attention: list[dict[str, Any]], orders: dict[str, Any]
) -> list[dict[str, Any]]:
    """One list of what waits: faults first, then the rest by urgency.

    Overdue orders and maintenance faults lead, then the counts in the
    order of attention_items(), then the remaining orders by due date,
    those without one last. "kind" tells the template whether a row is a
    count or an order.
    """
    overdue, later = _split(
        sorted(
            orders["own"] + orders["pi"],
            key=lambda row: (not row["due"], row["due"], row["label"]),
        ),
        "overdue",
    )
    faults, work = _split(attention, "warn")
    return overdue + faults + work + later


# ---------------------------------------------------------------------------
# Projects (#218, #404)
# ---------------------------------------------------------------------------


def _segments(parts: list[tuple[str, int]]) -> dict[str, Any]:
    """A share bar: label, count and colour of each part, and their total.

    The template sizes each segment by its count (flex-grow), so no
    percentages are computed; on a small base they would claim a precision
    the data does not have.
    """
    return {
        "segments": [
            {"label": label, "count": count, "colour": colour}
            for (label, count), colour in zip(
                parts, SEGMENT_COLOURS, strict=False
            )
        ],
        "total": sum(count for _, count in parts),
    }


def _stages(row: dict[str, int]) -> dict[str, Any]:
    """The four stages of one project, furthest first.

    Each sample counts once, at the furthest stage it reached. The stages
    do not nest: a sample can be accepted without an analysis (literature,
    legacy data), so cumulative counts read as a contradiction (#404).
    """
    accepted, reviewed, measured = (
        row["accepted"],
        row["reviewed"],
        row["measured"],
    )
    return _segments(
        [
            ("Accepted", accepted),
            ("Reviewed", reviewed),
            ("Measured", measured),
            ("Open", row["total"] - accepted - reviewed - measured),
        ]
    )


def project_progress(user: object) -> dict[str, Any] | None:
    """How far the samples of the user's active projects got.

    Only projects the user is a member of, superusers included: a
    superuser sees every project, and a row for each would bury the ones
    they work on. Projects with the most samples not yet accepted come
    first, at most PROGRESS_ROWS of them; "hidden" counts the rest. Rejected
    and archived samples are left out. Each sample is in one stage:
    accepted, reviewed, measured (a draft with an analysis) or open. None
    if the user is a member of no active project.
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
            measured=Count(
                "pk", filter=Q(status="draft") & ~without_analyses()
            ),
            reviewed=Count("pk", filter=Q(status="reviewed")),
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
                "bar": _stages(row),
            }
        )
    return {
        "rows": rows,
        "count": len(ordered),
        "hidden": max(len(ordered) - PROGRESS_ROWS, 0),
        "all_url": _changelist("prototype_project", status__exact="ACTIVE"),
    }


# ---------------------------------------------------------------------------
# Overview: totals, samples per month, measurements and locations by type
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


def _totals(queryset: QuerySet, now: datetime) -> tuple[int, int, int]:
    """Total, new in the last RECENT_DAYS, new in the RECENT_DAYS before.

    One query. The previous span is the baseline the new count is read
    against.
    """
    since = now - timedelta(days=RECENT_DAYS)
    result = queryset.aggregate(
        total=Count("id"),
        recent=Count("id", filter=Q(created_at__gte=since)),
        previous=Count(
            "id",
            filter=Q(
                created_at__gte=since - timedelta(days=RECENT_DAYS),
                created_at__lt=since,
            ),
        ),
    )
    return result["total"], result["recent"], result["previous"]


def _months() -> list[tuple[int, int]]:
    """(year, month) of the last 12 months, oldest first."""
    today = timezone.now()
    return [
        (
            (today - relativedelta(months=i)).year,
            (today - relativedelta(months=i)).month,
        )
        for i in range(11, -1, -1)
    ]


def _since(months: list[tuple[int, int]]) -> datetime:
    """The start of the first of *months*."""
    year, month = months[0]
    return make_aware(datetime(year, month, 1))  # noqa: DTZ001  # made aware right away


def _month_label(year: int, month: int, fmt: str = "%b %Y") -> str:
    return datetime(year, month, 1).strftime(fmt)  # noqa: DTZ001  # only formats the month


def monthly_counts(querysets: list[QuerySet]) -> list[tuple[str, int]]:
    """(label, count) for each of the last 12 months, summed over *querysets*.

    One TruncMonth-grouped query per queryset, not one per month. Labels
    read "Mar 2026".
    """
    months = _months()
    counts = dict.fromkeys(months, 0)
    for queryset in querysets:
        rows = (
            queryset.filter(created_at__gte=_since(months))
            .annotate(month=TruncMonth("created_at"))
            .values("month")
            .annotate(n=Count("id"))
            .order_by()
        )
        for row in rows:
            key = (row["month"].year, row["month"].month)
            if key in counts:
                counts[key] += row["n"]
    return [(_month_label(*key), counts[key]) for key in months]


def _sparkline(counts: list[int]) -> dict[str, str]:
    """SVG coordinates of a line through *counts* in a 110 x 24 box.

    "points" runs through the finished months, "last" is the segment to
    the current month, which the template draws dashed because the month
    is not over. All zero is a flat line at the bottom: no new records is a
    value, not a gap.
    """
    top = max(counts) or 1
    points = [
        (i * 10, round(22 - n / top * 20, 1)) for i, n in enumerate(counts)
    ]
    (x1, y1), (x2, y2) = points[-2:]
    return {
        "points": " ".join(f"{x},{y}" for x, y in points[:-1]),
        "last": f"M{x1},{y1} L{x2},{y2}",
    }


# One tile: title, (total, recent, previous), the querysets of its monthly
# line, and the changelist it opens ("" for none).
_Tile = tuple[str, tuple[int, int, int], list[QuerySet], str]


def _tiles(totals: list[_Tile]) -> list[dict[str, Any]]:
    """The tiles: each total with its recent count, history and list."""
    return [
        {
            "title": title,
            "metric": intcomma(total),
            "recent": f"+{intcomma(recent)}" if recent else "0",
            "previous": intcomma(previous),
            "spark": _sparkline([n for _, n in monthly_counts(querysets)]),
            "url": _changelist(admin_name) if admin_name else "",
        }
        for title, (total, recent, previous), querysets, admin_name in totals
    ]


def _location_types(location_qs: QuerySet) -> dict[str, Any]:
    """Share bar segments of the location types, most frequent first.

    More than SHARE_SEGMENTS types keep the first ones and sum the rest as
    "Other", so every segment has its own colour. The type "other" goes
    into that sum, so "Other" is not shown twice.
    """
    rows = list(
        location_qs.values("location_type")
        .annotate(n=Count("id"))
        .order_by("-n", "location_type")
    )
    if len(rows) > SHARE_SEGMENTS:
        named = [r for r in rows if r["location_type"] != "other"]
        named = named[: SHARE_SEGMENTS - 1]
        rest = sum(r["n"] for r in rows) - sum(r["n"] for r in named)
        rows = [*named, {"location_type": "other", "n": rest}]
    return _segments(
        [
            (
                _LOCATION_TYPE_LABELS.get(row["location_type"])
                or str(row["location_type"]).replace("_", " ").capitalize(),
                row["n"],
            )
            for row in rows
        ]
    )


def _measurement_types(
    measured: list[tuple[int, int, int]],
) -> list[dict[str, Any]]:
    """The analysis types with measurements, most first, with their list.

    *measured* holds the totals of each type in the order of
    ANALYSIS_TYPES. "share" is the bar width in percent of all
    measurements, a string so the template does not localise it.
    """
    rows: list[tuple[AnalysisType, int]] = sorted(
        (
            (analysis, total)
            for analysis, (total, _, _) in zip(
                ANALYSIS_TYPES, measured, strict=True
            )
            if total
        ),
        key=lambda row: (-row[1], row[0].name),
    )
    whole = sum(total for _, total in rows)
    return [
        {
            "label": analysis.label,
            "name": analysis.name,
            "count": intcomma(total),
            "share": f"{total / whole * 100:.1f}",
            "url": _changelist(
                "analysis_" + apps.get_model(analysis.model)._meta.model_name
            ),
        }
        for analysis, total in rows
    ]


def _month_bar(
    key: tuple[int, int], row: dict[str, int], top: int, current: bool
) -> dict[str, Any]:
    """One bar of the samples-per-month chart."""
    stages = _stages(row)
    label = _month_label(*key)
    if current:
        label += " (so far)"
    parts = ", ".join(
        f"{s['label']} {s['count']}" for s in stages["segments"] if s["count"]
    )
    return {
        "label": _month_label(*key, fmt="%b"),
        "title": f"{label}: {row['total']}" + (f" ({parts})" if parts else ""),
        "total": row["total"],
        "height": f"{row['total'] / top * BAR_REM:.2f}",
        "current": current,
        "segments": stages["segments"],
    }


def samples_per_month(sample_qs: QuerySet) -> dict[str, Any] | None:
    """New samples per month by the stage they reached, for a bar chart.

    The months run from the first of the last 12 with data to the current
    one, which the template draws paler because it is not over. Rejected
    and archived samples are left out, as in the project bars. None while
    fewer than MIN_CHART_MONTHS months have data.
    """
    months = _months()
    rows = {
        (row["month"].year, row["month"].month): row
        for row in annotate_analyses(
            sample_qs.exclude(status__in=["rejected", "archived"]).filter(
                created_at__gte=_since(months)
            )
        )
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(
            total=Count("pk"),
            measured=Count(
                "pk", filter=Q(status="draft") & ~without_analyses()
            ),
            reviewed=Count("pk", filter=Q(status="reviewed")),
            accepted=Count("pk", filter=Q(status="accepted")),
        )
        .order_by()
    }
    with_data = [i for i, key in enumerate(months) if key in rows]
    if len(with_data) < MIN_CHART_MONTHS:
        return None
    empty = {"total": 0, "measured": 0, "reviewed": 0, "accepted": 0}
    shown = months[with_data[0] :]
    top = max(row["total"] for row in rows.values())
    sums = {field: sum(row[field] for row in rows.values()) for field in empty}
    return {
        "months": [
            _month_bar(key, rows.get(key, empty), top, key == months[-1])
            for key in shown
        ],
        "legend": _stages(sums),
    }


def overview(user: object) -> dict[str, Any]:
    """Totals, samples per month, measurements and locations by type.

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
    now = timezone.now()
    project_qs = _scope(Project.objects.all(), "id", project_ids)
    measured = [_totals(qs, now) for qs in measurement_qs]
    tiles: list[_Tile] = [
        (
            "Projects",
            _totals(project_qs, now),
            [project_qs],
            "prototype_project",
        ),
        (
            "Locations",
            _totals(location_qs, now),
            [location_qs],
            "field_data_location",
        ),
        ("Samples", _totals(sample_qs, now), [sample_qs], "field_data_sample"),
        # Measurements have no single list.
        (
            "Measurements",
            (
                sum(t for t, _, _ in measured),
                sum(r for _, r, _ in measured),
                sum(p for _, _, p in measured),
            ),
            measurement_qs,
            "",
        ),
    ]
    return {
        "tiles": _tiles(tiles),
        "samples_per_month": samples_per_month(sample_qs),
        "measurement_types": _measurement_types(measured),
        "location_types": _location_types(location_qs),
        "recent_days": RECENT_DAYS,
    }
