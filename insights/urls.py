from django.urls import path
from . import views

app_name = "insights"
urlpatterns = [
    path("overview/", views.overview, name="overview"),
    path("activity/", views.activity, name="activity"),
    path("activity/<int:pk>/", views.job_detail, name="job_detail"),
    path("activity/<int:pk>/status.json", views.job_status, name="job_status"),
    path("activity/<int:pk>/action/", views.job_action, name="job_action"),
    path("analytics/", views.analytics, name="analytics"),
    path("analytics/data.json", views.analytics_json, name="analytics_json"),
    path("analytics/export.csv", views.analytics_export, name="analytics_export"),
]
