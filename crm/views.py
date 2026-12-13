from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, permission_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_safe

from . import planner, pulse
from .areas import AREAS, get_area
from .forms import form_for
from .models import AuditLog, College, Enquiry, Event, FollowUp, MoU, StudentEngagement, expiring_mous

PAGE_SIZE = 25
PLANNER_ROWS = 8
DEMO_ACCOUNTS = ("manager", "coordinator", "viewer")


def require(area, user, action):
    if not area.allows(user, action):
        raise PermissionDenied


def search(rows, fields, text):
    """Every word must appear somewhere, so "kaveri principal" finds the principal at Kaveri."""
    for word in text.replace("\x00", "").split()[:6]:  # Postgres rejects NUL bytes
        match = Q()
        for field in fields:
            match |= Q(**{f"{field}__icontains": word})
        rows = rows.filter(match)
    return rows


def page_of(request, rows):
    return Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page"))


def filter_choices(area):
    """The dropdowns above a list, as (name, label, [(value, label)])."""
    form = form_for(area)()
    for name in area.filters:
        field = form.fields[name]
        choices = [("True", "Yes"), ("False", "No")] if name.startswith("is_") else [
            (str(value), label) for value, label in field.choices if str(value)
        ]
        yield name, area.model._meta.get_field(name).verbose_name, choices


# Dashboard


@require_safe
def dashboard(request):
    if not AREAS["colleges"].allows(request.user, "view"):
        raise PermissionDenied
    today = timezone.localdate()
    mine = request.GET.get("who") == "me"
    me = request.user

    def whose(rows, field):
        return rows.filter(**{field: me}) if mine else rows

    followups = whose(FollowUp.objects.filter(status="open", due_on__lte=today + timedelta(days=7)), "assigned_to")
    mous = whose(MoU.objects.filter(expiring_mous(today)), "college__owner")
    events = whose(
        Event.objects.filter(
            status__in=["planned", "confirmed"], starts_at__range=(timezone.now(), timezone.now() + timedelta(days=30))
        ), "college__owner",
    )
    enquiries = whose(Enquiry.objects.exclude(status="closed"), "assigned_to")
    partners = whose(College.objects.filter(stage="partner"), "owner")
    care = list(partners.order_by("pulse", "pk")[:PLANNER_ROWS])
    year = planner.Planner(today)
    lanes = planner.overview(year, care)
    months = students_by_month(today, whose(StudentEngagement.objects.all(), "college__owner"))

    return render(request, "crm/dashboard.html", {
        "today": today,
        "mine": mine,
        "followup_count": followups.count(),
        "overdue_count": followups.filter(due_on__lt=today).count(),
        "followups": followups.select_related("college", "assigned_to").order_by("due_on", "pk")[:6],
        "mou_count": mous.count(),
        "mous": mous.select_related("college").order_by("expires_on", "pk")[:5],
        "event_count": events.count(),
        "events": events.select_related("college").order_by("starts_at", "pk")[:5],
        "enquiry_count": enquiries.count(),
        "enquiries": enquiries.select_related("college", "assigned_to").order_by("received_on", "pk")[:5],
        "planner": year,
        "care": [{"college": c, "step": pulse.next_step(c), "lane": lanes[c.pk]} for c in care],
        "partner_count": partners.count(),
        "at_risk_count": partners.filter(pulse__lt=pulse.STEADY).count(),
        "scored_on": partners.order_by("pulse_on").values_list("pulse_on", flat=True).first(),
        "months": months,
        "student_total": sum(m["total"] for m in months),
        "can_plan": AREAS["followups"].allows(me, "add"),
    })


