"""Help texts and units of the analysis fields on the forms (#409).

Text only: AlterFieldTexts changes the migration state, not the database.
"""

from django.db import migrations

from prototype.migration_operations import AlterFieldTexts


class Migration(migrations.Migration):
    dependencies = [
        ("analysis", "0018_display_names"),
        ("laboratory", "0009_display_names"),
    ]

    operations = [
        AlterFieldTexts(
            model_name="cosmogenicnuclidedating",
            fields={
                "error_ams": {
                    "help_text": "Part of the total error from the AMS measurement."
                },
                "error_muon": {
                    "help_text": "Part of the total error from muon production."
                },
                "error_production_rate": {
                    "help_text": "Part of the total error from the production rate."
                },
                "lab_id": {"verbose_name": "Lab ID"},
                "raw_data": {
                    "help_text": 'The uploaded raw measurement this result comes from. Without one, the sample list marks the result "raw data missing".'
                },
                "thesis": {"help_text": "Type of thesis."},
            },
        ),
        AlterFieldTexts(
            model_name="counting",
            fields={
                "raw_data": {
                    "help_text": 'The uploaded raw measurement this result comes from. Without one, the sample list marks the result "raw data missing".'
                },
                "type": {
                    "help_text": "Whether the counts below are absolute numbers or percentages."
                },
            },
        ),
        AlterFieldTexts(
            model_name="genericmeasurement",
            fields={
                "raw_data": {
                    "help_text": 'The uploaded raw measurement this result comes from. Without one, the sample list marks the result "raw data missing".'
                }
            },
        ),
        AlterFieldTexts(
            model_name="grainsize",
            fields={
                "classes": {
                    "help_text": "Bin diameters in µm. The fractions are computed from them on saving."
                },
                "clay": {"verbose_name": "Clay (< 2 µm) [%]"},
                "coarse_sand": {
                    "verbose_name": "Coarse sand (630–2000 µm) [%]"
                },
                "coarse_silt": {"verbose_name": "Coarse silt (20–63 µm) [%]"},
                "fine_sand": {"verbose_name": "Fine sand (63–200 µm) [%]"},
                "fine_silt": {"verbose_name": "Fine silt (2–6.3 µm) [%]"},
                "fwkurt": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file.",
                    "verbose_name": "Folk & Ward kurtosis",
                },
                "fwmean": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file.",
                    "verbose_name": "Folk & Ward mean",
                },
                "fwmedian": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file.",
                    "verbose_name": "Folk & Ward median",
                },
                "fwsd": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file.",
                    "verbose_name": "Folk & Ward standard deviation",
                },
                "fwskew": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file.",
                    "verbose_name": "Folk & Ward skewness",
                },
                "kurtosis": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file."
                },
                "mean": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file."
                },
                "measured_data": {
                    "help_text": "Amount in each bin, in the order of the classes. The fractions are percentages of their sum."
                },
                "median": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file."
                },
                "medium_sand": {
                    "verbose_name": "Medium sand (200–630 µm) [%]"
                },
                "medium_silt": {"verbose_name": "Medium silt (6.3–20 µm) [%]"},
                "mode": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file."
                },
                "raw_data": {
                    "help_text": 'The uploaded raw measurement this result comes from. Without one, the sample list marks the result "raw data missing".'
                },
                "sample_concentration": {
                    "help_text": "On import, the mean of the concentration (Obs) values in the .$av file."
                },
                "skew": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file."
                },
                "std": {
                    "help_text": "On import, copied from the [SizeStats] block of the .$av file.",
                    "verbose_name": "Standard deviation",
                },
            },
        ),
        AlterFieldTexts(
            model_name="luminescencedating",
            fields={
                "Lnat_Lsat_ratio": {"help_text": ""},
                "age_error": {"help_text": ""},
                "age_model": {"help_text": "e.g. CAM, MAM, AM or FMM."},
                "aliquot_number_used_for_palaeodose": {
                    "verbose_name": "aliquot number used for palaeodose"
                },
                "alpha_dose_rate": {"help_text": ""},
                "alpha_dose_rate_error": {"help_text": ""},
                "beta_dose_rate": {"help_text": ""},
                "beta_dose_rate_error": {"help_text": ""},
                "cosmic_dose_rate": {"help_text": ""},
                "cosmic_dose_rate_error": {"help_text": ""},
                "data_quality": {
                    "help_text": "Review of this result. Separate from the review status of the sample."
                },
                "dose_rate": {"help_text": ""},
                "dose_rate_error": {"help_text": ""},
                "g_value": {"help_text": ""},
                "g_value_error": {"help_text": ""},
                "gamma_dose_rate": {"help_text": ""},
                "gamma_dose_rate_error": {"help_text": ""},
                "k_percent": {"help_text": "Potassium concentration."},
                "k_percent_error": {"help_text": ""},
                "laboratory_id": {"verbose_name": "Lab ID"},
                "luminescence_age": {"help_text": ""},
                "od_gy": {"help_text": "Overdispersion."},
                "od_gy_error": {"help_text": ""},
                "od_percent": {"help_text": "Overdispersion."},
                "od_percent_error": {"help_text": ""},
                "palaeodose_error": {"help_text": ""},
                "palaeodose_value": {"help_text": ""},
                "protocol": {"help_text": "e.g. SAR or MAAD."},
                "quality_note": {
                    "help_text": "Why the data quality was set this way."
                },
                "raw_data": {
                    "help_text": 'The uploaded raw measurement this result comes from. Without one, the sample list marks the result "raw data missing".'
                },
                "sample_id_cll": {
                    "help_text": "Sample ID in the Cologne Luminescence Laboratory (CLL)."
                },
                "signal": {"help_text": "e.g. BSL, IRSL, pIRSL or TL."},
                "th_ppm": {"help_text": "Thorium concentration."},
                "th_ppm_error": {"help_text": ""},
                "thesis": {"help_text": "Type of thesis."},
                "u_ppm": {"help_text": "Uranium concentration."},
                "u_ppm_error": {"help_text": ""},
                "water_content_for_dating": {
                    "help_text": "Water content for dating."
                },
                "water_content_for_dating_error": {"help_text": ""},
            },
        ),
        AlterFieldTexts(
            model_name="microxrfmeasurement",
            fields={
                "measurement_date": {"help_text": ""},
                "method": {"help_text": "Method or device used."},
            },
        ),
        AlterFieldTexts(
            model_name="radiocarbondating",
            fields={
                "age": {"help_text": ""},
                "age_error": {
                    "help_text": "Uncertainty of the age as reported by the laboratory."
                },
                "data_quality": {
                    "help_text": "Review of this result. Separate from the review status of the sample."
                },
                "lab_id": {"verbose_name": "Lab ID"},
                "quality_note": {
                    "help_text": "Why the data quality was set this way."
                },
                "raw_data": {
                    "help_text": 'The uploaded raw measurement this result comes from. Without one, the sample list marks the result "raw data missing".'
                },
            },
        ),
    ]
