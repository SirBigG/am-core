from django.conf import settings
from django.contrib.admin.models import ADDITION, CHANGE
from django.contrib.sites.shortcuts import get_current_site
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.cache import add_never_cache_headers
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from core.classifier.category_seo import CategorySEO
from core.classifier.category_seo_access import can_manage_category_seo
from core.classifier.models import Category, CategorySEOConfiguration

from .management import audit
from .taxonomy import StrictFieldsMixin
from .views import ContentTokenMixin


class CategorySEOUpdate(StrictFieldsMixin, serializers.Serializer):
    index_enabled = serializers.BooleanField()


class CategorySEOView(ContentTokenMixin, APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        add_never_cache_headers(response)
        return response

    @staticmethod
    def _scope(request, pk, *, write=False):
        site_id = get_current_site(request).pk
        if not can_manage_category_seo(request.user, site_id, write=write, lock=write):
            raise PermissionDenied
        return site_id, get_object_or_404(Category, pk=pk)

    @staticmethod
    def _state(site_id, category, locale):
        seo = CategorySEO([category.pk], site_id=site_id, extra_locales=(locale,))
        variant = seo.variant(category.pk, locale)
        return Response(
            {
                "site_id": site_id,
                "category_id": category.pk,
                "locale": locale,
                "index_enabled": variant.index_enabled,
                "eligible": variant.eligible,
                "rejection_reasons": variant.rejection_reasons,
                "canonical": variant.canonical_url,
                "alternates": (
                    [{"locale": code, "url": url} for code, url in seo.alternatives(category.pk)]
                    if variant.eligible
                    else []
                ),
            }
        )

    def get(self, request, pk, locale):
        site_id, category = self._scope(request, pk)
        return self._state(site_id, category, locale)

    @transaction.atomic
    def patch(self, request, pk, locale):
        site_id, category = self._scope(request, pk, write=True)
        if locale == settings.LANGUAGE_CODE or locale not in dict(settings.LANGUAGES):
            raise serializers.ValidationError({"locale": "Choose a configured translation language."})
        form = CategorySEOUpdate(data=request.data)
        form.is_valid(raise_exception=True)
        record, created = CategorySEOConfiguration.objects.update_or_create(
            site_id=site_id,
            category=category,
            locale=locale,
            defaults={**form.validated_data, "updated_by": request.user},
        )
        audit(request, record, ADDITION if created else CHANGE, form.validated_data)
        return self._state(site_id, category, locale)
