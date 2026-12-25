from django.urls import path

from . import views

app_name = "procurement"

urlpatterns = [
    path("", views.procurement_dashboard, name="list"),
    path("planner/", views.replenishment_planner, name="planner"),
    path("create/", views.po_create, name="create"),
    path("<int:pk>/", views.po_detail, name="detail"),
    path("<int:pk>/approve/", views.po_approve, name="approve"),
    path("<int:pk>/send/", views.po_mark_sent, name="send"),
    path("<int:pk>/cancel/", views.po_cancel, name="cancel"),
    path("<int:pk>/receive/", views.po_receive, name="receive"),
]
