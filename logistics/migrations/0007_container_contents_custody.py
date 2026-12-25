"""Bring the contents of containers that are away in line (#408).

Before #408 an event for a container left its contents alone: the samples
in a shipped box still read "in storage". For every container whose
latest event is "shipped", "returned to owner" or "disposed", this
migration repeats that event for what was in the container at the time,
as logistics.services._follow_into_contents() does for new events,
including the contents of containers inside. Older events of a container
change nothing about the current state of its contents and are not
repeated. On a database without such containers it does nothing.
"""

from django.db import migrations

# CustodyEvent.KIND_RULES at the time of this migration: kind -> status.
_STATUS_AFTER = {
    "stored": "in_storage",
    "moved": "in_storage",
    "derived": "in_storage",
    "split": "split",
    "shipped": "at_external",
    "received": "in_storage",
    "returned_to_owner": "returned_to_owner",
    "consumed": "consumed",
    "disposed": "disposed",
}
_FINAL = {"consumed", "disposed", "split"}
_AWAY = ("shipped", "returned_to_owner", "disposed")
_ORDER = ("-at", "-id")


def _latest(events, **filters):
    return events.filter(**filters).order_by(*_ORDER).first()


def _inside(apps, container, at):
    """(subject field, object) for everything in *container* at *at*."""
    events = apps.get_model("logistics", "CustodyEvent").objects
    models = (
        ("sample", apps.get_model("field_data", "Sample")),
        ("core_section", apps.get_model("field_data", "CoreSection")),
        ("container", apps.get_model("logistics", "StorageLocation")),
    )
    for field, model in models:
        candidates = model.objects.filter(
            custody_events__to_storage=container, custody_events__at__lte=at
        ).exclude(custody_status__in=_FINAL)
        for obj in candidates.distinct().order_by("pk"):
            latest = _latest(events, **{field: obj, "at__lte": at})
            if latest.to_storage_id == container.pk:
                yield field, obj
    storage_location = models[2][1]
    for child in (
        storage_location.objects.filter(parent=container, custody_events__isnull=True)
        .exclude(custody_status__in=_FINAL)
        .order_by("pk")
    ):
        yield "container", child


def _apply_latest(apps, field, obj):
    """Set *obj*'s state from its latest event, as the service does."""
    events = apps.get_model("logistics", "CustodyEvent").objects
    latest = _latest(events, **{field: obj})
    obj.custody_status = _STATUS_AFTER.get(latest.kind, "unknown")
    if field == "container":
        last_place = _latest(events, container=obj, to_storage__isnull=False)
        obj.parent_id = last_place.to_storage_id
        obj.save(update_fields=["parent", "custody_status"])
    else:
        obj.current_storage_id = latest.to_storage_id
        obj.save(update_fields=["current_storage", "custody_status"])


def _follow(apps, event, container):
    events = apps.get_model("logistics", "CustodyEvent").objects
    for field, obj in list(_inside(apps, container, event.at)):
        if events.filter(**{field: obj, "via": event}).exists():
            continue
        repeated = events.create(
            **{field: obj},
            kind=event.kind,
            organisation_id=event.organisation_id,
            at=event.at,
            by_id=event.by_id,
            to_storage=container,
            via=event,
        )
        _apply_latest(apps, field, obj)
        if field == "container":
            _follow(apps, repeated, obj)


def follow_into_contents(apps, schema_editor):
    """Repeat the latest event of each container that is away."""
    storage_location = apps.get_model("logistics", "StorageLocation")
    events = apps.get_model("logistics", "CustodyEvent").objects
    for container in (
        storage_location.objects.filter(custody_events__isnull=False)
        .distinct()
        .order_by("pk")
    ):
        latest = _latest(events, container=container)
        if latest.kind in _AWAY and latest.via_id is None:
            _follow(apps, latest, container)


class Migration(migrations.Migration):

    dependencies = [
        ("logistics", "0006_container_custody"),
    ]

    operations = [
        migrations.RunPython(follow_into_contents, migrations.RunPython.noop),
    ]
