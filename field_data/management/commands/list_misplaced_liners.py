"""Management command: list_misplaced_liners.

Lists locations that have `liner` set but are not boreholes: outcrops,
excavations and locations without an exposure type. Since #359,
Location.clean() allows a liner on boreholes only, so these locations fail
on their next save. Fix them before upgrading: give them the exposure type
of a borehole, or clear `liner`.

Usage:
    python manage.py list_misplaced_liners
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db.models import Q

from field_data.models import Location


class Command(BaseCommand):
    """List non-borehole locations that have a liner."""

    help = "List locations with a liner that are not boreholes."

    def handle(self, *_args: object, **_options: object) -> None:
        """Print one line per location and a summary."""
        misplaced = (
            Location.objects.filter(liner=True)
            .filter(
                Q(exposure_type__isnull=True)
                | ~Q(exposure_type__main_type="B")
            )
            .select_related("exposure_type", "project")
            .order_by("pk")
        )
        for location in misplaced:
            self.stdout.write(
                f"Location '{location.identifier}' (id={location.pk}),"
                f" project {location.project or '-'}: exposure type"
                f" {location.exposure_type or 'empty'}."
            )
        count = misplaced.count()
        if count:
            self.stdout.write(
                self.style.WARNING(
                    f"{count} location(s) with a liner that are not"
                    " boreholes. Set a borehole exposure type or clear"
                    " the liner; otherwise they fail on their next save."
                )
            )
        else:
            self.stdout.write("Only boreholes have a liner.")
