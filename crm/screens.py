"""What each screen shows and does, as JSON for the React app in frontend/.

Every page of the app has one address, such as /colleges/5/, and its data lives at the same address
under /api/screens/. A GET answers with {"screen": name, ...}. A POST answers with where to go next,
or with 422 and the form again.
"""
from datetime import date, timedelta
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST, require_safe
from rest_framework.throttling import ScopedRateThrottle

from . import planner, pulse, reports
from .areas import AREAS, get_area
from .forms import GuestForm, PeriodForm, form_for
from .listing import as_seen_by, narrow, search
from .models import (
    AuditLog, College, Enquiry, Event, EventGuest, FollowUp, MoU, StudentEngagement, expiring_mous, takes_part,
)
from .show import badge, cell, day, due, form_fields, link, midsentence, person, table

PAGE_SIZE = 25
PLANNER_ROWS = 8
DEMO_ACCOUNTS = ("manager", "coordinator", "viewer")


# How a screen answers


def screen(view):
    """Signed in or 401, never a redirect: this is called by the app, not by a person."""

    @login_not_required
    @never_cache
    @wraps(view)
    def answer(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"detail": "Sign in first."}, status=401)
        try:
            return view(request, *args, **kwargs)
        except PermissionDenied:
            return JsonResponse({"detail": "Your role does not allow this"}, status=403)
        except Http404:
            return JsonResponse({"detail": "There is nothing at this address"}, status=404)

    return answer


def go(record, *notes):
    """Where the app should go next, and what to tell the person there."""
    to = record if isinstance(record, str) else record.get_absolute_url()
    return JsonResponse({"go": to, "notes": [note for note in notes if note]})


def problem(text, to):
    return JsonResponse({"go": to.get_absolute_url(), "notes": [{"text": text, "tone": "error"}]}, status=409)


def note(text, tone="success"):
    return {"text": text, "tone": tone}


def require(area, user, action):
    if not area.allows(user, action):
        raise PermissionDenied


def named(area):
    return {"slug": area.slug, "one": area.one, "many": area.many, "one_mid": midsentence(area.one),
            "many_mid": midsentence(area.many), "to": reverse("list", args=[area.slug])}


def paged(request, rows):
    page = Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page"))
    return page, {
        "number": page.number, "pages": page.paginator.num_pages, "count": page.paginator.count,
        "from": page.start_index(), "to": page.end_index(),
    }


# Signing in


def who(user):
    """The signed-in person and the sidebar their role gives them."""
    groups = {}
    for area in AREAS.values():
        if area.allows(user, "view"):
            groups.setdefault(area.group, []).append(
                {"to": reverse("list", args=[area.slug]), "text": area.many, "icon": area.icon})
    oversight = []
    if AREAS["colleges"].allows(user, "view"):
        oversight.append({"to": reverse("report"), "text": "Reports", "icon": "chart-column"})
    if user.has_perm("crm.view_auditlog"):
        oversight.append({"to": reverse("activity"), "text": "Activity log", "icon": "history"})
    if user.is_staff:
        oversight.append({"href": reverse("admin:index"), "text": "Administration", "icon": "settings"})
    if oversight:
        groups["Oversight"] = oversight
    role = "Administrator" if user.is_superuser else ", ".join(g.name for g in user.groups.all()) or "No role yet"
    return {"name": person(user), "role": role, "menu": [{"title": t, "items": items} for t, items in groups.items()]}


def sample_planner():
    """Three made-up colleges for the sign-in page, which is public and reads nothing from the database."""
    today = timezone.localdate()
    year = planner.Planner(today)

    def ago(days, kind="contact"):
        return (today - timedelta(days=days), kind, "")

    def mou(left):
        return [(today - timedelta(days=900), today + timedelta(days=left), "")]

    samples = (
        ("Kaveri Valley", "In touch 9 days ago", [ago(212), ago(150, "event"), ago(118), ago(74, "event"), ago(40), ago(9),
                                                  ago(-24, "event-planned")], mou(400)),
        ("Blue Hills", "In touch 31 days ago", [ago(190, "event"), ago(131), ago(66), ago(31, "event"),
                                                ago(-6, "planned")], mou(52)),
        ("Deccan Lakeside", "169 days quiet", [ago(221), ago(169), ago(12, "late")], mou(-22)),
    )
    return {"planner": axis(year), "colleges": [
        {"name": name, "said": said, "lane": year.lane(marks, spans, show_quiet=True)}
        for name, said, marks, spans in samples]}


