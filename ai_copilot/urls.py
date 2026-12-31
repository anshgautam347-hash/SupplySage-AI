from django.urls import path

from . import message_views, views

app_name = "ai_copilot"

urlpatterns = [
    path("", views.copilot_index, name="index"),
    path("ask/", views.ask, name="ask"),
    path("voice/", views.voice, name="voice"),
    path("supplier-message/", message_views.message_page, name="message"),
    path("supplier-message/read/", message_views.message_read, name="message_read"),
    path("supplier-message/plan/", message_views.message_plan, name="message_plan"),
    path("supplier-message/order/", message_views.message_order, name="message_order"),
    path("supplier-message/write/", message_views.message_write, name="message_write"),
]
