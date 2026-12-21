from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Case, F, Q, When
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView

from core.classifier.localized_display import category_display_names
from core.classifier.models import Category, Region
from core.posts.crop_hub import hub_market_categories
from core.utils.mixins import PaginatedCanonicalMixin

from .forms import AdminParseForm
from .market import crop_market_offers, requested_crop_hub
from .models import Company, CompanyType, MarketPage, Product
from .parser import get_content_from_url, parse_data_from_content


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


def admin_parse_form_view(request, company_id: int):
    if not settings.ENABLE_IN_PROCESS_COMPANY_PARSING:
        raise PermissionDenied("In-process company parsing is disabled.")

    if request.method == "POST":
        form = AdminParseForm(request.POST, request.FILES)
        if form.is_valid():
            # get company
            company = Company.objects.get(id=company_id)
            objects = []
            parser_map = form.cleaned_data.get("custom_parser_map") or company.parser_map or {}
            # process the form
            if form.cleaned_data.get("url"):
                # parse from url
                content = get_content_from_url(form.cleaned_data.get("url"), encoding=parser_map.get("encoding"))
                # parse content
                objects = parse_data_from_content(
                    content, form.cleaned_data.get("custom_parser_map") or company.parser_map
                )
            else:
                # parse from file
                for file in request.FILES.getlist("files"):
                    content = file.read()
                    if not parser_map.get("encoding"):
                        content = content.decode("utf-8")
                    # parse content
                    objects.extend(
                        parse_data_from_content(
                            content,
                            form.cleaned_data.get("custom_parser_map") or company.parser_map,
                        )
                    )

            # save objects
            _to_save = []
            for obj in objects:
                _to_save.append(Product(company_id=company.id, category=form.cleaned_data.get("category"), **obj))
            for obj in _to_save:
                # Check if price is decimal
                if obj.price:
                    try:
                        obj.price = float(obj.price)
                    except ValueError:
                        obj.price = None
            Product.objects.bulk_create(_to_save)
            # Redirect to admin company edit page
            return redirect("admin:companies_company_change", company.id)
    else:
        form = AdminParseForm()

    return render(request, "companies/admin_parse_form.html", {"form": form})
