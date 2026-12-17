from django.urls import path
from . import views

app_name = "intel"
urlpatterns = [path("reports/", views.reports, name="reports")]
