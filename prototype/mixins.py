"""Admin permission mixins for project-based and object-level access control."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist, PermissionDenied
from django.db.models import CharField, Q, QuerySet
from guardian.shortcuts import get_objects_for_user

from prototype.access import (
    accessible_projects,
    addable_projects,
    all_order_samples,
    follow_path,
    has_order_access,
    has_project_perm,
    is_literature,
    order_sample_ids,
    require_project_perm,
    resolve_project,
)
from prototype.models import Project

if TYPE_CHECKING:
    from django.contrib.admin import ModelAdmin as _AdminBase
    from django.contrib.admin.options import InlineModelAdmin as _InlineBase
    from django.contrib.auth.models import User
    from django.db.models import ForeignKey, ManyToManyField, Model
    from django.forms import (
        ModelChoiceField,
        ModelForm,
        ModelMultipleChoiceField,
    )
    from django.http import HttpRequest
    from import_export.resources import ModelResource as _ResourceBase

    from prototype.models import BaseModel

    class AuthenticatedHttpRequest(HttpRequest):
        """An HttpRequest whose `user` is a concrete, authenticated User.

        No custom AUTH_USER_MODEL exists in this project, and every caller of
        these methods runs behind Django admin's login gate — request.user is
        never AnonymousUser by the time they execute. Type-checking only,
        never instantiated.
        """

        user: User
else:
    _AdminBase = object
    _InlineBase = object
    _ResourceBase = object


def _has_data_source_field(model: type) -> bool:
    """Return True only when the model has a data_source CharField.

    Must check the field type, not just presence: a model can have an
    unrelated field literally named "data_source" that isn't the
    literature-marker convention this check exists for (e.g.
    RasterScene.data_source, a ForeignKey to DataSource) — filtering with
    Q(data_source="literature") against a ForeignKey raises ValueError.
    """
    try:
        field = model._meta.get_field("data_source")
    except FieldDoesNotExist:
        return False
    else:
        return isinstance(field, CharField)


AUDIT_READONLY_FIELDS = [
    "created_at",
    "created_by",
    "modified_at",
    "updated_by",
]

# Shown only once a record exists: on an add form they are all "-" (#274).
_NOT_ON_ADD_FORMS = frozenset({"id", *AUDIT_READONLY_FIELDS})


def _without_audit_fields(fields: Any) -> list[Any]:  # noqa: ANN401  # names and tuples of names, as Django's fieldsets hold them
    """Drop ID and audit fields from a fieldset's field list.

    A row (tuple of names) keeps its other fields; an emptied row goes.
    """
    kept: list[Any] = []
    for field in fields:
        if isinstance(field, (list, tuple)):
            row = [name for name in field if name not in _NOT_ON_ADD_FORMS]
            if len(row) == 1:
                kept.append(row[0])
            elif row:
                kept.append(tuple(row))
        elif field not in _NOT_ON_ADD_FORMS:
            kept.append(field)
    return kept


class HideAuditFieldsOnAddMixin(_AdminBase):
    """Leave ID and audit fields off add forms; change forms keep them.

    A fieldset left empty, such as a collapsed "Audit" section, goes too.
    """

    def get_fields(
        self, request: HttpRequest, obj: Model | None = None
    ) -> list[Any]:
        """The fields, without ID and audit fields for a new record."""
        fields = list(super().get_fields(request, obj))
        return fields if obj is not None else _without_audit_fields(fields)

    def get_fieldsets(
        self, request: HttpRequest, obj: Model | None = None
    ) -> list[Any]:
        """The fieldsets, without ID and audit fields for a new record."""
        fieldsets = list(super().get_fieldsets(request, obj))
        if obj is not None:
            return fieldsets
        kept = []
        for name, options in fieldsets:
            fields = _without_audit_fields(options.get("fields", ()))
            if fields:
                kept.append((name, {**options, "fields": fields}))
        return kept


def _project_scoped_queryset(
    request: AuthenticatedHttpRequest,
    admin_model: type[Any],
    field_name: str,
    related_model: type[Any],
    project_lookup: str,
) -> QuerySet:
    """Restrict a FK field's admin choices to add_project-permitted projects.

    Always also includes the object's *current* value for this field (found
    via the change view's object_id in the URL) even when the user can't
    newly "add" there — otherwise editing a record without touching this
    field could fail with a spurious "select a valid choice" error.

    *field_name* is the FK field on *admin_model* (e.g. "project",
    "study_area"); *related_model* is what it points at; *project_lookup* is
    the path from *related_model* back to Project ("pk" when related_model
    already is Project itself, otherwise an ORM lookup like "project" or
    "location__project").
    """
    addable_ids = addable_projects(request.user).values_list("id", flat=True)
    allowed = related_model.objects.filter(
        **{f"{project_lookup}__in": addable_ids}
    )
    object_id = (
        request.resolver_match.kwargs.get("object_id")
        if request.resolver_match
        else None
    )
    if object_id:
        current_id = (
            admin_model.objects.filter(pk=object_id)
            .values_list(f"{field_name}_id", flat=True)
            .first()
        )
        if current_id is not None:
            allowed = allowed | related_model.objects.filter(pk=current_id)
    return allowed.distinct()


REFUSED_PROJECT = (
    "You may not add records to this project. Choose a project in which"
    " you may add data."
)


def explain_refused_project(
    formfield: ModelChoiceField | None,
) -> ModelChoiceField | None:
    """Say why a project was refused, instead of "Select a valid choice".

    The project fields offer only projects the user may add to; a choice
    outside them is a question of rights, not a typing error (#270).
    """
    if (
        formfield is not None
        and getattr(formfield.queryset, "model", None) is Project
    ):
        formfield.error_messages["invalid_choice"] = REFUSED_PROJECT
    return formfield


class CreatedUpdatedModelAdminMixin(_AdminBase):
    """Sets created_by and updated_by on save. Use as a base for admin classes that manage BaseModel objects."""

    def save_model(
        self,
        request: AuthenticatedHttpRequest,
        obj: BaseModel,
        form: ModelForm,
        change: bool,
    ) -> None:
        """Set created_by on insert and updated_by on every save."""
        if not obj.pk:
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


class VisibleChoicesMixin(_AdminBase):
    """Offer related records in a form only if the user can view them.

    Applies to every relation whose target is registered with an admin class
    that uses this mixin too, i.e. to project data and projects; shared
    catalogues such as devices stay complete. The target's get_queryset()
    decides what is visible. Values the edited record already has stay
    selectable, so that saving does not drop them.

    The queryset is also what the form validates against, so raw-id and
    autocomplete fields reject other records as well. A subclass that passes
    its own queryset keeps it.
    """

    def _visible_choices(
        self,
        db_field: ForeignKey | ManyToManyField,
        request: AuthenticatedHttpRequest,
    ) -> QuerySet | None:
        """Return the visible records for *db_field*, None for no limit."""
        related_model = cast("type[Model]", db_field.related_model)
        related_admin = self.admin_site._registry.get(related_model)
        if not isinstance(related_admin, VisibleChoicesMixin):
            return None
        visible = Q(pk__in=related_admin.get_queryset(request).values("pk"))
        match = request.resolver_match
        object_id = match.kwargs.get("object_id") if match else None
        if object_id:
            visible |= Q(
                pk__in=self.model._default_manager.filter(pk=object_id).values(
                    db_field.name
                )
            )
        return related_model._default_manager.filter(visible)

    def get_search_results(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet,
        search_term: str,
    ) -> tuple[QuerySet, bool]:
        """Offer in an autocomplete only what the asking field accepts.

        The autocomplete searches this admin's records, but the form that
        asks validates against its own field's queryset, which can be
        narrower: a sample's project field takes only projects the user may
        add to. Offering more led to "Select a valid choice" (#270).
        """
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        accepted = self._accepted_by_asking_field(request)
        if accepted is not None:
            queryset = queryset.filter(pk__in=accepted.values("pk"))
        return queryset, may_have_duplicates

    def _accepted_by_asking_field(
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet | None:
        """The choices of the form field behind an autocomplete request.

        None for any other request, and for fields whose admin is unknown,
        such as those of inlines without an admin of their own.
        """
        match = request.resolver_match
        if match is None or match.url_name != "autocomplete":
            return None
        try:
            model = apps.get_model(
                request.GET["app_label"], request.GET["model_name"]
            )
            field = model._meta.get_field(request.GET["field_name"])
        except (KeyError, LookupError, FieldDoesNotExist):
            return None
        source_admin = self.admin_site._registry.get(model)
        if source_admin is None or not field.is_relation:
            return None
        formfield = source_admin.formfield_for_dbfield(field, request)
        return getattr(formfield, "queryset", None)

    def formfield_for_foreignkey(
        self,
        db_field: ForeignKey,
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField | None:
        """Limit the choices of a foreign key, see the class docstring."""
        if "queryset" not in kwargs:
            choices = self._visible_choices(db_field, request)
            if choices is not None:
                kwargs["queryset"] = choices
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(
        self,
        db_field: ManyToManyField,
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelMultipleChoiceField | None:
        """Limit the choices of a many-to-many field, see the class docstring."""
        if "queryset" not in kwargs:
            choices = self._visible_choices(db_field, request)
            if choices is not None:
                kwargs["queryset"] = choices
        return super().formfield_for_manytomany(db_field, request, **kwargs)


class ProjectBasedPermissionMixin(VisibleChoicesMixin):
    """Mixin for admin classes that need project-based permissions.

    Literature data (data_source='literature') is visible to all users but
    editable only by superusers.
    """

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return only objects belonging to projects the user may view."""
        if request.user.is_superuser:
            return super().get_queryset(request)

        accessible_project_ids = accessible_projects(
            request.user,
        ).values_list("id", flat=True)
        qs = super().get_queryset(request)

        visible = self.visible_to_projects(accessible_project_ids)
        if _has_data_source_field(self.model):
            return qs.filter(visible | Q(data_source="literature"))
        return qs.filter(visible)

    def visible_to_projects(self, project_ids: QuerySet[Any]) -> Q:
        """Filter for the rows that members of *project_ids* may view.

        Rows of these projects by default; CampaignAdmin adds the campaigns
        they participate in (#368).
        """
        return Q(project_id__in=project_ids)

    def formfield_for_foreignkey(
        self,
        db_field: ForeignKey,
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField | None:
        """Scope the "project" field's choices to add_project-permitted projects.

        Also restricts the *add* form's project dropdown, which had no
        restriction at all before this.
        """
        if db_field.name == "project" and not request.user.is_superuser:
            kwargs["queryset"] = _project_scoped_queryset(
                request, self.model, "project", Project, "pk"
            )
        return explain_refused_project(
            super().formfield_for_foreignkey(db_field, request, **kwargs)
        )

    def has_add_permission(self, request: AuthenticatedHttpRequest) -> bool:
        """Allow add only when the user has add_project permission on at least one project."""
        if request.user.is_superuser:
            return True
        return (
            super().has_add_permission(request)
            and addable_projects(request.user).exists()
        )

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow change only when the user has change_project on the object's project.

        This only ever checks the object's project *before* an edit — see
        save_model() below, which is what actually blocks reparenting the
        object into a project the user has no add_project permission on.
        """
        if obj is None:
            return super().has_change_permission(request, obj)
        if request.user.is_superuser:
            return True

        if is_literature(obj):
            return False

        project: Project | None = getattr(obj, "project", None)
        if project:
            return super().has_change_permission(
                request, obj
            ) and has_project_perm(request.user, "change", project)

        return super().has_change_permission(request, obj)

    def has_view_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow view only when the user has view_project on the object's project."""
        if obj is None:
            return super().has_view_permission(request, obj)
        if request.user.is_superuser:
            return True

        project: Project | None = getattr(obj, "project", None)
        if project:
            return super().has_view_permission(
                request, obj
            ) and has_project_perm(request.user, "view", project)

        return super().has_view_permission(request, obj)

    def has_delete_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow delete only when the user has delete_project on the object's project."""
        if obj is None:
            return super().has_delete_permission(request, obj)
        if request.user.is_superuser:
            return True

        if is_literature(obj):
            return False

        project: Project | None = getattr(obj, "project", None)
        if project:
            return super().has_delete_permission(
                request, obj
            ) and has_project_perm(request.user, "delete", project)

        return super().has_delete_permission(request, obj)

    def save_model(
        self,
        request: AuthenticatedHttpRequest,
        obj: BaseModel,
        form: ModelForm,
        change: bool,
    ) -> None:
        """Reject a save that reparents obj into a project the user can't add to.

        has_change_permission() above only ever sees the object's project
        *before* the edit — this is the check that actually looks at the
        form's new value. formfield_for_foreignkey() already keeps the
        project dropdown from offering an unauthorized project in the first
        place; this is the server-side backstop for direct POSTs.
        """
        if change and not request.user.is_superuser:
            old_project = getattr(
                self.model.objects.get(pk=obj.pk), "project", None
            )
            new_project = getattr(obj, "project", None)
            if (
                new_project is not None
                and new_project != old_project
                and not has_project_perm(request.user, "add", new_project)
            ):
                msg = "You do not have permission to move this record into that project."
                raise PermissionDenied(msg)
        super().save_model(request, obj, form, change)


class GuardianPermissionMixin(_AdminBase):
    """Generic Guardian permission mixin for any model.

    Provides object-level permission checking for models that inherit from BaseModel
    and use Guardian permissions.
    """

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return only objects the user has object-level view permission for."""
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs

        model_name = self.model._meta.model_name
        app_label = self.model._meta.app_label
        view_perm = f"{app_label}.view_{model_name}"

        accessible_objects = get_objects_for_user(
            request.user,
            view_perm,
            klass=self.model,
            use_groups=True,
            any_perm=False,
            with_superuser=False,
            accept_global_perms=False,
        )

        return qs.filter(
            id__in=accessible_objects.values_list("id", flat=True),
        )

    def has_add_permission(self, request: AuthenticatedHttpRequest) -> bool:
        """Allow add when the user has the model-level add permission."""
        if request.user.is_superuser:
            return True
        add_perm = f"{self.opts.app_label}.add_{self.opts.model_name}"
        return request.user.has_perm(add_perm)

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow change when the user has object-level change permission."""
        if obj is None:
            return True
        change_perm = f"{self.opts.app_label}.change_{self.opts.model_name}"
        return request.user.has_perm(change_perm, obj)

    def has_view_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow view when the user has object-level view permission."""
        if obj is None:
            return True
        view_perm = f"{self.opts.app_label}.view_{self.opts.model_name}"
        return request.user.has_perm(view_perm, obj)

    def has_delete_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow delete when the user has object-level delete permission."""
        if obj is None:
            return True
        delete_perm = f"{self.opts.app_label}.delete_{self.opts.model_name}"
        return request.user.has_perm(delete_perm, obj)


class CreatorScopedEditMixin(_AdminBase):
    """Object-level guard for shared, browsable catalogs.

    Everyone can view; only the permission holder (typically the creator)
    can change or delete. Unlike GuardianPermissionMixin above, this
    deliberately does NOT filter get_queryset() or override
    has_view_permission - those stay whatever the admin class itself
    defines (often a plain "allow all authenticated users" override),
    because a catalog like bibliography.Reference is meant to be browsed by
    everyone, not hidden per-owner. Only change/delete are object-scoped
    (tech debt LBG4/LBG17 - see bibliography/admin.py's ReferenceAdmin, the
    original motivating case, for the full rationale).
    """

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow change only when the user holds the per-object change permission."""
        if obj is None:
            return True
        change_perm = f"{self.opts.app_label}.change_{self.opts.model_name}"
        return request.user.has_perm(change_perm, obj)

    def has_delete_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow delete only when the user holds the per-object delete permission."""
        if obj is None:
            return True
        delete_perm = f"{self.opts.app_label}.delete_{self.opts.model_name}"
        return request.user.has_perm(delete_perm, obj)


class NestedProjectPermissionMixin(VisibleChoicesMixin):
    """Mixin for admin classes where the project relationship is nested.

    For example, layer.location.project. Set project_path to the ORM lookup path.

    Set order_path to the lookup from the record to its sample (for example
    "sample" on a measurement) to let the assignees of an open order work
    on the sample's records too (#363): they see them, add new ones, and
    change those they created. Deleting stays with the project.
    """

    project_path: str | None = None
    order_path: str | None = None

    def order_scope(self, request: AuthenticatedHttpRequest) -> Q | None:
        """Return the filter for records reachable through orders, if any."""
        if not self.order_path:
            return None
        return Q(**{f"{self.order_path}__in": order_sample_ids(request.user)})

    def order_sample_ids_of(self, obj: Model) -> list[int]:
        """Return the primary keys of the samples *obj* belongs to."""
        sample = follow_path(obj, self.order_path) if self.order_path else None
        pk = getattr(sample, "pk", None)
        return [pk] if pk is not None else []

    def order_allows(
        self, request: AuthenticatedHttpRequest, action: str, obj: Model
    ) -> bool:
        """Return True if an open order lets the user *action* on *obj*.

        Only the samples count here; the role's model permission is checked
        by the caller. Changing needs the user to have created the record.
        """
        if not self.order_path or action not in {"view", "add", "change"}:
            return False
        if action == "change" and (
            getattr(obj, "created_by_id", None) != request.user.pk
        ):
            return False
        return all_order_samples(request.user, self.order_sample_ids_of(obj))

    def get_project_filter_path(self) -> str:
        """Return the ORM filter keyword for filtering by accessible project IDs."""
        if self.project_path:
            return f"{self.project_path}_id__in"
        msg = "project_path must be defined or get_project_filter_path must be overridden"
        raise NotImplementedError(msg)

    def get_project_from_obj(self, obj: Model) -> Project | None:
        """Traverse project_path attributes on obj and return the project instance."""
        if self.project_path:
            return resolve_project(obj, (self.project_path,))
        msg = "project_path must be defined or get_project_from_obj must be overridden"
        raise NotImplementedError(msg)

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return only objects reachable through the nested project the user may view."""
        if request.user.is_superuser:
            return super().get_queryset(request)

        accessible_project_ids = accessible_projects(
            request.user,
        ).values_list("id", flat=True)
        qs = super().get_queryset(request)
        visible = Q(**{self.get_project_filter_path(): accessible_project_ids})
        through_orders = self.order_scope(request)
        if through_orders is not None:
            visible |= through_orders
        return qs.filter(visible)

    def formfield_for_foreignkey(
        self,
        db_field: ForeignKey,
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField | None:
        """Scope project_path's anchor field to add_project-permitted projects.

        E.g. for project_path="study_area__project", restricts the
        "study_area" field to study areas whose own project is addable.
        Derived entirely from project_path — no per-subclass code needed.
        """
        path_parts = (self.project_path or "").split("__")
        if (
            self.project_path
            and db_field.name == path_parts[0]
            and db_field.related_model is not None
            and not request.user.is_superuser
        ):
            scoped = _project_scoped_queryset(
                request,
                self.model,
                path_parts[0],
                db_field.related_model,
                "__".join(path_parts[1:]) or "pk",
            )
            if self.order_path == path_parts[0]:
                scoped = db_field.related_model._default_manager.filter(
                    Q(pk__in=scoped.values("pk"))
                    | Q(pk__in=order_sample_ids(request.user))
                )
            kwargs["queryset"] = scoped
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_add_permission(self, request: AuthenticatedHttpRequest) -> bool:
        """Allow add with add_project on a project, or with an open order.

        The order counts only where order_path is set.
        """
        if request.user.is_superuser:
            return True
        if not super().has_add_permission(request):
            return False
        if addable_projects(request.user).exists():
            return True
        return bool(self.order_path) and (
            order_sample_ids(request.user).exists()
        )

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow change when the user has change_project on the nested project.

        This only ever checks the pre-edit object — see save_model() below,
        which is what actually blocks reparenting the object into a project
        the user has no add_project permission on.
        """
        if obj is None:
            return super().has_change_permission(request, obj)
        if request.user.is_superuser:
            return True
        project = self.get_project_from_obj(obj)
        if project:
            return super().has_change_permission(request, obj) and (
                has_project_perm(request.user, "change", project)
                or self.order_allows(request, "change", obj)
            )
        return super().has_change_permission(request, obj)

    def has_view_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow view when the user has view_project on the nested project."""
        if obj is None:
            return super().has_view_permission(request, obj)
        if request.user.is_superuser:
            return True
        project = self.get_project_from_obj(obj)
        if project:
            return super().has_view_permission(request, obj) and (
                has_project_perm(request.user, "view", project)
                or self.order_allows(request, "view", obj)
            )
        return super().has_view_permission(request, obj)

    def has_delete_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow delete when the user has delete_project on the nested project."""
        if obj is None:
            return super().has_delete_permission(request, obj)
        if request.user.is_superuser:
            return True
        project = self.get_project_from_obj(obj)
        if project:
            return super().has_delete_permission(
                request, obj
            ) and has_project_perm(request.user, "delete", project)
        return super().has_delete_permission(request, obj)

    def save_model(
        self,
        request: AuthenticatedHttpRequest,
        obj: BaseModel,
        form: ModelForm,
        change: bool,
    ) -> None:
        """Reject a save that reparents obj into a project the user can't add to.

        See ProjectBasedPermissionMixin.save_model — same shape, resolving
        old/new project via get_project_from_obj() instead of a bare project
        attribute.
        """
        if change and not request.user.is_superuser:
            old_project = self.get_project_from_obj(
                self.model.objects.get(pk=obj.pk)
            )
            new_project = self.get_project_from_obj(obj)
            if (
                new_project is not None
                and new_project != old_project
                and not has_project_perm(request.user, "add", new_project)
                and not self.order_allows(request, "add", obj)
            ):
                msg = "You do not have permission to move this record into that project."
                raise PermissionDenied(msg)
        super().save_model(request, obj, form, change)


class HybridProjectPermissionMixin(VisibleChoicesMixin):
    """Mixin for models with both a direct project FK and an indirect one through location.

    For example, Sample which can have project or location.project.

    With order_access, the admin's records are samples that the assignees
    of an open order may view and change as well (#363). What they may
    change on the form is up to the admin class; deleting stays with the
    project.
    """

    order_access: bool = False

    def is_order_sample(
        self, request: AuthenticatedHttpRequest, obj: Model, action: str
    ) -> bool:
        """Return True if an open order lets the user *action* on sample *obj*."""
        return self.order_access and has_order_access(
            request.user,
            cast("Any", obj),
            action,
        )

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return objects accessible via either a direct or location-level project FK."""
        if request.user.is_superuser:
            return super().get_queryset(request)

        accessible_project_ids = accessible_projects(
            request.user,
        ).values_list("id", flat=True)
        qs = super().get_queryset(request)
        visible = Q(project_id__in=accessible_project_ids) | Q(
            location__project_id__in=accessible_project_ids
        )
        if self.order_access:
            visible |= Q(pk__in=order_sample_ids(request.user))
        return qs.filter(visible)

    def formfield_for_foreignkey(
        self,
        db_field: ForeignKey,
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField | None:
        """Scope the direct "project" field's choices to add_project-permitted projects.

        The indirect "location" field is scoped by SampleAdmin's own
        formfield_for_foreignkey override (field_data/admin.py) instead —
        Location isn't native to this app, and that override already exists.
        """
        if db_field.name == "project" and not request.user.is_superuser:
            kwargs["queryset"] = _project_scoped_queryset(
                request, self.model, "project", Project, "pk"
            )
        return explain_refused_project(
            super().formfield_for_foreignkey(db_field, request, **kwargs)
        )

    def has_add_permission(self, request: AuthenticatedHttpRequest) -> bool:
        """Allow add with add_project on a project, or with an open order.

        Through an order, the user adds subsamples of its samples.
        """
        if request.user.is_superuser:
            return True
        if not super().has_add_permission(request):
            return False
        if addable_projects(request.user).exists():
            return True
        return self.order_access and order_sample_ids(request.user).exists()

    project_paths: tuple[str, ...] = ("project", "location__project")

    def _get_project(self, obj: Model) -> Project | None:
        return resolve_project(obj, self.project_paths)

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow change when the user has change_project on the resolved project."""
        if obj is None:
            return super().has_change_permission(request, obj)
        if request.user.is_superuser:
            return True
        project = self._get_project(obj)
        if project:
            return super().has_change_permission(request, obj) and (
                has_project_perm(request.user, "change", project)
                or self.is_order_sample(request, obj, "change")
            )
        return super().has_change_permission(request, obj)

    def has_view_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow view when the user has view_project on the resolved project."""
        if obj is None:
            return super().has_view_permission(request, obj)
        if request.user.is_superuser:
            return True
        project = self._get_project(obj)
        if project:
            return super().has_view_permission(request, obj) and (
                has_project_perm(request.user, "view", project)
                or self.is_order_sample(request, obj, "view")
            )
        return super().has_view_permission(request, obj)

    def has_delete_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow delete when the user has delete_project on the resolved project."""
        if obj is None:
            return super().has_delete_permission(request, obj)
        if request.user.is_superuser:
            return True
        project = self._get_project(obj)
        if project:
            return super().has_delete_permission(
                request, obj
            ) and has_project_perm(request.user, "delete", project)
        return super().has_delete_permission(request, obj)

    def save_model(
        self,
        request: AuthenticatedHttpRequest,
        obj: BaseModel,
        form: ModelForm,
        change: bool,
    ) -> None:
        """Reject a save that reparents obj into a project the user can't add to.

        See ProjectBasedPermissionMixin.save_model — same shape, resolving
        old/new project via _get_project() instead of a bare project
        attribute.
        """
        if change and not request.user.is_superuser:
            old_project = self._get_project(self.model.objects.get(pk=obj.pk))
            new_project = self._get_project(obj)
            if (
                new_project is not None
                and new_project != old_project
                and not has_project_perm(request.user, "add", new_project)
            ):
                msg = "You do not have permission to move this record into that project."
                raise PermissionDenied(msg)
        super().save_model(request, obj, form, change)


class ProjectInlinePermissionMixin(_InlineBase):
    """Apply the project permissions to rows added or deleted in an inline.

    Django asks an inline only for the role's model permission; the parent's
    admin class checks the project for the parent, not for the rows below it.
    List this mixin before the inline class. Changing rows needs no check
    here, because the parent's form already requires change_project.
    """

    # Paths from the parent object to its project: a location or study area,
    # a layer, or a measurement.
    project_paths: tuple[str, ...] = (
        "project",
        "location__project",
        "sample__project",
    )

    def _parent_allows(
        self, request: AuthenticatedHttpRequest, action: str, obj: Model | None
    ) -> bool:
        """Return True if the user may *action* data in the parent's project.

        *obj* is the parent, or None on the parent's add form, where the
        project is not known yet and the parent's own checks decide.
        Without the project permission, an open order on the parent's
        sample allows it if the user created the parent.
        """
        if obj is None or request.user.is_superuser:
            return True
        project = resolve_project(obj, self.project_paths)
        if project is not None and has_project_perm(
            request.user, action, project
        ):
            return True
        # The rows of a measurement belong to it: whoever may change the
        # measurement through an open order may edit its rows (#363).
        return getattr(
            obj, "created_by_id", None
        ) == request.user.pk and has_order_access(
            request.user,
            cast("Any", getattr(obj, "sample", None)),
            "change",
            model=type(obj),
        )

    def has_add_permission(
        self, request: AuthenticatedHttpRequest, obj: Model | None
    ) -> bool:
        """Allow add when the user also has add_project on the parent's project."""
        return super().has_add_permission(request, obj) and (
            self._parent_allows(request, "add", obj)
        )

    def has_delete_permission(
        self, request: AuthenticatedHttpRequest, obj: Model | None = None
    ) -> bool:
        """Allow delete when the user also has delete_project on the parent's project."""
        return super().has_delete_permission(request, obj) and (
            self._parent_allows(request, "delete", obj)
        )


class ProjectScopedResourceMixin(_ResourceBase):
    """Apply the admin's project rules to each row of a table import.

    The admin's has_*_permission() methods and save_model() never run for an
    import, because rows are saved by the resource. Set project_path to the
    same lookup as the admin class. The import's `user` keyword comes from the
    admin views; code that calls import_data() without one (management
    commands, scripts) is not restricted.

    A PermissionDenied raised here becomes an error on that row, so the
    preview offers no confirm button, and the confirm step, which runs the
    import again, rolls back.
    """

    project_path: str = "project"

    def _project_of(self, instance: Model) -> Project | None:
        """Follow project_path from *instance* to its project, if it has one."""
        return resolve_project(instance, (self.project_path,))

    @staticmethod
    def _deny_without_perm(
        user: User | None,
        codename: str,
        instance: Model,
        project: Project | None,
        msg: str,
    ) -> None:
        """Raise PermissionDenied unless *user* may *codename* this record.

        Needs the role permission on the record's model and the project
        permission on *project*. No user means the import was started from
        code (a management command or script), not from the admin: that path
        stays unrestricted.
        """
        if user is None:
            return
        require_project_perm(
            user, codename, project, msg, model=type(instance)
        )

    def after_init_instance(
        self, instance: Model, new: bool, row: dict[str, Any], **kwargs: object
    ) -> None:
        """Check an existing record before any of its values get overwritten.

        Runs ahead of the import's diff, so that a refused row doesn't show
        the record's current values in the preview.
        """
        super().after_init_instance(instance, new, row, **kwargs)
        if new:
            return
        user = cast("User | None", kwargs.get("user"))
        msg = "You do not have permission to change this record."
        if (
            user is not None
            and not user.is_superuser
            and is_literature(instance)
        ):
            raise PermissionDenied(msg)
        self._deny_without_perm(
            user, "change", instance, self._project_of(instance), msg
        )

    def before_save_instance(
        self, instance: Model, row: dict[str, Any], **kwargs: object
    ) -> None:
        """Check the project that the row's values point the record at."""
        super().before_save_instance(instance, row, **kwargs)
        project = self._project_of(instance)
        if not instance._state.adding:
            stored = type(instance)._default_manager.get(pk=instance.pk)
            if self._project_of(stored) == project:
                return
        self._deny_without_perm(
            cast("User | None", kwargs.get("user")),
            "add",
            instance,
            project,
            "You do not have permission to add records to this project.",
        )
