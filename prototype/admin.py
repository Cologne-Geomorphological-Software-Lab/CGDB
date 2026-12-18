"""Django admin registrations and configuration for the prototype app."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.auth.admin import GroupAdmin as DjangoGroupAdmin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import Group, Permission, User
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import (
    BooleanRadioFilter,
    ChoicesDropdownFilter,
    RangeDateFilter,
    RelatedDropdownFilter,
)
from unfold.decorators import display

from .access import has_model_perm, sync_member_permissions
from .mixins import (
    AUDIT_READONLY_FIELDS,
    GuardianPermissionMixin,
    HideAuditFieldsOnAddMixin,
    VisibleChoicesMixin,
)
from .models import (
    Organisation,
    Project,
    ProjectUserObjectPermission,
    Researcher,
    ResearchGroup,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.db.models import ForeignKey, Model, QuerySet
    from django.forms import BaseFormSet, Field, ModelForm

    from .mixins import AuthenticatedHttpRequest
    from .models import BaseModel


class PermissionBasedModelAdmin(
    GuardianPermissionMixin,
    admin.ModelAdmin,
):
    """Base admin class with object-level Guardian permissions."""

    def has_add_permission(self, request: AuthenticatedHttpRequest) -> bool:
        """Allow add when the user holds the model-level add permission."""
        if request.user.is_superuser:
            return True
        add_perm = f"{self.opts.app_label}.add_{self.opts.model_name}"
        return request.user.has_perm(add_perm)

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


_PERMISSION_LABELS: dict[str, str] = {
    "view_project": "View data",
    "add_project": "Add data",
    "change_project": "Edit data",
    "delete_project": "Delete data",
}


class ProjectUserObjectPermissionInline(TabularInline):
    """Inline editor for per-user object permissions on a Project."""

    model = ProjectUserObjectPermission
    extra = 1
    tab = True
    verbose_name = "User Permission"
    verbose_name_plural = "User Permissions"
    autocomplete_fields = ["user"]
    fields = ["user", "permission", "permission_label"]
    readonly_fields = ["permission_label"]
    ordering = [
        "user__last_name",
        "user__first_name",
        "permission__codename",
    ]

    @display(description="Access level")
    def permission_label(self, obj: ProjectUserObjectPermission) -> str:
        """Return a human-readable access level label for the permission codename."""
        codename: str = obj.permission.codename
        return _PERMISSION_LABELS.get(codename, codename)

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return the queryset with user and permission pre-fetched."""
        return (
            super().get_queryset(request).select_related("user", "permission")
        )

    def formfield_for_foreignkey(
        self,
        db_field: ForeignKey,
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> Field | None:
        """Restrict the permission dropdown to project-level prototype permissions."""
        if db_field.name == "permission":
            kwargs["queryset"] = Permission.objects.filter(
                content_type__app_label="prototype",
                content_type__model="project",
            ).order_by("codename")
        return super().formfield_for_foreignkey(
            db_field,
            request,
            **kwargs,
        )

    def has_add_permission(
        self,
        request: AuthenticatedHttpRequest,
        _obj: Model | None = None,
    ) -> bool:
        """Allow add only for superusers."""
        return request.user.is_superuser

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        _obj: Model | None = None,
    ) -> bool:
        """Allow change only for superusers."""
        return request.user.is_superuser

    def has_delete_permission(
        self,
        request: AuthenticatedHttpRequest,
        _obj: Model | None = None,
    ) -> bool:
        """Allow delete only for superusers."""
        return request.user.is_superuser

    def has_view_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Allow view for superusers or users with change_project on the project."""
        return request.user.is_superuser or (
            obj is not None
            and request.user.has_perm("prototype.change_project", obj)
        )


class ResearchGroupAdmin(
    HideAuditFieldsOnAddMixin, PermissionBasedModelAdmin, ModelAdmin
):
    """Admin for ResearchGroup with object-level Guardian permissions."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["label", "head_of_group", "created_at"]
    search_fields = ["label"]
    list_filter = [("created_at", RangeDateFilter)]
    list_filter_sheet = False
    list_filter_submit = True
    readonly_fields = AUDIT_READONLY_FIELDS