class SignInLimit(ScopedRateThrottle):
    """Passwords get guessed here, so tries are counted for each address."""

    throttle_scope = "token"

    def may_try(self, request):
        return self.allow_request(request, self)


@login_not_required
@never_cache
@ensure_csrf_cookie
@require_http_methods(["GET", "POST", "DELETE"])
def session(request):
    if request.method == "DELETE":
        logout(request)
    elif request.method == "POST":
        if not SignInLimit().may_try(request):
            return JsonResponse({"detail": "Too many tries. Wait a minute, then try again."}, status=429)
        form = AuthenticationForm(request, request.POST)
        if not form.is_valid():
            return JsonResponse(
                {"detail": "That username and password do not match an active account."}, status=400)
        login(request, form.get_user())
    if request.user.is_authenticated:
        return JsonResponse({"user": who(request.user)})
    return JsonResponse({
        "user": None, "sample": sample_planner(),
        # Usernames only. The shared demo password stays in the README.
        "demo_accounts": DEMO_ACCOUNTS if settings.DEBUG else [],
    })


# Today


def axis(year):
    return {
        "months": [{"text": f"{m['first']:%b}", "left": m["left"], "now": m["now"]} for m in year.months],
        "today_left": year.today_left, "start": f"{year.start:%b %Y}", "last": f"{year.last:%b %Y}",
    }


def next_step_link(college, factor):
    """Where a suggested next step leads: the late follow-up itself, or a pre-filled new one."""
    action = factor["action"]
    if "open_followup" in action:
        to = reverse("detail", args=["followups", action["open_followup"]])
    else:
        due_on = timezone.localdate() + timedelta(days=3)
        to = f"{reverse('create', args=['followups'])}?{urlencode({'college': college.pk, 'due_on': due_on, **action})}"
    return {"text": action["subject"], "to": to}


@screen
@require_safe
def today(request):
    require(AREAS["colleges"], request.user, "view")
    now = timezone.localdate()
    mine = request.GET.get("who") == "me"
    me = request.user

    def whose(rows, field):
        return rows.filter(**{field: me}) if mine else rows

    followups = whose(FollowUp.objects.filter(status="open", due_on__lte=now + timedelta(days=7)), "assigned_to")
    mous = whose(MoU.objects.filter(expiring_mous(now)), "college__owner")
    events = Event.objects.filter(
        status__in=["planned", "confirmed"], starts_at__range=(timezone.now(), timezone.now() + timedelta(days=30))
    )
    if mine:
        events = events.filter(takes_part(*College.objects.filter(owner=me).values_list("pk", flat=True)))
    enquiries = whose(Enquiry.objects.exclude(status="closed"), "assigned_to")
    partners = whose(College.objects.filter(stage="partner"), "owner")
    care = list(partners.order_by("pulse", "pk")[:PLANNER_ROWS])
    year = planner.Planner(now)
    lanes = planner.overview(year, care)
    months = students_by_month(now, whose(StudentEngagement.objects.all(), "college__owner"))
    can_plan = AREAS["followups"].allows(me, "add")

    def row(record, when="", by="", late=False, text=None, on=None):
        return {"id": record.pk, "to": record.get_absolute_url(), "text": text or str(record),
                "college": str(record.college), "when": when, "on": on, "by": by, "late": late}

    care_rows = []
    for college in care:
        step = pulse.next_step(college)
        care_rows.append({
            "id": college.pk, "to": college.get_absolute_url(), "name": str(college), "score": college.pulse,
            "low": (college.pulse or 0) < pulse.STEADY, "lane": lanes[college.pk],
            "reason": (step or (college.pulse_factors or [{"reason": ""}])[0])["reason"],
            "step": next_step_link(college, step) if step and can_plan else None,
            "planned": not step and (college.pulse or 0) < 100,
        })
    return JsonResponse({
        "screen": "today", "title": "Today", "date": f"{now:%-d %B}", "weekday": f"{now:%A}", "mine": mine,
        "can_plan": can_plan, "planner": axis(year), "care": care_rows, "partner_count": partners.count(),
        "overdue_count": followups.filter(due_on__lt=now).count(), "followup_count": followups.count(),
        "followups": [row(f, due(f.due_on), person(f.assigned_to), f.is_overdue, on=f.due_on)
                      for f in followups.select_related("college", "assigned_to").order_by("due_on", "pk")[:6]],
        "mou_count": mous.count(),
        "mous": [row(m, by=f"{m.days_left} day{'' if m.days_left == 1 else 's'} left", text=m.reference)
                 for m in mous.select_related("college").order_by("expires_on", "pk")[:5]],
        "event_count": events.count(),
        "events": [row(e, f"{timezone.localtime(e.starts_at):%a %-d %b}", e.get_kind_display(), on=timezone.localtime(e.starts_at))
                   for e in events.select_related("college").order_by("starts_at", "pk")[:5]],
        "enquiry_count": enquiries.count(),
        "enquiries": [row(e, by="Today" if e.days_open < 1 else f"{e.days_open} day{'' if e.days_open == 1 else 's'}")
                      for e in enquiries.select_related("college").order_by("received_on", "pk")[:5]],
        "months": months, "student_total": sum(m["total"] for m in months),
    })


