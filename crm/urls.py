from django.contrib.auth import views as auth
from django.urls import path

from . import api, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("healthz", views.healthz, name="healthz"),
    path("sign-in/", views.SignIn.as_view(), name="login"),
    path("sign-out/", auth.LogoutView.as_view(), name="logout"),
    path("activity/", views.activity, name="activity"),
    path("reports/", views.report, name="report"),
    path("api/", api.Root.as_view(), name="api"),
    path("api/token/", api.Token.as_view(), name="api-token"),
    path("api/mous/<int:pk>/signed-copy/", api.SignedCopy.as_view(), {"slug": "mous"}, name="api-document"),
    path("api/<slug:slug>/", api.RecordList.as_view(), name="api-list"),
    path("api/<slug:slug>/<int:pk>/", api.RecordDetail.as_view(), name="api-detail"),
    path("mous/<int:pk>/signed-copy/", views.document, name="document"),
    path("taking-part/<int:event_pk>/new/", views.guest_form, name="guest-add"),
    path("taking-part/<int:event_pk>/<int:pk>/", views.guest_form, name="guest-edit"),
    path("taking-part/<int:event_pk>/<int:pk>/remove/", views.guest_remove, name="guest-remove"),
    path("followups/<int:pk>/complete/", views.complete_followup, name="complete_followup"),
    path("<slug:slug>/", views.record_list, name="list"),
    path("<slug:slug>/download/", views.record_download, name="download"),
    path("<slug:slug>/new/", views.record_form, name="create"),
    path("<slug:slug>/<int:pk>/", views.record_detail, name="detail"),
    path("<slug:slug>/<int:pk>/edit/", views.record_form, name="edit"),
]
