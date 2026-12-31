"""Table imports with the files people have, and errors in words (#246)."""

import io

import tablib
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm
from openpyxl import load_workbook

from analysis.models import RadiocarbonDating
from analysis.resources import RadiocarbonDatingResource
from field_data.models import Location, Sample
from field_data.resources import LocationResource
from prototype.imports import ExcelCSV, ImportFileError
from prototype.models import Project
from prototype.permissions import create_permission_groups


class ExcelCSVTest(TestCase):
    """What the CSV reader makes of files from Excel."""

    def read(self, data):
        return ExcelCSV().create_dataset(data)

    def test_semicolons_windows_encoding_and_decimal_commas(self):
        data = "identifier;easting;relief_description\nKÖLN-1;6,96;Hang, steil\n"
        dataset = self.read(data.encode("cp1252"))
        self.assertEqual(
            dataset.headers, ["identifier", "easting", "relief_description"]
        )
        # Only a cell that is a number gets a decimal point.
        self.assertEqual(dataset[0], ("KÖLN-1", "6.96", "Hang, steil"))

    def test_utf8_with_byte_order_mark_and_commas(self):
        data = "﻿identifier,easting\nKÖLN-1,6.96\n".encode()
        dataset = self.read(data)
        self.assertEqual(dataset.headers, ["identifier", "easting"])
        self.assertEqual(dataset[0], ("KÖLN-1", "6.96"))

    def test_commas_in_a_comma_separated_file_stay(self):
        dataset = self.read(b'identifier,note\nA,"1,5"\n')
        self.assertEqual(dataset[0], ("A", "1,5"))

    def test_a_single_column_needs_no_delimiter(self):
        self.assertEqual(self.read(b"identifier\nA\n")[0], ("A",))

    def test_ragged_rows_are_explained(self):
        with self.assertRaisesMessage(ImportFileError, "more or fewer cells"):
            self.read(b"a;b\n1;2;3\n")

    def test_an_empty_file_is_explained(self):
        with self.assertRaisesMessage(ImportFileError, "The file is empty."):
            self.read(b"  \n")


