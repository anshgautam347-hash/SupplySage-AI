from django.urls import path

from . import views

app_name = "ai_copilot"

urlpatterns = [
    path("", views.copilot_index, name="index"),
    path("ask/", views.ask, name="ask"),
    path("voice/", views.voice, name="voice"),
]
