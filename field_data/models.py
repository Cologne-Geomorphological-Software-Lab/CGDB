"""Models for field data including locations, layers, samples, and related entities."""

from __future__ import annotations

import logging
from typing import Any

from django.contrib.contenttypes.fields import (
    GenericForeignKey,
    GenericRelation,
)
from django.contrib.contenttypes.models import ContentType
from django.contrib.gis.db import models
from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import Point
from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
    StepValueValidator,
)
from django.db import transaction
from django.db.models import Q, QuerySet

from logistics.choices import CUSTODY_STATUS_CHOICES, UNKNOWN
from prototype.models import BaseModel, Project, Researcher
from prototype.storage import get_protected_storage

logger = logging.getLogger(__name__)


def _current_storage_field(related_name: str) -> models.ForeignKey[Any, Any]:
    """Where a sample or core section is now; set by custody events only.

    Both fields are written by logistics.services.record_custody_event()
    (#360), never by forms or imports.
    """
    return models.ForeignKey(
        "logistics.StorageLocation",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        editable=False,
        related_name=related_name,
        help_text="Where it is now, from the latest custody event.",
    )


def _custody_status_field() -> models.CharField[Any, Any]:
    """Custody status after the latest custody event."""
    return models.CharField(
        max_length=20,
        choices=CUSTODY_STATUS_CHOICES,
        default=UNKNOWN,
        editable=False,
        help_text="Custody status after the latest custody event.",
    )


class Country(models.Model):
    """Simplified Country model for basic country information."""

    name = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text="Country name",
    )
    iso_code = models.CharField(
        verbose_name="ISO code",
        max_length=3,
        unique=True,
        blank=True,
        null=True,
        help_text="ISO 3166-1 alpha-3 code",
    )
    geometry = models.MultiPolygonField(
        srid=4326,
        blank=True,
        null=True,
        help_text="Country borders",
    )

    class Meta:
        """Model metadata."""

        verbose_name = "country"
        verbose_name_plural = "countries"
        ordering = ["name"]

    def __str__(self) -> str:
        """Return the country name or a fallback string."""
        return self.name or f"Country {self.id}"  # pyright: ignore[reportAttributeAccessIssue]


class Province(models.Model):
    """Simplified Province model for administrative divisions."""

    name = models.CharField(
        max_length=100,
        help_text="Province/state name",
        blank=True,
        null=True,
    )
    country = models.ForeignKey(
        Country,
        blank=True,
        null=True,
        on_delete=models.RESTRICT,
        help_text="Country this province belongs to",
    )
    geometry = models.MultiPolygonField(
        srid=4326,
        blank=True,
        null=True,
        help_text="Province borders",
    )

    class Meta:
        """Model metadata."""

        ordering = ["name"]

    def __str__(self) -> str:
        """Return the province name or a fallback string."""
        return self.name or f"Province {self.id}"  # pyright: ignore[reportAttributeAccessIssue]


class Tag(BaseModel):
    """Represents a Tag model that is associated with a content type and optionally a project.

    Attributes:
        content_type (ForeignKey): A foreign key to the ContentType model, indicating the type of content this tag is associated with.
        word (CharField): The word or name of the tag, with a maximum length of 255 characters.
        slug (SlugField): A unique slug for the tag, with a maximum length of 255 characters. Can be blank or null.
        project (ForeignKey): An optional foreign key to the Project model, indicating the project this tag is associated with. Can be blank or null.

    Methods:
        __str__(): Returns a string representation of the tag in the format "word (content_type.name)".
        __repr__(): Returns a detailed string representation of the tag in the format "<Tag: word, content_type>".
    """

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
    )

    word = models.CharField(max_length=255)
    slug = models.SlugField(
        max_length=255,
        blank=True,
        null=True,
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="tags",
        blank=True,
        null=True,
    )

    class Meta:
        """Tag constraints."""

        constraints = [
            models.UniqueConstraint(
                fields=["slug"],
                condition=Q(slug__isnull=False),
                name="unique_tag_slug_when_not_null",
            ),
        ]

    def __str__(self) -> str:
        """Return the tag word and its associated content type name."""
        return f"{self.word} ({self.content_type.name})"

    def __repr__(self) -> str:
        """Return a detailed string representation of the Tag."""
        return f"<Tag: {self.word}, {self.content_type}>"


class SampleType(BaseModel):
    """SampleType model represents a type of sample with a unique identifier and label.

    Attributes:
        word (CharField): A short, unique identifier for the sample type.
        label (CharField): A short, abbreviated label.
        created_at (DateTimeField): The creation timestamp, automatically set.

    Methods:
        __str__(): Returns the unique word identifier of the sample type.
    """

    word = models.CharField(
        max_length=35,
        help_text="A short, unique identifier for the sample type.",
    )
    label = models.CharField(
        max_length=5,
        help_text="A short, abbreviated label.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="The creation timestamp, automatically set.",
    )

    def __str__(self) -> str:
        """Return the unique word identifier of the sample type."""
        return self.word


class StudyArea(BaseModel):
    """Model representing a study area with climate and ecozone classifications.

    Attributes:
        label (CharField): A short label for the study area.
        project (ForeignKey): A reference to the associated project.
        province (ForeignKey): A reference to the associated province, can be blank or null.
        geometry (PolygonField): The geometric representation of the study area, can be blank or null.
        climate_koeppen (CharField): The climate classification based on the Koppen system, can be blank or null.
        ecozone_schultz (CharField): The ecozone classification based on the Schultz system, can be blank or null.

    Choices:
        CHOICES_KOEPPEN: A list of tuples representing the Koppen climate classification system.
        CHOICES_SCHULTZ: A list of tuples representing the Schultz ecozone classification system.

    Meta:
        unique_together (tuple): Ensures label is unique within a project.
        verbose_name_plural (str): The plural name for the model.

    Methods:
        __str__: Returns the string representation of the study area, which is its label.
    """

    label = models.CharField(max_length=20)
    project = models.ForeignKey(
        Project,
        on_delete=models.RESTRICT,
    )
    province = models.ForeignKey(
        Province,
        on_delete=models.CASCADE,
        blank=True,
        null=True,
    )
    geometry = models.PolygonField(
        srid=4326,
        blank=True,
        null=True,
    )
    CHOICES_KOEPPEN = [
        (
            "A: Tropical climates",
            (
                ("Af", "Tropical rainforest climate"),
                (
                    "Aw",
                    "Tropical savanna climate with dry-winter characteristics",
                ),
                (
                    "As",
                    "Tropical savanna climate with dry-summer characteristics",
                ),
                ("Am", "Tropical monsoon climate"),
            ),
        ),
        (
            "B: Dry climates",
            (
                ("BWh", "Hot arid climate"),
                ("BWc", "Cold arid climate"),
                ("BSh", "Hot semi-arid climate"),
                ("BSc", "Cold semi-arid climate"),
            ),
        ),
        (
            "C: Temperate climates",
            (
                ("Csa", "Mediterranean hot summer climate"),
                ("Csb", "Mediterranean warm/cool summer climate"),
                ("Csc", "Mediterranean cold summer climate"),
                ("Cfa", "Humid subtropical climate"),
                ("Cfb", "Oceanic climate"),
                ("Cfc", "Subpolar oceanic climate"),
                ("Cwa", "Dry-winter humid subtropical climate"),
                ("Cwb", "Dry-winter subtropical highland climate"),
                ("Cwc", "Dry-winter subpolar oceanic climate"),
            ),
        ),
        (
            "D: Continental climates",
            (
                ("Dfa", "Hot-summer humid continental climate"),
                ("Dfb", "Warm-summer humid continental climate"),
                ("Dfc", "Subarctic climate"),
                ("Dfd", "Extremely cold subarctic climate"),
                (
                    "Dwa",
                    "Monsoon-influenced hot-summer humid continental climate",
                ),
                (
                    "Dwb",
                    "Monsoon-influenced warm-summer humid continental climate",
                ),
                ("Dwc", "Monsoon-influenced subarctic climate"),
                ("Dwd", "Monsoon-influenced extremely cold subarctic climate"),
                (
                    "Dsa",
                    "Mediterranean-influenced hot-summer humid continental climate",
                ),
                (
                    "Dsb",
                    "Mediterranean-influenced warm-summer humid continental climate",
                ),
                ("Dsc", "Mediterranean-influenced subarctic climate"),
                (
                    "Dsd",
                    "Mediterranean-influenced extremely cold subarctic climate",
                ),
            ),
        ),
        (
            "E: Polar and alpine climates",
            (
                ("ET", "Tundra climate"),
                ("EF", "Ice cap climate"),
            ),
        ),
    ]
    climate_koeppen = models.CharField(
        verbose_name="Köppen climate",
        max_length=3,
        choices=CHOICES_KOEPPEN,
        blank=True,
        null=True,
    )
    CHOICES_SCHULTZ = [
        ("TYR", "Tropics with year-round rain"),
        ("TSR", "Tropics with summer rain"),
        ("TSD", "Dry Tropics and subtropics"),
        ("SYR", "Subtropics with year-round rain"),
        ("SWR", "Subtropics with winter rain (Mediterranean climate)"),
        ("MHU", "Humid mid-latitudes"),
        ("MDR", "Dry mid-latitudes"),
        ("BOR", "Boreal zone"),
        ("POS", "Polar-subpolar zone"),
    ]
    ecozone_schultz = models.CharField(
        verbose_name="ecozone (Schultz)",
        max_length=3,
        choices=CHOICES_SCHULTZ,
        blank=True,
        null=True,
    )

    class Meta:
        """Meta options for StudyArea."""

        verbose_name = "study area"
        verbose_name_plural = "study areas"
        unique_together = ("project", "label")

    def __str__(self) -> str:
        """Return the study area label."""
        return str(self.label)


