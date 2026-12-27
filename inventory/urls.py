from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.product_list, name="list"),
    path("onboarding/", views.inventory_onboarding, name="onboarding"),
    path("import/", views.inventory_import, name="import"),
    path("import/template/<str:fmt>/", views.download_import_template, name="import_template"),
    path("import/errors/<int:job_id>/", views.download_import_error_report, name="import_errors"),
    path("add/", views.product_create, name="create"),
    path("<int:pk>/", views.product_detail, name="detail"),
    path("<int:pk>/stock/", views.product_stock_operation, name="stock_operation"),
    path("<int:pk>/edit/", views.product_update, name="update"),
    path("<int:pk>/delete/", views.product_delete, name="delete"),
]
