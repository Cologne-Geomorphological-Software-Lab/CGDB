"""Django-filter FilterSet definitions for the analysis API."""

import django_filters as filters

from .models import RadiocarbonDating


class RadiocarbonDatingApiFilter(filters.FilterSet):
    """Filter for the radiocarbon API.

    `lab` filters by the lab's name, as it did while the lab was a fixed
    list of names (#407).
    """

    lab = filters.CharFilter(field_name="organisation__name")

    class Meta:
        """FilterSet metadata."""

        model = RadiocarbonDating
        fields = ["sample"]