class Site(BaseModel):
    """Represents a Site model.

    Attributes:
        label (CharField): The label of the site, with a maximum length of 30 characters.
        study_area (ForeignKey): A foreign key to the StudyArea model, with a cascade delete option.
        tags (ManyToManyField): A many-to-many relationship with the Tag model.

    Methods:
        __str__(): Returns the string representation of the site, which is its label.
    """

    label = models.CharField(max_length=30)
    study_area = models.ForeignKey(
        StudyArea,
        on_delete=models.CASCADE,
    )
    tags = models.ManyToManyField(Tag)

    def __str__(self) -> str:
        """Return the site label."""
        return str(self.label)


class Campaign(BaseModel):
    """Represents a Campaign model.

    Attributes:
        label (CharField): The label of the campaign, with a maximum length of 20 characters; unique within a project.
        project (ForeignKey): The lead project; its members edit the campaign.
        participating_projects (ManyToManyField): Further projects that share the campaign (#368).
        date_start (DateField): The starting date of the campaign (nullable).
        date_end (DateField): The ending date of the campaign (nullable).
        destination_country (ForeignKey): Foreign key to the Country model, represents country of destination.
        study_areas (ManyToManyField): Many-to-many relationship with StudyArea model.
        season (CharField): The season code, with predefined choices relating to climate seasonality.

    Methods:
        __str__(): Returns the string representation of the campaign, which is its label.
    """

    label = models.CharField(
        max_length=20,
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.RESTRICT,
        help_text="Lead project. Whoever may change this project may change the campaign.",
    )
    participating_projects = models.ManyToManyField(
        Project,
        blank=True,
        related_name="participating_campaigns",
        help_text=(
            "Further projects that share the campaign. Their members see it"
            " and use it for their locations and transects."
        ),
    )
    date_start = models.DateField(
        verbose_name="Starting date",
        blank=True,
        null=True,
    )
    date_end = models.DateField(
        verbose_name="Ending date",
        blank=True,
        null=True,
    )
    destination_country = models.ForeignKey(
        Country,
        verbose_name="Country of destination",
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
    )
    study_areas = models.ManyToManyField(
        StudyArea,
        blank=True,
    )
    CHOICES_SEASON = [
        (
            "Temperate climates",
            (
                ("SP", "Spring"),
                ("SU", "Summer"),
                ("AU", "Autumn"),
                ("WI", "Winter"),
            ),
        ),
        (
            "Monsoonal climates",
            (
                ("WS", "Wet season"),
                ("DS", "Dry season"),
            ),
        ),
        (
            "Equatorial climates",
            (("NS", "No significant seasonality for plant growth"),),
        ),
    ]
    season = models.CharField(
        max_length=2,
        choices=CHOICES_SEASON,
        blank=True,
        null=True,
    )

    class Meta:
        """Meta options for Campaign."""

        unique_together = ("project", "label")

    def __str__(self) -> str:
        """Return the campaign label."""
        return str(self.label)


class Transect(BaseModel):
    """Represents a transect within a study area for structuring profiles by spatial location.

    Attributes:
        identifier (CharField): A unique identifier for the transect.
        study_area (ForeignKey): A reference to the associated study area.
        campaign (ForeignKey): A reference to the associated field campaign, can be null or blank.
        description (CharField): A brief description of the transect.
        multiline (MultiLineStringField): Spatial data representing the transect, can be null or blank.

    Methods:
        __str__(): Returns the string representation of the transect, which is its identifier.
    """

    identifier = models.CharField(max_length=40)
    study_area = models.ForeignKey(
        StudyArea,
        on_delete=models.RESTRICT,
    )
    campaign = models.ForeignKey(
        Campaign,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
    )
    description = models.CharField(max_length=250)
    multiline = models.MultiLineStringField(
        srid=4326,
        blank=True,
        null=True,
    )

    def __str__(self) -> str:
        """Return the transect identifier."""
        return str(self.identifier)

    def clean(self) -> None:
        """Require the campaign to be open to the study area's project."""
        super().clean()
        study_area = getattr(self, "study_area", None)
        message = campaign_project_mismatch(
            study_area.project_id if study_area else None,  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated FK _id shadow attribute; no mypy-plugin support in basedpyright
            self.campaign,
            "the study area's",
        )
        if message:
            raise ValidationError({"campaign": message})


def open_campaigns(project_ids: QuerySet[Any]) -> Q:
    """Filter for campaigns led by or shared with one of *project_ids* (#368).

    Members of these projects see such a campaign and may use it.
    """
    shared = Campaign.participating_projects.through.objects.filter(
        project_id__in=project_ids
    ).values("campaign_id")
    return Q(project_id__in=project_ids) | Q(pk__in=shared)


def campaign_project_mismatch(
    project_id: int | None, campaign: Campaign | None, whose: str
) -> str | None:
    """Return an error message if *campaign* is not open to the project.

    A campaign is open to its lead project and to its participating
    projects (#368). Shared by Transect.clean(), Location.clean() and the
    API's TransectWriteSerializer (DRF does not call clean()). Linking a
    campaign of a foreign project would also show its label to users of
    this project on the map. *whose* names the project in the message,
    e.g. "the location's".
    """
    if project_id is None or campaign is None:
        return None
    if (
        campaign.project_id == project_id  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated FK _id shadow attribute; no mypy-plugin support in basedpyright
        or campaign.participating_projects.filter(pk=project_id).exists()
    ):
        return None
    return (
        f"The campaign must belong to {whose} project or have it as a"
        " participating project."
    )


