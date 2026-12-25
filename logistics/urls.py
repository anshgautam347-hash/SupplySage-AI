from django.urls import path

from . import views

app_name = "logistics"

urlpatterns = [
    path("", views.logistics_dashboard, name="list"),
    path("create/", views.shipment_create, name="create"),
    path("<int:pk>/", views.shipment_detail, name="detail"),
    path("<int:pk>/update/", views.shipment_update_status, name="update_status"),
]