def students_by_month(today, engagements):
    months, year, month = [], today.year, today.month
    for _ in range(12):
        months.insert(0, date(year, month, 1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    totals = dict(
        engagements.filter(starts_on__range=(months[0], today)).exclude(status="cancelled")
        .annotate(month=TruncMonth("starts_on")).values("month").order_by("month")
        .annotate(total=Sum("participated")).values_list("month", "total")
    )
    top = max(totals.values(), default=0) or 1
    return [
        {"month": m, "total": totals.get(m, 0), "height": round(100 * totals.get(m, 0) / top),
         "is_top": totals.get(m, 0) == top}
        for m in months
    ]


# Shared screens for every area


@require_safe
def record_list(request, slug):
    area = get_area(slug)
    require(area, request.user, "view")
    params = request.GET
    rows = area.rows().select_related(*area.related)

    view = params.get("view", area.default_view)
    if view in area.views:
        rows = rows.filter(area.views[view][1](timezone.localdate()))
    else:
        view = "all"
    if slug == "colleges" and view == "at_risk":
        rows = rows.order_by("pulse", "pk")

    college = None
    if slug != "colleges" and params.get("college", "").isdecimal():
        college = College.objects.filter(pk=params["college"]).first()
        rows = rows.filter(college=college) if college else rows.none()

    filters = []
    for name, label, choices in filter_choices(area):
        chosen = params.get(name, "")
        # Anything not on offer is ignored rather than passed to the database.
        if chosen in dict(choices):
            rows = rows.filter(**{name: chosen})
        else:
            chosen = ""
        filters.append({"name": name, "label": label, "choices": choices, "chosen": chosen})

    text = params.get("q", "").strip()
    rows = search(rows, area.search, text)
    return render(request, "crm/list.html", {
        "area": area,
        "page": page_of(request, rows),
        "views": [("all", "All"), *((key, label) for key, (label, _) in area.views.items())],
        "view": view,
        "filters": filters,
        "filtering": bool(text or any(f["chosen"] for f in filters)),
        "q": text,
        "for_college": college,
        "can_add": area.allows(request.user, "add"),
    })


@require_safe
def record_detail(request, slug, pk):
    area = get_area(slug)
    require(area, request.user, "view")
    record = get_object_or_404(area.rows().select_related(*area.related), pk=pk)
    user = request.user
    context = {
        "area": area,
        "record": record,
        "details": [(area.model._meta.get_field(name).verbose_name, name) for name in area.fields]
        + [(name.replace("_", " "), name) for name in area.extra_details if getattr(record, name)],
        "can_change": area.allows(user, "change"),
        # The date-aware status from the list, so an overdue follow-up says so here as well.
        "status": next((name for _, name in area.columns if name in {"standing", "status"}), None),
    }
    if user.has_perm("crm.view_auditlog"):
        context["history"] = AuditLog.objects.filter(
            model=area.model_name, object_id=pk
        ).select_related("actor")[:20]
    if slug != "colleges":
        return render(request, "crm/detail.html", context)

    if record.pulse_on != timezone.localdate():
        pulse.refresh(record)
    context["sections"] = [
        {
            "area": other,
            "rows": other.rows().filter(college=record).select_related(*other.related)[:5],
            "count": other.rows().filter(college=record).count(),
            "columns": [c for c in other.columns if c[1] != "college"],
            "can_add": other.allows(user, "add"),
        }
        for other in AREAS.values()
        if other.slug != "colleges" and other.allows(user, "view")
    ]
    context["can_plan"] = AREAS["followups"].allows(user, "add")
    context["planner"] = planner.Planner(timezone.localdate())
    context["tracks"] = planner.tracks(context["planner"], record)
    return render(request, "crm/college.html", context)


def tell_score_change(request, before, college_id):
    after = College.objects.only("name", "pulse").get(pk=college_id)
    if before is not None and after.pulse is not None and before != after.pulse:
        verb = "rose" if after.pulse > before else "fell"
        messages.info(request, f"{after.name}'s pulse {verb} from {before} to {after.pulse}")


def score_of(college_id):
    return College.objects.filter(pk=college_id).values_list("pulse", flat=True).first()


def record_form(request, slug, pk=None):
    area = get_area(slug)
    require(area, request.user, "change" if pk else "add")
    if pk:
        # Lock the row so that two people saving at once cannot both pass the "seen" check.
        rows = area.rows().select_for_update() if request.method == "POST" else area.rows()
        record = get_object_or_404(rows, pk=pk)
    elif slug == "colleges":
        record = College()
    else:
        college_id = request.GET.get("college", "")
        if not college_id.isdecimal():
            return pick_college(request, area)
        record = area.model(college=get_object_or_404(College, pk=college_id), **area.fixed)

    initial = {}
    if not pk:
        # Suggested next steps arrive as query parameters and only ever pre-fill the form.
        initial = {name: request.GET[name] for name in area.fields if name in request.GET}
        for name in {"assigned_to", "owner"} & set(area.fields):
            initial.setdefault(name, request.user.pk)
    form = form_for(area)(request.POST or None, instance=record, initial=initial)
    if request.method == "POST" and form.is_valid():
        before = score_of(record.college.pk) if record.college.pk else None
        record = form.save()
        messages.success(request, f"{area.one} {'saved' if pk else 'added'}")
        tell_score_change(request, before, record.college.pk)
        return redirect(record)
    return render(request, "crm/form.html", {
        "area": area,
        "form": form,
        # A failed save leaves unsaved values on the instance, so the heading uses the stored name.
        "record": area.rows().filter(pk=pk).first() if pk else None,
        "college": None if slug == "colleges" else record.college,
    }, status=422 if form.errors else 200)


def pick_college(request, area):
    """First step of adding anything: a search, because a dropdown of 5,000 colleges helps nobody."""
    text = request.GET.get("q", "").strip()
    rows = search(College.objects.all(), AREAS["colleges"].search, text)
    return render(request, "crm/pick_college.html", {"area": area, "page": page_of(request, rows), "q": text})


@require_POST
def complete_followup(request, pk):
    area = AREAS["followups"]
    require(area, request.user, "change")
    followup = get_object_or_404(FollowUp.objects.select_for_update(), pk=pk)
    if followup.status != FollowUp.Status.OPEN:
        messages.error(request, "This follow-up is already finished")
        return redirect(followup)
    before = score_of(followup.college_id)
    followup.status = FollowUp.Status.DONE
    followup.outcome = request.POST.get("outcome", "")
    try:
        followup.full_clean()
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect(followup)
    followup.save()
    messages.success(request, "Follow-up marked done")
    tell_score_change(request, before, followup.college_id)
    return redirect(followup)


@require_safe
@permission_required("crm.view_auditlog", raise_exception=True)
def activity(request):
    rows = AuditLog.objects.select_related("actor")
    text = request.GET.get("q", "").strip()
    rows = search(rows, ("object_label", "actor__first_name", "actor__last_name", "actor__username"), text)
    return render(request, "crm/activity.html", {"page": page_of(request, rows), "q": text})


class SignIn(LoginView):
    """The sign-in page shows what the planner looks like, using three made-up colleges."""

    redirect_authenticated_user = True

    def get_initial(self):
        chosen = self.request.GET.get("as")
        return {"username": chosen} if settings.DEBUG and chosen in DEMO_ACCOUNTS else {}

    def get_context_data(self, **kwargs):
        today = timezone.localdate()
        year = planner.Planner(today)

        def ago(days, kind="contact"):
            return (today - timedelta(days=days), kind, "")

        def mou(left):
            return [(today - timedelta(days=900), today + timedelta(days=left), "")]

        samples = (
            ("Kaveri Valley", "In touch 9 days ago", [ago(212), ago(150, "event"), ago(118), ago(74, "event"), ago(40), ago(9),
                                         ago(-24, "event-planned")], mou(400)),
            ("Blue Hills", "In touch 31 days ago", [ago(190, "event"), ago(131), ago(66), ago(31, "event"), ago(-6, "planned")],
             mou(52)),
            ("Deccan Lakeside", "169 days quiet", [ago(221), ago(169), ago(12, "late")], mou(-22)),
        )
        return super().get_context_data(
            planner=year, samples=[(name, said, year.lane(marks, spans, show_quiet=True)) for name, said, marks, spans in samples],
            # Fills in the username only. The shared demo password stays in the README.
            demo_accounts=DEMO_ACCOUNTS if settings.DEBUG else (),
            **kwargs,
        )


@login_not_required
@require_GET
def healthz(request):
    """For load balancers: answers only if the database does."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")
