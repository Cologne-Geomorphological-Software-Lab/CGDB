# The lab of a radiocarbon date became the foreign key "organisation" in
# analysis 0021/0022 (#407). An export setting naming the old field "lab"
# would make the DuckDB export fail with a FieldError (#471). Only text in
# the settings changes, so this needs no particular state of analysis.

from django.db import migrations


def _rename(apps, old, new):
    """Replace *old* by *new* in the field lists of the radiocarbon configs."""
    config = apps.get_model("orchestration", "DuckDBTableConfig")
    # The export resolves model names case-insensitively.
    for cfg in config.objects.filter(
        app_label="analysis", model_name__iexact="RadiocarbonDating"
    ):
        changed = False
        for attr in ("include_fields", "exclude_fields"):
            fields = getattr(cfg, attr)
            if old not in fields:
                continue
            renamed = []
            for name in fields:
                name = new if name == old else name
                if name not in renamed:
                    renamed.append(name)
            setattr(cfg, attr, renamed)
            changed = True
        if changed:
            cfg.save()


def lab_to_organisation(apps, schema_editor):
    _rename(apps, "lab", "organisation")


def organisation_to_lab(apps, schema_editor):
    _rename(apps, "organisation", "lab")


class Migration(migrations.Migration):

    dependencies = [
        ("orchestration", "0006_display_names"),
    ]

    operations = [
        migrations.RunPython(lab_to_organisation, organisation_to_lab),
    ]
