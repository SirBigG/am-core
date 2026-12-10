from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib import admin
from django.contrib.sites.shortcuts import get_current_site
from django.core.exceptions import PermissionDenied

from .category_seo import CategorySEO
from .category_seo_access import can_manage_category_seo

_category_deletion_request = ContextVar("category_deletion_request", default=None)


@contextmanager
def category_deletion_preflight(request):
    """Allow SEO cascades only inside Django's category deletion checks."""
    token = _category_deletion_request.set(request)
    try:
        yield
    finally:
        _category_deletion_request.reset(token)


class CategorySEOConfigurationAdmin(admin.ModelAdmin):
    list_display = ("category", "locale", "index_enabled", "updated_at", "updated_by")
    list_filter = ("locale", "index_enabled")
    autocomplete_fields = ("category",)
    list_select_related = ("category", "updated_by")
    fields = (
        "site",
        "category",
        "locale",
        "index_enabled",
        "eligible",
        "rejection_reasons",
        "resolved_canonical",
        "language_alternatives",
        "updated_at",
        "updated_by",
    )
    readonly_fields = (
        "eligible",
        "rejection_reasons",
        "resolved_canonical",
        "language_alternatives",
        "updated_at",
        "updated_by",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).filter(site_id=get_current_site(request).pk)

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_view_permission(self, request, obj=None):
        return self._allowed(request, obj)

    def has_add_permission(self, request):
        return self._allowed(request, write=True)

    def has_change_permission(self, request, obj=None):
        return self._allowed(request, obj, write=True)

    def has_delete_permission(self, request, obj=None):
        if obj is None or _category_deletion_request.get() is not request:
            return False
        return request.user.is_superuser or obj.site_id == get_current_site(request).pk

    def _allowed(self, request, obj=None, *, write=False):
        site_id = get_current_site(request).pk
        return (obj is None or obj.site_id == site_id) and can_manage_category_seo(request.user, site_id, write=write)

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, "site", "category", "locale") if obj else self.readonly_fields

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "site":
            site = get_current_site(request)
            field.queryset = field.queryset.filter(pk=site.pk)
            field.initial = site.pk
            field.disabled = True
        return field

    def save_model(self, request, obj, form, change):
        site = get_current_site(request)
        if (
            obj.site_id != site.pk
            or request.POST.get("site", str(site.pk)) != str(site.pk)
            or not can_manage_category_seo(request.user, site.pk, write=True, lock=True)
        ):
            raise PermissionDenied
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)

    @staticmethod
    def _seo(obj):
        if not hasattr(obj, "_admin_category_seo"):
            obj._admin_category_seo = CategorySEO([obj.category_id], site_id=obj.site_id, extra_locales=(obj.locale,))
        return obj._admin_category_seo

    @admin.display(boolean=True)
    def eligible(self, obj):
        return self._seo(obj).variant(obj.category_id, obj.locale).eligible if obj and obj.pk else None

    def rejection_reasons(self, obj):
        if obj and obj.pk:
            return ", ".join(self._seo(obj).variant(obj.category_id, obj.locale).rejection_reasons)
        return ""

    def resolved_canonical(self, obj):
        return self._seo(obj).variant(obj.category_id, obj.locale).canonical_url if obj and obj.pk else ""

    def language_alternatives(self, obj):
        if obj and obj.pk:
            return " · ".join(f"{locale} {url}" for locale, url in self._seo(obj).alternatives(obj.category_id))
        return ""
