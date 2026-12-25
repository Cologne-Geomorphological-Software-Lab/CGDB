"""Django-filter FilterSet definitions for Location and Sample list views."""

import django_filters as filters

from .models import Location, Sample


class LocationFilter(filters.FilterSet):
    """Filter for the Location changelist."""

    class Meta:
        """FilterSet metadata."""

        model = Location
        fields = [
            "exposure_type",
            "drilling_method",
            "identifier",
            "liner",
            "study_site__study_area",
            "study_site",
            "tags",
            "date_of_record",
            "processor",
            "transect",
        ]


LocationFilter.base_filters["study_site__study_area"].label = "Study area"


class LocationApiFilter(filters.FilterSet):
    """Filter for the location API.

    `has_samples` and `sampling` filter by the `has_samples` annotation of
    LocationViewSet.get_queryset(); `sampling` stays as a deprecated alias
    until 3.0.0 (#367).
    """

    has_samples = filters.BooleanFilter(field_name="has_samples")
    sampling = filters.BooleanFilter(
        field_name="has_samples",
        label="Deprecated alias of has_samples; removed in 3.0.0.",
    )

    class Meta:
        """FilterSet metadata."""

        model = Location
        fields = [
            "project",
            "campaign",
            "data_source",
            "location_type",
            "exposure_type",
            "drilling_method",
            "study_site__study_area",
        ]


class SampleFilter(filters.FilterSet):
    """Filter for the Sample changelist."""

    class Meta:
        """FilterSet metadata."""

        model = Sample
        fields = [
            "processor",
            "type",
            "tags",
            "layer",
        ]
