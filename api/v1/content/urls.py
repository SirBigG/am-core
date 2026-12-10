from django.urls import include, path
from rest_framework.routers import SimpleRouter

from api.v1.content.views import CategoryTreeView, CountryListView, PostListCreateView, PostUpdateView
from core.catalog.public_views import related_catalog

from .attribute_schema import (
    CategorySchemaView,
    ChoiceDetailView,
    ChoiceListView,
    FieldDetailView,
    FieldListView,
    GroupDetailView,
    GroupListView,
)
from .block_configurations import HubBlocksView
from .category_seo import CategorySEOView
from .hubs import (
    CategoryPresentationView,
    GuidePlacementViewSet,
    GuideSectionViewSet,
    HubSectionViewSet,
    HubViewSet,
)
from .media import CategoryImagesView, ContentPhotoViewSet
from .product_matching import ProductMatchView
from .taxonomy import CategorySetupDetail, CategorySetupList
from .translations import (
    ContentTranslationAction,
    ContentTranslationLanguages,
    ContentTranslations,
    FlatPageTranslations,
)

hub_router = SimpleRouter()
hub_router.register("hubs", HubViewSet, basename="content-hub")
hub_router.register("hub-sections", HubSectionViewSet, basename="content-hub-section")
hub_router.register("guide-sections", GuideSectionViewSet, basename="content-guide-section")
hub_router.register("guide-placements", GuidePlacementViewSet, basename="content-guide-placement")
hub_router.register("photos", ContentPhotoViewSet, basename="content-photo")

urlpatterns = [
    path("related-catalog/<str:anchor_type>/<int:pk>/", related_catalog, name="public-related-catalog"),
    path("hubs/<int:hub_id>/catalog-blocks/", HubBlocksView.as_view(), name="content-hub-blocks"),
    path("hubs/<int:hub_id>/catalog-blocks/<str:action>/", HubBlocksView.as_view(), name="content-hub-block-action"),
    path("catalog/", include("api.v1.content.catalog.urls")),
    path("products/<int:pk>/match/", ProductMatchView.as_view(), name="content-product-match"),
    path("categories/", CategorySetupList.as_view(), name="content-category-list"),
    path("categories/<int:pk>/", CategorySetupDetail.as_view(), name="content-category-detail"),
    path("categories/<int:pk>/images/", CategoryImagesView.as_view(), name="content-category-images"),
    path("categories/<int:pk>/seo/<slug:locale>/", CategorySEOView.as_view(), name="content-category-seo"),
    path("categories/<int:pk>/presentation/", CategoryPresentationView.as_view(), name="content-category-presentation"),
    path("categories/<int:pk>/schema/", CategorySchemaView.as_view(), name="content-category-schema"),
    path("attribute-groups/", GroupListView.as_view(), name="content-attribute-groups"),
    path("attribute-groups/<int:pk>/", GroupDetailView.as_view(), name="content-attribute-group"),
    path("attribute-fields/", FieldListView.as_view(), name="content-attribute-fields"),
    path("attribute-fields/<int:pk>/", FieldDetailView.as_view(), name="content-attribute-field"),
    path("attribute-choices/", ChoiceListView.as_view(), name="content-attribute-choices"),
    path("attribute-choices/<int:pk>/", ChoiceDetailView.as_view(), name="content-attribute-choice"),
    path("categories/tree/", CategoryTreeView.as_view(), name="content-category-tree"),
    path("countries/", CountryListView.as_view(), name="content-country-list"),
    path("posts/", PostListCreateView.as_view(), name="content-post-list-create"),
    path("posts/<int:pk>/", PostUpdateView.as_view(), name="content-post-detail"),
    path("posts/<int:pk>/translations/", ContentTranslations.as_view(), name="content-post-translations"),
    path("flatpages/<int:pk>/translations/", FlatPageTranslations.as_view(), name="content-flatpage-translations"),
    path("translations/languages/", ContentTranslationLanguages.as_view(), name="content-translation-languages"),
    path("translations/<int:pk>/action/", ContentTranslationAction.as_view(), name="content-translation-action"),
]

urlpatterns += hub_router.urls
