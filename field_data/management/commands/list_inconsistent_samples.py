"""Management command: list_inconsistent_samples.

Lists samples whose location, layer, parent sample or project disagree
(rules K1 to K6 of issue #357), and samples with a top depth below their
bottom depth or a negative weight (V1 and V2, #340). Sample.clean()
refuses such a sample on its next save, so fix these rows before users
edit them. Run it after upgrading and again whenever the integrity check
job reports sample consistency issues.

Usage:
    python manage.py list_inconsistent_samples
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from field_data.consistency import find_violations


class Command(BaseCommand):
    """List samples that break the consistency or value rules."""

    help = (
        "List samples whose location, layer, parent sample or project"
        " disagree, and samples with inverted depths or a negative weight."
    )

    def handle(self, *_args: object, **_options: object) -> None:
        """Print one line per violation and a summary."""
        count = 0
        for violation in find_violations():
            count += 1
            self.stdout.write(f"{violation.rule}: {violation.description}")
        if count:
            self.stdout.write(
                self.style.WARNING(
                    f"{count} violation(s). Each listed sample fails"
                    " validation on its next save until it is fixed."
                )
            )
        else:
            self.stdout.write("Every sample is consistent.")
