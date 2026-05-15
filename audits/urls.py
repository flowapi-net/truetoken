from django.urls import path

from . import views


urlpatterns = [
    path("", views.home, name="home"),
    path("audits/new/", views.new_audit, name="new_audit"),
    path("audits/models/", views.list_models, name="list_models"),
    path("audits/<int:job_id>/estimate/", views.estimate, name="estimate"),
    path("audits/<int:job_id>/status/", views.status, name="status"),
    path("audits/<int:job_id>/report/", views.report, name="report"),
]
