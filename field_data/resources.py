"""Import/export resource definitions for field_data models."""

from import_export import fields, resources

from prototype.imports import (
    ColumnCheckResourceMixin,
    LookupWidget,
    ProjectLabelWidget,
)
from prototype.mixins import ProjectScopedResourceMixin

from .models import (
    Campaign,
    Country,
    DrillingMethod,
    ExposureType,
    Location,
    Province,
    SampleType,
    Site,
    StudyArea,
)


class LocationResource(
    ColumnCheckResourceMixin,
    ProjectScopedResourceMixin,
    resources.ModelResource,
):
    """Import/export resource for the Location model.

    The project column holds the project label, on import and export (#246).
    """

    project_path = "project"

    exposure_type = fields.Field(
        column_name="exposure_type",
        attribute="exposure_type",
        widget=LookupWidget(ExposureType, field="name_en"),
    )
    drilling_method = fields.Field(
        column_name="drilling_method",
        attribute="drilling_method",
        widget=LookupWidget(DrillingMethod, field="name_en"),
    )
    campaign = fields.Field(
        column_name="campaign",
        attribute="campaign",
        widget=LookupWidget(Campaign, field="label", project_lookup="project"),
    )
    project = fields.Field(
        column_name="project",
        attribute="project",
        widget=ProjectLabelWidget(),
    )

    class Meta:
        """Resource metadata for LocationResource."""

        model = Location
        skip_unchanged = True
        report_skipped = True
        fields = (
            "id",
            "project",
            "altitude",
            "campaign",
            "current_weather_conditions",
            "date_of_record",
            "easting",
            "northing",
            "exposure_type",
            "drilling_method",
            "gradient_downslope",
            "gradient_upslope",
            "identifier",
            "liner",
            "location",
            "past_weather_conditions",
            "relief_description",
            "sampling",
            "slope_aspect",
            "srid",
            "study_site",
            "transect",
        )


class CountryResource(ColumnCheckResourceMixin, resources.ModelResource):
    """Import/export resource for the Country model."""

    class Meta:
        """Resource metadata for CountryResource."""

        model = Country
        skip_unchanged = True
        report_skipped = True
        fields = ("id", "name", "iso_code")


class ProvinceResource(ColumnCheckResourceMixin, resources.ModelResource):
    """Import/export resource for the Province model."""

    country = fields.Field(
        column_name="country",
        attribute="country",
        widget=LookupWidget(Country, field="name"),
    )

    class Meta:
        """Resource metadata for ProvinceResource."""

        model = Province
        skip_unchanged = True
        report_skipped = True
        fields = ("id", "name", "country")


class ExposureTypeResource(ColumnCheckResourceMixin, resources.ModelResource):
    """Import/export resource for the ExposureType model."""

    class Meta:
        """Resource metadata for ExposureTypeResource."""

        model = ExposureType
        skip_unchanged = True
        report_skipped = True
        fields = ("id", "main_type", "abbreviation", "name_ger", "name_en")


class SampleTypeResource(ColumnCheckResourceMixin, resources.ModelResource):
    """Import/export resource for the SampleType model."""

    class Meta:
        """Resource metadata for SampleTypeResource."""

        model = SampleType
        skip_unchanged = True
        report_skipped = True
        fields = ("id", "word", "label")


class SiteResource(
    ColumnCheckResourceMixin,
    ProjectScopedResourceMixin,
    resources.ModelResource,
):
    """Import/export resource for the Site model."""

    project_path = "study_area__project"

    study_area = fields.Field(
        column_name="study_area",
        attribute="study_area",
        widget=LookupWidget(
            StudyArea, field="label", project_lookup="project"
        ),
    )

    class Meta:
        """Resource metadata for SiteResource."""

        model = Site
        skip_unchanged = True
        report_skipped = True
        fields = ("id", "label", "study_area")
