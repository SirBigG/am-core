from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.translation import get_language
from django.views.decorators.cache import never_cache
from django.views.decorators.gzip import gzip_page
from django.views.decorators.http import require_GET

from .geometry import load_geometry_asset
from .models import Metric
from .publication import active_release
from .slices import AtlasSlice, InvalidSlice


@never_cache
@require_GET
def index(request):
    release = active_release()
    methodology = (release.methodology.get(get_language()) or release.methodology.get("uk")) if release else ""
    return render(request, "atlas/index.html", {"release": release, "methodology": methodology})


def _get_release(request):
    release = active_release()
    if release is None:
        return None, JsonResponse({"error": "no_release"}, status=503)
    if request.GET.get("release") != release.identifier:
        return None, JsonResponse({"error": "release_changed", "release": release.identifier}, status=409)
    return release, None


def _get_slice(request):
    release, error = _get_release(request)
    if error is not None:
        return None, error
    try:
        return (
            AtlasSlice(
                release,
                request.GET.get("metric", Metric.AREA),
                request.GET.get("year", release.base_year),
                request.GET.get("group", "all"),
                request.GET.get("crop", ""),
            ),
            None,
        )
    except InvalidSlice as error:
        return None, JsonResponse({"error": str(error)}, status=400)


@never_cache
@require_GET
def configuration(request):
    release, error = _get_release(request)
    if error is not None:
        return error
    crops = list(release.crops.order_by("code"))
    return JsonResponse(
        {
            "release": release.identifier,
            "first_year": release.first_year,
            "last_year": release.last_year,
            "base_year": release.base_year,
            "period_kind": release.period_kind,
            "synthetic": release.synthetic,
            "geometry_version": release.geometry_version,
            "geometry_asset_sha256": release.geometry_asset_sha256,
            "crops": [
                {"code": crop.code, "name": crop.name, "group": crop.group, "metric_years": crop.metric_years}
                for crop in crops
            ],
            "source": {
                "name": release.source_name,
                "url": release.source_url,
                "date": release.source_date.isoformat(),
                "license": release.license_name,
                "license_url": release.license_url,
                "methodology": release.methodology,
            },
        }
    )


@never_cache
@gzip_page
@require_GET
def geometry_data(request):
    release, error = _get_release(request)
    if error is not None:
        return error
    data = load_geometry_asset(release.geometry_asset_sha256, release.geometry_version)
    return HttpResponse(data, content_type="application/json")


@never_cache
@require_GET
def map_data(request):
    selected, error = _get_slice(request)
    if error is not None:
        return error
    return JsonResponse(selected.map_payload())


@never_cache
@require_GET
def country_data(request, territory_id):
    selected, error = _get_slice(request)
    if error is not None:
        return error
    try:
        data = selected.country_payload(territory_id, request.GET.get("history_crop", ""))
    except InvalidSlice as error:
        return JsonResponse({"error": str(error)}, status=400)
    return JsonResponse(data)
