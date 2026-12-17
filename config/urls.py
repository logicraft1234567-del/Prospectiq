from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from insights.api import DraftViewSet, JobViewSet, ProspectViewSet

router = DefaultRouter()
router.register("prospects", ProspectViewSet, basename="api-prospect")
router.register("jobs", JobViewSet, basename="api-job")
router.register("drafts", DraftViewSet, basename="api-draft")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include(router.urls)),
    path("", include("landing.urls")),
    path("", include("accounts.urls")),
    path("", include("crm.urls")),
    path("", include("intel.urls")),
    path("", include("outreach.urls")),
    path("", include("insights.urls")),
]
