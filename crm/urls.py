from django.urls import path

from . import views

app_name = "crm"
urlpatterns = [
    path("icp/", views.icp_list, name="icp_list"),
    path("icp/new/", views.icp_edit, name="icp_new"),
    path("icp/<int:pk>/edit/", views.icp_edit, name="icp_edit"),
    path("icp/<int:pk>/action/", views.icp_action, name="icp_action"),
    path("discover/", views.discover, name="discover"),
    path("discover/csv/upload/", views.csv_upload, name="csv_upload"),
    path("discover/csv/map/", views.csv_map, name="csv_map"),
    path("prospects/", views.prospects, name="prospects"),
    path("prospects/export.csv", views.prospect_export, name="prospect_export"),
    path("prospects/bulk/", views.bulk_action, name="bulk"),
    path("prospects/move/", views.kanban_move, name="kanban_move"),
    path("prospects/<int:pk>/", views.prospect_detail, name="prospect_detail"),
    path("prospects/<int:pk>/action/", views.prospect_action, name="prospect_action"),
]