class ExposureType(BaseModel):
    """Model representing different types of geological exposures.

    Attributes:
        CHOICES_MAIN_TYPE (list of tuple): Choices for the main type of exposure.
        main_type (CharField): The main type of exposure, chosen from CHOICES_MAIN_TYPE.
        abbreviation (CharField): Abbreviation for the exposure type.
        name_ger (CharField): German name for the exposure type.
        name_en (CharField): English name for the exposure type.

    Methods:
        __str__(): Returns a string representation of the exposure type in the format "main_type: name_en (abbreviation)".
    """

    CHOICES_MAIN_TYPE = [
        ("B", "Borehole"),
        ("E", "Excavation"),
        ("O", "Outcrop"),
    ]
    main_type = models.CharField(
        choices=CHOICES_MAIN_TYPE,
        max_length=10,
    )
    abbreviation = models.CharField(max_length=5)
    name_ger = models.CharField(
        verbose_name="German name",
        max_length=100,
    )
    name_en = models.CharField(
        verbose_name="English name",
        max_length=100,
    )

    def __str__(self) -> str:
        """Return the main type, English name, and abbreviation."""
        return f"{self.main_type}: {self.name_en} ({self.abbreviation})"


class DrillingMethod(BaseModel):
    """How a borehole was drilled, e.g. percussion corer or hand auger.

    A lookup maintained by administrators: no fixed list ships with the
    code. Every role may view the entries, only superusers edit them
    (#359).

    Attributes:
        abbreviation (CharField): Short form, e.g. "PC".
        name_ger (CharField): German name.
        name_en (CharField): English name.
        liner_possible (BooleanField): Whether the method can drill with a
            closed liner. Location.clean() rejects `liner` for methods
            that cannot.
    """

    abbreviation = models.CharField(max_length=10)
    name_ger = models.CharField(verbose_name="German name", max_length=100)
    name_en = models.CharField(verbose_name="English name", max_length=100)
    liner_possible = models.BooleanField(
        default=False,
        help_text="Can this method drill with a closed liner?",
    )

    class Meta:
        """Ordering of DrillingMethod."""

        ordering = ["name_en"]

    def __str__(self) -> str:
        """Return the English name and abbreviation."""
        return f"{self.name_en} ({self.abbreviation})"


# Coordinate-system constants shared with the admin form validation.
_SRID_WGS84 = 4326
_UTM_N_SRID_MIN = 32601  # WGS84 UTM Zone 1N
_UTM_N_SRID_MAX = 32660  # WGS84 UTM Zone 60N
_UTM_S_SRID_MIN = 32701  # WGS84 UTM Zone 1S
_UTM_S_SRID_MAX = 32760  # WGS84 UTM Zone 60S
_UTM_EASTING_MIN = 100_000
_UTM_EASTING_MAX = 900_000
_WGS84_LON_MIN = -180.0
_WGS84_LON_MAX = 180.0
_WGS84_LAT_MIN = -90.0
_WGS84_LAT_MAX = 90.0
_UTM_N_NORTHING_MAX = 9_400_000
_UTM_S_NORTHING_MIN = 1_000_000
_UTM_S_NORTHING_MAX = 10_000_000


def _validate_coord_bounds(
    errors: dict[str, str],
    easting: float,
    northing: float,
    srid: int,
) -> None:
    """Populate *errors* with field-specific messages for out-of-range coordinates."""
    if srid == _SRID_WGS84:
        if not (_WGS84_LON_MIN <= easting <= _WGS84_LON_MAX):
            errors["easting"] = "Longitude must be between −180 and 180."
        if not (_WGS84_LAT_MIN <= northing <= _WGS84_LAT_MAX):
            errors["northing"] = "Latitude must be between −90 and 90."
    elif _UTM_N_SRID_MIN <= srid <= _UTM_N_SRID_MAX:
        if not (_UTM_EASTING_MIN <= easting <= _UTM_EASTING_MAX):
            errors["easting"] = (
                "UTM easting must be between 100 000 and 900 000 m."
            )
        if not (0 <= northing <= _UTM_N_NORTHING_MAX):
            errors["northing"] = (
                "UTM northing (N hemisphere) must be between 0 and 9 400 000 m."
            )
    elif _UTM_S_SRID_MIN <= srid <= _UTM_S_SRID_MAX:
        if not (_UTM_EASTING_MIN <= easting <= _UTM_EASTING_MAX):
            errors["easting"] = (
                "UTM easting must be between 100 000 and 900 000 m."
            )
        if not (_UTM_S_NORTHING_MIN <= northing <= _UTM_S_NORTHING_MAX):
            errors["northing"] = (
                "UTM northing (S hemisphere) must be between"
                " 1 000 000 and 10 000 000 m."
            )


def _wgs84_point(easting: float, northing: float, srid: int) -> Point:
    """Return the coordinates as a WGS 84 point.

    Raises:
        ValidationError: PROJ cannot transform from ``srid``. Raised on the
            coordinate fields so that forms show it there instead of the
            admin answering with a server error (#249).
    """
    pt = Point(easting, northing, srid=srid)
    if srid == _SRID_WGS84:
        return pt
    try:
        pt.transform(_SRID_WGS84)
    except GDALException as exc:
        logger.warning(
            "Transforming %s/%s from EPSG:%s to WGS 84 failed: %s",
            easting,
            northing,
            srid,
            exc,
        )
        msg = (
            f"The coordinates could not be transformed from EPSG:{srid} to "
            f"WGS 84 ({exc}). Check the CRS; if it is right, the PROJ "
            "installation on the server needs attention."
        )
        raise ValidationError({"easting": msg, "northing": msg}) from exc
    return pt


