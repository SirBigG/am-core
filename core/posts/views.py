import logging
import os
from copy import copy
from datetime import date, datetime, timedelta
from itertools import groupby
from urllib.parse import urlencode

from dal import autocomplete
from django.conf import settings
from django.contrib.postgres.search import SearchQuery, SearchRank
from django.contrib.sites.shortcuts import get_current_site
from django.core.cache import cache
from django.db.models import F, Q
from django.http import FileResponse, Http404, HttpResponsePermanentRedirect, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils.translation import override
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.views.generic import DetailView, ListView, RedirectView, TemplateView

from core.adverts.models import Advert
from core.catalog.public_blocks import public_blocks
from core.classifier.category_seo import CategorySEO, category_page_seo
from core.classifier.models import Category, CategoryPresentationMode
from core.companies.market import publication_market_context
from core.posts.category_attribute_filters import (
    apply_category_attribute_filters,
    build_category_attribute_filters,
    public_category_filter_fields,
)
from core.posts.category_attributes import get_public_category_attribute_groups
from core.posts.crop_hub import (
    build_crop_hub_context,
    configured_sections,
    crop_scope_for_post,
    hub_config,
    public_posts,
)
from core.posts.guide_hub import build_guide_hub_context, get_public_guide_sections
from core.posts.localized_content import eligible_translation_publications
from core.posts.localized_views import (
    flatpage_sitemap_paths,
    localized_post_cards,
    post_language_publications,
    posts_in_locale,
    same_canonical_path,
)
from core.posts.metadata import resolve_publication_metadata
from core.posts.models import Photo, Post, SearchStatistic
from core.posts.original_editorial import DETAIL_VISIBILITY
from core.posts.publication_checks import material_digest
from core.posts.recommendations import get_random_recommendations
from core.posts.sectioned_hub import build_sectioned_hub_context
from core.posts.templatetags.post_extras import default_og_image, full_url
from core.registry.models import Variety
from core.search.inputs import clean_query
from core.utils.localization import localized_home_redirect, original_post_path
from core.utils.mixins import PaginatedCanonicalMixin
from core.utils.rotating import get_rotating_ids, order_by_id_list

CATEGORY_PAGE_RELATIONS = ("meta", "parent__parent", "crop_hub")


def _bounded_positive_ids(value, limit=20):
    ids = []
    for raw_id in (value or "").split(","):
        try:
            post_id = int(raw_id)
        except TypeError, ValueError:
            continue
        if post_id > 0 and post_id not in ids:
            ids.append(post_id)
        if len(ids) == limit:
            break
    return ids


@require_GET
@never_cache
def random_post_recommendations(request):
    current_ids = _bounded_positive_ids(request.GET.get("current"), limit=1)
    current_post_id = current_ids[0] if current_ids else None
    excluded_ids = _bounded_positive_ids(request.GET.get("exclude"))
    posts = get_random_recommendations(
        current_post_id=current_post_id,
        exclude_ids=excluded_ids,
    )
    refresh_params = {"exclude": ",".join(str(post.pk) for post in posts)}
    if current_post_id:
        refresh_params["current"] = current_post_id
    refresh_url = f"{reverse('random-post-recommendations')}?{urlencode(refresh_params)}"
    return render(
        request,
        "posts/random_posts.html",
        {
            "posts": posts,
            "refresh_url": refresh_url,
        },
    )


def service_worker(request):
    """Serve the service worker from the current origin."""
    response = FileResponse(
        open(os.path.join(settings.BASE_DIR, "pwa", "service-worker.js"), "rb"),
        content_type="application/javascript",
    )
    response["Cache-Control"] = "no-cache"
    return response


class IndexView(TemplateView):
    template_name = "index.html"

    def get(self, request, *args, **kwargs):
        response = localized_home_redirect(request)
        if response is None:
            response = super().get(request, *args, **kwargs)
        patch_vary_headers(response, ("Cookie", "Accept-Language"))
        return response

    def get_context_data(self, **kwargs):
        from core.events.models import Event

        context = super().get_context_data(**kwargs)
        _ids = set(posts_in_locale(Post.objects.order_by("-hits")).values_list("rubric__parent_id", flat=True)[:100])
        context["categories"] = Category.objects.filter(id__in=list(_ids)[:8])
        context["events"] = (
            Event.objects.select_related("location").filter(status=1, start__gte=date.today()).order_by("start")[:4]
        )
        context["object_list"] = posts_in_locale(Post.objects.select_objects().active().order_by("-publish_date"))[:8]
        active_posts = posts_in_locale(Post.objects.active())
        locale = self.request.LANGUAGE_CODE
        scope = "homepage" if locale == settings.LANGUAGE_CODE else f"homepage:{locale}"
        random_post_ids = get_rotating_ids(active_posts, scope, 8)
        context["random_posts"] = order_by_id_list(posts_in_locale(Post.objects.select_objects()), random_post_ids)
        context["random_adverts"] = []
        if settings.ENABLE_INTERNAL_ADVERTS:
            recent_adverts = Advert.objects.filter(updated__gte=datetime.now() - timedelta(days=14)).prefetch_related(
                "photos"
            )
            random_advert_ids = get_rotating_ids(recent_adverts, "homepage", 8)
            context["random_adverts"] = order_by_id_list(recent_adverts, random_advert_ids)
        return context