class ResearcherAdminForm(forms.ModelForm):
    """Researcher form that takes empty names from the linked user.

    The family name is required on the model. The form relaxes that so a
    researcher with a login can be saved with the names of that login; one
    without a login still needs a family name.
    """

    class Meta:
        """All editable Researcher fields."""

        model = Researcher
        fields = "__all__"  # noqa: DJ007 — every editable field belongs on this form

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Make the family name optional in the form only."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        if "family_name" in self.fields:
            family_name = self.fields["family_name"]
            family_name.required = False
            family_name.help_text = "Taken from the linked user if left empty."

    def clean(self) -> dict[str, object]:
        """Fill empty name fields from the user, then require a family name."""
        cleaned = super().clean() or {}
        user = cleaned.get("user")
        if isinstance(user, User):
            if not cleaned.get("family_name"):
                cleaned["family_name"] = user.last_name.strip()
            if not cleaned.get("given_name"):
                cleaned["given_name"] = user.first_name.strip()
        if not cleaned.get("family_name"):
            self.add_error("family_name", "Enter a family name.")
        return cleaned


class ResearcherAdmin(
    HideAuditFieldsOnAddMixin, PermissionBasedModelAdmin, ModelAdmin
):
    """Admin for Researcher with object-level Guardian permissions."""

    form = ResearcherAdminForm
    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = [
        "display_researcher",
        "organisation",
        "academic_rank",
        "user",
    ]
    list_select_related = ["organisation", "user"]
    search_fields = [
        "family_name",
        "given_name",
        "email",
        "orcid",
        "user__username",
    ]
    list_filter = [
        ("academic_rank", ChoicesDropdownFilter),
        ("position", ChoicesDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    # Not "user": its autocomplete view needs view permission on User,
    # which the roles do not grant.
    autocomplete_fields = ["organisation"]
    fields = [
        ("given_name", "family_name"),
        ("email", "orcid"),
        "organisation",
        ("academic_rank", "position"),
        "user",
        *AUDIT_READONLY_FIELDS,
    ]
    # The "+" next to a researcher field (e.g. the project lead) opens this
    # admin as a popup. There a person is added in passing, so only what
    # identifies them is asked; the rest can be filled in later.
    popup_fields = [
        ("given_name", "family_name"),
        "position",
        "organisation",
    ]
    readonly_fields = AUDIT_READONLY_FIELDS

    def get_fields(
        self, request: AuthenticatedHttpRequest, obj: Model | None = None
    ) -> Sequence[str | Sequence[str]]:
        """Return the short field list when the form opens as an add popup."""
        if obj is None and IS_POPUP_VAR in request.GET:
            return self.popup_fields
        return super().get_fields(request, obj)

    @display(header=True, description="Researcher", ordering="family_name")
    def display_researcher(self, obj: Researcher) -> list:
        """Return a display triple of [full name, position, initials] for the Researcher."""
        initials = "".join(
            n[0].upper() for n in [obj.given_name, obj.family_name] if n
        )
        return [
            str(obj),
            obj.get_position_display() or "",  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor; no mypy-plugin support in basedpyright
            initials or "?",
        ]

    def save_model(
        self,
        request: AuthenticatedHttpRequest,
        obj: Researcher,
        form: ModelForm,
        change: bool,
    ) -> None:
        """Save, and warn when a new researcher's name already exists."""
        super().save_model(request, obj, form, change)
        if change:
            return
        same_name = (
            Researcher.objects.filter(
                family_name__iexact=obj.family_name,
                given_name__iexact=obj.given_name,
            )
            .exclude(pk=obj.pk)
            .count()
        )
        if same_name:
            messages.warning(
                request,
                f"{same_name} other researcher(s) already have the name "
                f'"{obj}". Check whether this is the same person.',
            )


class OrganisationAdmin(
    HideAuditFieldsOnAddMixin, PermissionBasedModelAdmin, ModelAdmin
):
    """Admin for Organisation: universities, labs and companies."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["name", "kind", "country"]
    list_filter = [("kind", ChoicesDropdownFilter)]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = ["name", "country"]
    readonly_fields = AUDIT_READONLY_FIELDS


class ProjectAdmin(
    HideAuditFieldsOnAddMixin,
    VisibleChoicesMixin,
    PermissionBasedModelAdmin,
    ModelAdmin,
):
    """Admin for Project with Guardian permissions and member permission syncing."""

    save_on_top = True
    change_form_show_cancel_button = True
    list_fullwidth = True
    compressed_fields = True
    warn_unsaved_form = True
    list_display = [
        "title",
        "label",
        "colored_status",
        "kind",
        "start_date",
        "public",
    ]
    search_fields = ["title", "label", "description"]
    readonly_fields = ["id", *AUDIT_READONLY_FIELDS]
    autocomplete_fields = [
        "principal_investigator",
        "associated_investigator",
        "research_group",
        "members",
    ]
    list_filter = [
        ("status", ChoicesDropdownFilter),
        ("kind", ChoicesDropdownFilter),
        ("start_date", RangeDateFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    inlines = [ProjectUserObjectPermissionInline]

    def has_change_permission(
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
    ) -> bool:
        """Require the role permission on top of the object permission.

        Every member holds change_project on the project, because it also
        covers the project's data. Editing the project itself includes its
        member list, so the role must allow it as well.
        """
        return super().has_change_permission(request, obj) and (
            obj is None or has_model_perm(request.user, "change", Project)
        )

    def save_related(
        self,
        request: AuthenticatedHttpRequest,
        form: ModelForm,
        formsets: list[BaseFormSet],
        change: bool,
    ) -> None:
        """Save related objects then sync Guardian permissions for project members."""
        super().save_related(request, form, formsets, change)
        self._sync_member_permissions(form.instance)
        self._warn_about_leads_without_access(request, form.instance)

    def _warn_about_leads_without_access(
        self, request: AuthenticatedHttpRequest, project: Project
    ) -> None:
        """Warn for each project lead who could log in but is no member.

        The lead field is metadata, so such a person cannot see the project.
        Leads without a user cannot log in anyway and get no warning.
        """
        leads = project.principal_investigator.filter(
            user__isnull=False
        ).exclude(user__in=project.members.all())
        for lead in leads:
            messages.warning(
                request,
                f"{lead} is entered as project lead but is not a member and "
                "has no access to this project.",
            )

    def _sync_member_permissions(self, project: Project) -> None:
        """Sync Guardian object-permissions to match the current members M2M.

        Called after save_related so that project.members already reflects the
        new state saved by the form. See prototype.access.sync_member_permissions.
        """
        sync_member_permissions(project)

    @display(
        label={
            "ACTIVE": "success",
            "COMPLETED": "info",
            "PAUSED": "warning",
            "CANCELLED": "danger",
        },
        description="Status",
    )
    def colored_status(self, obj: Project) -> str:
        """Return the project status string for the colored label display."""
        return obj.status

    fieldsets = (
        (
            "Project",
            {
                "classes": ["tab"],
                "fields": (
                    "id",
                    ("title", "label"),
                    "subtitle",
                    ("status", "public"),
                    "kind",
                    ("start_date", "deadline"),
                    "parent",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Team",
            {
                "classes": ["tab"],
                "fields": (
                    "principal_investigator",
                    "associated_investigator",
                    "research_group",
                    "members",
                ),
            },
        ),
        (
            "Description",
            {
                "classes": ["tab"],
                "fields": ("description",),
            },
        ),
    )


# ---------------------------------------------------------------------------
# Django Auth — User and Group
# ---------------------------------------------------------------------------


class GroupAdmin(DjangoGroupAdmin, ModelAdmin):
    """Unfold-styled admin for Django's built-in Group model."""

    list_fullwidth = True
    search_fields = ["name"]
    list_display = ["name"]
    filter_horizontal = ["permissions"]


class UserAdmin(DjangoUserAdmin, ModelAdmin):
    """Unfold-styled admin for Django's built-in User model."""

    compressed_fields = True
    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = [
        "username",
        "email",
        "first_name",
        "last_name",
        "is_staff",
        "is_active",
    ]
    search_fields = ["username", "first_name", "last_name", "email"]
    list_filter = [
        ("is_staff", BooleanRadioFilter),
        ("is_superuser", BooleanRadioFilter),
        ("is_active", BooleanRadioFilter),
        ("groups", RelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    readonly_fields = ["date_joined", "last_login"]
    autocomplete_fields = ["groups"]
    filter_horizontal = ["user_permissions"]
    fieldsets = (
        (
            "Account",
            {
                "classes": ["tab"],
                "fields": (
                    "username",
                    ("first_name", "last_name"),
                    "email",
                    ("is_active", "is_staff", "is_superuser"),
                    ("date_joined", "last_login"),
                ),
            },
        ),
        (
            "Password",
            {
                "classes": ["tab"],
                "fields": ("password",),
            },
        ),
        (
            "Groups",
            {
                "classes": ["tab"],
                "description": (
                    "Assign pre-built permission groups. "
                    "Use the management command 'create_permission_groups' to create them."
                ),
                "fields": ("groups",),
            },
        ),
        (
            "Individual Permissions",
            {
                "classes": ["tab"],
                "description": "Only use this for permissions not covered by a group.",
                "fields": ("user_permissions",),
            },
        ),
    )


admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.register(User, UserAdmin)
admin.site.register(Group, GroupAdmin)

# ---------------------------------------------------------------------------
# API Token admin (unfold design)
# ---------------------------------------------------------------------------

from rest_framework.authtoken.admin import TokenAdmin  # noqa: E402
from rest_framework.authtoken.models import TokenProxy  # noqa: E402

admin.site.unregister(TokenProxy)


@admin.register(TokenProxy)
class AuthTokenAdmin(TokenAdmin, ModelAdmin):
    """Unfold-styled admin for DRF auth tokens.

    Superuser-only: this admin displays every user's plaintext bearer token
    in the changelist. The sidebar already hides it from non-superusers
    (see UNFOLD["SIDEBAR"] in unfold_settings.py), but that's UI-only --
    without these overrides, any staff user granted view/change permission
    on TokenProxy (e.g. accidentally, via Django's standard per-app user
    permissions widget) would get full API-impersonation access to every
    user's token.

    TokenAdmin comes first in the MRO because TokenProxy.pk is the user id,
    while the concrete Token is keyed on `key`. Its changelist, get_object()
    and `actions = None` keep URLs and object lookup on the user id.
    """

    list_fullwidth = True
    list_display = ("key", "user", "created")
    list_filter = ()
    fields = ("user",)
    ordering = ("-created",)

    def has_module_perms(self, request: AuthenticatedHttpRequest) -> bool:
        """Grant module-level access to superusers only."""
        return request.user.is_superuser

    def has_view_permission(
        self, request: AuthenticatedHttpRequest, _obj: object = None
    ) -> bool:
        """Grant view permission to superusers only."""
        return request.user.is_superuser

    def has_add_permission(self, request: AuthenticatedHttpRequest) -> bool:
        """Grant add permission to superusers only."""
        return request.user.is_superuser

    def has_change_permission(
        self, request: AuthenticatedHttpRequest, _obj: object = None
    ) -> bool:
        """Grant change permission to superusers only."""
        return request.user.is_superuser

    def has_delete_permission(
        self, request: AuthenticatedHttpRequest, _obj: object = None
    ) -> bool:
        """Grant delete permission to superusers only."""
        return request.user.is_superuser


# ---------------------------------------------------------------------------
# CGDB models
# ---------------------------------------------------------------------------

admin.site.register(ResearchGroup, ResearchGroupAdmin)
admin.site.register(Organisation, OrganisationAdmin)
admin.site.register(Researcher, ResearcherAdmin)
admin.site.register(Project, ProjectAdmin)
