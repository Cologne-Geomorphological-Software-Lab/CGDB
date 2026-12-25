"""Django admin configuration for field_data models."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from django import forms as django_forms
from django.apps import apps
from django.contrib import messages
from django.contrib.admin import ActionLocation, SimpleListFilter
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.contrib.gis import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html_join
from import_export.admin import ExportMixin, ImportExportMixin
from unfold.admin import (
    GenericTabularInline,
    ModelAdmin,
    StackedInline,
    TabularInline,
)
from unfold.contrib.filters.admin import (
    BooleanRadioFilter,
    ChoicesDropdownFilter,
    DropdownFilter,
    RangeDateFilter,
    RelatedDropdownFilter,
)
from unfold.decorators import display

from logistics.custody_admin import (
    STORAGE_PATH,
    CustodyActionsMixin,
    CustodyHistoryInline,
    StorageLocationFilter,
    custody_history_table,
)
from logistics.models import CustodyEvent
from logistics.order_admin import AddToOrderMixin
from prototype.access import scope_to_accessible_projects
from prototype.filters import VisibleRelatedDropdownFilter
from prototype.imports import ImportFeedbackMixin
from prototype.mixins import (
    AUDIT_READONLY_FIELDS,
    HideAuditFieldsOnAddMixin,
    HybridProjectPermissionMixin,
    NestedProjectPermissionMixin,
    ProjectBasedPermissionMixin,
    ProjectInlinePermissionMixin,
    _project_scoped_queryset,
)
from prototype.models import Project

from .analyses import (
    ANALYSIS_TYPES,
    analyses_of,
    annotate_analyses,
    with_raw_data_missing,
    without_analyses,
)
from .consistency import move_sample_with_subsamples, split_core_section
from .models import (
    _SRID_WGS84,
    _UTM_N_SRID_MIN,
    _UTM_S_SRID_MIN,
    Campaign,
    CoreSection,
    Country,
    DrillingMethod,
    ExposureType,
    FieldPhoto,
    Layer,
    Location,
    Province,
    Sample,
    SampleType,
    Site,
    StudyArea,
    Tag,
    Transect,
    _validate_coord_bounds,
    open_campaigns,
)
from .order_access_admin import SampleOrderAccessMixin
from .resources import (
    CountryResource,
    ExposureTypeResource,
    LocationResource,
    ProvinceResource,
    SampleTypeResource,
    SiteResource,
)

if TYPE_CHECKING:
    import tablib
    from django.contrib.admin import ModelAdmin as DjangoModelAdmin
    from django.db.models import ForeignKey, ManyToManyField, QuerySet
    from django.forms import ModelChoiceField, ModelMultipleChoiceField
    from django.http import HttpRequest, HttpResponse
    from django.utils.safestring import SafeString
    from import_export.results import Result

    from prototype.mixins import AuthenticatedHttpRequest

    _AdminBase = DjangoModelAdmin[Any]
else:
    _AdminBase = object


class FieldPhotoTabularInline(
    ProjectInlinePermissionMixin, GenericTabularInline
):
    """Generic tabular inline for FieldPhoto records attached to any model.

    FieldPhoto.file lives in protected storage, so the widget's "Currently"
    link already points at the permission-checked download view.
    """

    model = FieldPhoto
    tab = True
    extra = 0
    fields = [
        "file",
        "caption",
        "taken_at",
    ]


class CoreSectionCustodyInline(CustodyHistoryInline):
    """Custody history of a core section (#360)."""

    fk_name = "core_section"


class SampleTabularInline(ProjectInlinePermissionMixin, TabularInline):
    """Tabular inline for Sample records nested under a Location."""

    model = Sample
    tab = True
    extra = 0
    show_change_link = True
    fields = [
        "identifier",
        "depth_top",
        "depth_bottom",
        "type",
        "description",
    ]


class SiteStackedInline(ProjectInlinePermissionMixin, StackedInline):
    """Stacked inline for Site records nested under a StudyArea."""

    model = Site
    tab = True
    fields = [
        "label",
    ]
    extra = 0


class LayerStackedInline(ProjectInlinePermissionMixin, StackedInline):
    """Stacked inline for Layer records nested under a Location."""

    model = Layer
    tab = True
    extra = 0
    show_change_link = True
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("identifier", "token"),
                    ("depth_top", "depth_bottom"),
                ),
            },
        ),
        (
            "Properties",
            {
                "fields": (
                    ("structure", "fine_soil_field"),
                    ("calcite", "secondary_calcite"),
                ),
            },
        ),
        (
            "Munsell Color",
            {
                "description": (
                    "Munsell notation: e.g. 7.5YR 4/6 → hue_value=7.5, hue=YR, value=4, chroma=6. "
                    "Step size for all numeric fields: 0.5."
                ),
                "fields": (
                    ("munsell_hue_value", "munsell_hue"),
                    ("munsell_value", "munsell_chroma"),
                ),
            },
        ),
    )


class CountryAdmin(
    ImportFeedbackMixin,
    ImportExportMixin,
    ModelAdmin,
    admin.GISModelAdmin,  # type: ignore[type-arg]
):
    """Admin interface for Country records."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    resource_classes = [CountryResource]
    list_display = ["name", "iso_code"]
    search_fields = ["name", "iso_code"]
    ordering = ["name"]
    list_filter_sheet = False
    list_filter_submit = True


class ProvinceAdmin(
    ImportFeedbackMixin,
    ImportExportMixin,
    ModelAdmin,
    admin.GISModelAdmin,  # type: ignore[type-arg]
):
    """Admin interface for Province records."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    resource_classes = [ProvinceResource]
    list_display = ["name", "country"]
    search_fields = ["name", "country__name"]
    ordering = ["name"]
    list_filter = [("country", RelatedDropdownFilter)]
    list_filter_sheet = False
    list_filter_submit = True

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Province]:
        """select_related('country') — list_display renders it per row."""
        return super().get_queryset(request).select_related("country")


class ExposureTypeAdmin(ImportFeedbackMixin, ImportExportMixin, ModelAdmin):
    """Admin interface for ExposureType records."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    resource_classes = [ExposureTypeResource]
    list_display = [
        "name_en",
        "name_ger",
        "main_type",
    ]
    list_filter = [
        (
            "main_type",
            ChoicesDropdownFilter,
        ),
    ]
    list_filter_sheet = False
    list_filter_submit = True


class DrillingMethodAdmin(HideAuditFieldsOnAddMixin, ModelAdmin):
    """Admin for drilling methods; every role views, superusers edit."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["name_en", "name_ger", "abbreviation", "liner_possible"]
    list_filter = [("liner_possible", BooleanRadioFilter)]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = ["name_en", "name_ger", "abbreviation"]
    readonly_fields = AUDIT_READONLY_FIELDS


class HasCoreSectionsFilter(SimpleListFilter):
    """Filter locations by whether core material is kept."""

    title = "core material kept"
    parameter_name = "has_core_sections"

    def lookups(
        self,
        request: object,  # noqa: ARG002 — signature fixed by SimpleListFilter
        model_admin: object,  # noqa: ARG002 — see above
    ) -> list[tuple[str, str]]:
        """Offer yes and no."""
        return [("yes", "Yes"), ("no", "No")]

    def queryset(
        self,
        request: object,  # noqa: ARG002 — signature fixed by SimpleListFilter
        queryset: QuerySet[Any],
    ) -> QuerySet[Any]:
        """Keep locations with or without core sections."""
        if self.value() == "yes":
            return queryset.filter(has_core_sections=True)
        if self.value() == "no":
            return queryset.filter(has_core_sections=False)
        return queryset


class HasSamplesFilter(SimpleListFilter):
    """Filter locations by whether samples are recorded there (#367)."""

    title = "samples taken"
    parameter_name = "has_samples"

    def lookups(
        self,
        request: object,  # noqa: ARG002 — signature fixed by SimpleListFilter
        model_admin: object,  # noqa: ARG002 — see above
    ) -> list[tuple[str, str]]:
        """Offer yes and no."""
        return [("yes", "Yes"), ("no", "No")]

    def queryset(
        self,
        request: object,  # noqa: ARG002 — signature fixed by SimpleListFilter
        queryset: QuerySet[Any],
    ) -> QuerySet[Any]:
        """Keep locations with or without recorded samples."""
        if self.value() == "yes":
            return queryset.filter(has_samples=True)
        if self.value() == "no":
            return queryset.filter(has_samples=False)
        return queryset