class PlantDiaryLandingView(TemplateView):
    template_name = "plant_diary.html"


class CropHubCanonicalMixin:
    def get_crop_hub_context(self, category):
        sectioned = self.crop_hub_config["layout"] == "sectioned"
        sections = configured_sections(category, self.crop_hub_config) if sectioned else None
        context = build_crop_hub_context(category, config=self.crop_hub_config, sections=sections)
        related = public_blocks(category, self.request.path, self.request.GET, category=True, include_offers=True)
        context["related_catalog"] = related
        if related["manual_ids"]:
            guides = [
                {
                    **section,
                    "articles": [
                        article
                        for article in section["articles"]
                        if article.get("placement_id") not in related["manual_ids"]
                    ],
                }
                for section in context["growing_guides"]
            ]
            context["growing_guides"] = [section for section in guides if section["articles"]]
        if sectioned:
            context["hub_sections"] = build_sectioned_hub_context(
                category, self.crop_hub_config, self.request.GET, context, sections
            )
        return context

    def get(self, request, *args, **kwargs):
        slug = kwargs.get("child") or kwargs.get("parent")
        config = hub_config(slug) if request.LANGUAGE_CODE == settings.LANGUAGE_CODE else None
        if config is not None:
            category = get_object_or_404(Category.objects.select_related(*CATEGORY_PAGE_RELATIONS), slug=slug)
            if category.get_ancestors(include_self=True).filter(is_active=False).exists():
                raise Http404
            if kwargs.get("child") and (category.parent is None or category.parent.slug != kwargs["parent"]):
                raise Http404
            if category.absolute_url and request.path != category.absolute_url:
                return HttpResponsePermanentRedirect(category.absolute_url)
            self.crop_hub_category = category
            self.crop_hub_config = config
        response = super().get(request, *args, **kwargs)
        if hasattr(self, "crop_hub_category") and self.crop_hub_category.entity_id:
            add_never_cache_headers(response)
        return response


class ParentRubricView(CropHubCanonicalMixin, TemplateView):
    """For base rubric text."""

    template_name = "posts/parent_index.html"

    def get_context_data(self, **kwargs):
        """Get extra context for classifier to view."""
        context = super().get_context_data(**kwargs)
        context["category"] = getattr(self, "crop_hub_category", None) or get_object_or_404(
            Category.objects.select_related(*CATEGORY_PAGE_RELATIONS), slug=self.kwargs["parent"]
        )
        category = context["category"]
        if category.level != 1 and not hasattr(self, "crop_hub_config"):
            raise Http404
        context["category_seo"] = category_page_seo(self.request, category)
        if hasattr(self, "crop_hub_config"):
            self.template_name = "posts/crop_hub.html"
            context.update(self.get_crop_hub_context(category))
            return context
        context["object_list"] = posts_in_locale(
            Post.objects.select_objects().filter(rubric__parent_id=context["category"].pk).active()
        )[:4]
        context["card_posts"] = localized_post_cards(context["object_list"])
        return context


def _validate_public_guide_category(category, parent_slug):
    if category.parent is None or category.parent.slug != parent_slug:
        raise Http404
    if category.get_ancestors(include_self=True).filter(is_active=False).exists():
        raise Http404


