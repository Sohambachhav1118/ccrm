from django.urls import path

from . import api, screens

# Each page of the app: its address, its name, and where its data comes from.
PAGES = [
    ("", "dashboard", screens.today),
    ("reports/", "report", screens.report),
    ("activity/", "activity", screens.activity),
    ("taking-part/<int:event_pk>/new/", "guest-add", screens.guest_form),
    ("taking-part/<int:event_pk>/<int:pk>/", "guest-edit", screens.guest_form),
    ("<slug:slug>/", "list", screens.record_list),
    ("<slug:slug>/new/", "create", screens.record_form),
    ("<slug:slug>/<int:pk>/", "detail", screens.record_detail),
    ("<slug:slug>/<int:pk>/edit/", "edit", screens.record_form),
]

urlpatterns = [
    path("healthz", screens.healthz, name="healthz"),
    # For the app
    path("api/session/", screens.session, name="session"),
    path("api/screens/followups/<int:pk>/complete/", screens.complete_followup, name="complete_followup"),
    path("api/screens/taking-part/<int:event_pk>/<int:pk>/remove/", screens.guest_remove, name="guest-remove"),
    *(path(f"api/screens/{route}", data, name=f"screen-{name}") for route, name, data in PAGES),
    path("api/screens/<path:rest>", screens.nothing),
    # For other systems, with a token
    path("api/", api.Root.as_view(), name="api"),
    path("api/token/", api.Token.as_view(), name="api-token"),
    path("api/mous/<int:pk>/signed-copy/", api.SignedCopy.as_view(), {"slug": "mous"}, name="api-document"),
    path("api/<slug:slug>/", api.RecordList.as_view(), name="api-list"),
    path("api/<slug:slug>/<int:pk>/", api.RecordDetail.as_view(), name="api-detail"),
    path("api/<path:rest>", screens.nothing),
    # Files
    path("reports/download/", screens.report_download, name="report-download"),
    path("mous/<int:pk>/signed-copy/", screens.document, name="document"),
    path("<slug:slug>/download/", screens.record_download, name="download"),
    # The app
    path("sign-in/", screens.app, name="login"),
    *(path(route, screens.app, name=name) for route, name, _ in PAGES),
]
