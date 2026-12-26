from datetime import timedelta

from django.conf import settings
from django.db.models import Case, F, Q, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.views.generic import DetailView, ListView

from core.classifier.localized_display import category_display_names
from core.classifier.models import Category, Region
from core.posts.crop_hub import hub_market_categories
from core.utils.mixins import PaginatedCanonicalMixin

from .market import crop_market_offers, requested_crop_hub
from .models import Company, CompanyType, MarketPage, Product


class CompanyListView(PaginatedCanonicalMixin, ListView):
    model = Company
    template_name = "companies/list.html"
    context_object_name = "companies"
    paginate_by = 24

    def get_queryset(self):
        crop_hub = requested_crop_hub(self.request)
        self.crop_hub = crop_hub
        if crop_hub:
            queryset = Company.objects.filter(active=True, pk__in=crop_market_offers(*crop_hub).values("company_id"))
        else:
            queryset = Company.objects.filter(active=True, type=CompanyType.SHOP)
        category = self.request.GET.get("category", "")
        region = self.request.GET.get("region", "")
        if category:
            if crop_hub:
                queryset = queryset.filter(
                    pk__in=crop_market_offers(*crop_hub).filter(category__slug=category).values("company_id")
                )
            else:
                queryset = queryset.filter(products__category__slug=category, products__active=True)
        if region:
            queryset = queryset.filter(location__region__slug=region)
        return queryset.select_related("location__region").distinct().order_by("name", "pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        shops = Company.objects.filter(active=True, type=CompanyType.SHOP)
        if self.crop_hub:
            shops = Company.objects.filter(pk__in=crop_market_offers(*self.crop_hub).values("company_id"))
        context.update(
            market_tab="companies",
            market_heading=MarketPage.objects.filter(category=None).values_list("heading", flat=True).first(),
            crop_hub_category=self.crop_hub[0] if self.crop_hub else None,
            company_categories=category_display_names(
                hub_market_categories(*self.crop_hub)
                if self.crop_hub
                else Category.objects.filter(product__company__in=shops, product__active=True, is_active=True)
            )
            .distinct()
            .order_by("display_value"),
            company_regions=Region.objects.filter(location__company__in=shops).distinct().order_by("value"),
        )
        return context


class CompanyDetailView(DetailView):
    model = Company
    template_name = "companies/detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        products = Product.objects.filter(company=self.object, active=True)
        categories = category_display_names(
            Category.objects.filter(is_active=True, pk__in=products.order_by().values("category_id"))
        ).order_by("display_value", "pk")
        category = self.request.GET.get("category", "")
        sort = self.request.GET.get("sort", "")

        if category:
            products = products.filter(category__in=categories.filter(slug=category))

        fresh_after = timezone.now() - timedelta(days=settings.PRODUCT_PRICE_FRESH_DAYS)
        products = products.annotate(
            display_price=Case(
                When(
                    Q(price__gt=0) | Q(price__isnull=True, min_price__gt=0),
                    price_updated_at__gte=fresh_after,
                    then=Coalesce("price", "min_price"),
                )
            )
        )
        if sort == "price":
            products = products.order_by(
                Case(When(display_price__isnull=True, then=1), default=0),
                F("currency").asc(nulls_last=True),
                F("display_price").asc(nulls_last=True),
                "pk",
            )
        context.update(products=products, offer_categories=categories, selected_category=category, offer_sort=sort)
        return context
