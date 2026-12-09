from django.urls import path, reverse_lazy
from django.views.generic import RedirectView

from . import views

app_name = "adverts"

urlpatterns = [
    path("", views.AdvertListView.as_view(), name="list"),
    path("create/", views.AdvertFormView.as_view(), name="adverts-create"),
    path(
        "kury/",
        RedirectView.as_view(
            url=reverse_lazy("adverts:list", query={"category": "kury"}),
            permanent=True,
            http_method_names=["get", "head", "options"],
        ),
    ),
    path("<str:category>/", views.AdvertListView.as_view(), name="adverts-list-categories"),
    path("<int:pk>.html", views.AdvertDetailView.as_view(), name="detail"),
    path("<str:slug>-<int:pk>.html", views.AdvertDetailView.as_view(), name="detail"),
]