class BulkTagForm(django_forms.Form):
    """Form used on the intermediate bulk-tag-action page."""

    tags = django_forms.ModelMultipleChoiceField(
        queryset=Tag.objects.none(),
        widget=django_forms.CheckboxSelectMultiple,
        required=False,
        label="Tags",
    )

    def __init__(
        self, tag_qs: object, *args: object, **kwargs: object
    ) -> None:
        """Bind the tag queryset to the tags field."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.fields["tags"].queryset = tag_qs  # type: ignore[attr-defined]


class BulkTagActionMixin(_AdminBase):
    """Admin mixin that adds add/remove bulk tag actions."""

    actions = ["add_tags_to_selected", "remove_tags_from_selected"]

    def get_actions(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        action_location: ActionLocation = ActionLocation.CHANGE_LIST,
    ) -> dict[str, Any]:
        """Offer the tag actions only with the model-level change permission.

        Removing an action here also makes Django refuse a POST that names
        it. Each selected record is checked again in _changeable().
        """
        actions = super().get_actions(request, action_location)
        opts = self.model._meta
        if not request.user.has_perm(
            f"{opts.app_label}.change_{opts.model_name}"
        ):
            actions.pop("add_tags_to_selected", None)
            actions.pop("remove_tags_from_selected", None)
        return actions

    def _changeable(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Any]
    ) -> QuerySet[Any]:
        """Narrow *queryset* to the records the user may change."""
        if request.user.is_superuser:
            return queryset
        return queryset.filter(
            pk__in=[
                obj.pk
                for obj in queryset
                if self.has_change_permission(request, obj)
            ]
        )

    def _bulk_write_tags(
        self, queryset: QuerySet[Any], tags: list[Tag], verb: str
    ) -> None:
        """Add/remove *tags* on every object in *queryset* in bulk.

        Writes directly through the "tags" M2M's auto-generated through
        model instead of looping `obj.tags.add(*tags)`/`.remove(*tags)`
        once per selected object — the loop issued one M2M query (or more)
        per object, O(N) round-trips for an N-object admin selection.
        Field names (self_field/tag_field) are derived from the M2M field
        itself so this works for every model that includes this mixin
        (Location/Sample/Site/Layer all define their own "tags" field).
        """
        m2m_field = self.model._meta.get_field("tags")
        through = m2m_field.remote_field.through
        self_field = m2m_field.m2m_field_name()
        tag_field = m2m_field.m2m_reverse_field_name()
        if verb == "add":
            through.objects.bulk_create(
                [
                    through(**{self_field: obj, tag_field: tag})
                    for obj in queryset
                    for tag in tags
                ],
                ignore_conflicts=True,
            )
        else:
            through.objects.filter(
                **{f"{self_field}__in": queryset, f"{tag_field}__in": tags}
            ).delete()

    def _bulk_tag_action(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        action_name: str,
        verb: str,
    ) -> HttpResponse | None:
        from django.template.response import TemplateResponse

        selected_count = queryset.count()
        queryset = self._changeable(request, queryset)
        count = queryset.count()
        skipped = selected_count - count
        if not count:
            self.message_user(
                request,
                "You have no permission to change the selected records.",
                messages.WARNING,
            )
            return None

        ct = ContentType.objects.get_for_model(self.model)
        project_ids = queryset.values_list("project", flat=True).distinct()
        tag_qs = Tag.objects.filter(content_type=ct, project__in=project_ids)

        if "_apply_tag_action" in request.POST:
            form = BulkTagForm(tag_qs, request.POST)
            if form.is_valid():
                selected_tags = list(form.cleaned_data["tags"])
                self._bulk_write_tags(queryset, selected_tags, verb)
                past = "added to" if verb == "add" else "removed from"
                # The bulk writes bypass the model and its signals, so without
                # this the change would leave no trace in the history.
                words = ", ".join(tag.word for tag in selected_tags)
                LogEntry.objects.log_actions(
                    request.user.pk,
                    queryset,
                    CHANGE,
                    change_message=f"Tags {past} record: {words}",
                )
                self.message_user(
                    request,
                    f"Tags {past} {count} record(s).",
                    messages.SUCCESS,
                )
                if skipped:
                    self.message_user(
                        request,
                        f"{skipped} selected record(s) skipped: "
                        "no permission to change them.",
                        messages.WARNING,
                    )
                return None
        else:
            form = BulkTagForm(tag_qs)

        return TemplateResponse(
            request,
            "admin/field_data/bulk_tag_action.html",
            {
                **self.admin_site.each_context(request),
                "title": "Add tags" if verb == "add" else "Remove tags",
                "queryset": queryset,
                "action_name": action_name,
                "verb": verb,
                "form": form,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "opts": self.model._meta,
                "media": self.media,
            },
        )

    @admin.action(description="Add tags to selected")
    def add_tags_to_selected(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
    ) -> HttpResponse | None:
        """Open an intermediate page to add tags to all selected records."""
        return self._bulk_tag_action(
            request, queryset, "add_tags_to_selected", "add"
        )

    @admin.action(description="Remove tags from selected")
    def remove_tags_from_selected(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
    ) -> HttpResponse | None:
        """Open an intermediate page to remove tags from all selected records."""
        return self._bulk_tag_action(
            request, queryset, "remove_tags_from_selected", "remove"
        )


class TagFilterMixin(_AdminBase):
    """Restrict the tags M2M dropdown to the current model's content type and project.

    The restricted queryset is also what the form validates against, so a
    crafted POST with a tag of another model is rejected server-side, not
    only hidden in the dropdown (#251). The project is read through the
    admin's ``project_path`` (``"project"`` when the admin sets none), so
    models that reach their project through a relation, such as Layer via
    its location, work too.
    """

    def formfield_for_manytomany(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        db_field: ManyToManyField[Any, Any],
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelMultipleChoiceField[Any] | None:
        """Filter tag choices to the current model's content type and project."""
        if db_field.name == "tags":
            ct = ContentType.objects.get_for_model(self.model)
            qs = scope_to_accessible_projects(
                request.user, Tag.objects.filter(content_type=ct)
            )
            object_id = (
                request.resolver_match.kwargs.get("object_id")
                if request.resolver_match
                else None
            )
            if object_id:
                try:
                    project = self.model.objects.values_list(
                        getattr(self, "project_path", "project"),
                        flat=True,
                    ).get(pk=object_id)
                    if project:
                        qs = qs.filter(project=project)
                except self.model.DoesNotExist:
                    pass
            kwargs["queryset"] = qs
        return super().formfield_for_manytomany(db_field, request, **kwargs)


def _srid_choices() -> list[tuple[int, str]]:
    _utm_n_base = _UTM_N_SRID_MIN - 1
    _utm_s_base = _UTM_S_SRID_MIN - 1
    return [
        (_SRID_WGS84, f"EPSG:{_SRID_WGS84} — WGS-84 (decimal degrees)"),
        *[
            (_utm_n_base + z, f"EPSG:{_utm_n_base + z} — UTM Zone {z}N")
            for z in range(1, 61)
        ],
        *[
            (_utm_s_base + z, f"EPSG:{_utm_s_base + z} — UTM Zone {z}S")
            for z in range(1, 61)
        ],
    ]


class CoreSectionTabularInline(ProjectInlinePermissionMixin, TabularInline):
    """Core sections on a borehole's page."""

    model = CoreSection
    fk_name = "location"
    tab = True
    extra = 0
    show_change_link = True
    fields = ["identifier", "half", "depth_top", "depth_bottom", "note"]
    readonly_fields = ["half"]


class LocationAdminForm(django_forms.ModelForm):  # type: ignore[type-arg]
    """ModelForm for Location with a SRID dropdown instead of a raw integer field."""

    srid = django_forms.TypedChoiceField(
        choices=_srid_choices(),
        coerce=int,
        initial=_SRID_WGS84,
        label="CRS (SRID)",
        help_text=(
            "EPSG code — e.g. 4326 (WGS-84 decimal degrees), "
            "32632 (UTM zone 32N), 32633 (UTM zone 33N)."
        ),
    )

    class Meta:
        """Metadata for LocationAdminForm."""

        model = Location
        fields = "__all__"  # noqa: DJ007 — admin form; fieldsets control visibility

    def clean(self) -> dict[str, Any]:
        """Validate coordinate ranges against the selected CRS."""
        cleaned_data: dict[str, Any] = super().clean() or {}
        easting: float | None = cleaned_data.get("easting")
        northing: float | None = cleaned_data.get("northing")
        srid: int = cleaned_data.get("srid", _SRID_WGS84)
        if easting is None or northing is None:
            return cleaned_data
        errors: dict[str, str] = {}
        _validate_coord_bounds(errors, easting, northing, srid)
        if errors:
            raise django_forms.ValidationError(errors)
        return cleaned_data


class LocationAdmin(
    HideAuditFieldsOnAddMixin,
    BulkTagActionMixin,
    TagFilterMixin,
    ImportFeedbackMixin,
    ImportExportMixin,
    ProjectBasedPermissionMixin,
    ModelAdmin,
):
    """Admin interface for Location records with export and project-based permissions."""

    form = LocationAdminForm

    save_on_top = True
    change_form_show_cancel_button = True
    list_fullwidth = True
    warn_unsaved_form = True
    list_per_page = 20
    resource_classes = [LocationResource]
    readonly_fields = [
        "id",
        "location",
        *AUDIT_READONLY_FIELDS,
        "map_preview",
    ]

    list_display = [
        "identifier",
        "colored_data_source",
        "colored_location_type",
        "project",
        "reference",
        "campaign",
        "date_of_record",
        "has_samples",
        "has_core_sections",
    ]
    autocomplete_fields = ["project", "reference", "campaign", "tags"]
    list_filter = [
        (
            "location_type",
            ChoicesDropdownFilter,
        ),
        (
            "data_source",
            ChoicesDropdownFilter,
        ),
        (
            "project",
            VisibleRelatedDropdownFilter,
        ),
        (
            "reference",
            RelatedDropdownFilter,
        ),
        (
            "campaign",
            VisibleRelatedDropdownFilter,
        ),
        (
            "date_of_record",
            RangeDateFilter,
        ),
        ("drilling_method", RelatedDropdownFilter),
        HasSamplesFilter,
        HasCoreSectionsFilter,
    ]
    list_filter_sheet = False
    list_filter_submit = True

    inlines = [
        LayerStackedInline,
        CoreSectionTabularInline,
        SampleTabularInline,
        FieldPhotoTabularInline,
    ]

    def get_inlines(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest, obj: Location | None
    ) -> list[Any]:
        """Show core sections only on boreholes."""
        inlines = list(super().get_inlines(request, obj))
        if obj is None or not obj.is_borehole:
            inlines.remove(CoreSectionTabularInline)
        return inlines

    @display(description="Samples taken", boolean=True)
    def has_samples(self, obj: Location) -> bool:
        """Whether samples of this location are recorded (#367)."""
        return bool(getattr(obj, "has_samples", False))

    @display(description="Core kept", boolean=True)
    def has_core_sections(self, obj: Location) -> bool:
        """Whether core material of this location is kept."""
        return bool(getattr(obj, "has_core_sections", False))

    search_fields = ["identifier", "campaign__label"]

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Offer a sample only the locations of its chosen project.

        The sample form's script adds the chosen project to the
        autocomplete request (#270). Sample.clean() still checks that
        location and project agree.
        """
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        project = request.GET.get("project", "")
        if (
            project.isdigit()
            and request.GET.get("model_name") == "sample"
            and request.GET.get("field_name") == "location"
        ):
            queryset = queryset.filter(project_id=int(project))
        return _ordered(queryset, "identifier", "pk"), may_have_duplicates

    @display(
        label={"internal": "success", "literature": "info"},
        description="Data Source",
    )
    def colored_data_source(self, obj: Location) -> str:
        """Return the data source value for colour-coded display."""
        return obj.data_source

    @display(
        label={
            "sampling_location": "info",
            "camp": "warning",
            "road_access": "warning",
            "infrastructure": "warning",
            "weather_station": "success",
            "survey_point": "success",
            "observation": "success",
            "other": "danger",
        },
        description="Type",
    )
    def colored_location_type(self, obj: Location) -> str:
        """Return the location type display value for colour-coded display."""
        return obj.get_location_type_display() or "—"  # pyright: ignore[reportAttributeAccessIssue]

    def map_preview(self, obj: Location) -> str:
        """Render a satellite preview map that reacts to easting/northing changes."""
        from django.utils.safestring import mark_safe
        from django_vite.core.asset_loader import DjangoViteAssetLoader

        if not obj.pk or obj.location is None:
            return "Enter easting and northing, then save to see a satellite preview."
        lon = obj.location.x
        lat = obj.location.y
        # generate_vite_asset is the same call django-vite's {% vite_asset %}
        # template tag makes internally; called directly here since this
        # widget is built from a plain string, not a rendered template.
        asset_tags = DjangoViteAssetLoader.instance().generate_vite_asset(
            "src/adminLocationPreview.js"
        )
        html = (
            f'<div class="cgdb-loc-preview" data-lon="{lon}" data-lat="{lat}" '
            'style="width:100%;height:300px;border-radius:4px;margin-top:4px;">'
            f"</div>\n{asset_tags}"
        )
        return mark_safe(html)  # noqa: S308  # nosec B703 B308 — interpolates only floats (lon/lat) via generate_vite_asset's own manifest-driven URLs; no user-controlled strings

    map_preview.short_description = "Map preview (satellite)"  # type: ignore[attr-defined]

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Location]:
        """Return queryset with related records, has_samples and has_core_sections.

        has_samples counts every recorded sample, whoever can see it: it is
        a fact about the location and replaces the hand-entered `sampling`
        (#367). has_core_sections says whether core material is kept. It is
        independent of `liner`: a lined borehole may have no kept material
        and an open sampler's material may be kept in trays (#359).
        """
        queryset: QuerySet[Location] = (
            super()
            .get_queryset(request)
            .select_related("project", "campaign", "reference")
            .annotate(
                has_samples=Exists(
                    Sample.objects.filter(location=OuterRef("pk"))
                ),
                has_core_sections=Exists(
                    CoreSection.objects.filter(location=OuterRef("pk"))
                ),
            )
        )
        return queryset

    def process_dataset(
        self,
        dataset: tablib.Dataset,
        form: Any,  # noqa: ANN401  # import-export's form
        request: HttpRequest,
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> Result:
        """Import the confirmed file; warn once if it has a sampling column.

        LocationResource ignores the column (#367).
        """
        result = super().process_dataset(dataset, form, request, **kwargs)
        headers = {str(h).strip() for h in (dataset.headers or [])}
        if "sampling" in headers:
            messages.warning(
                request,
                'The column "sampling" was ignored. Whether samples were'
                " taken now follows from the recorded samples; the column"
                " will be removed in 3.0.0.",
            )
        return result

    fieldsets = (
        (
            "Identification",
            {
                "classes": ["tab"],
                "fields": (
                    "id",
                    ("identifier", "data_source"),
                    ("location_type", "exposure_type"),
                    ("project", "reference"),
                    ("campaign", "date_of_record"),
                    "processor",
                    "tags",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Coordinates",
            {
                "classes": ["tab"],
                "fields": (
                    ("easting", "northing"),
                    ("altitude", "srid"),
                    ("gps_accuracy", "positioning_method"),
                    "location",
                    "map_preview",
                ),
            },
        ),
        (
            "Field Setting",
            {
                "classes": ["tab"],
                "fields": (
                    ("study_site", "transect"),
                    ("drilling_method", "liner"),
                ),
            },
        ),
        (
            "Topography",
            {
                "classes": ["tab"],
                "fields": (
                    ("gradient_upslope", "gradient_downslope"),
                    "slope_aspect",
                    "relief_description",
                ),
            },
        ),
        (
            "Weather",
            {
                "classes": ["tab"],
                "fields": (
                    ("current_weather_conditions", "past_weather_conditions"),
                ),
            },
        ),
    )


class StudyAreaAdmin(
    HideAuditFieldsOnAddMixin,
    ExportMixin,
    ProjectBasedPermissionMixin,
    ModelAdmin,
    admin.GISModelAdmin,  # type: ignore[type-arg]
):
    """Admin interface for StudyArea records with export and project-based permissions."""

    save_on_top = True
    change_form_show_cancel_button = True
    list_fullwidth = True
    warn_unsaved_form = True
    readonly_fields = ["id", *AUDIT_READONLY_FIELDS]
    list_display = [
        "label",
        "project",
        "province",
        "climate_koeppen",
        "ecozone_schultz",
    ]
    search_fields = ["label", "project__title"]
    autocomplete_fields = ["project"]
    list_filter = [
        ("climate_koeppen", ChoicesDropdownFilter),
        ("ecozone_schultz", ChoicesDropdownFilter),
        ("project", VisibleRelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    inlines = [SiteStackedInline]

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[StudyArea]:
        """Return queryset with related project and province pre-fetched.

        Avoids one extra query per FK column per row on the changelist —
        list_display includes both.
        """
        return (
            super().get_queryset(request).select_related("project", "province")
        )

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Page the autocomplete through a fixed order (#215)."""
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        return _ordered(queryset, "label", "pk"), may_have_duplicates

    fieldsets = (
        (
            "Study Area",
            {
                "classes": ["tab"],
                "fields": (
                    "id",
                    ("label", "project"),
                    "province",
                    ("climate_koeppen", "ecozone_schultz"),
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Geometry",
            {
                "classes": ["tab"],
                "fields": ("geometry",),
            },
        ),
    )


class SiteAdmin(
    ImportFeedbackMixin,
    ImportExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin interface for Site records with nested project permissions.

    Site has no geometry field (label/study_area/tags only) — the GIS admin
    mixin this class used to carry was dead weight left over from an earlier
    iteration of the model.
    """

    change_form_show_cancel_button = True
    list_fullwidth = True
    resource_classes = [SiteResource]
    project_path = "study_area__project"
    list_display = [
        "label",
        "study_area",
    ]
    search_fields = ["label", "study_area__label"]
    list_filter = [
        ("study_area", VisibleRelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Site]:
        """Return queryset with related study_area pre-fetched."""
        return super().get_queryset(request).select_related("study_area")

    fieldsets = (
        (
            "Data",
            {
                "fields": (
                    "label",
                    "study_area",
                ),
            },
        ),
    )


class CampaignAdminForm(django_forms.ModelForm):  # type: ignore[type-arg]
    """Checks the participating projects of a campaign (#368).

    Many-to-many fields are saved after the model, so these checks live in
    the form rather than in Campaign.clean().
    """

    class Meta:
        """Metadata for CampaignAdminForm."""

        model = Campaign
        fields = "__all__"  # noqa: DJ007 — admin form; fieldsets control visibility

    def clean(self) -> dict[str, Any]:
        """Keep the lead out of the list and every project in use covered.

        A project whose locations or transects use the campaign must stay
        the lead or participating, also when the lead project changes.
        """
        cleaned_data: dict[str, Any] = super().clean() or {}
        lead: Project | None = cleaned_data.get("project")
        participating: QuerySet[Project] | None = cleaned_data.get(
            "participating_projects"
        )
        if lead is None or participating is None:
            return cleaned_data
        if lead in participating:
            self.add_error(
                "participating_projects",
                "The lead project cannot also be a participating project.",
            )
            return cleaned_data
        if self.instance.pk is None:
            return cleaned_data
        in_use = set(
            Location.objects.filter(
                campaign=self.instance, project__isnull=False
            ).values_list("project_id", flat=True)
        ) | set(
            Transect.objects.filter(
                campaign=self.instance, study_area__isnull=False
            ).values_list("study_area__project_id", flat=True)
        )
        missing = in_use - {
            lead.pk,
            *participating.values_list("pk", flat=True),
        }
        if missing:
            labels = ", ".join(
                sorted(
                    Project.objects.filter(pk__in=missing).values_list(
                        "label", flat=True
                    )
                )
            )
            self.add_error(
                "participating_projects",
                f"Locations or transects of {labels} use this campaign. Keep"
                " the project as lead or participating, or give those"
                " records another campaign first.",
            )
        return cleaned_data


class CampaignAdmin(
    HideAuditFieldsOnAddMixin,
    ExportMixin,
    ProjectBasedPermissionMixin,
    ModelAdmin,
):
    """Admin interface for Campaign records with export and project-based permissions."""

    form = CampaignAdminForm
    save_on_top = True
    change_form_show_cancel_button = True
    list_fullwidth = True
    warn_unsaved_form = True
    list_per_page = 20
    readonly_fields = ["id", *AUDIT_READONLY_FIELDS]
    list_display = [
        "label",
        "project",
        "date_start",
        "date_end",
        "destination_country",
        "colored_season",
    ]
    search_fields = ["label", "project__title"]
    autocomplete_fields = ["project", "participating_projects", "study_areas"]
    list_filter = [
        ("project", VisibleRelatedDropdownFilter),
        ("date_start", RangeDateFilter),
        ("date_end", RangeDateFilter),
        ("destination_country", RelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Campaign]:
        """Return queryset with related project and destination_country pre-fetched."""
        return (
            super()
            .get_queryset(request)
            .select_related("project", "destination_country")
        )

    def visible_to_projects(self, project_ids: QuerySet[Any]) -> Q:
        """Campaigns led by or shared with these projects (#368)."""
        return open_campaigns(project_ids)

    def has_view_permission(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        obj: Campaign | None = None,
    ) -> bool:
        """Members of a participating project may view the campaign too.

        Changing and deleting it still need the right on the lead project.
        """
        if super().has_view_permission(request, obj):
            return True
        return (
            obj is not None
            and super().has_view_permission(request, None)
            and self.get_queryset(request).filter(pk=obj.pk).exists()
        )

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Page the autocomplete through a fixed order (#215)."""
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        return _ordered(queryset, "label", "pk"), may_have_duplicates

    @display(
        label={
            "SP": "info",
            "SU": "warning",
            "AU": "danger",
            "WI": "default",
            "WS": "info",
            "DS": "warning",
            "NS": "default",
        },
        description="Season",
    )
    def colored_season(self, obj: Campaign) -> str:
        """Return the season value for colour-coded display."""
        return obj.season or ""

    fieldsets = (
        (
            "Campaign",
            {
                "classes": ["tab"],
                "fields": (
                    "id",
                    ("label", "project"),
                    "participating_projects",
                    ("date_start", "date_end"),
                    ("destination_country", "season"),
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Study Areas",
            {
                "classes": ["tab"],
                "fields": ("study_areas",),
            },
        ),
    )


REFUSED_LOCATION = (
    "You may not add samples to this location. Choose a location of a"
    " project in which you may add data."
)


def _ordered(queryset: QuerySet[Any], *fields: str) -> QuerySet[Any]:
    """Order an unordered autocomplete queryset by *fields*.

    The autocomplete pages through the queryset, 20 hits a page; unordered,
    a hit could appear on two pages or on none (#428). A change list orders
    its queryset itself afterwards, so its order stays as it was.
    """
    return queryset if queryset.ordered else queryset.order_by(*fields)


def _sample_autocomplete_source(
    request: AuthenticatedHttpRequest,
    admin_site: admin.AdminSite,
    field_name: str,
) -> Sample | None:
    """Return the sample whose change form asks for *field_name* choices.

    The admin autocomplete request names the field but not the record, so
    the record comes from the Referer, as in TagAdmin.get_search_results.
    The sample is looked up through SampleAdmin's permission-filtered
    queryset, so a crafted Referer reveals nothing outside the user's
    projects. Returns None on the add form and for any other request.
    """
    if (
        request.GET.get("app_label") != "field_data"
        or request.GET.get("model_name") != "sample"
        or request.GET.get("field_name") != field_name
    ):
        return None
    match = re.search(
        r"/field_data/sample/(\d+)/change/",
        request.META.get("HTTP_REFERER", ""),
    )
    if not match:
        return None
    try:
        sample_admin = admin_site.get_model_admin(Sample)
    except admin.sites.NotRegistered:  # type: ignore[attr-defined]
        return None
    return sample_admin.get_queryset(request).filter(pk=match.group(1)).first()


def _has_ancestor_in(sample: Sample, ids: set[int]) -> bool:
    """Return True if an ancestor of *sample* has its id in *ids*."""
    seen: set[int] = {sample.pk}
    current = sample.parent
    while current is not None and current.pk not in seen:
        if current.pk in ids:
            return True
        seen.add(current.pk)
        current = current.parent
    return False


def _descendant_ids(sample: Sample) -> set[int]:
    """Return the ids of *sample*'s subsamples at every depth."""
    found: set[int] = set()
    level = {sample.pk}
    while level:
        level = (
            set(
                Sample.objects.filter(parent_id__in=level).values_list(
                    "pk", flat=True
                )
            )
            - found
        )
        found |= level
    return found


class LayerAdminForm(django_forms.ModelForm):  # type: ignore[type-arg]
    """ModelForm for Layer with help text on Munsell colour fields."""

    class Meta:
        """Metadata for LayerAdminForm."""

        model = Layer
        fields = "__all__"  # noqa: DJ007 — admin form; fieldsets control visibility

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Set Munsell field help texts."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.fields[
            "munsell_hue_value"
        ].help_text = "Numeric prefix of the hue page (0–10, step 0.5); e.g. 7.5 for 7.5YR."
        self.fields["munsell_hue"].help_text = "Hue letter code; e.g. YR."
        self.fields[
            "munsell_value"
        ].help_text = "Lightness value (0–10, step 0.5); e.g. 4."
        self.fields[
            "munsell_chroma"
        ].help_text = "Chroma/saturation (0–12, step 0.5); e.g. 6."


class LayerAdmin(
    HideAuditFieldsOnAddMixin,
    TagFilterMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin interface for Layer records with nested project permissions."""

    form = LayerAdminForm
    change_form_show_cancel_button = True
    list_fullwidth = True
    project_path = "location__project"
    list_display = [
        "location",
        "identifier",
        "depth_top",
        "depth_bottom",
    ]
    search_fields = ["identifier", "location__identifier"]
    list_filter = [
        (
            "location__project",
            VisibleRelatedDropdownFilter,
        ),
        (
            "location",
            VisibleRelatedDropdownFilter,
        ),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    readonly_fields = AUDIT_READONLY_FIELDS
    inlines = [FieldPhotoTabularInline]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "location",
                    ("identifier", "token"),
                    "description",
                    ("depth_top", "depth_bottom"),
                    ("structure", "fine_soil_field"),
                    ("calcite", "secondary_calcite"),
                    "tags",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Munsell Color",
            {
                "description": (
                    "Munsell notation: e.g. 7.5YR 4/6 → hue_value=7.5, hue=YR, value=4, chroma=6. "
                    "Step size for all numeric fields: 0.5."
                ),
                "fields": (
                    ("munsell_hue_value", "munsell_hue"),
                    ("munsell_value", "munsell_chroma"),
                ),
            },
        ),
    )

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Offer only the sample's own location's layers on its change form.

        A convenience: Sample.clean() rejects a layer from another location
        on every path (rule K1, #357). On the add form the location is not
        known yet, so every visible layer is offered.
        """
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        sample = _sample_autocomplete_source(request, self.admin_site, "layer")
        if sample is not None and sample.location_id is not None:  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            queryset = queryset.filter(location_id=sample.location_id)  # pyright: ignore[reportAttributeAccessIssue]  # see above
        return (
            _ordered(queryset, "location__identifier", "identifier", "pk"),
            may_have_duplicates,
        )


class CoreSectionAdmin(
    HideAuditFieldsOnAddMixin,
    CustodyActionsMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Kept core sections of boreholes; access follows the borehole."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    project_path = "location__project"
    custody_subject = "core_section"
    list_display = [
        "location",
        "identifier",
        "half",
        "depth_top",
        "depth_bottom",
        "current_storage",
        "custody_status",
    ]
    list_filter = [
        ("location", VisibleRelatedDropdownFilter),
        ("half", ChoicesDropdownFilter),
        ("custody_status", ChoicesDropdownFilter),
        StorageLocationFilter,
    ]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = ["identifier", "location__identifier"]
    autocomplete_fields = ["location", "split_from"]
    readonly_fields = [
        "current_storage",
        "custody_status",
        *AUDIT_READONLY_FIELDS,
    ]
    inlines = [CoreSectionCustodyInline]
    actions = [
        "split_into_halves",
        "move_to_storage",
        "mark_consumed",
        "mark_disposed",
    ]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("location", "identifier"),
                    ("depth_top", "depth_bottom"),
                    ("half", "split_from"),
                    ("current_storage", "custody_status"),
                    "note",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
    )

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[CoreSection]:
        """Fetch borehole and storage path along, for the list."""
        return (
            super()
            .get_queryset(request)
            .select_related("location", STORAGE_PATH)
        )

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Offer only the sample's own borehole's sections on its form.

        A convenience: Sample.clean() rejects a section of another
        location on every path (rule K2, #357).
        """
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        sample = _sample_autocomplete_source(
            request, self.admin_site, "core_section"
        )
        if sample is not None and sample.location_id is not None:  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            queryset = queryset.filter(location_id=sample.location_id)  # pyright: ignore[reportAttributeAccessIssue]  # see above
        return queryset, may_have_duplicates

    @admin.action(description="Split into halves", permissions=["change"])
    def split_into_halves(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[CoreSection],
    ) -> None:
        """Create an archive and a working half for each whole section.

        The whole section stays: samples taken before the split refer to
        it. Sections that are halves or already split are skipped.
        """
        split = skipped = 0
        for section in queryset.filter(half=CoreSection.WHOLE):
            if not self.has_change_permission(request, section) or (
                section.halves.exists()  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
            ):
                skipped += 1
                continue
            try:
                split_core_section(section)
            except ValidationError as exc:
                self.message_user(
                    request,
                    f"{section} was not split: {' '.join(exc.messages)}",
                    messages.ERROR,
                )
                continue
            split += 1
        skipped += queryset.exclude(half=CoreSection.WHOLE).count()
        if split:
            self.message_user(
                request,
                f"{split} section(s) split into archive and working halves.",
                messages.SUCCESS,
            )
        if skipped:
            self.message_user(
                request,
                f"{skipped} section(s) skipped: halves, already split, or"
                " no permission to change them.",
                messages.WARNING,
            )


class MoveSamplesForm(django_forms.Form):
    """Target of the "Move with subsamples" action."""

    location = django_forms.ModelChoiceField(
        queryset=Location.objects.none(), label="New location"
    )
    layer = django_forms.ModelChoiceField(
        queryset=Layer.objects.none(),
        required=False,
        label="New layer",
        help_text="Optional. Must belong to the new location.",
    )
    core_section = django_forms.ModelChoiceField(
        queryset=CoreSection.objects.none(),
        required=False,
        label="New core section",
        help_text="Optional. Must belong to the new location.",
    )

    def __init__(
        self,
        location_qs: QuerySet[Location],
        *args: object,
        **kwargs: object,
    ) -> None:
        """Bind the locations the user may add samples to."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.fields["location"].queryset = location_qs  # type: ignore[attr-defined]
        self.fields["layer"].queryset = Layer.objects.filter(  # type: ignore[attr-defined]
            location__in=location_qs
        ).select_related("location")
        self.fields["core_section"].queryset = CoreSection.objects.filter(  # type: ignore[attr-defined]
            location__in=location_qs
        ).select_related("location")

    def clean(self) -> dict[str, Any]:
        """Check that layer and core section belong to the new location."""
        cleaned = super().clean() or {}
        location = cleaned.get("location")
        for field in ("layer", "core_section"):
            target = cleaned.get(field)
            if location and target and target.location_id != location.pk:
                self.add_error(
                    field, f"{target} does not belong to {location}."
                )
        return cleaned


class PreparationStateForm(django_forms.Form):
    """Target of the "Set preparation state" action."""

    preparation_state = django_forms.ChoiceField(
        choices=Sample.PREPARATION_CHOICES, label="Preparation state"
    )


class AnalysisFilter(DropdownFilter):
    """Filter samples by the analyses they have (#361).

    Needs the annotations of field_data.analyses.annotate_analyses(),
    which SampleAdmin adds on its changelist.
    """

    title = "analyses"
    parameter_name = "analysis"
    NONE = "none"
    RAW_MISSING = "raw_missing"

    def lookups(
        self,
        request: AuthenticatedHttpRequest,  # noqa: ARG002  # Django signature
        model_admin: Any,  # noqa: ARG002, ANN401  # Django signature
    ) -> list[tuple[str, str]]:
        """Offer each analysis type, none at all, and raw data missing."""
        return [
            *((a.key, f"Has {a.name.lower()}") for a in ANALYSIS_TYPES),
            (self.NONE, "No analysis"),
            (self.RAW_MISSING, "Raw data missing"),
        ]

    def queryset(
        self,
        request: AuthenticatedHttpRequest,  # noqa: ARG002  # Django signature
        queryset: QuerySet[Any],
    ) -> QuerySet[Any]:
        """Keep the samples that match the chosen entry."""
        value = self.value()
        if value == self.NONE:
            return queryset.filter(without_analyses())
        if value == self.RAW_MISSING:
            return queryset.filter(with_raw_data_missing())
        if value in {a.key for a in ANALYSIS_TYPES}:
            return queryset.filter(**{f"has_{value}": True})
        return queryset


class SampleAdmin(
    HideAuditFieldsOnAddMixin,
    SampleOrderAccessMixin,
    AddToOrderMixin,
    CustodyActionsMixin,
    BulkTagActionMixin,
    TagFilterMixin,
    ExportMixin,
    HybridProjectPermissionMixin,
    ModelAdmin,
):
    """Admin interface for Sample records with analysis sub-views and hybrid project permissions."""

    save_on_top = True
    change_form_show_cancel_button = True
    list_fullwidth = True
    warn_unsaved_form = True
    show_full_result_count = False
    readonly_fields = [
        "id",
        "depth_mid",
        "current_storage",
        "custody_status",
        "custody_history",
        *AUDIT_READONLY_FIELDS,
    ]
    search_fields = ["identifier", "location__identifier"]
    custody_subject = "sample"
    # What the fields mean, in the documentation (#409).
    change_form_outer_before_template = (
        "admin/includes/field_reference_link.html"
    )

    class Media:
        """Keep project and location of the sample form in step (#270)."""

        js = ("admin/js/jquery.init.js", "js/sample_project_location.js")

    autocomplete_fields = [
        "project",
        "location",
        "processor",
        "parent",
        "layer",
        "core_section",
        "type",
    ]
    list_display = [
        "identifier",
        "project",
        "location",
        "depth_mid",
        "colored_status",
        "colored_preparation_state",
        "current_storage",
        "custody_status",
        "analyses",
    ]
    actions = [
        "add_tags_to_selected",
        "remove_tags_from_selected",
        "set_preparation_state",
        "add_to_order",
        "move_with_subsamples",
        "move_to_storage",
        "mark_consumed",
        "mark_disposed",
    ]
    list_filter = [
        ("project", VisibleRelatedDropdownFilter),
        ("location__campaign", VisibleRelatedDropdownFilter),
        ("location", VisibleRelatedDropdownFilter),
        ("status", ChoicesDropdownFilter),
        ("preparation_state", ChoicesDropdownFilter),
        ("custody_status", ChoicesDropdownFilter),
        StorageLocationFilter,
        AnalysisFilter,
    ]
    list_filter_sheet = False
    list_filter_submit = True

    @display(
        label={
            "draft": "default",
            "reviewed": "info",
            "accepted": "success",
            "rejected": "danger",
            "archived": "warning",
        },
        description="Status",
    )
    def colored_status(self, obj: Sample) -> str:
        """Return the status value for colour-coded display."""
        return obj.status

    @display(
        label={
            "Unprocessed": "default",
            "In preparation": "warning",
            "Prepared": "success",
        },
        description="Preparation",
    )
    def colored_preparation_state(self, obj: Sample) -> str:
        """Return the preparation state for colour-coded display."""
        return obj.get_preparation_state_display()  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor

    @display(description="Analyses")
    def analyses(self, obj: Sample) -> SafeString | str:
        """One label per analysis type; orange where raw data are missing.

        Each label opens the sample's tab of that type (#219).
        """
        present = analyses_of(obj)
        if not present:
            return "-"
        return format_html_join(
            " ",
            "{}",
            (
                (
                    render_to_string(
                        "unfold/helpers/label.html",
                        {
                            "text": analysis.label,
                            "href": reverse(
                                "admin:field_data_sample_"
                                + apps.get_model(
                                    analysis.model
                                )._meta.model_name,
                                args=[obj.pk],
                            ),
                            "size": "md",
                            "type": "warning" if raw_missing else "",
                            "label_title": (
                                f"{analysis.name}, raw data missing"
                                if raw_missing
                                else analysis.name
                            ),
                        },
                    ),
                )
                for analysis, raw_missing in present
            ),
        )

    @admin.action(description="Set preparation state…", permissions=["change"])
    def set_preparation_state(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Sample],
    ) -> HttpResponse | None:
        """Set the preparation state of the selected samples (#361).

        Assignees of an open order may set it on the order's samples (#363).
        """
        from django.template.response import TemplateResponse

        changeable = self._changeable(request, queryset, through_orders=True)
        skipped = queryset.count() - changeable.count()
        if not changeable.exists():
            self.message_user(
                request,
                "You have no permission to change the selected samples.",
                messages.WARNING,
            )
            return None
        if "_apply_preparation" in request.POST:
            form = PreparationStateForm(request.POST)
            if form.is_valid():
                state = form.cleaned_data["preparation_state"]
                updated = changeable.update(
                    preparation_state=state,
                    updated_by=request.user,
                    modified_at=timezone.now(),
                )
                label = dict(Sample.PREPARATION_CHOICES)[state].lower()
                self.message_user(
                    request,
                    f"{updated} sample(s) set to {label}.",
                    messages.SUCCESS,
                )
                if skipped:
                    self.message_user(
                        request,
                        f"{skipped} selected sample(s) skipped: no"
                        " permission to change them.",
                        messages.WARNING,
                    )
                return None
        else:
            form = PreparationStateForm()
        return TemplateResponse(
            request,
            "admin/action_form.html",
            {
                **self.admin_site.each_context(request),
                "title": "Set preparation state",
                "intro": (
                    "Set the preparation state of"
                    f" {changeable.count()} selected sample(s)."
                ),
                "objects": changeable,
                "apply_name": "_apply_preparation",
                "submit_label": "Set",
                "action_name": "set_preparation_state",
                "form": form,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "opts": self.model._meta,
                "media": self.media + form.media,
            },
        )

    fieldsets = (
        (
            "Sample",
            {
                "classes": ["tab"],
                "fields": (
                    "id",
                    ("identifier", "igsn"),
                    ("status", "preparation_state"),
                    ("project", "location"),
                    ("processor", "date"),
                    "parent",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Properties",
            {
                "classes": ["tab"],
                "fields": (
                    ("type", "material"),
                    ("depth_top", "depth_bottom", "depth_mid"),
                    ("layer", "core_section"),
                    "weight",
                    "description",
                ),
            },
        ),
        (
            "Tags",
            {
                "classes": ["tab"],
                "fields": ("tags",),
            },
        ),
        (
            # Not an inline tab: the sample's page has a tab bar of its own,
            # and Unfold drops inline tabs there (#219).
            "Custody",
            {
                "classes": ["tab"],
                "fields": (
                    ("current_storage", "custody_status"),
                    "custody_history",
                ),
            },
        ),
    )

    @admin.display(description="Depth mid [cm]")
    def depth_mid(self, obj: Sample) -> float | None:
        """The model's midpoint depth, labelled with its unit (#409)."""
        return obj.depth_mid

    @admin.display(description="History")
    def custody_history(self, obj: Sample) -> str:
        """Where the sample was taken, newest first."""
        return custody_history_table(CustodyEvent.objects.filter(sample=obj))

    def get_fieldsets(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest, obj: Sample | None = None
    ) -> list[Any]:
        """Leave out the Custody tab while adding: a new sample has none."""
        fieldsets = list(super().get_fieldsets(request, obj))
        if obj is None:
            return [fs for fs in fieldsets if fs[0] != "Custody"]
        return fieldsets

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Sample]:
        """Return the project-scoped queryset with project/location pre-fetched.

        list_display renders "project" and "location" for every row; without
        select_related each column triggers its own query per row (~2N extra
        queries for N samples on the changelist).
        """
        queryset = (
            super()
            .get_queryset(request)
            .select_related("project", "location", STORAGE_PATH)
        )
        # The analyses column and filter need one subquery per analysis
        # type; only the changelist pays for them.
        match = request.resolver_match
        if (
            match is not None
            and match.url_name == "field_data_sample_changelist"
        ):
            queryset = annotate_analyses(queryset)
        return queryset

    def formfield_for_foreignkey(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        db_field: ForeignKey[Any, Any],
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField[Any] | None:
        """Restrict the location dropdown to locations in add_project-permitted projects.

        Narrower than the previous view-level restriction: reassigning a
        Sample's location is effectively adding data under that location's
        project, so it needs add_project, not just view_project — same
        reasoning as HybridProjectPermissionMixin.formfield_for_foreignkey's
        "project" field (prototype/mixins.py), which this pairs with.
        """
        if db_field.name == "location" and not request.user.is_superuser:
            kwargs["queryset"] = _project_scoped_queryset(
                request,
                self.model,  # pyright: ignore[reportArgumentType]  # basedpyright mis-infers self.model through this mixin's unparameterized ModelAdmin base; mypy resolves it correctly
                "location",
                Location,
                "project",
            )
        formfield = super().formfield_for_foreignkey(
            db_field, request, **kwargs
        )
        if formfield is not None and db_field.name == "location":
            formfield.error_messages["invalid_choice"] = REFUSED_LOCATION
        return formfield

    def location_project_view(
        self, request: AuthenticatedHttpRequest, location_pk: int
    ) -> JsonResponse:
        """Return the project of a location, for the sample form's script.

        Choosing a location fills in its project (#270). The location is
        looked up through LocationAdmin, so the answer reveals nothing the
        user could not already see.
        """
        location_admin = self.admin_site.get_model_admin(Location)
        location = get_object_or_404(
            location_admin.get_queryset(request).select_related("project"),
            pk=location_pk,
        )
        project = location.project
        if project is None:
            return JsonResponse({"id": None, "text": ""})
        return JsonResponse({"id": project.pk, "text": str(project)})

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Offer only possible parents on a sample's change form.

        That is samples of the same project, minus the sample itself and
        its subsamples. A convenience: Sample.clean() enforces rules K3 and
        K5 (#357) on every path.
        """
        queryset, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        sample = _sample_autocomplete_source(
            request, self.admin_site, "parent"
        )
        if sample is not None:
            if sample.project_id is not None:  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
                queryset = queryset.filter(project_id=sample.project_id)  # pyright: ignore[reportAttributeAccessIssue]  # see above
            queryset = queryset.exclude(
                pk__in={sample.pk, *_descendant_ids(sample)}
            )
        return _ordered(queryset, "identifier", "pk"), may_have_duplicates

    @admin.action(description="Move with subsamples", permissions=["change"])
    def move_with_subsamples(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Sample],
    ) -> HttpResponse | None:
        """Move the selected samples and all their subsamples together.

        Changing the location or layer of a sample with subsamples one by
        one is refused (#357), because each subsample would disagree with
        its parent in between. This action moves each selected sample with
        its whole subtree in one transaction; if any sample in a tree fails
        validation, that tree stays where it was.
        """
        from django.template.response import TemplateResponse

        selected_count = queryset.count()
        queryset = self._changeable(request, queryset)
        skipped = selected_count - queryset.count()
        if not queryset.exists():
            self.message_user(
                request,
                "You have no permission to change the selected samples.",
                messages.WARNING,
            )
            return None

        location_qs = (
            Location.objects.all()
            if request.user.is_superuser
            else _project_scoped_queryset(
                request,
                self.model,  # pyright: ignore[reportArgumentType]  # basedpyright mis-infers self.model through this mixin's unparameterized ModelAdmin base; mypy resolves it correctly
                "location",
                Location,
                "project",
            )
        )
        if "_apply_move" in request.POST:
            form = MoveSamplesForm(location_qs, request.POST)
            if form.is_valid():
                self._apply_move(request, queryset, form.cleaned_data)
                if skipped:
                    self.message_user(
                        request,
                        f"{skipped} selected sample(s) skipped: no"
                        " permission to change them.",
                        messages.WARNING,
                    )
                return None
        else:
            form = MoveSamplesForm(location_qs)

        return TemplateResponse(
            request,
            "admin/field_data/move_samples_action.html",
            {
                **self.admin_site.each_context(request),
                "title": "Move with subsamples",
                "queryset": queryset,
                "action_name": "move_with_subsamples",
                "form": form,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "opts": self.model._meta,
                "media": self.media + form.media,
            },
        )

    def _apply_move(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Sample],
        target: dict[str, Any],
    ) -> None:
        """Move each selected tree and report the result per tree.

        *target* is the cleaned MoveSamplesForm: location, layer and core
        section. A selected sample whose ancestor is selected too moves
        with that ancestor's tree, not on its own.
        """
        location = target["location"]
        layer = target["layer"]

        selected = list(queryset.order_by("identifier"))
        selected_ids = {sample.pk for sample in selected}
        moved_total = 0
        for sample in selected:
            if _has_ancestor_in(sample, selected_ids):
                continue
            try:
                moved = move_sample_with_subsamples(
                    sample, location, layer, target["core_section"]
                )
            except ValidationError as exc:
                self.message_user(
                    request,
                    f"{sample} was not moved: {' '.join(exc.messages)}",
                    messages.ERROR,
                )
                continue
            moved_total += moved
            LogEntry.objects.log_actions(
                request.user.pk,
                [sample],
                CHANGE,
                change_message=(
                    f"Moved to {location}"
                    f"{f', layer {layer}' if layer else ''}"
                    f" with {moved - 1} subsample(s)"
                ),
            )
        if moved_total:
            self.message_user(
                request,
                f"{moved_total} sample(s) moved to {location}.",
                messages.SUCCESS,
            )

    # Registry: (url_slug, model_import_path) — drives get_urls() without 18 delegates.
    _ANALYSIS_REGISTRY = [
        ("genericmeasurement", "analysis.models.GenericMeasurement"),
        ("grainsize", "analysis.models.GrainSize"),
        ("luminescencedating", "analysis.models.LuminescenceDating"),
        ("radiocarbondating", "analysis.models.RadiocarbonDating"),
        ("counting", "analysis.models.Counting"),
        ("microxrfmeasurement", "analysis.models.MicroXRFMeasurement"),
        ("cosmogenicnuclidedating", "analysis.models.CosmogenicNuclideDating"),
    ]

    def get_urls(self) -> list[Any]:
        """Register custom analysis sub-view URLs for each registered analysis model."""
        from importlib import import_module

        def _load(dotted: str) -> type[Any]:
            mod, cls = dotted.rsplit(".", 1)
            return getattr(import_module(mod), cls)  # type: ignore[no-any-return]

        custom_urls = []
        for slug, model_path in self._ANALYSIS_REGISTRY:
            model_class = _load(model_path)
            prefix = f"field_data_sample_{slug}"

            def make_views(m: type[Any]) -> tuple[Any, ...]:
                def _cl(
                    request: AuthenticatedHttpRequest, sample_pk: int
                ) -> HttpResponse:
                    return self._analysis_changelist_view(
                        request,
                        sample_pk,
                        m,
                    )

                def _add(
                    request: AuthenticatedHttpRequest, sample_pk: int
                ) -> HttpResponse:
                    return self._analysis_add_view(request, sample_pk, m)

                def _change(
                    request: AuthenticatedHttpRequest,
                    sample_pk: int,
                    object_id: str,
                ) -> HttpResponse:
                    return self._analysis_change_view(
                        request,
                        sample_pk,
                        m,
                        object_id,
                    )

                return _cl, _add, _change

            cl_view, add_view, change_view = make_views(model_class)
            custom_urls += [
                path(
                    f"<int:sample_pk>/{slug}/",
                    self.admin_site.admin_view(cl_view),
                    name=prefix,
                ),
                path(
                    f"<int:sample_pk>/{slug}/add/",
                    self.admin_site.admin_view(add_view),
                    name=f"{prefix}_add",
                ),
                path(
                    f"<int:sample_pk>/{slug}/<path:object_id>/change/",
                    self.admin_site.admin_view(change_view),
                    name=f"{prefix}_change",
                ),
            ]
        custom_urls.append(
            path(
                "location-project/<int:location_pk>/",
                self.admin_site.admin_view(self.location_project_view),
                name="field_data_sample_location_project",
            )
        )
        return custom_urls + super().get_urls()

    def _get_accessible_sample(
        self,
        request: AuthenticatedHttpRequest,
        sample_pk: int,
    ) -> None:
        """Return Sample if accessible; raise 404 if missing, 403 if forbidden."""
        get_object_or_404(Sample, pk=sample_pk)
        if not self.get_queryset(request).filter(pk=sample_pk).exists():
            raise PermissionDenied

    def _analysis_changelist_view(
        self,
        request: AuthenticatedHttpRequest,
        sample_pk: int,
        model_class: type,
    ) -> HttpResponse:
        """Render an analysis model's changelist filtered for sample_pk.

        With exactly one record of the type, open that record instead: a
        list of one row adds a click and nothing else (#417). Only a plain
        GET; actions, sorting and paging keep the list.
        """
        self._get_accessible_sample(request, sample_pk)
        analysis_admin: DjangoModelAdmin[Any] = (
            self.admin_site.get_model_admin(model_class)
        )
        if request.method == "GET" and not request.GET:
            pks = list(
                analysis_admin.get_queryset(request)
                .filter(sample_id=sample_pk)
                .values_list("pk", flat=True)[:2]
            )
            if len(pks) == 1:
                return redirect(
                    "admin:field_data_sample_"
                    f"{analysis_admin.model._meta.model_name}_change",
                    sample_pk,
                    pks[0],
                )

        # Inject the sample filter — changelist reads this from GET params
        mutable_get = request.GET.copy()
        mutable_get["sample__id__exact"] = str(sample_pk)
        request.GET = mutable_get  # type: ignore[assignment]

        response = analysis_admin.changelist_view(request)

        # get_preserved_filters() checks current_url == changelist_url — fails for
        # our custom sub-view URLs. Patch both the context variable AND cl.preserved_filters
        # (used by the empty-state template via {% include ... with preserved_filters=cl.preserved_filters %}).
        if hasattr(response, "context_data"):
            from urllib.parse import urlencode

            pf = urlencode(
                {"_changelist_filters": f"sample__id__exact={sample_pk}"},
            )
            response.context_data["preserved_filters"] = pf  # pyright: ignore[reportAttributeAccessIssue]
            cl = response.context_data.get("cl")  # pyright: ignore[reportAttributeAccessIssue]
            if cl is not None:
                cl.preserved_filters = pf
                # "x results (y total)": y counts the sample's rows, not
                # every row of the type (#219).
                cl.full_result_count = (
                    analysis_admin.get_queryset(request)
                    .filter(sample_id=sample_pk)
                    .count()
                )

        return response

    # ------------------------------------------------------------------
    # Add-view helpers
    # ------------------------------------------------------------------

    def _analysis_add_view(
        self,
        request: AuthenticatedHttpRequest,
        sample_pk: int,
        model_class: type,
    ) -> HttpResponse:
        self._get_accessible_sample(request, sample_pk)
        analysis_admin: DjangoModelAdmin[Any] = (
            self.admin_site.get_model_admin(model_class)
        )
        mutable_get = request.GET.copy()
        mutable_get["sample"] = str(sample_pk)
        request.GET = mutable_get  # type: ignore[assignment]
        response = analysis_admin.add_view(request)
        if hasattr(response, "context_data"):
            from urllib.parse import urlencode

            response.context_data["preserved_filters"] = urlencode(  # pyright: ignore[reportAttributeAccessIssue]
                {"_changelist_filters": f"sample__id__exact={sample_pk}"},
            )
        return response

    # ------------------------------------------------------------------
    # Change-view helpers
    # ------------------------------------------------------------------

    def _analysis_change_view(
        self,
        request: AuthenticatedHttpRequest,
        sample_pk: int,
        model_class: type,
        object_id: str,
    ) -> HttpResponse:
        self._get_accessible_sample(request, sample_pk)
        # Ensure the analysis object actually belongs to the declared sample so
        # a crafted URL like /sample/1/luminescencedating/99/change/ cannot expose
        # a measurement that belongs to an inaccessible sample.
        get_object_or_404(model_class, pk=object_id, sample_id=sample_pk)
        analysis_admin: DjangoModelAdmin[Any] = (
            self.admin_site.get_model_admin(model_class)
        )
        response = analysis_admin.change_view(request, str(object_id))
        if hasattr(response, "context_data"):
            from urllib.parse import urlencode

            response.context_data["preserved_filters"] = urlencode(  # pyright: ignore[reportAttributeAccessIssue]
                {"_changelist_filters": f"sample__id__exact={sample_pk}"},
            )
        return response


class SampleTypeAdmin(ImportFeedbackMixin, ImportExportMixin, ModelAdmin):
    """Admin interface for SampleType records."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    resource_classes = [SampleTypeResource]
    list_display = [
        "word",
        "label",
    ]
    search_fields = ["word", "label"]
    ordering = ["word"]
    list_filter: list[Any] = []
    list_filter_sheet = False
    list_filter_submit = True


class TagAdmin(ExportMixin, ProjectBasedPermissionMixin, ModelAdmin):
    """Admin interface for Tag records with project-based permissions."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["word", "content_type", "project"]
    search_fields = ["word"]
    ordering = ["word"]
    list_filter = [
        ("content_type", RelatedDropdownFilter),
        ("project", VisibleRelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Tag]:
        """Return queryset with related content_type and project pre-fetched."""
        return (
            super()
            .get_queryset(request)
            .select_related("content_type", "project")
        )

    def get_search_results(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        search_term: str,
    ) -> tuple[QuerySet[Any], bool]:
        """Filter tag search results by content type and project when called from a related field."""
        queryset, may_have_duplicates = super().get_search_results(
            request,
            queryset,
            search_term,
        )
        app_label = request.GET.get("app_label")
        field_name = request.GET.get("field_name")
        model_name = request.GET.get("model_name")
        model_map: dict[str, type[Location | Sample]] = {
            "location": Location,
            "sample": Sample,
        }
        if (
            app_label == "field_data"
            and field_name == "tags"
            and model_name in model_map
        ):
            model_class = model_map[model_name]
            queryset = queryset.filter(
                content_type=ContentType.objects.get_for_model(model_class),
            )
            match = re.search(
                rf"/{model_name}/(\d+)/change/",
                request.META.get("HTTP_REFERER", ""),
            )
            if match:
                object_pk = int(match.group(1))
                # Validate via the model's own admin queryset (permission-filtered) so a
                # crafted Referer header cannot expose data from inaccessible projects.
                try:
                    model_admin = self.admin_site.get_model_admin(model_class)
                except admin.sites.NotRegistered:  # type: ignore[attr-defined]
                    model_admin = None
                if model_admin:
                    accessible = model_admin.get_queryset(request).filter(
                        pk=object_pk,
                    )
                    project_id = accessible.values_list(
                        "project",
                        flat=True,
                    ).first()
                    if project_id:
                        queryset = queryset.filter(project=project_id)
        return queryset, may_have_duplicates


class TransectAdmin(
    HideAuditFieldsOnAddMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
    admin.GISModelAdmin,  # type: ignore[type-arg]
):
    """Admin interface for Transect records with nested project permissions."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    project_path = "study_area__project"
    readonly_fields = ["id", *AUDIT_READONLY_FIELDS]
    list_display = ["identifier", "study_area", "campaign"]
    search_fields = ["identifier", "study_area__label"]
    list_filter = [
        ("study_area", VisibleRelatedDropdownFilter),
        ("campaign", VisibleRelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    autocomplete_fields = ["study_area", "campaign"]

    def get_queryset(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> QuerySet[Transect]:
        """Return queryset with related study_area and campaign pre-fetched."""
        return (
            super()
            .get_queryset(request)
            .select_related("study_area", "campaign")
        )

    fieldsets = (
        (
            "Transect",
            {
                "classes": ["tab"],
                "fields": (
                    "id",
                    ("identifier", "study_area"),
                    ("campaign", "description"),
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
        (
            "Geometry",
            {
                "classes": ["tab"],
                "fields": ("multiline",),
            },
        ),
    )


admin.site.register(Country, CountryAdmin)
admin.site.register(Province, ProvinceAdmin)
admin.site.register(ExposureType, ExposureTypeAdmin)
admin.site.register(DrillingMethod, DrillingMethodAdmin)
admin.site.register(CoreSection, CoreSectionAdmin)
admin.site.register(Campaign, CampaignAdmin)
admin.site.register(StudyArea, StudyAreaAdmin)
admin.site.register(Site, SiteAdmin)
admin.site.register(Transect, TransectAdmin)
admin.site.register(Location, LocationAdmin)
admin.site.register(Layer, LayerAdmin)
admin.site.register(Sample, SampleAdmin)
admin.site.register(SampleType, SampleTypeAdmin)
admin.site.register(Tag, TagAdmin)