class _ImportSetup(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_permission_groups()
        cls.project_a = Project.objects.create(
            title="Project A", label="TOB01", status="ACTIVE"
        )
        cls.project_b = Project.objects.create(
            title="Project B", label="BRA01", status="ACTIVE"
        )
        cls.hidden = Project.objects.create(
            title="Hidden", label="HID01", status="ACTIVE"
        )
        cls.researcher = User.objects.create_user(
            username="imp246", password="pw", is_staff=True
        )
        cls.researcher.groups.add(Group.objects.get(name="Researcher"))
        for project in (cls.project_a, cls.project_b):
            for perm in ("view_project", "add_project", "change_project"):
                assign_perm(perm, cls.researcher, project)

    def _url(self, model, view):
        opts = model._meta
        return reverse(f"admin:{opts.app_label}_{opts.model_name}_{view}")

    def _upload(self, model, content, fmt="csv", name="data.csv"):
        self.client.force_login(self.researcher)
        url = self._url(model, "import")
        page = self.client.get(url)
        choices = page.context["form"].fields["format"].choices
        value = next(v for v, label in choices if label == fmt)
        return self.client.post(
            url,
            {"format": value, "import_file": SimpleUploadedFile(name, content)},
        )


class ImportPageTest(_ImportSetup):
    """The admin import page with the files from the issue."""

    def test_german_excel_csv_reaches_the_preview(self):
        content = "identifier;project;easting;northing;srid\nKÖLN-1;TOB01;6,96;50,94;4326\n"
        response = self._upload(Location, content.encode("cp1252"))
        self.assertEqual(response.context["form"].errors, {})
        form = response.context.get("confirm_form")
        assert form is not None
        # The confirm step reads the stored file again, as bytes.
        confirmed = self.client.post(
            self._url(Location, "process_import"), dict(form.initial)
        )
        self.assertEqual(confirmed.status_code, 302)
        location = Location.objects.get(identifier="K\u00d6LN-1")
        self.assertEqual(location.project, self.project_a)
        self.assertAlmostEqual(location.easting, 6.96)

    def test_wrong_format_gets_a_plain_message(self):
        response = self._upload(Location, b"identifier\nA\n", fmt="xlsx")
        errors = response.context["form"].errors["import_file"]
        self.assertIn("could not be read in the chosen format", errors[0])
        self.assertNotIn("encountered", errors[0])

    def test_unknown_columns_are_refused_before_the_preview(self):
        response = self._upload(Location, b"foo,bar\n1,2\n")
        self.assertIsNone(response.context.get("confirm_form"))
        result = response.context["result"]
        message = str(result.base_errors[0].error)
        self.assertIn("Missing columns: identifier.", message)
        self.assertIn("Unknown columns: foo, bar.", message)
        # The rows are not imported one by one to repeat the same problem.
        self.assertEqual(result.row_errors(), [])

    def test_page_links_to_the_template(self):
        self.client.force_login(self.researcher)
        page = self.client.get(self._url(Location, "import"))
        self.assertContains(page, self._url(Location, "import_template"))


class ColumnCheckTest(_ImportSetup):
    def test_updates_may_leave_out_required_columns(self):
        location = Location.objects.create(
            identifier="L-1", project=self.project_a, data_source="internal"
        )
        dataset = tablib.Dataset(headers=["id", "altitude"])
        dataset.append([location.pk, "120"])
        result = LocationResource().import_data(dataset, user=self.researcher)
        self.assertFalse(result.has_errors())
        self.assertFalse(result.has_validation_errors())

    def test_new_rows_need_the_required_columns(self):
        dataset = tablib.Dataset(headers=["id", "altitude"])
        dataset.append(["", "120"])
        result = LocationResource().import_data(dataset, user=self.researcher)
        self.assertIn(
            "Missing columns: identifier.", str(result.base_errors[0].error)
        )


def _cell_errors(result):
    """All cell messages of an import result, as one list of strings."""
    return [
        str(message)
        for row in result.invalid_rows
        for messages in row.error_dict.values()
        for message in messages
    ]


class ProjectLabelTest(_ImportSetup):
    def _import(self, label):
        dataset = tablib.Dataset(headers=["identifier", "project"])
        dataset.append(["NEW", label])
        return LocationResource().import_data(dataset, user=self.researcher)

    def test_project_is_given_by_label(self):
        result = self._import("TOB01")
        self.assertFalse(result.has_validation_errors())
        self.assertEqual(
            Location.objects.get(identifier="NEW").project, self.project_a
        )

    def test_unknown_label_is_named(self):
        result = self._import("TOB")
        self.assertIn(
            "There is no project with label “TOB”.", _cell_errors(result)
        )

    def test_a_project_the_user_may_not_see_is_not_found(self):
        result = self._import("HID01")
        self.assertIn(
            "There is no project with label “HID01”.",
            _cell_errors(result),
        )

    def test_export_writes_the_label(self):
        Location.objects.create(
            identifier="L-EXP", project=self.project_a, data_source="internal"
        )
        dataset = LocationResource().export()
        self.assertEqual(dataset["project"], ["TOB01"])


class SampleLookupTest(_ImportSetup):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sample_a = Sample.objects.create(identifier="S-12", project=cls.project_a)
        cls.sample_b = Sample.objects.create(identifier="S-12", project=cls.project_b)
        Sample.objects.create(identifier="S-99", project=cls.hidden)

    def _import(self, headers, row):
        dataset = tablib.Dataset(headers=headers)
        dataset.append(row)
        return RadiocarbonDatingResource().import_data(
            dataset, user=self.researcher
        )

    def test_ambiguous_identifier_names_both_projects(self):
        result = self._import(["sample", "lab", "lab_id"], ["S-12", "", "X-1"])
        self.assertIn(
            "Sample “S-12” exists in BRA01 and TOB01. Add a project"
            " column with the project label.",
            _cell_errors(result),
        )

    def test_project_column_resolves_it(self):
        result = self._import(
            ["sample", "project", "lab", "lab_id"], ["S-12", "BRA01", "", "X-1"]
        )
        self.assertFalse(result.has_validation_errors())
        self.assertEqual(RadiocarbonDating.objects.get().sample, self.sample_b)

    def test_missing_sample_in_the_named_project(self):
        result = self._import(
            ["sample", "project", "lab", "lab_id"], ["S-13", "TOB01", "", "X-1"]
        )
        self.assertIn(
            "There is no sample “S-13” in project TOB01.",
            _cell_errors(result),
        )

    def test_a_sample_the_user_may_not_see_is_not_found(self):
        result = self._import(["sample", "lab", "lab_id"], ["S-99", "", "X-1"])
        self.assertIn("There is no sample “S-99”.", _cell_errors(result))

    def test_export_has_the_project_column(self):
        RadiocarbonDating.objects.create(
            sample=self.sample_b, lab_id="X-2"
        )
        dataset = RadiocarbonDatingResource().export()
        self.assertEqual(dataset["project"], ["BRA01"])
        self.assertEqual(dataset.headers[:3], ["id", "sample", "project"])


class TemplateTest(_ImportSetup):
    def _download(self, model, user=None):
        self.client.force_login(user or self.researcher)
        return self.client.get(self._url(model, "import_template"))

    def test_location_template_lists_columns_and_allowed_values(self):
        response = self._download(Location)
        self.assertEqual(response.status_code, 200)
        self.assertIn("location-import-template.xlsx", response["Content-Disposition"])
        workbook = load_workbook(io.BytesIO(response.content))
        headers = [c.value for c in workbook["data"][1]]
        self.assertIn("identifier", headers)
        self.assertNotIn("id", headers)
        rows = {
            row[0]: row
            for row in workbook["allowed values"].iter_rows(min_row=2, values_only=True)
        }
        self.assertEqual(rows["identifier"][1], "yes")
        # Only the projects the user may see.
        self.assertEqual(rows["project"][3], "BRA01, TOB01")
        # Grouped choices are listed by value, without the group names.
        types = str(rows["location_type"][3]).split(", ")
        self.assertIn("observation", types)
        self.assertNotIn("Scientific", types)

    def test_radiocarbon_template_names_choices_and_the_project_column(self):
        workbook = load_workbook(io.BytesIO(self._download(RadiocarbonDating).content))
        headers = [c.value for c in workbook["data"][1]]
        self.assertEqual(headers[:2], ["sample", "project"])
        rows = {
            row[0]: row
            for row in workbook["allowed values"].iter_rows(min_row=2, values_only=True)
        }
        self.assertIn("pending", str(rows["data_quality"][3]))
        self.assertEqual(rows["project"][1], "no")

    def test_user_without_import_permission_gets_403(self):
        viewer = User.objects.create_user(username="v246", password="pw", is_staff=True)
        viewer.groups.add(Group.objects.get(name="Viewer"))
        self.assertEqual(self._download(Location, viewer).status_code, 403)
