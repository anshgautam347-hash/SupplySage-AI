from django.urls import path

from . import views

app_name = "risk_management"

urlpatterns = [
    path("", views.risk_analysis, name="analysis"),
]