class Location(BaseModel):
    """Geographical location associated with either a project (internal) or a reference (literature).

    Attributes:
        data_source (CharField): Source type - 'internal' for project data, 'literature' for published data.
        campaign (ForeignKey): Reference to the associated Campaign (mainly for internal data).
        identifier (CharField): Unique identifier for the location.
        project (ForeignKey): Reference to the associated Project (for internal data).
        reference (ForeignKey): Reference to the associated Reference/Paper (for literature data).
        date_of_record (DateField): Date when the record was created.
        easting (FloatField): Easting coordinate in decimal degrees.
        northing (FloatField): Northing coordinate in decimal degrees.
        srid (IntegerField): Spatial Reference System Identifier (default is 4326).
        location (PointField): Geographical point representing the location.
        altitude (FloatField): Altitude in meters above sea level.
        study_site (ForeignKey): Reference to the associated Site.
        transect (ForeignKey): Reference to the associated Transect.
        processor (ForeignKey): Reference to the Researcher who processed the location.
        exposure_type (ForeignKey): Reference to the associated ExposureType.
        drilling_method (ForeignKey): How a borehole was drilled. Boreholes only.
        liner (BooleanField): Whether a borehole was drilled with a closed liner. Boreholes only.
        sampling (BooleanField): Deprecated, entered by hand; replaced by the
            derived has_samples (#367) and removed in 3.0.0.
        gradient_upslope (FloatField): Gradient upslope value.
        gradient_downslope (FloatField): Gradient downslope value.
        slope_aspect (IntegerField): Slope aspect with validators for range 0-360.
        relief_description (TextField): Qualitative description of the relief.
        current_weather_conditions (CharField): Current weather conditions with choices.
        past_weather_conditions (CharField): Past weather conditions with choices.
        tags (ManyToManyField): Tags associated with the location.

    Business Logic:
        - data_source='internal': Must have project, should have campaign
        - data_source='literature': Must have reference, project/campaign optional

    Meta:
        constraints (list): Identifier unique per campaign for locations
            without a project.
        verbose_name_plural (str): Plural name for the model.

    Methods:
        __str__: Returns the string representation of the location identifier.
        save: Overrides the save method to set the location point based on easting and northing.
    """

    DATA_SOURCE_CHOICES = [
        ("internal", "Internal Project Data"),
        ("literature", "Literature Data"),
    ]

    data_source = models.CharField(
        max_length=10,
        choices=DATA_SOURCE_CHOICES,
        default="internal",
        help_text="Source of the location data",
    )

    LOCATION_TYPE_CHOICES = [
        (
            "Sampling",
            [
                ("sampling_location", "Sampling Location"),
            ],
        ),
        (
            "Infrastructure / Logistics",
            [
                ("camp", "Camp / Base camp"),
                ("road_access", "Road access point"),
                ("infrastructure", "Infrastructure"),
            ],
        ),
        (
            "Scientific",
            [
                ("weather_station", "Weather station"),
                ("survey_point", "Survey point"),
                ("observation", "Observation point"),
            ],
        ),
        (
            "Other",
            [
                ("other", "Other"),
            ],
        ),
    ]
    location_type = models.CharField(
        max_length=30,
        choices=LOCATION_TYPE_CHOICES,
        default="sampling_location",
        help_text="Category of this location.",
    )

    campaign = models.ForeignKey(
        Campaign,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        db_index=True,
    )
    identifier = models.CharField(
        max_length=80,
        help_text="Identifier of the location, unique within its project.",
        db_index=True,
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.RESTRICT,
        db_index=True,
        blank=True,
        null=True,
        help_text=(
            "Required for all locations. For general-purpose locations "
            "(e.g. weather stations) shared across projects, assign to a "
            'project of kind "shared".'
        ),
    )

    reference = models.ForeignKey(
        "bibliography.Reference",
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="Reference/Paper for literature data",
    )
    date_of_record = models.DateField(
        auto_now=False,
        auto_now_add=False,
        blank=True,
        null=True,
    )
    easting = models.FloatField(
        verbose_name="easting / longitude",
        blank=True,
        null=True,
        help_text="X coordinate — longitude in decimal degrees (EPSG:4326) or easting in metres (UTM).",
    )
    northing = models.FloatField(
        verbose_name="northing / latitude",
        blank=True,
        null=True,
        help_text="Y coordinate — latitude in decimal degrees (EPSG:4326) or northing in metres (UTM).",
    )
    srid = models.IntegerField(
        verbose_name="SRID",
        default=4326,
        help_text="EPSG code — e.g. 4326 (WGS-84 decimal degrees), 32632 (UTM zone 32N), 32633 (UTM zone 33N).",
    )
    location = models.PointField(
        srid=4326,
        blank=True,
        null=True,
    )
    altitude = models.FloatField(
        blank=True,
        null=True,
        help_text="in meters above sea level",
    )
    gps_accuracy = models.FloatField(
        verbose_name="GPS accuracy",
        blank=True,
        null=True,
        help_text="Horizontal accuracy of the GPS measurement in meters.",
    )
    POSITIONING_METHOD_CHOICES = [
        (
            "Centimeter-level",
            [
                ("rtk_gnss", "RTK GNSS"),
                ("total_station", "Total Station / Theodolite"),
            ],
        ),
        (
            "Submeter-level",
            [
                ("gnss_rover", "GNSS Rover (survey-grade)"),
            ],
        ),
        (
            "Meter-level",
            [
                ("handheld_gps", "Handheld GPS"),
                ("smartphone", "Smartphone"),
            ],
        ),
        (
            "Low accuracy",
            [
                ("map_digitized", "Topographic map / digitized"),
                ("estimated", "Estimated / literature"),
            ],
        ),
    ]
    positioning_method = models.CharField(
        max_length=20,
        choices=POSITIONING_METHOD_CHOICES,
        blank=True,
        null=True,
        help_text="Device or method used to determine the coordinates.",
    )
    study_site = models.ForeignKey(
        Site,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
    )
    transect = models.ForeignKey(
        Transect,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
    )
    processor = models.ForeignKey(
        Researcher,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
    )
    exposure_type = models.ForeignKey(
        ExposureType,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
    )
    drilling_method = models.ForeignKey(
        DrillingMethod,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="How the borehole was drilled. Boreholes only.",
    )
    liner = models.BooleanField(
        default=False,
        help_text=(
            "Drilled with a closed liner (as opposed to an open sampler)?"
            " Boreholes only."
        ),
    )
    sampling = models.BooleanField(
        default=False,
        help_text=(
            "Deprecated: entered by hand and no longer written. Whether"
            " samples were taken is derived from the recorded samples"
            " (has_samples). Removed in 3.0.0."
        ),
    )
    gradient_upslope = models.FloatField(
        blank=True,
        null=True,
    )
    gradient_downslope = models.FloatField(
        blank=True,
        null=True,
    )
    slope_aspect = models.IntegerField(
        validators=[
            MaxValueValidator(360),
            MinValueValidator(0),
        ],
        blank=True,
        null=True,
    )
    relief_description = models.TextField(
        blank=True,
        null=True,
        help_text="Qualitative description of the relief.",
    )

    CHOICES_CURRENTWEATHER = [
        ("SU", "Sunny/clear"),
        ("PC", "Partly cloudy"),
        ("OV", "Overcast"),
        ("RA", "Rain"),
        ("SL", "Sleet"),
        ("SN", "Snow"),
    ]
    current_weather_conditions = models.CharField(
        max_length=2,
        choices=CHOICES_CURRENTWEATHER,
        blank=True,
        null=True,
    )

    CHOICES_PASTWEATHER = [
        ("NM", "No rain the last month"),
        ("NW", "No rain in the last week"),
        ("ND", "No rain the last 24 hours"),
        ("RD", "Rain but no heavy rain the last 24 hours"),
        (
            "RH",
            "Heavy rain for some days or excessive rain in the last 24 hours",
        ),
        ("RE", "Extremely rainy or snow melting"),
    ]

    past_weather_conditions = models.CharField(
        max_length=2,
        choices=CHOICES_PASTWEATHER,
        blank=True,
        null=True,
    )
    tags = models.ManyToManyField(
        Tag,
        blank=True,
    )
    field_photos = GenericRelation(
        "FieldPhoto",
        related_query_name="location",
    )

    class Meta:
        """Meta options for Location."""

        verbose_name = "location"
        verbose_name_plural = "locations"
        constraints = [
            # Literature locations have no project: their identifier is
            # unique per campaign. Locations of a project are checked per
            # project in clean(), so projects sharing a campaign (#368) may
            # use the same identifier.
            models.UniqueConstraint(
                fields=["campaign", "identifier"],
                condition=Q(project__isnull=True),
                name="unique_location_identifier_per_campaign_without_project",
            ),
        ]

    def __str__(self) -> str:
        """Return the location identifier."""
        return f"{self.identifier}"

    def clean(self) -> None:
        """Validate data_source logic and coordinate ranges."""
        if self.data_source == "internal":
            if not self.project:
                msg = (
                    "A project is required. For general-purpose locations "
                    "shared across projects (e.g. weather stations), assign "
                    'to a project of kind "shared".'
                )
                raise ValidationError(msg)
            if self.reference:
                msg = (
                    "Internal data source cannot have a reference assignment."
                )
                raise ValidationError(msg)
        elif self.data_source == "literature" and not self.reference:
            msg = "Literature data source requires a reference assignment."
            raise ValidationError(msg)

        message = campaign_project_mismatch(
            self.project_id,  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated FK _id shadow attribute; no mypy-plugin support in basedpyright
            self.campaign,
            "the location's",
        )
        if message:
            raise ValidationError({"campaign": message})
        self._validate_coordinates()
        self._validate_identifier_unique_in_project()
        self._validate_drilling()

    @property
    def is_borehole(self) -> bool:
        """Whether the exposure type is a borehole (main type "B")."""
        return (
            self.exposure_type is not None
            and self.exposure_type.main_type == "B"
        )

    def _validate_drilling(self) -> None:
        """Allow drilling method and liner only where they mean something.

        Both describe how a borehole was drilled, so outcrops, excavations
        and locations without an exposure type carry neither, and a liner
        needs a method that can use one (#359).
        """
        errors: dict[str, str] = {}
        if not self.is_borehole:
            if self.drilling_method is not None:
                errors["drilling_method"] = (
                    "Only boreholes have a drilling method."
                )
            if self.liner:
                errors["liner"] = "Only boreholes are drilled with a liner."
        elif (
            self.liner
            and self.drilling_method is not None
            and not self.drilling_method.liner_possible
        ):
            errors["liner"] = (
                f"{self.drilling_method} does not drill with a liner."
            )
        if errors:
            raise ValidationError(errors)

    def _validate_coordinates(self) -> None:
        """Check the coordinate ranges and that PROJ can transform them."""
        if self.easting is None or self.northing is None:
            return
        errors: dict[str, str] = {}
        _validate_coord_bounds(errors, self.easting, self.northing, self.srid)
        if errors:
            raise ValidationError(errors)
        # Validates the transform too, so a PROJ failure is a form error
        # rather than a server error from save() (#249).
        _wgs84_point(self.easting, self.northing, self.srid)

    def _validate_identifier_unique_in_project(self) -> None:
        """Reject an identifier another location of the project already has.

        Stopgap for #256 until 3.0 adds UniqueConstraint(project,
        identifier): the database constraint covers locations without a
        project only (per campaign, #368). save() runs
        full_clean(), so the form, the table import and scripts all pass
        through here. `manage.py check_duplicates` lists existing offenders.
        """
        if not self.project or not self.identifier:
            return
        clash = (
            Location.objects.filter(
                project=self.project, identifier=self.identifier
            )
            .exclude(pk=self.pk)
            .exists()
        )
        if clash:
            raise ValidationError(
                {
                    "identifier": (
                        f"A location with the identifier "
                        f"{self.identifier!r} already exists in this project."
                    )
                }
            )

    def save(self, *args: object, **kwargs: object) -> None:
        """Compute the location point from easting/northing before saving."""
        if self.easting is not None and self.northing is not None:
            self.location = _wgs84_point(
                self.easting, self.northing, self.srid
            )
        else:
            self.location = None
        # full_clean() (not just clean()) so field-level validators (e.g.
        # slope_aspect's Min/MaxValueValidator) are enforced on every save
        # path, not only when going through the admin's ModelForm - bulk
        # import (resources.py) and direct ORM/script .save() used to skip
        # them entirely.
        self.full_clean()
        super().save(*args, **kwargs)


