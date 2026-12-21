"""Atomic publication, rollback and withdrawal of validated Atlas releases."""

import json
import logging

from django.conf import settings
from django.db import transaction

from .geometry import load_geometry_asset
from .models import AtlasPublication, AtlasPublicationEvent, AtlasRelease

logger = logging.getLogger(__name__)


def _validate_candidate(release):
    if not release.verified or (release.synthetic and not settings.DEBUG):
        raise ValueError("Only verified eligible releases can be activated.")
    geometry = json.loads(load_geometry_asset(release.geometry_asset_sha256, release.geometry_version))
    geometry_ids = {feature["id"] for feature in geometry["features"]}
    territory_ids = set(release.territories.values_list("geometry_id", flat=True))
    if geometry_ids != territory_ids:
        raise ValueError("The release territory registry does not match its geometry asset.")
    count = release.quality_report.get("normalized_rows")
    if not count or count != release.observations.count():
        raise ValueError("The release observation count does not match its quality report.")
    expected = {
        (crop.code, metric, year)
        for crop in release.crops.all()
        for metric, years in crop.metric_years.items()
        for year in range(years[0], years[1] + 1)
    }
    present = set(release.observations.values_list("crop", "metric", "year").distinct())
    observed_territories = set(release.observations.values_list("territory", flat=True).distinct())
    if present - expected or observed_territories - territory_ids:
        raise ValueError("The release contains observations outside its crop, year or territory registry.")
    known = set(release.observations.filter(value__isnull=False).values_list("crop", "metric", "year").distinct())
    if not expected or expected - known:
        raise ValueError("The release lacks known observations for required crop, metric and year combinations.")


def _audit_inputs(reason, operator, approval_reference="", *, approving=False):
    if not reason.strip() or not operator.strip():
        raise ValueError("An operator and a reason are required.")
    if approving and not approval_reference.strip():
        raise ValueError("A publication decision reference is required.")
    if len(operator) > 200 or len(approval_reference) > 500:
        raise ValueError("Publication audit attribution exceeds its supported length.")


@transaction.atomic
def activate_release(identifier, reason, *, operator, approval_reference):
    _audit_inputs(reason, operator, approval_reference, approving=True)
    publication, _ = AtlasPublication.objects.select_for_update().get_or_create(id=1)
    release = AtlasRelease.objects.select_for_update().get(identifier=identifier)
    _validate_candidate(release)
    previous_release = publication.release
    if previous_release == release:
        return publication
    if not AtlasPublicationEvent.objects.filter(release=release).exists():
        comparison = release.quality_report.get("previous_release_comparison", {})
        predecessor = previous_release.identifier if previous_release else None
        if "active_release_at_import" not in comparison or comparison["active_release_at_import"] != predecessor:
            raise ValueError(
                "The active predecessor changed after candidate preparation; prepare and review a new candidate."
            )
    publication.release = release
    publication.save(update_fields=("release", "changed_at"))
    AtlasPublicationEvent.objects.create(
        previous_release=previous_release,
        release=release,
        reason=reason,
        operator=operator,
        approval_reference=approval_reference,
    )
    return publication


@transaction.atomic
def withdraw_release(reason, *, operator, approval_reference=""):
    """Remove a defective active release and prevent its accidental
    reactivation."""
    _audit_inputs(reason, operator, approval_reference)
    publication = AtlasPublication.objects.select_for_update().filter(id=1).first()
    if publication is None or publication.release_id is None:
        return False
    release = AtlasRelease.objects.select_for_update().get(pk=publication.release_id)
    release.verified = False
    release.save(update_fields=("verified",))
    publication.release = None
    publication.save(update_fields=("release", "changed_at"))
    AtlasPublicationEvent.objects.create(
        previous_release=release,
        release=None,
        reason=reason,
        operator=operator,
        approval_reference=approval_reference,
    )
    return True


def active_release():
    if not settings.DEBUG and not settings.ENABLE_ATLAS_NAVIGATION:
        return None
    publication = AtlasPublication.objects.select_related("release").filter(id=1).first()
    if publication is None or publication.release is None or not publication.release.verified:
        return None
    release = publication.release
    if release.synthetic and not settings.DEBUG:
        return None
    try:
        load_geometry_asset(release.geometry_asset_sha256, release.geometry_version)
    except ValueError:
        logger.exception("Atlas release %s has incompatible geometry", release.identifier)
        return None
    return release
