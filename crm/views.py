from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, permission_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_safe

from . import planner, pulse, reports
from .areas import AREAS, get_area
from .forms import GuestForm, PeriodForm, form_for
from .listing import as_seen_by, narrow, search
from .models import (
    AuditLog, College, Enquiry, Event, EventGuest, FollowUp, MoU, StudentEngagement, expiring_mous, takes_part,
)

PAGE_SIZE = 25
PLANNER_ROWS = 8
DEMO_ACCOUNTS = ("manager", "coordinator", "viewer")


def require(area, user, action):
    if not area.allows(user, action):
        raise PermissionDenied


def page_of(request, rows):
    return Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page"))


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
    events = Event.objects.filter(
        status__in=["planned", "confirmed"], starts_at__range=(timezone.now(), timezone.now() + timedelta(days=30))
    )
    if mine:
        events = events.filter(takes_part(*College.objects.filter(owner=me).values_list("pk", flat=True)))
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
    listing = narrow(area, request.GET)
    page = page_of(request, listing.rows.select_related(*area.related))
    if listing.college:
        page.object_list = as_seen_by(listing.college, page.object_list)
    return render(request, "crm/list.html", {
        "area": area,
        "page": page,
        "views": [("all", "All"), *((key, label) for key, (label, _) in area.views.items())],
        "view": listing.view,
        "filters": listing.filters,
        "filtering": listing.filtering,
        "q": listing.text,
        "for_college": listing.college,
        "can_add": area.allows(request.user, "add"),
    })


@require_safe
def record_download(request, slug):
    """The whole of the list on screen, with the same search and filters."""
    area = get_area(slug)
    require(area, request.user, "view")
    listing = narrow(area, request.GET)
    return reports.csv_response(slug, reports.list_rows(area, listing.rows, listing.college))


@require_safe
def report(request):
    require(AREAS["colleges"], request.user, "view")
    today = timezone.localdate()
    form = PeriodForm(request.GET if "start" in request.GET else {"start": today - timedelta(days=365), "end": today})
    period = (form.cleaned_data["start"], form.cleaned_data["end"]) if form.is_valid() else None
    if period and "download" in request.GET:
        return reports.csv_response("ccrm-report", reports.summary_rows(*period))
    return render(request, "crm/report.html", {"form": form, "tables": reports.summary(*period) if period else []},
                  status=200 if period else 422)


def signed_copy(pk):
    """The only way to a file, used by the screen and the API once each has checked the role."""
    mou = get_object_or_404(MoU.objects.exclude(document=""), pk=pk)
    try:
        return FileResponse(mou.document.open("rb"), as_attachment=True, filename=mou.document_name)
    except FileNotFoundError:
        raise Http404("The stored file is missing") from None


@require_safe
def document(request, pk):
    require(AREAS["mous"], request.user, "view")
    return signed_copy(pk)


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
    if isinstance(record, Event):
        guests = list(record.guests.select_related("college"))
        context["guests"] = guests
        context["all_registered"] = record.registered + sum(g.registered for g in guests)
        context["all_attended"] = record.attended + sum(g.attended for g in guests)
        if guests:  # the host's own numbers would read as the total here, and the table below has both
            context["details"] = [d for d in context["details"] if d[1] not in {"registered", "attended"}]
    if slug != "colleges":
        return render(request, "crm/detail.html", context)

    if record.pulse_on != timezone.localdate():
        pulse.refresh(record)
    context["sections"] = [
        {
            "area": other,
            "rows": as_seen_by(record, other.rows_for(record).select_related(*other.related)[:5]),
            "count": other.rows_for(record).count(),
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
        record = area.model(college=get_object_or_404(College, pk=college_id[:20]), **area.fixed)

    initial = {}
    if not pk:
        # Suggested next steps arrive as query parameters and only ever pre-fill the form.
        # Never the file: a path in a link would otherwise attach something that was never checked.
        initial = {name: request.GET[name] for name in area.fields if name in request.GET and name != "document"}
        for name in {"assigned_to", "owner"} & set(area.fields):
            initial.setdefault(name, request.user.pk)
    form = form_for(area)(request.POST or None, request.FILES or None, instance=record, initial=initial)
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


def guest_form(request, event_pk, pk=None):
    """Add a college to someone else's event, or correct its numbers."""
    event = get_object_or_404(Event, pk=event_pk)
    area = AREAS[event.area]
    require(area, request.user, "change")
    if pk:
        rows = event.guests.select_for_update() if request.method == "POST" else event.guests
        guest = get_object_or_404(rows, pk=pk)
    else:
        college_id = request.GET.get("college", "")
        others = College.objects.exclude(pk=event.college_id).exclude(guest_events__event=event)
        if not college_id.isdecimal():
            text = request.GET.get("q", "").strip()
            rows = search(others, AREAS["colleges"].search, text)
            return render(request, "crm/pick_college.html", {
                "area": area, "page": page_of(request, rows), "q": text, "event": event})
        guest = EventGuest(event=event, college=get_object_or_404(others, pk=college_id[:20]))
    form = GuestForm(request.POST or None, instance=guest)
    if request.method == "POST" and form.is_valid():
        before = score_of(guest.college_id)
        form.save()
        messages.success(request, f"{guest.college} {'saved' if pk else 'added'}")
        tell_score_change(request, before, guest.college_id)
        return redirect(event)
    return render(request, "crm/form.html", {
        "area": area, "form": form, "college": guest.college, "event": event, "guest": guest,
        "record": guest if pk else None,  # for the page title
    }, status=422 if form.errors else 200)


@require_POST
def guest_remove(request, event_pk, pk):
    event = get_object_or_404(Event, pk=event_pk)
    require(AREAS[event.area], request.user, "change")
    guest = get_object_or_404(event.guests.select_related("college"), pk=pk)
    if event.engagements.filter(college=guest.college_id).exists():
        messages.error(request, f"{guest.college} has a student programme that came from this, so it cannot be removed")
        return redirect(event)
    before = score_of(guest.college_id)
    guest.delete()
    messages.success(request, f"{guest.college} removed from this {AREAS[event.area].one.lower()}")
    tell_score_change(request, before, guest.college_id)
    return redirect(event)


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