class PostListView(CropHubCanonicalMixin, TemplateView):
    template_name = "posts/list_order.html"

    def _get_post_countries(self, rubric_id):
        cache_key = f"post_countries_{rubric_id}"
        countries = cache.get(cache_key)
        if not countries:
            countries = (
                Post.objects.filter(country__isnull=False, rubric_id=rubric_id)
                .values_list("country__slug", "country__value")
                .distinct()
            )
            countries = dict(countries)
            cache.set(cache_key, countries, 3600)
        return countries

    def _filter_posts(self, posts):
        if self.request.GET.get("country"):
            posts = posts.filter(country__slug=self.request.GET.get("country"))
        return posts

    def get_context_data(self, **kwargs):
        category = getattr(self, "crop_hub_category", None) or get_object_or_404(
            Category.objects.select_related(*CATEGORY_PAGE_RELATIONS),
            slug=self.kwargs["child"],
            parent__slug=self.kwargs["parent"],
        )
        category_seo = category_page_seo(self.request, category)
        if hasattr(self, "crop_hub_config"):
            self.template_name = "posts/crop_hub.html"
            return {
                "view": self,
                "request": self.request,
                "category_seo": category_seo,
                **self.get_crop_hub_context(category),
            }
        original_locale = self.request.LANGUAGE_CODE == settings.LANGUAGE_CODE
        if category.presentation_mode == CategoryPresentationMode.GUIDE_HUB:
            _validate_public_guide_category(category, self.kwargs["parent"])
            self.template_name = "posts/guide_hub.html"
            eligible_posts = None if original_locale else posts_in_locale(Post.objects.all())
            sections = get_public_guide_sections(category.pk, eligible_posts=eligible_posts)
            return {
                "view": self,
                "request": self.request,
                "category_seo": category_seo,
                **build_guide_hub_context(category, sections, localized=not original_locale),
            }
        category_posts = Post.objects.filter(rubric_id=category.id).active()
        posts_queryset = self._filter_posts(category_posts)
        fields = list(public_category_filter_fields(category))
        attribute_filters = build_category_attribute_filters(
            category, posts_in_locale(posts_queryset), self.request.GET, fields=fields
        )
        posts_queryset = apply_category_attribute_filters(posts_queryset, category, self.request.GET, fields=fields)
        if original_locale:
            posts = list(posts_queryset.values("title", "absolute_url", "country__short_slug"))
            countries = self._get_post_countries(category.id)
        else:
            posts = list(
                eligible_translation_publications()
                .filter(content_locale=self.request.LANGUAGE_CODE, post_id__in=posts_queryset.values("pk"))
                .order_by("-post__publish_date")
                .values(
                    title=F("translation__title"),
                    absolute_url=F("canonical_path"),
                    country__short_slug=F("post__country__short_slug"),
                )
            )
            countries = dict(
                posts_in_locale(category_posts)
                .filter(country__isnull=False)
                .order_by()
                .values_list("country__slug", "country__value")
                .distinct()
            )
        post_count = len(posts)
        posts = [
            [key, list(g)] for key, g in groupby(sorted(posts, key=lambda x: x["title"]), key=lambda x: x["title"][0])
        ]
        return {
            "posts": posts,
            "category": category,
            "category_seo": category_seo,
            "view": self,
            "request": self.request,
            "countries": countries,
            "attribute_filters": attribute_filters,
            "has_active_filters": bool(self.request.GET),
            "post_count": post_count,
            "group_count": len(posts),
        }