# How many sample identifiers a validation message names before it
# adds "and more".
_LISTED_SAMPLES = 10


def _format_identifiers(identifiers: list[str]) -> str:
    """Join sample identifiers for a message, cut after _LISTED_SAMPLES.

    Callers fetch at most _LISTED_SAMPLES + 1 rows, so a longer list only
    says that more exist, not how many.
    """
    shown = ", ".join(identifiers[:_LISTED_SAMPLES])
    if len(identifiers) > _LISTED_SAMPLES:
        return f"{shown} and more"
    return shown


class Layer(BaseModel):
    """Layer model representing a geological layer with various attributes.

    Attributes:
        location (ForeignKey): Reference to the Location model.
        identifier (IntegerField): Identifier for the layer; unique within a location.
        token (CharField): Optional token with a maximum length of 7 characters.
        description (CharField): Optional description with a maximum length of 500 characters.
        depth_top (FloatField): Optional top depth of the layer.
        depth_bottom (FloatField): Optional bottom depth of the layer.
        thickness (FloatField): Optional thickness of the layer, calculated as the difference between depth_bottom and depth_top.
        structure (CharField): Optional structure type of the layer, chosen from predefined choices.
        fine_soil_field (CharField): Optional fine soil field with a maximum length of 6 characters.
        munsell_hue_value (FloatField): Optional Munsell hue value with validators for range and step.
        munsell_hue (CharField): Optional Munsell hue, chosen from predefined choices.
        munsell_value (FloatField): Optional Munsell value with validators for range and step.
        munsell_chroma (FloatField): Optional Munsell chroma with validators for range and step.
        calcite (FloatField): Optional calcite content with validators for range and step.
        secondary_calcite (BooleanField): Optional boolean indicating the presence of secondary calcite.
        tags (ManyToManyField): Many-to-many relationship with the Tag model.

    Meta:
        unique_together (tuple): Ensures identifier is unique within a location.

    Methods:
        _thickness(): Calculates and returns the thickness of the layer.
        save(): Overrides the save method to calculate thickness before saving.
    """

    location = models.ForeignKey(
        Location,
        on_delete=models.CASCADE,
    )
    identifier = models.IntegerField(
        help_text=(
            "A whole number, unique within the location, e.g. 1, 2, 3."
            " Unlike other identifiers it holds no letters."
        ),
    )
    token = models.CharField(
        max_length=7,
        blank=True,
        null=True,
    )
    description = models.CharField(
        max_length=500,
        blank=True,
        null=True,
    )
    depth_top = models.FloatField(
        blank=True,
        null=True,
    )
    depth_bottom = models.FloatField(
        blank=True,
        null=True,
    )

    @property
    def thickness(self) -> float | None:
        """Calculates layer thickness from depth_top and depth_bottom."""
        if self.depth_top is not None and self.depth_bottom is not None:
            return self.depth_bottom - self.depth_top
        return None

    structure_choices = [
        ("ein", "Single grain structure"),
        ("kit", "Cemented structure"),
        ("koh", "Coherent structure"),
        ("ris", "Fissured structure"),
        ("sau", "Columnar structure"),
        ("shi", "Layered structure"),
        ("kru", "Crumb structure"),
        ("sub", "Subangular blocky structure"),
        ("pol", "Angular blocky structure"),
        ("pri", "Prismatic structure"),
        ("pla", "Platy structure"),
    ]
    structure = models.CharField(
        max_length=3,
        blank=True,
        null=True,
        choices=structure_choices,
    )

    fine_soil_field = models.CharField(
        max_length=6,
        blank=True,
        null=True,
        verbose_name="Fine soil",
        help_text="Finger test for soil texture",
    )

    hue_choices = [
        ("R", "R"),
        ("Y", "Y"),
        ("B", "B"),
        ("P", "P"),
        ("YR", "YR"),
        ("GY", "GY"),
        ("BG", "BG"),
        ("PB", "PB"),
        ("RP", "RP"),
    ]
    munsell_hue_value = models.FloatField(
        blank=True,
        null=True,
        validators=[
            MinValueValidator(0.0),
            MaxValueValidator(10),
            StepValueValidator(0.5),
        ],
    )
    munsell_hue = models.CharField(
        max_length=2,
        blank=True,
        null=True,
        choices=hue_choices,
    )
    munsell_value = models.FloatField(
        blank=True,
        null=True,
        validators=[
            MinValueValidator(0),
            MaxValueValidator(10),
            StepValueValidator(0.5),
        ],
    )
    munsell_chroma = models.FloatField(
        blank=True,
        null=True,
        validators=[
            MinValueValidator(0),
            MaxValueValidator(12),
            StepValueValidator(0.5),
        ],
    )
    calcite = models.FloatField(
        blank=True,
        null=True,
        validators=[
            MinValueValidator(0.0),
            MaxValueValidator(10),
            StepValueValidator(0.5),
        ],
    )
    secondary_calcite = models.BooleanField(
        default=False,
        blank=True,
        null=True,
    )
    tags = models.ManyToManyField(
        Tag,
        blank=True,
    )
    field_photos = GenericRelation(
        "FieldPhoto",
        related_query_name="layer",
    )

    class Meta:
        """Meta options for Layer."""

        unique_together = ("location", "identifier")

    def __str__(self) -> str:
        """Return the location identifier and layer identifier."""
        return str(f"{self.location}-{self.identifier}")

    def clean(self) -> None:
        """Refuse a location change while samples refer to this layer."""
        self._check_location_unchanged()

    def save(self, *args: object, **kwargs: object) -> None:
        """Refuse a location change while samples refer to this layer.

        Checked here as well as in clean() because Layer.save() does not
        call full_clean(): imports and scripts reach save() directly.
        """
        self._check_location_unchanged()
        super().save(*args, **kwargs)

    def _check_location_unchanged(self) -> None:
        """Raise if location changes while samples point at this layer.

        Moving the layer would leave every sample on it with a layer from
        one location and a location of another (rule K1 in Sample.clean).
        """
        if self.pk is None:
            return
        stored = (
            Layer.objects.filter(pk=self.pk)
            .values_list("location_id", flat=True)
            .first()
        )
        if stored is None or stored == self.location_id:  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            return
        identifiers = list(
            Sample.objects.filter(layer_id=self.pk)
            .order_by("identifier")
            .values_list("identifier", flat=True)[: _LISTED_SAMPLES + 1]
        )
        if identifiers:
            msg = (
                "The location of this layer cannot change while samples"
                f" refer to it: {_format_identifiers(identifiers)}."
                " Move or detach the samples first."
            )
            raise ValidationError({"location": msg})


