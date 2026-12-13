"""Models for raster data management: data sources, scenes, and datasets."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from django.conf import settings
from django.contrib.gis.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator

from prototype.models import BaseModel
from prototype.storage import get_protected_storage

if TYPE_CHECKING:
    from django.db.models.fields.related_descriptors import RelatedManager


class DataSource(BaseModel):
    """Describes the origin, sensor, or product of a raster dataset.

    Examples: "Sentinel-2 L2A", "Copernicus DEM 30m", "Landsat 9 OLI".
    """

    name = models.CharField(max_length=200, unique=True)
    provider = models.CharField(max_length=200, blank=True)
    platform = models.CharField(max_length=200, blank=True)
    product_type = models.CharField(max_length=200, blank=True)
    typical_resolution_m = models.FloatField(
        verbose_name="typical resolution [m]", null=True, blank=True
    )
    temporal_resolution_days = models.FloatField(
        verbose_name="temporal resolution [days]",
        null=True,
        blank=True,
        help_text="Revisit interval in days. Null for static products (e.g. DEM).",
    )
    band_descriptions = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Ordered list of band descriptions, "
            'e.g. ["Blue (490 nm)", "Green (560 nm)"].'
        ),
    )
    url = models.URLField(
        verbose_name="URL",
        blank=True,
        help_text="Link to product documentation.",
    )
    notes = models.TextField(blank=True)

    class Meta:
        """Model metadata."""

        verbose_name = "data source"
        verbose_name_plural = "data sources"
        ordering = ["name"]

    def __str__(self) -> str:
        """Return the data source name."""
        return self.name


class RasterScene(BaseModel):
    """A georeferenced raster TIFF — spectral, elevation, classification, or any raster.

    Classification rasters (formerly called label rasters) are represented here too:
    populate n_classes and class_names to describe their thematic content.
    """

    if TYPE_CHECKING:
        datasets: RelatedManager[RasterDataset]

    project = models.ForeignKey(
        "prototype.Project",
        on_delete=models.CASCADE,
        related_name="raster_scenes",
    )
    data_source = models.ForeignKey(
        DataSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="raster_scenes",
    )
    file = models.FileField(
        upload_to="raster_data/scenes/",
        storage=get_protected_storage,
        blank=True,
        help_text=(
            "Uploaded file, kept in protected storage. "
            "Leave blank if the file lives on an external filesystem."
        ),
    )
    corpus_path = models.CharField(
        max_length=1000,
        blank=True,
        help_text="Path for manifest export. Takes precedence over file.name when set.",
    )
    acquisition_date = models.DateField(null=True, blank=True)
    n_bands = models.PositiveSmallIntegerField(
        verbose_name="number of bands", null=True, blank=True
    )
    resolution_m = models.FloatField(
        verbose_name="resolution [m]",
        null=True,
        blank=True,
        help_text="Actual ground sampling distance of this file in metres.",
    )
    cloud_cover_pct = models.FloatField(
        verbose_name="cloud cover [%]",
        null=True,
        blank=True,
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    crs = models.CharField(
        verbose_name="CRS",
        max_length=50,
        blank=True,
        help_text='Coordinate reference system, e.g. "EPSG:32632".',
    )
    spatial_bbox = models.PolygonField(
        verbose_name="bounding box",
        srid=4326,
        null=True,
        blank=True,
        help_text="WGS-84 bounding box of the raster.",
    )
    # Optional: only relevant for classification rasters
    n_classes = models.PositiveSmallIntegerField(
        verbose_name="number of classes",
        null=True,
        blank=True,
        help_text="Number of distinct classes — for classification rasters only.",
    )
    class_names = models.JSONField(
        default=list,
        blank=True,
        help_text="Ordered list of class names — for classification rasters only.",
    )
    notes = models.TextField(blank=True)

    class Meta:
        """Model metadata."""

        verbose_name = "raster scene"
        verbose_name_plural = "raster scenes"
        ordering = ["-acquisition_date", "data_source"]

    def __str__(self) -> str:
        """Return the data source name paired with the effective path."""
        path = self.effective_path or str(self.pk)
        source = self.data_source.name if self.data_source else "—"
        return f"{source} | {path}"

    @property
    def effective_path(self) -> str:
        """Return corpus_path if set, else the FileField name."""
        return self.corpus_path or self.file.name or ""

    def resolved_corpus_path(self) -> Path:
        """Return corpus_path as an absolute path below RASTER_CORPUS_ROOT.

        Raises ValidationError if it lies outside. Every read of the file
        must go through here, so that it opens the path clean() checked.

        Without this, a user with only add_project/change_project on their
        own project could point corpus_path at an arbitrary server
        filesystem path, then use the "Recompute metadata from file" admin
        action (which they also have access to, scoped to their own
        project's scenes) to probe whether that path exists and read back
        its CRS/bbox/band-count — a project-boundary bypass.

        Relative values are resolved against RASTER_CORPUS_ROOT itself, not
        the server process's working directory: a relative value with
        enough leading ".." segments (e.g. "../../../../etc/passwd") walks
        past any anchor and clamps at the filesystem root the same way an
        absolute path would, so it must be checked too, not just rooted
        values.
        """
        root = Path(settings.RASTER_CORPUS_ROOT).resolve()
        candidate = Path(self.corpus_path)
        # Checked via .root, not Path.is_absolute()/os.path.isabs(): both
        # of those require an explicit drive letter on Windows, so a
        # rooted POSIX-style value like "/etc/passwd" (drive='',
        # root='\\') counts as neither "absolute" there, even though
        # .resolve() anchors it to the current drive regardless (e.g.
        # "C:\etc\passwd"). A genuinely relative value has root == "".
        resolved = (
            candidate.resolve()
            if candidate.root
            else (root / candidate).resolve()
        )
        if not resolved.is_relative_to(root):
            msg = f"corpus_path must be under {root}."
            raise ValidationError({"corpus_path": msg})
        return resolved

    def clean(self) -> None:
        """Reject a corpus_path outside settings.RASTER_CORPUS_ROOT."""
        if self.corpus_path:
            self.resolved_corpus_path()

    def save(self, *args: object, **kwargs: object) -> None:
        """Validate corpus_path before saving (see clean())."""
        self.clean()
        super().save(*args, **kwargs)


class RasterDataset(BaseModel):
    """A named, curated collection of raster scenes.

    Provides a stable reference to a specific set of scenes for reproducibility.
    Associated rasters (e.g. spatially overlapping classification rasters) are
    discovered at query time via spatial intersection — not stored explicitly.
    """

    project = models.ForeignKey(
        "prototype.Project",
        on_delete=models.CASCADE,
        related_name="raster_datasets",
    )
    name = models.CharField(max_length=200)
    slug = models.SlugField(
        max_length=120,
        unique=True,
        help_text="URL-safe identifier used in manifest endpoints.",
    )
    description = models.TextField(blank=True)
    scenes = models.ManyToManyField(
        RasterScene,
        blank=True,
        related_name="datasets",
    )

    class Meta:
        """Model metadata."""

        verbose_name = "raster dataset"
        verbose_name_plural = "raster datasets"
        ordering = ["-modified_at", "-created_at"]

    def __str__(self) -> str:
        """Return the dataset name."""
        return self.name
