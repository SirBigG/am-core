from datetime import timedelta

from django.conf import settings
from django.db.models import F
from django.http.response import Http404, HttpResponseGone, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, FormView, ListView, TemplateView, UpdateView, View

from core.classifier.localized_display import category_display_names
from core.classifier.models import Category
from core.utils.mixins import PaginatedCanonicalMixin

from .forms import AdvertForm
from .models import Advert


class AdvertFormView(FormView):
    form_class = AdvertForm
    template_name = "adverts/form.html"

    def form_valid(self, form):
        if self.request.user.is_authenticated:
            form.instance.user = self.request.user
        form.save()
        return HttpResponseRedirect(reverse("adverts:list"))


class ProfileAdvertListView(ListView):
    template_name = "adverts/profile/list.html"
    model = Advert
    ordering = "-updated"

    def get_queryset(self):
        return Advert.objects.filter(user=self.request.user).prefetch_related("photos")


class ProfileAdvertAddView(FormView):
    form_class = AdvertForm
    template_name = "adverts/profile/add.html"

    def form_valid(self, form):
        form.instance.user = self.request.user
        form.save()
        return HttpResponseRedirect(reverse("pro_auth:profile-adverts"))


class UpdateProfileAdvertsView(UpdateView):
    form_class = AdvertForm
    template_name = "adverts/profile/update.html"

    def get_queryset(self):
        return Advert.objects.filter(user=self.request.user).prefetch_related("photos")

    def get_success_url(self):
        return reverse("pro_auth:profile-adverts")

    def form_valid(self, form):
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class UpdateProfileAdvertsDateView(View):
    http_method_names = ["post"]

    def post(self, request, pk):
        advert = get_object_or_404(Advert, pk=pk, user=request.user)
        advert.updated = timezone.now()
        advert.save()
        return HttpResponseRedirect(reverse("pro_auth:profile-adverts"))


class AdvertDeleteView(View):
    http_method_names = ["post"]

    def post(self, request, pk):
        advert = get_object_or_404(Advert, pk=pk, user=request.user)
        advert.delete()
        return HttpResponseRedirect(reverse("pro_auth:profile-adverts"))


class AdvertDeactivateView(View):
    http_method_names = ["post"]

    def post(self, request, pk):
        advert = get_object_or_404(Advert, pk=pk, user=request.user)
        advert.deactivate()
        return HttpResponseRedirect(reverse("pro_auth:profile-adverts"))


class AdvertActivateView(View):
    http_method_names = ["post"]

    def post(self, request, pk):
        advert = get_object_or_404(Advert, pk=pk, user=request.user)
        advert.activate()
        return HttpResponseRedirect(reverse("pro_auth:profile-adverts"))


class AdvertListView(PaginatedCanonicalMixin, ListView):
    paginate_by = 25
    template_name = "adverts/list.html"

    def get_queryset(self):
        slug = self.request.GET.get("category", "")
        self.selected_category = Category.objects.filter(slug=slug, is_active=True).first() if slug else None
        if self.selected_category:
            adverts = Advert.active_objects.for_category(self.selected_category)
        elif slug:
            adverts = Advert.active_objects.none()
        else:
            adverts = Advert.active_objects.all()
        return adverts.prefetch_related("photos").order_by("-updated", "-pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        categories = Category.objects.filter(is_active=True)
        choices = categories.filter(level=1)
        if self.selected_category:
            choices = choices | categories.filter(pk=self.selected_category.pk)
        context["advert_categories"] = category_display_names(choices).order_by("display_value", "pk")
        context["selected_category"] = self.selected_category
        return context

    def get(self, request, *args, **kwargs):
        try:
            return super().get(request, *args, **kwargs)
        except Http404:
            return HttpResponseGone()


class AdvertDetailView(DetailView):
    model = Advert
    template_name = "adverts/detail.html"
    queryset = Advert.objects.prefetch_related("photos")

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        # increment views count
        Advert.objects.filter(pk=obj.pk).update(views=F("views") + 1)
        obj.views += 1
        return obj


class AdvertSitemap(TemplateView):
    template_name = "sitemap.xml"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base_url = settings.HOST.rstrip("/")
        sitemap_cutoff = timezone.now() - timedelta(
            days=settings.ADVERT_ACTIVE_DAYS + settings.ADVERT_SITEMAP_RETENTION_DAYS
        )
        context["urls"] = [
            {
                "loc": f"{base_url}{reverse('adverts:detail', kwargs={'pk': i['pk'], 'slug': i['slug']})}",
                "lastmod": i["updated"],
            }
            for i in Advert.objects.filter(is_active=True, updated__gte=sitemap_cutoff).values("updated", "slug", "pk")
        ]
        return context