class CoreSection(BaseModel):
    """A kept part of a borehole's core, e.g. one liner segment or half.

    A 12 m core is stored as several segments, often split lengthwise into
    an archive and a working half that end up in different boxes. A sample
    taken from kept core material points to its section (`Sample.core_section`);
    samples taken in the field point only to the location (#359).

    Attributes:
        location (ForeignKey): The borehole. Cannot change once samples or
            halves refer to the section.
        identifier (CharField): Segment name or number, e.g. "3" or "C3".
        depth_top (DecimalField): Drilled top depth in cm, like sample
            depths. Core loss and compaction are not modelled.
        depth_bottom (DecimalField): Drilled bottom depth in cm.
        half (CharField): Whole section, or its archive or working half.
        split_from (ForeignKey): For a half, the whole section it was split
            from. Halves share location, identifier and depths with it.
        note (TextField): Free remarks, e.g. on the state of the material.
        current_storage (ForeignKey): Where the section is now. Set only by
            custody events (logistics.services.record_custody_event).
        custody_status (CharField): Custody status after the latest
            custody event, e.g. in storage or split.
    """

    WHOLE = "whole"
    ARCHIVE = "archive"
    WORKING = "working"
    HALF_CHOICES = [
        (WHOLE, "Whole"),
        (ARCHIVE, "Archive half"),
        (WORKING, "Working half"),
    ]
    _DEPTH_HELP = (
        "Drilled depth in cm, like sample depths. Core loss and compaction"
        " are not corrected."
    )

    location = models.ForeignKey(
        Location,
        on_delete=models.RESTRICT,
        related_name="core_sections",
        help_text="The borehole this section comes from.",
    )
    identifier = models.CharField(max_length=40)
    depth_top = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        help_text=_DEPTH_HELP,
    )
    depth_bottom = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        help_text=_DEPTH_HELP,
    )
    half = models.CharField(max_length=10, choices=HALF_CHOICES, default=WHOLE)
    split_from = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        related_name="halves",
        help_text="For a half: the whole section it was split from.",
    )
    note = models.TextField(blank=True)
    current_storage = _current_storage_field("core_sections")
    custody_status = _custody_status_field()

    class Meta:
        """Uniqueness and ordering of CoreSection."""

        constraints = [
            models.UniqueConstraint(
                fields=["location", "identifier", "half"],
                name="unique_core_section_half_per_location",
            ),
        ]
        ordering = ["location", "depth_top", "identifier", "half"]

    def __str__(self) -> str:
        """Return location and identifier, plus the half if split."""
        label = f"{self.location}-{self.identifier}"
        if self.half != self.WHOLE:
            label += f" ({self.get_half_display().lower()})"  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
        return label

    def clean(self) -> None:
        """Check borehole, depths, halves and the location lock."""
        errors: dict[str, list[str]] = {}
        if self.location_id is not None and not self.location.is_borehole:  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            errors.setdefault("location", []).append(
                "Core sections belong to boreholes only."
            )
        if (
            self.depth_top is not None
            and self.depth_bottom is not None
            and self.depth_top >= self.depth_bottom
        ):
            errors.setdefault("depth_bottom", []).append(
                "The bottom depth must be greater than the top depth."
            )
        self._check_half(errors)
        self._check_location_unchanged(errors)
        if errors:
            raise ValidationError(errors)

    def _check_half(self, errors: dict[str, list[str]]) -> None:
        """A half is split from a whole section and matches it."""
        source = self.split_from
        if source is None:
            if self.half != self.WHOLE:
                errors.setdefault("split_from", []).append(
                    "A half needs the whole section it was split from."
                )
            return
        if self.half == self.WHOLE or source.half != self.WHOLE:
            errors.setdefault("split_from", []).append(
                "Only an archive or working half is split from a whole"
                " section."
            )
            return
        differing = [
            field
            for field in (
                "location",
                "identifier",
                "depth_top",
                "depth_bottom",
            )
            if getattr(self, field) != getattr(source, field)
        ]
        if differing:
            errors.setdefault("split_from", []).append(
                f"A half has the {', '.join(differing)} of the section it"
                f" was split from ({source})."
            )

    def _check_location_unchanged(self, errors: dict[str, list[str]]) -> None:
        """Refuse a location change once samples or halves refer to it."""
        if self.pk is None:
            return
        stored = (
            CoreSection.objects.filter(pk=self.pk)
            .values_list("location_id", flat=True)
            .first()
        )
        if stored is None or stored == self.location_id:  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            return
        has_halves = CoreSection.objects.filter(split_from_id=self.pk).exists()
        has_samples = Sample.objects.filter(core_section_id=self.pk).exists()
        if has_halves or has_samples:
            errors.setdefault("location", []).append(
                "The location of this section cannot change while samples"
                " or halves refer to it."
            )

    def save(self, *args: object, **kwargs: object) -> None:
        """Validate on every save path, then save."""
        self.full_clean()
        super().save(*args, **kwargs)


