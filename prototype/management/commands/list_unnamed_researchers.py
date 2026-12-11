"""Management command: list_unnamed_researchers.

Lists researchers whose family name is still the placeholder "(unnamed)".
Migration prototype 0007 sets it for researchers that had no user, or whose
user had no last name, because until then a researcher's name came only
from the user (#355). Correct the names in the admin.

Usage:
    python manage.py list_unnamed_researchers
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from prototype.models import UNNAMED_RESEARCHER, Researcher


class Command(BaseCommand):
    """List researchers that still carry the placeholder family name."""

    help = 'List researchers whose family name is still "(unnamed)".'

    def handle(self, *_args: object, **_options: object) -> None:
        """Print one line per researcher and a summary."""
        unnamed = Researcher.objects.filter(
            family_name=UNNAMED_RESEARCHER
        ).order_by("pk")
        for researcher in unnamed:
            self.stdout.write(
                f"Researcher {researcher.pk}: position "
                f"{researcher.get_position_display() or '-'}, "  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
                f"ORCID {researcher.orcid or '-'}."
            )
        count = unnamed.count()
        if count:
            self.stdout.write(
                self.style.WARNING(
                    f"{count} researcher(s) without a name. Enter their names "
                    "in the admin under Researchers."
                )
            )
        else:
            self.stdout.write("Every researcher has a name.")
