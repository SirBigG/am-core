from django.urls import path

from . import views

app_name = "atlas"
urlpatterns = [
    path("", views.index, name="index"),
    path("data/configuration/", views.configuration, name="configuration"),
    path("data/geometry/", views.geometry_data, name="geometry-data"),
    path("data/map/", views.map_data, name="map-data"),
    path("data/country/<str:territory_id>/", views.country_data, name="country-data"),
]