class Sample(BaseModel):
    """Model representing a Sample that belongs to a Project.

    Attributes:
        identifier (CharField): Unique identifier for the sample.
        project (ForeignKey): Reference to the project this sample belongs to.
        date (DateField): Date when the sample was taken.
        location (ForeignKey): Reference to the location where the sample was taken.
        processor (ForeignKey): Reference to the Researcher member who processed the sample.
        parent (ForeignKey): Reference to the parent sample, if any.
        description (CharField): Description of the sample.
        material (CharField): Material of the sample.
        layer (ForeignKey): Reference to the layer where the sample was found.
        core_section (ForeignKey): The kept core section the sample was taken
            from. Empty for samples taken in the field.
        current_storage (ForeignKey): Where the sample is now. Set only by
            custody events (logistics.services.record_custody_event); a new
            subsample starts where its parent is.
        custody_status (CharField): Custody status after the latest
            custody event, e.g. in storage or consumed.
        status (CharField): Review status of the sample's data.
        preparation_state (CharField): What was done to the material:
            unprocessed, in preparation or prepared. Set by hand; custody
            events do not change it (#361).
        weight (DecimalField): Weight of the sample in grams, not negative.
        depth_top (DecimalField): Depth at the top of the sample (in cm). For literature data with only midpoint, use same value as depth_bottom.
        depth_bottom (DecimalField): Depth at the bottom of the sample (in cm), not above depth_top. For literature data with only midpoint, use same value as depth_top.
        depth_mid (property): Midpoint depth of the sample, automatically calculated from top and bottom values.
        type (ForeignKey): Reference to the type of sample.
        tags (ManyToManyField): Tags associated with the sample.

    Business Logic:
        - Sample needs either a project OR a location (or both)
        - Location, layer, core section, parent sample and project must
          agree: layer and core section belong to the location, the sample
          lies within the core section's depths, a subsample has its
          parent's location, project, layer and core section (or a half
          split from it), and a sample is never its own ancestor (#357)
        - Empty fields are filled from the parent, then the layer or core
          section, then the location
        - A sample with subsamples changes location, layer or core section
          only together with them, through
          field_data.consistency.move_sample_with_subsamples

    Methods:
        clean(): Checks that location, layer, core section, parent and
            project agree.
        save(): Fills empty fields from related records, then validates.
    """

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("reviewed", "Reviewed"),
        ("accepted", "Accepted"),
        ("rejected", "Rejected"),
        ("archived", "Archived"),
    ]
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft",
        help_text=(
            "Review status of the sample's data. Says nothing about what was"
            " done to the material; see preparation state."
        ),
    )

    UNPROCESSED = "unprocessed"
    IN_PREPARATION = "in_preparation"
    PREPARED = "prepared"
    PREPARATION_CHOICES = [
        (UNPROCESSED, "Unprocessed"),
        (IN_PREPARATION, "In preparation"),
        (PREPARED, "Prepared"),
    ]
    preparation_state = models.CharField(
        max_length=20,
        choices=PREPARATION_CHOICES,
        default=UNPROCESSED,
        help_text=(
            "What was done to the material, set by hand. Separate from the"
            " review status of the data and from where the sample is kept."
        ),
    )

    identifier = models.CharField(
        max_length=40,
        help_text="Name of the sample, unique within its project.",
    )
    igsn = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name="International Generic Sample Number",
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="Decides who may see and change the sample. A sample needs a project or a location.",
    )

    date = models.DateField(
        blank=True,
        null=True,
        help_text="Day the sample was taken.",
    )
    location = models.ForeignKey(
        Location,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="Where the sample was taken. Fields left empty are filled from the parent sample, then the layer or core section, then the location.",
    )

    processor = models.ForeignKey(
        Researcher,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="Person who processed the sample.",
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        related_name="children",
        on_delete=models.RESTRICT,
        help_text="The sample this one was split from. A subsample keeps its parent's location, project and layer, and its core section or a half split from it.",
    )

    description = models.CharField(
        max_length=40,
        blank=True,
        null=True,
        help_text="Short free text, up to 40 characters.",
    )
    material = models.CharField(
        max_length=40,
        blank=True,
        null=True,
    )
    layer = models.ForeignKey(
        Layer,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="Layer of the location the sample was taken from.",
    )
    core_section = models.ForeignKey(
        CoreSection,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        related_name="samples",
        help_text=(
            "The kept core section the sample was taken from. Leave empty"
            " for samples taken in the field."
        ),
    )
    current_storage = _current_storage_field("samples")
    custody_status = _custody_status_field()
    weight = models.DecimalField(
        verbose_name="weight [g]",
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    depth_top = models.DecimalField(
        verbose_name="depth top [cm]",
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        help_text="Depth below the surface. For literature data with only a midpoint depth, enter the same value in both depth fields.",
    )

    depth_bottom = models.DecimalField(
        verbose_name="depth bottom [cm]",
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        help_text="Depth below the surface, at least the top depth. For literature data with only a midpoint depth, enter the same value in both depth fields.",
    )

    @property
    def depth_mid(self) -> float | None:
        """Calculate the midpoint depth of the sample."""
        if self.depth_top is not None and self.depth_bottom is not None:
            return float((self.depth_top + self.depth_bottom) / 2)
        return None

    type = models.ForeignKey(
        SampleType,
        blank=True,
        null=True,
        on_delete=models.RESTRICT,
        help_text="Kind of sample, from the list of sample types.",
    )
    tags = models.ManyToManyField(
        Tag,
        blank=True,
    )

    class Meta:
        """Sample constraints."""

        constraints = [
            models.UniqueConstraint(
                fields=["project", "identifier"],
                name="unique_sample_identifier_per_project",
            ),
        ]

    # Set by move_sample_with_subsamples() so the subsample check in clean()
    # lets the whole subtree move together. Not a field.
    _moving_subtree: bool = False

    def clean(self) -> None:
        """Check that location, layer, parent sample and project agree.

        The rules (numbered as in issue #357):

        - K1: the layer belongs to the sample's location.
        - K2: the core section belongs to the sample's location.
        - K3: a subsample has its parent's location and project.
        - K4: a subsample has its parent's layer, or none, and its parent's
          core section, a half split from it, or none.
        - K5: the parent is neither the sample itself nor a descendant.
        - K6: the sample's depths lie within the core section's.
        - K8: the project is the location's project.
        - V1: the top depth is not below the bottom depth (#340).

        K3, K4 and K6 compare only values that are set on both sides;
        save() fills empty fields from the parent before it validates.

        Changing location, layer or core section of a sample that has
        subsamples is refused: use move_sample_with_subsamples() to move
        them together.
        """
        if not self.project and not self.location:
            msg = "Sample must have either a project or a location."
            raise ValidationError(msg)

        errors: dict[str, list[str]] = {}
        self._check_depth_order(errors)
        self._check_layer(errors)
        if self.core_section is not None:
            self._check_core_section(self.core_section, errors)
        self._check_project(errors)
        if self.parent is not None:
            self._check_parent(self.parent, errors)
        self._check_subsamples_follow(errors)
        if errors:
            raise ValidationError(errors)

    def _check_depth_order(self, errors: dict[str, list[str]]) -> None:
        """V1: the top depth is not below the bottom depth.

        Equal depths are allowed: literature data with only a midpoint
        depth enters it as both.
        """
        if (
            self.depth_top is not None
            and self.depth_bottom is not None
            and self.depth_top > self.depth_bottom
        ):
            errors.setdefault("depth_bottom", []).append(
                f"The bottom depth ({self.depth_bottom} cm) is above the top"
                f" depth ({self.depth_top} cm). Depths count downwards from"
                " the surface."
            )

    def _check_layer(self, errors: dict[str, list[str]]) -> None:
        """K1: the layer belongs to the sample's location."""
        if (
            self.layer is not None
            and self.location is not None
            and self.layer.location_id != self.location.pk  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
        ):
            errors.setdefault("layer", []).append(
                f"Layer {self.layer} belongs to location"
                f" {self.layer.location}, not to {self.location}."
            )

    def _check_core_section(
        self, section: CoreSection, errors: dict[str, list[str]]
    ) -> None:
        """K2 and K6: the core section fits location and depths."""
        if (
            self.location is not None
            and section.location_id != self.location.pk  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
        ):
            errors.setdefault("core_section", []).append(
                f"Core section {section} belongs to location"
                f" {section.location}, not to {self.location}."
            )
        outside = (
            self.depth_top is not None
            and section.depth_top is not None
            and self.depth_top < section.depth_top
        ) or (
            self.depth_bottom is not None
            and section.depth_bottom is not None
            and self.depth_bottom > section.depth_bottom
        )
        if outside:
            errors.setdefault("core_section", []).append(
                f"The sample's depths lie outside core section {section}"
                f" ({section.depth_top}-{section.depth_bottom} cm)."
            )

    def _check_project(self, errors: dict[str, list[str]]) -> None:
        """K8: the project is the location's project."""
        if (
            self.project
            and self.location
            and self.location.project
            and self.location.project != self.project
        ):
            errors.setdefault("project", []).append(
                "Sample project must match location project."
            )

    def _check_parent(
        self, parent: Sample, errors: dict[str, list[str]]
    ) -> None:
        """K3, K4 and K5: a subsample agrees with its parent."""
        if self.pk is not None and self._is_own_ancestor(parent):
            errors.setdefault("parent", []).append(
                "A sample cannot be its own parent or the parent of one"
                " of its ancestors."
            )
            return
        for field in ("location", "project", "layer"):
            own = getattr(self, field)
            theirs = getattr(parent, field)
            if own is not None and theirs is not None and own != theirs:
                errors.setdefault(field, []).append(
                    f"Parent sample {parent} has {field} {theirs}; a"
                    f" subsample must have the same {field} or leave it"
                    " empty."
                )
        self._check_parent_core_section(parent, errors)

    def _check_parent_core_section(
        self, parent: Sample, errors: dict[str, list[str]]
    ) -> None:
        """K4: a subsample comes from the parent's section or a half of it."""
        own_section = self.core_section
        parent_section = parent.core_section
        if (
            own_section is not None
            and parent_section is not None
            and own_section != parent_section
            and own_section.split_from_id != parent_section.pk  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
        ):
            errors.setdefault("core_section", []).append(
                f"Parent sample {parent} comes from core section"
                f" {parent_section}; a subsample must come from the same"
                " section, a half split from it, or leave it empty."
            )

    def _is_own_ancestor(self, parent: Sample) -> bool:
        """K5: True if *parent* is this sample or one of its descendants.

        Walks up from *parent*. The visited set stops the walk on a cycle
        that already exists in the data, written by a bulk update.
        """
        visited: set[int] = set()
        current: Sample | None = parent
        while current is not None:
            if current.pk == self.pk:
                return True
            if current.pk in visited:
                return False
            visited.add(current.pk)
            current = current.parent
        return False

    def _check_subsamples_follow(self, errors: dict[str, list[str]]) -> None:
        """Refuse a location, layer or core section change with subsamples."""
        if self.pk is None or self._moving_subtree:
            return
        fields = ("location", "layer", "core_section")
        stored = (
            Sample.objects.filter(pk=self.pk)
            .values_list(*(f"{field}_id" for field in fields))
            .first()
        )
        if stored is None:
            return
        changed = [
            field
            for field, old in zip(fields, stored, strict=True)
            if old != getattr(self, f"{field}_id")
        ]
        if not changed:
            return
        identifiers = list(
            Sample.objects.filter(parent_id=self.pk)
            .order_by("identifier")
            .values_list("identifier", flat=True)[: _LISTED_SAMPLES + 1]
        )
        if identifiers:
            for field in changed:
                errors.setdefault(field, []).append(
                    f"This sample has subsamples"
                    f" ({_format_identifiers(identifiers)}). Use the"
                    ' "Move with subsamples" action to change its'
                    f" {field} together with theirs."
                )

    def _fill_from_relations(self) -> None:
        """Fill empty fields from parent, then layer or core section, then location.

        Only empty fields are filled. A value that disagrees stays as it
        is, so clean() reports the conflict instead of hiding it.
        """
        if self.parent is not None:
            self._fill_from_parent(self.parent)
        if self.location is None:
            source = self.layer or self.core_section
            if source is not None:
                self.location = source.location
        if self.location and self.location.project and not self.project:
            self.project = self.location.project

    def _fill_from_parent(self, parent: Sample) -> None:
        """Take location, project, layer and core section from *parent*.

        Only empty fields are filled. Layer and core section are only
        taken when the sample sits at the parent's location; at another
        location clean() reports the conflict.
        """
        if self.location is None:
            self.location = parent.location
        if self.project is None:
            self.project = parent.project
        if self.location != parent.location:
            return
        if self.layer is None:
            self.layer = parent.layer
        if self.core_section is None:
            self.core_section = parent.core_section

    def save(self, *args: object, **kwargs: object) -> None:
        """Fill empty fields from related records, then validate and save."""
        self._fill_from_relations()

        # full_clean() (not just clean()) so field-level validators are
        # enforced on every save path - see Location.save()'s equivalent
        # change (tech debt FD7) for the full rationale.
        self.full_clean()
        creating = self.pk is None
        with transaction.atomic():
            super().save(*args, **kwargs)
            if creating and self.parent is not None:
                self._start_where_parent_is(self.parent)

    def _start_where_parent_is(self, parent: Sample) -> None:
        """Store a new subsample where its parent is now (#360).

        Writes a "derived" custody event when the parent has a current
        storage location; the parent itself is unchanged.
        """
        storage_id = (
            Sample.objects.filter(pk=parent.pk)
            .values_list("current_storage_id", flat=True)
            .first()
        )
        if storage_id is None:
            return
        # Imported here: logistics.services imports this module.
        from logistics.models import CustodyEvent, StorageLocation
        from logistics.services import record_custody_event

        record_custody_event(
            sample=self,
            kind=CustodyEvent.DERIVED,
            to_storage=StorageLocation.objects.get(pk=storage_id),
            note=f"Subsample of {parent}.",
        )

    def __str__(self) -> str:
        """Return the sample identifier."""
        return str(self.identifier)


class FieldPhoto(BaseModel):
    """Field documentation (photos, sketches, notes) attached to any record.

    Uses a generic relation so a single model can hold stratigraphic photos,
    profile sketches, and scanned field notes for Locations, Layers, or any
    other model. Attach via the ``field_photos`` GenericRelation on the
    target model.

    Attributes:
        content_type (ForeignKey): Content type of the record this photo belongs to.
        object_id (PositiveIntegerField): Primary key of the related record.
        content_object (GenericForeignKey): The related record itself.
        file (FileField): The uploaded photo, sketch, or note file.
        caption (CharField): Optional short caption describing the file.
        taken_at (DateTimeField): Optional timestamp when the photo was taken.

    Methods:
        __str__(): Returns the caption if set, otherwise the file name.
    """

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
    )
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")

    file = models.FileField(
        upload_to="field_photos/",
        storage=get_protected_storage,
        help_text="Photo, sketch, or scanned field note.",
    )
    caption = models.CharField(
        max_length=200,
        blank=True,
        help_text="Short description of the photo or sketch.",
    )
    taken_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the photo was taken in the field.",
    )

    class Meta:
        """Meta options for FieldPhoto."""

        verbose_name = "field photo"
        verbose_name_plural = "field photos"
        indexes = [
            models.Index(fields=["content_type", "object_id"]),
        ]

    def __str__(self) -> str:
        """Return the caption if set, otherwise the file name."""
        return self.caption or self.file.name or ""
