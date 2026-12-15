from django.urls import path

from . import views

app_name = "forecasting"

urlpatterns = [
    path("", views.forecast_overview, name="overview"),
    path("add-record/", views.add_demand_record, name="add_record"),
    path("load-sample/<int:product_id>/", views.load_sample_demand, name="load_sample"),
]
