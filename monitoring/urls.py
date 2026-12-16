from django.urls import path

from . import views

urlpatterns = [
    path("", views.upload_page, name="upload"),
    path("sessions/<int:pk>/", views.dashboard_page, name="dashboard"),
    path("sessions/<int:pk>/report/", views.report_page, name="report"),

    path("api/sessions/", views.sessions_collection, name="api-sessions"),
    path("api/sessions/<int:pk>/", views.session_detail, name="api-session"),
    path("api/sessions/<int:pk>/process/", views.session_process, name="api-process"),
    path("api/sessions/<int:pk>/progress/", views.session_progress, name="api-progress"),
    path("api/sessions/<int:pk>/results/", views.session_results, name="api-results"),
    path("api/sessions/<int:pk>/events/", views.session_events, name="api-events"),
    path("api/sessions/<int:pk>/alerts/", views.session_alerts, name="api-alerts"),
    path("api/sessions/<int:pk>/alerts/<int:alert_id>/ack/", views.alert_acknowledge, name="api-alert-ack"),
    path("api/sessions/<int:pk>/human-count/", views.human_count, name="api-human-count"),
    path("api/sessions/<int:pk>/csv/<str:kind>/", views.session_csv, name="api-csv"),
    path("api/sessions/<int:pk>/report/", views.report_page, name="api-report"),
    path("api/sessions/<int:pk>/video/<str:which>/", views.session_video, name="api-video"),
]
