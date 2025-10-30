from django.urls import path
from . import views

app_name = "transactions"

urlpatterns = [
    path("", views.list_transactions, name="list"),
    path("add/", views.add_transaction, name="add"),
    path("analytics/", views.analytics_dashboard, name="analytics"),
    path("analytics/export/excel/", views.analytics_export_excel, name="analytics_export_excel"),
    path("analytics/export/pdf/", views.analytics_export_pdf, name="analytics_export_pdf"),
    path("analytics/save/", views.save_report, name="save_report"),
    path("reports/", views.saved_reports, name="saved_reports"),
    path("reports/<int:report_id>/", views.open_saved_report, name="open_saved_report"),
]

