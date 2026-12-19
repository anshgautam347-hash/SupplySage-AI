from django.urls import path

from . import views

app_name = "ai_copilot"

urlpatterns = [
    path("ask/", views.ask, name="ask"),
]
