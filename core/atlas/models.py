from django.db import models
from django.db.models import F, Q
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _


class Metric(models.TextChoices):
    AREA = "area", _("Зібрана площа")
    PRODUCTION = "production", _("Виробництво")
    IMPORT = "import", _("Імпорт")
    EXPORT = "export", _("Експорт")

    @property
    def unit(self):
        return "ha" if self == Metric.AREA else "t"


class PeriodKind(models.TextChoices):
    CALENDAR = "calendar", _("Календарний рік")
    MARKETING = "marketing", _("Маркетинговий рік")


class AtlasRelease(models.Model):
    """An immutable source/registry candidate; publication is an independent
    pointer."""

    identifier = models.CharField(max_length=100, unique=True)
    source_name = models.CharField(max_length=200)
    source_url = models.URLField()
    license_name = models.CharField(max_length=100)
    license_url = models.URLField()
    source_date = models.DateField()
    imported_at = models.DateTimeField(auto_now_add=True)
    archive_sha256 = models.CharField(max_length=64)
    manifest_sha256 = models.CharField(max_length=64)
    period_kind = models.CharField(max_length=16, choices=PeriodKind)
    first_year = models.PositiveSmallIntegerField()
    last_year = models.PositiveSmallIntegerField()
    base_year = models.PositiveSmallIntegerField()
    geometry_version = models.CharField(max_length=100)
    geometry_asset_sha256 = models.CharField(max_length=64, blank=True)
    synthetic = models.BooleanField(default=False)
    verified = models.BooleanField(default=False)
    methodology = models.JSONField(default=dict)
    quality_report = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(first_year__lte=F("base_year"), base_year__lte=F("last_year")),
                name="atlas_release_year_interval",
            ),
        ]

    def __str__(self):
        return self.identifier

    def display_year(self, year):
        return f"{year}/{(year + 1) % 100:02d}" if self.period_kind == PeriodKind.MARKETING else str(year)


class AtlasCrop(models.Model):
    """The approved crop identity and denominator rules of one release."""

    release = models.ForeignKey(AtlasRelease, on_delete=models.CASCADE, related_name="crops")
    code = models.CharField(max_length=40)
    source_code = models.CharField(max_length=40)
    names = models.JSONField()
    group = models.CharField(max_length=40)
    metric_years = models.JSONField()
    category = models.ForeignKey(
        "classifier.Category", null=True, blank=True, on_delete=models.SET_NULL, related_name="atlas_crops"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("release", "code"), name="atlas_crop_release_code"),
            models.UniqueConstraint(fields=("release", "source_code"), name="atlas_crop_release_source_code"),
        ]

    @property
    def name(self):
        return self.names.get(get_language()) or self.names.get("uk") or self.names.get("en") or self.code

    def supports(self, metric, year):
        interval = self.metric_years.get(metric)
        return interval is not None and interval[0] <= year <= interval[1]


class AtlasTerritory(models.Model):
    """A versioned territory/geometry mapping, independent of observed rows."""

    release = models.ForeignKey(AtlasRelease, on_delete=models.CASCADE, related_name="territories")
    geometry_id = models.CharField(max_length=40)
    names = models.JSONField()
    source_code = models.CharField(max_length=40, blank=True)
    expected = models.BooleanField(default=True)
    source_note = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("release", "geometry_id"), name="atlas_territory_release_geometry"),
            models.UniqueConstraint(
                fields=("release", "source_code"),
                condition=~Q(source_code=""),
                name="atlas_territory_release_source_code",
            ),
        ]

    @property
    def name(self):
        return self.names.get(get_language()) or self.names.get("uk") or self.names.get("en") or self.geometry_id


class AtlasObservation(models.Model):
    release = models.ForeignKey(AtlasRelease, on_delete=models.CASCADE, related_name="observations")
    territory = models.CharField(max_length=40)
    crop = models.CharField(max_length=40)
    metric = models.CharField(max_length=16, choices=Metric)
    year = models.PositiveSmallIntegerField()
    value = models.DecimalField(max_digits=30, decimal_places=9, blank=True, null=True)
    original_value = models.CharField(max_length=100, blank=True)
    original_unit = models.CharField(max_length=50)
    original_flag = models.CharField(max_length=50, blank=True)
    source_metadata = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("release", "territory", "crop", "metric", "year"), name="atlas_observation_unique"
            ),
            models.CheckConstraint(condition=Q(value__gte=0) | Q(value__isnull=True), name="atlas_value_nonnegative"),
        ]
        indexes = [models.Index(fields=("release", "metric", "year", "crop"), name="atlas_map_slice_idx")]


class AtlasPublication(models.Model):
    """The single active release, changed transactionally as a whole."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    release = models.ForeignKey(
        AtlasRelease, null=True, blank=True, on_delete=models.PROTECT, related_name="publications"
    )
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="atlas_single_publication")]


class AtlasPublicationEvent(models.Model):
    previous_release = models.ForeignKey(
        AtlasRelease, null=True, blank=True, on_delete=models.PROTECT, related_name="withdrawal_events"
    )
    release = models.ForeignKey(
        AtlasRelease, null=True, blank=True, on_delete=models.PROTECT, related_name="activation_events"
    )
    occurred_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    operator = models.CharField(max_length=200, blank=True)
    approval_reference = models.CharField(max_length=500, blank=True)
