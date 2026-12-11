"""Give researchers their own names and add Organisation (#355).

Until now a researcher's name came from the linked user, and a researcher
without a user had none. The names are copied from the user once; there is
no sync afterwards. Researchers without a user, or whose user has no last
name, get the family name "(unnamed)". ``manage.py list_unnamed_researchers``
lists them for cleanup.

A filled ORCID becomes unique. If existing researchers share an ORCID, the
migration stops and names them, since only a person can tell which record
is right.
"""

import django.db.models.deletion
from django.db import migrations, models

UNNAMED = "(unnamed)"


def copy_names_from_users(apps: object, schema_editor: object) -> None:  # noqa: ARG001 — RunPython signature
    """Copy first and last name of the linked user into the researcher."""
    Researcher = apps.get_model("prototype", "Researcher")  # pyright: ignore[reportAttributeAccessIssue]  # historical-apps registry
    for researcher in Researcher.objects.select_related("user"):
        user = researcher.user
        given = (user.first_name if user else "").strip()
        family = (user.last_name if user else "").strip()
        researcher.given_name = given[:100]
        researcher.family_name = family[:100] or UNNAMED
        researcher.save(update_fields=["given_name", "family_name"])


def check_orcid_duplicates(apps: object, schema_editor: object) -> None:  # noqa: ARG001 — RunPython signature
    """Stop with a readable message if a filled ORCID appears twice."""
    Researcher = apps.get_model("prototype", "Researcher")  # pyright: ignore[reportAttributeAccessIssue]  # historical-apps registry
    duplicates = (
        Researcher.objects.exclude(orcid="")
        .values("orcid")
        .annotate(n=models.Count("id"))
        .filter(n__gt=1)
        .values_list("orcid", flat=True)
    )
    if duplicates:
        listed = ", ".join(sorted(duplicates))
        msg = (
            f"Several researchers share an ORCID: {listed}. Merge the records "
            "or correct the ORCID in the admin, then run migrate again."
        )
        raise RuntimeError(msg)


class Migration(migrations.Migration):
    dependencies = [
        ("prototype", "0006_create_cache_table"),
    ]

    operations = [
        migrations.CreateModel(
            name="Organisation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, null=True),
                ),
                ("modified_at", models.DateTimeField(auto_now=True, null=True)),
                ("name", models.CharField(max_length=200, unique=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("university", "University"),
                            ("lab", "Laboratory"),
                            ("company", "Company"),
                            ("other", "Other"),
                        ],
                        default="other",
                        max_length=20,
                    ),
                ),
                ("country", models.CharField(blank=True, max_length=100)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_created",
                        to="auth.user",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_updated",
                        to="auth.user",
                    ),
                ),
            ],
            options={
                "ordering": ["name"],
            },
        ),
        migrations.AddField(
            model_name="researcher",
            name="given_name",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="researcher",
            name="family_name",
            field=models.CharField(default="", max_length=100),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="researcher",
            name="email",
            field=models.EmailField(blank=True, max_length=254),
        ),
        migrations.AddField(
            model_name="researcher",
            name="organisation",
            field=models.ForeignKey(
                blank=True,
                help_text="Leave empty for members of the own institution.",
                null=True,
                on_delete=django.db.models.deletion.RESTRICT,
                related_name="researchers",
                to="prototype.organisation",
            ),
        ),
        migrations.AlterField(
            model_name="researcher",
            name="user",
            field=models.OneToOneField(
                blank=True,
                help_text="Only for people who log in. Leave empty for everyone else.",
                null=True,
                on_delete=django.db.models.deletion.RESTRICT,
                to="auth.user",
            ),
        ),
        migrations.AlterModelOptions(
            name="researcher",
            options={
                "ordering": ["family_name", "given_name"],
                "verbose_name_plural": "Researchers",
            },
        ),
        migrations.RunPython(copy_names_from_users, migrations.RunPython.noop),
        migrations.RunPython(check_orcid_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="researcher",
            constraint=models.UniqueConstraint(
                condition=models.Q(("orcid", ""), _negated=True),
                fields=("orcid",),
                name="researcher_orcid_unique_when_filled",
            ),
        ),
    ]
