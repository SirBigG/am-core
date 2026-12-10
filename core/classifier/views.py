from dal import autocomplete
from django.db.models import Subquery
from django.utils.translation import gettext as _
from django.views.generic import TemplateView
from mptt.utils import get_cached_trees
from taggit.models import Tag

from core.classifier.category_seo import category_page_seo
from core.classifier.localized_display import prefetch_category_display
from core.classifier.models import Category, Location


class LocationAutocomplete(autocomplete.Select2QuerySetView):
    """Return locations queryset."""

    def get_queryset(self):
        qs = Location.objects.prefetch_related("region", "area").all()
        if self.q:
            qs = qs.filter(value__istartswith=self.q)
        return qs


class TagAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        # Don't forget to filter out results depending on the visitor !
        if not self.request.user.is_authenticated:
            return Tag.objects.none()

        qs = Tag.objects.all()

        if self.q:
            qs = qs.filter(name__istartswith=self.q)

        return qs


class DiaryPlantCategoryAutocomplete(autocomplete.Select2QuerySetView):
    """Return diary species categories."""

    def get_queryset(self):
        qs = Category.objects.filter(
            is_active=True,
            parent__is_active=True,
            parent__value="Рослинництво",
        ).order_by("value")

        if self.q:
            qs = qs.filter(value__icontains=self.q)

        return qs


class CategoriesIndex(TemplateView):
    template_name = "categories.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        metadata = {
            "title": _("Категорії"),
            "description": _("Список доступних категорій."),
            "page_title": _("Публікації за категоріями"),
        }
        slug = self.kwargs.get("slug")
        tree = Category.objects.filter(level__lte=2).order_by("tree_id", "lft")
        if slug:
            root_tree = Category.objects.filter(level=0, slug=slug, is_active=True).values("tree_id")[:1]
            tree = tree.filter(tree_id=Subquery(root_tree)).select_related("meta")
        categories = list(tree)
        roots = [root for root in get_cached_trees(categories) if root.is_active]
        if slug:
            category = roots[0] if roots else None
            context["category_seo"] = category_page_seo(self.request, category)
            if category:
                context["category_meta"] = category.display_meta
                page_title = _("Публікації в категорії %(category)s") % {"category": category.display_name}
                metadata = {
                    "title": category.display_name,
                    "description": page_title,
                    "page_title": page_title,
                }
        prefetch_category_display(categories)
        context["roots"] = sorted(roots, key=lambda category: category.display_name)
        context["metadata"] = metadata
        return context
