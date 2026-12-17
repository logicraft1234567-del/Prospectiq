from django.urls import path
from . import views

app_name = "outreach"
urlpatterns = [
    path("outreach/", views.studio, name="studio"),
    path("outreach/generate/", views.generate, name="generate"),
    path("outreach/<int:pk>/action/", views.draft_action, name="draft_action"),
]
