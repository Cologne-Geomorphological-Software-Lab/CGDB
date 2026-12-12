"""Project-based access checks shared by the admin, the REST API and imports.

Access to project data needs two permissions: the model permission from
the user's role group (what the user may do with this kind of record) and
the object permission on the project (which project's data). Every write or
read of project-owned data is decided here, so the admin
mixins (prototype.mixins), the DRF permission classes
(prototype.api_permissions), the import resources and the API views apply
the same rules instead of each re-implementing them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from guardian.shortcuts import assign_perm, get_objects_for_user, remove_perm

from prototype.models import Project, ProjectUserObjectPermission

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import Model, QuerySet

    from field_data.models import Sample


# Models whose records can be literature data (data_source="literature"):
# visible to every authenticated user, editable only by superusers, and not
# owned by a single project. Add a model here only when it has its own
# data_source CharField with a "literature" value — a model that merely lacks
# a project link must not be treated as public by accident.
LITERATURE_ELIGIBLE_MODELS = frozenset({"Location"})


# Object permissions a project member receives. delete_project is granted
# explicitly, never through membership.
MEMBER_PERMS = ("view_project", "add_project", "change_project")


def sync_member_permissions(project: Project) -> None:
    """Make the member object permissions on *project* match project.members.

    Adding a user to Project.members grants nothing by itself; this does.
    Members get MEMBER_PERMS, former members lose them, except the project's
    creator. Safe to call repeatedly.
    """
    user_model = get_user_model()
    with transaction.atomic():
        new_members = set(project.members.all())
        existing_user_ids = set(
            ProjectUserObjectPermission.objects.filter(
                content_object=project,
                permission__codename__in=MEMBER_PERMS,
            ).values_list("user", flat=True),
        )
        existing_members = set(
            user_model.objects.filter(pk__in=existing_user_ids)
        )

        for user in new_members:
            for perm in MEMBER_PERMS:
                assign_perm(perm, user, project)

        creator = project.created_by
        for user in existing_members - new_members:
            if user != creator:
                for perm in MEMBER_PERMS:
                    remove_perm(perm, user, project)


def is_superuser(user: object) -> bool:
    """Return True for an authenticated superuser."""
    return bool(getattr(user, "is_superuser", False))


def accessible_projects(user: object) -> QuerySet[Project]:
    """Return the projects on which *user* holds view_project.

    Object permissions only: a global view_project permission does not open
    every project, and superusers are handled by the callers.
    """
    return get_objects_for_user(
        user,
        "prototype.view_project",
        klass=Project,
        use_groups=True,
        any_perm=False,
        with_superuser=False,
        accept_global_perms=False,
    )


def addable_projects(user: object) -> QuerySet[Project]:
    """Return the projects on which *user* holds add_project."""
    return get_objects_for_user(
        user,
        "prototype.add_project",
        klass=Project,
        use_groups=True,
        any_perm=False,
        with_superuser=False,
        accept_global_perms=False,
    )


def scope_to_accessible_projects[T: Model](
    user: object, qs: QuerySet[T], lookup: str = "project"
) -> QuerySet[T]:
    """Restrict *qs* to rows whose project (reached via *lookup*) the user may view."""
    if is_superuser(user):
        return qs
    project_ids = accessible_projects(user).values_list("id", flat=True)
    return qs.filter(**{f"{lookup}__in": project_ids})


def resolve_project(obj: object, paths: Iterable[str]) -> Project | None:
    """Follow each dunder path from *obj* and return the first project found.

    Each path names the full attribute chain ending at the project, e.g.
    "project", "location__project" or "sample__location__project". A missing
    or unset link on the way yields None for that path, never an error.
    """
    for path in paths:
        current = follow_path(obj, path)
        if current is not None:
            return current  # type: ignore[return-value]
    return None


def follow_path(obj: object, path: str) -> object | None:
    """Follow the dunder *path* from *obj*; None if a link on the way is unset."""
    current: object = obj
    for attr in path.split("__"):
        current = getattr(current, attr, None)
        if current is None:
            return None
    return current


def is_literature(obj: object) -> bool:
    """Return True only for literature records of an eligible model."""
    return (
        type(obj).__name__ in LITERATURE_ELIGIBLE_MODELS
        and getattr(obj, "data_source", None) == "literature"
    )


def has_model_perm(user: object, action: str, model: type[Model]) -> bool:
    """Return True if the user's role allows *action* on *model*.

    Model-level permissions come from the role and domain groups
    (prototype.permissions). They are the first half of every check on
    project data; the project permission is the second.
    """
    if is_superuser(user):
        return True
    opts = model._meta
    has_perm = getattr(user, "has_perm", None)
    return bool(
        has_perm and has_perm(f"{opts.app_label}.{action}_{opts.model_name}")
    )


def has_project_perm(user: object, action: str, project: Project) -> bool:
    """Return True if *user* may perform *action* on data of *project*.

    *action* is one of view, add, change, delete and maps to the matching
    Guardian object permission on the project.
    """
    if is_superuser(user):
        return True
    has_perm = getattr(user, "has_perm", None)
    return bool(has_perm and has_perm(f"prototype.{action}_project", project))


def is_principal_investigator_of(user: object, project: Project) -> bool:
    """Return True if *user* has the PI role and is a member of *project*.

    The role grants change_project as a model permission; membership
    grants it on the project. Both are needed, as for editing the project.
    """
    if is_superuser(user):
        return True
    has_perm = getattr(user, "has_perm", None)
    return bool(
        has_perm
        and has_perm("prototype.change_project")
        and has_perm("prototype.change_project", project)
    )


_DENIED_MESSAGES = {
    "view": "You do not have permission to view data in this project.",
    "add": "You do not have permission to add data to this project.",
    "change": "You do not have permission to change data in this project.",
    "delete": "You do not have permission to delete data in this project.",
}


def require_project_perm(
    user: object,
    action: str,
    project: Project | None,
    msg: str | None = None,
    *,
    model: type[Model] | None = None,
) -> None:
    """Raise PermissionDenied unless *user* may perform *action* on *project*.

    With *model*, the user's role must also allow *action* on that model.
    A missing project denies (fail closed) for everyone but superusers. DRF
    turns the exception into a 403 with *msg* as its detail.
    """
    if is_superuser(user):
        return
    if (
        project is None
        or (model is not None and not has_model_perm(user, action, model))
        or not has_project_perm(user, action, project)
    ):
        raise PermissionDenied(msg or _DENIED_MESSAGES[action])


# Access through orders (#363). The assignees of an open order work on its
# samples without being members of the samples' projects: they see each
# sample, record custody events, set its preparation state, add
# subsamples and measurements, and change the measurements they made. They
# never delete. The model permission from the role is still required.
ORDER_ACTIONS = frozenset({"view", "add", "change"})


def order_samples(user: object) -> QuerySet[Sample]:
    """Return the samples of the open orders *user* is an assignee of.

    The user must be linked to a researcher. Once every order that holds a
    sample is completed or cancelled, the sample drops out.
    """
    # Imported here: both apps import this module.
    from field_data.models import Sample
    from logistics.models import Order

    user_pk = getattr(user, "pk", None)
    if user_pk is None:
        return Sample.objects.none()
    return Sample.objects.filter(
        order_items__order__status=Order.OPEN,
        order_items__order__assignees__user_id=user_pk,
    ).distinct()


def order_sample_ids(user: object) -> QuerySet[Sample, int]:
    """Return the primary keys of order_samples(user), for use in filters."""
    return order_samples(user).values_list("pk", flat=True)


def accessible_samples(user: object) -> QuerySet[Sample]:
    """Return the samples *user* may view: by project or through an order."""
    from field_data.models import Sample

    if is_superuser(user):
        return Sample.objects.all()
    project_ids = accessible_projects(user).values_list("id", flat=True)
    return Sample.objects.filter(
        Q(project_id__in=project_ids)
        | Q(location__project_id__in=project_ids)
        | Q(pk__in=order_sample_ids(user))
    )


def has_order_access(
    user: object,
    sample: Sample | None,
    action: str,
    *,
    model: type[Model] | None = None,
) -> bool:
    """Return True if *user* may *action* on *sample* through an open order.

    *model* is the kind of record the action concerns: the sample itself by
    default, or for example a measurement of it. Deleting is never allowed
    through an order.
    """
    sample_pk = getattr(sample, "pk", None)
    if sample_pk is None or action not in ORDER_ACTIONS:
        return False
    if not has_model_perm(
        user, action, model or cast("type[Model]", type(sample))
    ):
        return False
    return order_samples(user).filter(pk=sample_pk).exists()


def all_order_samples(user: object, sample_ids: Iterable[int]) -> bool:
    """Return True if every sample in *sample_ids* is one of order_samples(user).

    False for an empty selection.
    """
    wanted = set(sample_ids)
    if not wanted:
        return False
    found = order_samples(user).filter(pk__in=wanted).count()
    return found == len(wanted)


def scope_to_accessible_samples[T: Model](
    user: object, qs: QuerySet[T], lookup: str = "sample"
) -> QuerySet[T]:
    """Restrict *qs* to rows whose sample (reached via *lookup*) the user may view.

    That is a sample of a project the user may view, or of one of the
    user's open orders.
    """
    if is_superuser(user):
        return qs
    project_ids = accessible_projects(user).values_list("id", flat=True)
    return qs.filter(
        Q(**{f"{lookup}__project_id__in": project_ids})
        | Q(**{f"{lookup}__in": order_sample_ids(user)})
    )