def students_by_month(now, engagements):
    months, year, month = [], now.year, now.month
    for _ in range(12):
        months.insert(0, date(year, month, 1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    totals = dict(
        engagements.filter(starts_on__range=(months[0], now)).exclude(status="cancelled")
        .annotate(month=TruncMonth("starts_on")).values("month").order_by("month")
        .annotate(total=Sum("participated")).values_list("month", "total")
    )
    top = max(totals.values(), default=0) or 1
    return [{"month": f"{m:%b %Y}", "full": f"{m:%B %Y}", "total": totals.get(m, 0), "height": round(100 * totals.get(m, 0) / top)}
            for m in months]


# Shared screens for every area


@screen
@require_safe
def record_list(request, slug):
    area = get_area(slug)
    require(area, request.user, "view")
    listing = narrow(area, request.GET)
    page, pages = paged(request, listing.rows.select_related(*area.related))
    college = listing.college
    rows = as_seen_by(college, page.object_list) if college else page.object_list
    return JsonResponse({
        "screen": "list", "title": area.many, "area": named(area), "intro": area.intro,
        "views": [{"key": key, "text": text} for key, text in
                  [("all", "All"), *((key, label) for key, (label, _) in area.views.items())]],
        "view": listing.view, "q": listing.text, "filtering": listing.filtering,
        "filters": [{"name": f["name"], "label": str(f["label"])[:1].upper() + str(f["label"])[1:], "chosen": f["chosen"],
                     "choices": [[str(v), str(t)] for v, t in f["choices"]]} for f in listing.filters],
        "college": {"id": college.pk, **link(college)} if college else None,
        "table": table(area.columns, rows, for_college=college), "page": pages,
        "can_add": area.allows(request.user, "add"), "download": reverse("download", args=[slug]),
    })


def history_of(user, area, pk):
    if not user.has_perm("crm.view_auditlog"):
        return None
    return entries(AuditLog.objects.filter(model=area.model_name, object_id=pk).select_related("actor")[:20])


def entries(rows):
    def short(text):
        text = str(text) or "Empty"
        return text if len(text) <= 80 else f"{text[:79]}…"

    return [{
        "id": e.pk, "at": day(e.at), "actor": person(e.actor) if e.actor else "System", "action": e.action,
        "label": e.object_label,
        "changes": [{"name": n[:1].upper() + n[1:], "before": short(b), "after": short(a)} for n, b, a in e.changes]
        if e.action == "changed" else [],
    } for e in rows]


@screen
@require_safe
def record_detail(request, slug, pk):
    area = get_area(slug)
    require(area, request.user, "view")
    user = request.user
    record = get_object_or_404(area.rows().select_related(*area.related), pk=pk)
    names = [*area.fields, *(n for n in area.extra_details if getattr(record, n))]
    found = {
        "screen": "college" if slug == "colleges" else "detail", "title": str(record), "area": named(area), "id": pk,
        "can_change": area.allows(user, "change"), "history": history_of(user, area, pk),
    }
    if isinstance(record, Event):
        guests = list(record.guests.select_related("college"))
        found["guests"] = {
            "host": {**link(record.college), "registered": record.registered, "attended": record.attended},
            "rows": [{"id": g.pk, **link(g.college), "registered": g.registered, "attended": g.attended,
                      "edit": reverse("guest-edit", args=[record.pk, g.pk])} for g in guests],
            "registered": record.registered + sum(g.registered for g in guests),
            "attended": record.attended + sum(g.attended for g in guests),
            "add": reverse("guest-add", args=[record.pk]),
        }
        if guests:  # the host's own numbers would read as the total here, and the table has both
            names = [n for n in names if n not in {"registered", "attended"}]
    labels = {n: str(record._meta.get_field(n).verbose_name) for n in area.fields}
    labels |= {n: n.replace("_", " ") for n in area.extra_details}
    found["details"] = [{"label": labels[n][:1].upper() + labels[n][1:], "value": cell(record, n)} for n in names]
    if slug != "colleges":
        # The date-aware status from the list, so an overdue follow-up says so here as well.
        status = next((name for _, name in area.columns if name in {"standing", "status"}), None)
        found["status"] = cell(record, status) if status else None
        found["college"] = link(record.college)
        found["can_finish"] = slug == "followups" and record.status == "open" and found["can_change"]
        return JsonResponse(found)

    if record.pulse_on != timezone.localdate():
        pulse.refresh(record)
    can_plan = AREAS["followups"].allows(user, "add")
    year = planner.Planner(timezone.localdate())
    return JsonResponse({
        **found, "can_plan": can_plan, "stage": badge(record.get_stage_display()),
        "facts": [f"{record.city}, {record.state}", record.code,
                  f"Looked after by {person(record.owner)}" if record.owner else "No owner yet"],
        "planner": axis(year), "tracks": [{"text": text, "lane": lane} for text, lane in planner.tracks(year, record)],
        "pulse": None if record.pulse is None else {
            "score": record.pulse, "band": badge(pulse.band(record.pulse)),
            "factors": [{
                "label": f["label"], "reason": f["reason"], "points": f["points"], "max": f["max"],
                "step": next_step_link(record, f) if f["action"] and can_plan else None,
                "planned": f["points"] < f["max"] and not f["action"],
            } for f in record.pulse_factors]},
        "sections": [{
            "area": named(other), "count": other.rows_for(record).count(), "can_add": other.allows(user, "add"),
            "table": table([c for c in other.columns if c[1] != "college"],
                           as_seen_by(record, other.rows_for(record).select_related(*other.related)[:5])),
        } for other in AREAS.values() if other.slug != "colleges" and other.allows(user, "view")],
    })


def score_of(college_id):
    return College.objects.filter(pk=college_id).values_list("pulse", flat=True).first()


def score_change(before, college_id):
    after = College.objects.only("name", "pulse").get(pk=college_id)
    if before is None or after.pulse is None or before == after.pulse:
        return None
    verb = "rose" if after.pulse > before else "fell"
    return note(f"{after.name}'s pulse {verb} from {before} to {after.pulse}", "info")


def form_screen(form, **about):
    return JsonResponse({
        "screen": "form", "fields": form_fields(form), "seen": form["seen"].value() or "",
        "errors": list(form.non_field_errors()), "sent_back": bool(form.errors), **about,
    }, status=422 if form.errors else 200)


@screen
@require_http_methods(["GET", "POST"])
def record_form(request, slug, pk=None):
    area = get_area(slug)
    require(area, request.user, "change" if pk else "add")
    if pk:
        # Lock the row so that two people saving at once cannot both pass the "seen" check.
        rows = area.rows().select_for_update() if request.method == "POST" else area.rows()
        record = get_object_or_404(rows, pk=pk)
        title = f"Edit {record}"  # read now: a failed save leaves unsaved values on the record
    else:
        title = f"Add {midsentence(area.one)}"
        if slug == "colleges":
            record = College()
        else:
            college_id = request.GET.get("college", "")
            if not college_id.isdecimal():
                return pick_college(request, area, College.objects.all(), title,
                                    f"Which college is this {midsentence(area.one)} for?")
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
        return go(record, note(f"{area.one} {'saved' if pk else 'added'}"), score_change(before, record.college.pk))
    college = None if slug == "colleges" else record.college
    return form_screen(
        form, title=title, crumbs=[{"text": area.many, "to": named(area)["to"]}, *([link(college)] if college else [])],
        button="Save changes" if pk else title,
        cancel=record.get_absolute_url() if pk else college.get_absolute_url() if college else named(area)["to"],
    )


def pick_college(request, area, colleges, title, question, event=None):
    """First step of adding anything: a search, because a dropdown of 5,000 colleges helps nobody."""
    text = request.GET.get("q", "").strip()
    page, pages = paged(request, search(colleges, AREAS["colleges"].search, text))
    return JsonResponse({
        "screen": "pick", "title": title, "question": question, "q": text, "page": pages,
        "crumbs": [{"text": area.many, "to": named(area)["to"]}, *([link(event)] if event else [])],
        "colleges": [{"id": c.pk, "name": c.name, "city": c.city} for c in page],
        "joining": bool(event), "can_add_college": AREAS["colleges"].allows(request.user, "add"),
    })


@screen
@require_http_methods(["GET", "POST"])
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
            return pick_college(request, area, others, f"Add a college to {event}",
                                f"Which college is joining {event}?", event)
        guest = EventGuest(event=event, college=get_object_or_404(others, pk=college_id[:20]))
    form = GuestForm(request.POST or None, instance=guest)
    if request.method == "POST" and form.is_valid():
        before = score_of(guest.college_id)
        form.save()
        return go(event, note(f"{guest.college} {'saved' if pk else 'added'}"), score_change(before, guest.college_id))
    return form_screen(
        form, title=f"{guest.college} at {event}", crumbs=[{"text": area.many, "to": named(area)["to"]}, link(event)],
        button="Save", cancel=event.get_absolute_url(),
    )


@screen
@require_POST
def guest_remove(request, event_pk, pk):
    event = get_object_or_404(Event, pk=event_pk)
    require(AREAS[event.area], request.user, "change")
    guest = get_object_or_404(event.guests.select_related("college"), pk=pk)
    if event.engagements.filter(college=guest.college_id).exists():
        return problem(
            f"{guest.college} has a student programme that came from this, so it cannot be removed", event)
    before = score_of(guest.college_id)
    guest.delete()
    return go(event, note(f"{guest.college} removed from this {AREAS[event.area].one.lower()}"),
              score_change(before, guest.college_id))


@screen
@require_POST
def complete_followup(request, pk):
    require(AREAS["followups"], request.user, "change")
    followup = get_object_or_404(FollowUp.objects.select_for_update(), pk=pk)
    if followup.status != FollowUp.Status.OPEN:
        return problem("This follow-up is already finished", followup)
    before = score_of(followup.college_id)
    followup.status = FollowUp.Status.DONE
    followup.outcome = request.POST.get("outcome", "")
    try:
        followup.full_clean()
    except ValidationError as error:
        return problem(" ".join(error.messages), followup)
    followup.save()
    return go(followup, note("Follow-up marked done"), score_change(before, followup.college_id))


@screen
@require_safe
def report(request):
    require(AREAS["colleges"], request.user, "view")
    now = timezone.localdate()
    form = PeriodForm(request.GET if "start" in request.GET else {"start": now - timedelta(days=365), "end": now})
    period = (form.cleaned_data["start"], form.cleaned_data["end"]) if form.is_valid() else None
    return JsonResponse({
        "screen": "report", "title": "Reports", "start": str(form["start"].value() or ""),
        "end": str(form["end"].value() or ""), "download": reverse("report-download"),
        "errors": [] if period else list(form.non_field_errors()) or ["Choose two real dates."],
        "tables": [{"title": title, "note": text, "headings": headings, "rows": rows}
                   for title, text, headings, rows in (reports.summary(*period) if period else [])],
    }, status=200 if period else 422)


@screen
@require_safe
def activity(request):
    if not request.user.has_perm("crm.view_auditlog"):
        raise PermissionDenied
    text = request.GET.get("q", "").strip()
    rows = search(AuditLog.objects.select_related("actor"),
                  ("object_label", "actor__first_name", "actor__last_name", "actor__username"), text)
    page, pages = paged(request, rows)
    return JsonResponse({"screen": "activity", "title": "Activity log", "q": text, "entries": entries(page), "page": pages})


# Plain addresses: the app itself, files, and the health check


@login_not_required
@cache_control(no_cache=True)
@ensure_csrf_cookie
@require_safe
def app(request, **kwargs):
    """Every page is the same small document. React reads the address and asks for that screen."""
    if "slug" in kwargs:
        get_area(kwargs["slug"])  # an area that does not exist is a real 404
    return render(request, "app.html")


@require_safe
def record_download(request, slug):
    """The whole of the list on screen, with the same search and filters."""
    area = get_area(slug)
    require(area, request.user, "view")
    listing = narrow(area, request.GET)
    return reports.csv_response(slug, reports.list_rows(area, listing.rows, listing.college))


@require_safe
def report_download(request):
    require(AREAS["colleges"], request.user, "view")
    form = PeriodForm(request.GET)
    if not form.is_valid():
        raise Http404("No such period")
    return reports.csv_response("ccrm-report", reports.summary_rows(form.cleaned_data["start"], form.cleaned_data["end"]))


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


@login_not_required
def nothing(request, rest=""):
    return JsonResponse({"detail": "There is nothing at this address"}, status=404)


@login_not_required
@require_GET
def healthz(request):
    """For load balancers: answers only if the database does."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")
