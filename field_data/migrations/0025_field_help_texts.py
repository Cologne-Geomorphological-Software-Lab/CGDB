"""Help texts and units of the field_data fields on the forms (#409).

Text only: AlterFieldTexts changes the migration state, not the database.
"""

from django.db import migrations

from prototype.migration_operations import AlterFieldTexts


class Migration(migrations.Migration):
    dependencies = [
        ("field_data", "0024_sample_value_rules"),
        ("prototype", "0010_display_names"),
    ]

    operations = [
        AlterFieldTexts(
            model_name="sample",
            fields={
                "date": {"help_text": "Day the sample was taken."},
                "description": {
                    "help_text": "Short free text, up to 40 characters."
                },
                "identifier": {
                    "help_text": "Name of the sample, unique within its project."
                },
                "layer": {
                    "help_text": "Layer of the location the sample was taken from."
                },
                "location": {
                    "help_text": "Where the sample was taken. Fields left empty are filled from the parent sample, then the layer or core section, then the location."
                },
                "parent": {
                    "help_text": "The sample this one was split from. A subsample keeps its parent's location, project and layer, and its core section or a half split from it."
                },
                "processor": {"help_text": "Person who processed the sample."},
                "project": {
                    "help_text": "Decides who may see and change the sample. A sample needs a project or a location."
                },
                "type": {
                    "help_text": "Kind of sample, from the list of sample types."
                },
            },
        ),
    ]