class PostList(PaginatedCanonicalMixin, ListView):
    """View for list of posts by category."""

    paginate_by = 50
    template_name = "posts/list.html"
    ordering = "-publish_date"

    def get(self, request, *args, **kwargs):
        self.category = get_object_or_404(
            Category.objects.select_related(*CATEGORY_PAGE_RELATIONS),
            slug=self.kwargs["child"],
            parent__slug=self.kwargs["parent"],
        )
        category = self.category
        if category.presentation_mode == CategoryPresentationMode.GUIDE_HUB or (
            request.LANGUAGE_CODE == settings.LANGUAGE_CODE and hub_config(category.slug) is not None
        ):
            _validate_public_guide_category(category, self.kwargs["parent"])
            response = HttpResponseRedirect(
                reverse("posts-list-view", kwargs={"parent": category.parent.slug, "child": category.slug})
            )
            add_never_cache_headers(response)
            return response
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Get extra context for classifier to view."""
        context = super().get_context_data(**kwargs)
        context["category"] = self.category
        context["card_posts"] = localized_post_cards(context["object_list"])
        context["category_seo"] = category_page_seo(
            self.request, self.category, canonical_page=context.get("canonical_page")
        )
        return context

    def get_ordering(self):
        if self.request.GET.get("order"):
            return "title"
        return self.ordering

    def get_queryset(self):
        return posts_in_locale(
            Post.objects.select_objects()
            .filter(rubric_id=self.category.pk)
            .active()
            .order_by(self.get_ordering(), "pk")
        )


class PostSearchView(ListView):
    paginate_by = 20
    template_name = "posts/search.html"

    def get_queryset(self):
        self.query = clean_query(self.request.GET.get("q", ""))
        if not self.query:
            return Post.objects.none()
        if not any(key in self.request.GET for key in ("page", "type", "archive")):
            SearchStatistic.objects.create(fingerprint="", search_phrase=self.query)
        if self.request.LANGUAGE_CODE != settings.LANGUAGE_CODE:
            matching_translations = (
                eligible_translation_publications()
                .filter(content_locale=self.request.LANGUAGE_CODE)
                .filter(Q(translation__title__icontains=self.query) | Q(translation__body__icontains=self.query))
            )
            return Post.objects.select_objects().filter(pk__in=matching_translations.values("post_id")).order_by("pk")
        return (
            public_posts()
            .select_objects()
            .annotate(rank=SearchRank(F("text_search"), SearchQuery(self.query, config="english")))
            .filter(rank__gt=0.01)
            .order_by("-rank", "pk")
        )

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {"search_query": self.query}


class PostDetail(DetailView):
    """Return one post from list."""

    model = Post
    template_name = "posts/detail.html"

    def get_queryset(self):
        return (
            Post.objects.select_objects()
            .select_related("publisher", "original_editorial__current_revision")
            .filter(DETAIL_VISIBILITY)
        )

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        canonical_path = self.object.get_absolute_url()
        locale = getattr(request, "LANGUAGE_CODE", settings.LANGUAGE_CODE)
        if locale == settings.LANGUAGE_CODE and not same_canonical_path(request.path, canonical_path):
            return HttpResponsePermanentRedirect(canonical_path)
        publications = {item.content_locale: item for item in post_language_publications(self.object)}
        publication = publications.get(locale)
        revision = publication.translation if publication and locale != settings.LANGUAGE_CODE else None
        if locale != settings.LANGUAGE_CODE and revision is None:
            raise Http404
        target = publication.canonical_path if revision else canonical_path
        if not same_canonical_path(request.path, target):
            return HttpResponsePermanentRedirect(target)
        context = self.get_context_data(object=self.object)
        context["publication_locale"] = locale if revision else "und"
        context["publication_alternates"] = []
        if revision:
            display_post = copy(self.object)
            display_post.title = revision.title
            display_post.text = revision.body
            display_post.sources = revision.sources
            display_post.meta_title = revision.meta_title
            display_post.meta_description = revision.meta_description
            context.update(
                object=display_post,
                post=display_post,
                publication_metadata=resolve_publication_metadata(display_post),
                publication_canonical_url=full_url(target),
            )
        state = getattr(self.object, "original_editorial", None)
        original_locale = state.current_revision.reviewed_locale if state and state.current_revision else ""
        if (
            not original_locale
            and self.object.publication_approvals.filter(
                content_locale=settings.LANGUAGE_CODE,
                language_verified=True,
                content_digest=material_digest(self.object),
            ).exists()
        ):
            original_locale = settings.LANGUAGE_CODE
        if original_locale and not revision:
            context["publication_locale"] = original_locale
        if revision or original_locale:
            context["publication_alternates"] = [
                (code, full_url(item.canonical_path))
                for code, item in publications.items()
                if code in dict(settings.LANGUAGES)
            ]
            if original_locale in dict(settings.LANGUAGES) and original_locale not in publications:
                context["publication_alternates"].append((original_locale, full_url(canonical_path)))
        response = self.render_to_response(context)
        add_never_cache_headers(response)
        return response

    def get_context_data(self, **kwargs):
        """Get extra context for classifier to view."""
        context = super().get_context_data(**kwargs)
        try:
            context["main_photo_object"] = context["object"].primary_photo
            if context["main_photo_object"]:
                context["main_photo_thumbnail"] = context["main_photo_object"].image.url
                context["main_photo_full_url"] = full_url(context["main_photo_thumbnail"])
        except Exception as e:
            logging.error(e)
            context["main_photo_object"] = None
        context["photo_count"] = context["object"].public_photo_count
        context["category"] = context["object"].rubric
        context["publisher_name"] = context["object"].publisher.get_full_name()
        context["publication_metadata"] = resolve_publication_metadata(context["object"])
        context["publication_image_url"] = context.get("main_photo_full_url") or default_og_image()
        context["publication_canonical_url"] = full_url(context["object"].get_absolute_url())
        context["registry_variety_exists"] = Variety.objects.filter(publication_id=context["object"].id).exists()
        crop_scope = crop_scope_for_post(context["object"])
        context["planner_crop_id"] = crop_scope[0].pk if crop_scope and context["object"].status else None
        context["publication_market"] = publication_market_context(
            context["object"],
            context["registry_variety_exists"],
            crop_scope=crop_scope,
        )
        context["category_attribute_groups"] = get_public_category_attribute_groups(context["object"])
        context["related_catalog"] = public_blocks(
            context["object"], self.request.path, self.request.GET, include_offers=True
        )
        return context


class PostFormView(RedirectView):
    permanent = True
    url = "/create/"


class SiteMap(TemplateView):
    template_name = "sitemap.xml"

    def get(self, request, *args, **kwargs):
        if getattr(request, "LANGUAGE_CODE", settings.LANGUAGE_CODE) != settings.LANGUAGE_CODE:
            with override(settings.LANGUAGE_CODE):
                return HttpResponsePermanentRedirect(reverse("sitemap-main"))
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from core.events.models import Event

        context = super().get_context_data(**kwargs)
        base_url = settings.HOST.rstrip("/")
        site = get_current_site(self.request)
        seo = CategorySEO(Category.objects.filter(is_active=True, level__lte=2).values("pk"), site_id=site.pk)
        urls = [
            {"loc": f"{base_url}/"},
            {"loc": f"{base_url}/events/"},
            {"loc": f"{base_url}/news/"},
            {"loc": f"{base_url}/adverts/"},
        ]
        if settings.ENABLE_ATLAS_NAVIGATION:
            from core.atlas.publication import active_release

            atlas_release = active_release()
            if atlas_release and not atlas_release.synthetic:
                urls.append({"loc": f"{base_url}/atlas/", "lastmod": atlas_release.imported_at})
        urls.extend({"loc": url} for category_id in seo.categories for _, url in seo.alternatives(category_id))
        urls.extend(
            [
                {"loc": f'{base_url}{original_post_path(p["absolute_url"])}', "lastmod": p["update_date"]}
                for p in Post.objects.filter(status=True).values("update_date", "absolute_url")
            ]
        )
        urls.extend(
            {"loc": f"{base_url}{path}", "lastmod": published}
            for path, published in eligible_translation_publications()
            .filter(content_locale__in=dict(settings.LANGUAGES))
            .values_list("canonical_path", "publish_at")
        )
        urls.extend({"loc": f"{base_url}{path}"} for path in flatpage_sitemap_paths(site.pk))
        urls.extend(
            [
                {"loc": f"{base_url}/events/{slug}.html"}
                for slug in Event.objects.filter(status=1).values_list("slug", flat=True)
            ]
        )
        context["urls"] = list({url["loc"]: url for url in urls}.values())
        return context


class SitemapIndexView(TemplateView):
    template_name = "sitemap_index.xml"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base_url = settings.HOST.rstrip("/")
        latest_post = Post.objects.filter(status=True).order_by("-update_date").first()
        latest_advert = Advert.active_objects.order_by("-updated").first()
        context["urls"] = [
            {
                "loc": f"{base_url}/sitemap-main.xml",
                "lastmod": latest_post.update_date if latest_post else None,
            },
            {
                "loc": f"{base_url}/sitemap-adverts.xml",
                "lastmod": latest_advert.updated if latest_advert else None,
            },
            {"loc": f"{base_url}/sitemap-news.xml"},
            {"loc": f"{base_url}/agromarket/sitemap.xml"},
            {"loc": f"{settings.FORUM_BASE_URL.rstrip('/')}/sitemap.xml"},
        ]
        return context


class GalleryView(ListView):
    paginate_by = 48
    template_name = "posts/gallery.html"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=object_list, **kwargs)
        display_posts = localized_post_cards([self.post])
        if not display_posts:
            raise Http404
        context["post"] = display_posts[0]
        return context

    def get_queryset(self):
        self.post = get_object_or_404(
            posts_in_locale(Post.objects.filter(DETAIL_VISIBILITY)), pk=self.kwargs["post_id"]
        )
        return Photo.objects.filter(post_id=self.post.pk).order_by("pk")


class PostAutocomplete(autocomplete.Select2QuerySetView):
    """Return articles eligible for anonymous discovery."""

    def get_queryset(self):
        qs = Post.objects.prefetch_related("rubric").filter(DETAIL_VISIBILITY)
        if self.q:
            qs = qs.filter(title__icontains=self.q)
        return qs
