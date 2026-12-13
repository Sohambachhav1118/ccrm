"""One description per area of the product. The shared list, detail and form screens read these."""
from dataclasses import dataclass, field
from datetime import timedelta

from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from .models import (
    College, Contact, Enquiry, Event, FollowUp, MoU, StudentEngagement, expiring_mous, takes_part,
)


@dataclass(frozen=True)
class Area:
    slug: str
    model: type
    one: str
    many: str
    intro: str
    icon: str
    group: str  # heading in the sidebar
    columns: tuple  # (heading, attribute)
    search: tuple
    filters: tuple
    fields: tuple
    views: dict = field(default_factory=dict)  # key -> (label, function of today returning Q)
    default_view: str = "all"
    scope: Q = Q()  # which rows of the table belong to this area
    fixed: dict = field(default_factory=dict)  # values set on every new record
    extra_details: tuple = ()
    related: tuple = ("college",)

    @property
    def model_name(self):
        return self.model._meta.model_name

    def rows(self):
        return self.model.objects.filter(self.scope)

    def rows_for(self, college):
        """This area's rows for one college, counting events it joined as a guest."""
        return self.rows().filter(takes_part(college.pk) if self.model is Event else Q(college=college))

    def allows(self, user, action):
        return user.has_perm(f"crm.{action}_{self.model_name}")


COLLEGE_SEARCH = ("college__name", "college__code")
WORKSHOP = Q(kind=Event.Kind.WORKSHOP)
EVENT_VIEWS = {
    "upcoming": ("Upcoming", lambda today: Q(status__in=["planned", "confirmed"], starts_at__gte=timezone.now())),
    "to_close": ("Needs closing off", lambda today: Q(status__in=["planned", "confirmed"], ends_at__lt=timezone.now())),
}
EVENT_FIELDS = ("title", "status", "starts_at", "ends_at", "mode", "venue", "speaker", "registered", "attended", "notes")

AREAS = {
    area.slug: area
    for area in (
        Area(
            slug="colleges", model=College, one="College", many="Colleges",
            intro="Partners, and the ones you are talking to", icon="school", group="Partnerships",
            columns=(("Name", "name"), ("City", "city"), ("Type", "kind"), ("Stage", "stage"),
                     ("Owner", "owner"), ("Pulse", "pulse")),
            search=("name", "code", "city", "state"),
            filters=("stage", "kind", "owner"),
            fields=("name", "code", "kind", "stage", "city", "state", "website", "student_strength", "owner", "notes"),
            views={
                "at_risk": ("Partners at risk", lambda today: Q(stage="partner", pulse__lt=45)),
                "partners": ("Partners", lambda today: Q(stage="partner")),
                "pipeline": ("Not yet partners", lambda today: Q(stage__in=["prospect", "in_discussion"])),
            },
            related=("owner",),
        ),
        Area(
            slug="contacts", model=Contact, one="Contact", many="Contacts",
            intro="Who to ask for at each college", icon="users", group="Partnerships",
            columns=(("Name", "name"), ("Designation", "designation"), ("College", "college"), ("Email", "email"),
                     ("Phone", "phone"), ("Primary", "is_primary")),
            search=("name", "designation", "department", "email", "phone", *COLLEGE_SEARCH),
            filters=("is_primary", "is_active"),
            fields=("name", "designation", "department", "email", "phone", "is_primary", "is_active", "notes"),
        ),
        Area(
            slug="mous", model=MoU, one="MoU", many="MoUs",
            intro="Agreements from first draft to renewal", icon="file-signature", group="Partnerships",
            columns=(("Reference", "reference"), ("Title", "title"), ("College", "college"),
                     ("Expires", "expires_on"), ("Standing", "standing")),
            search=("reference", "title", *COLLEGE_SEARCH),
            filters=("status",),
            fields=("reference", "title", "status", "signed_on", "starts_on", "expires_on", "document",
                    "document_url", "scope"),
            views={
                "expiring": ("Expiring in 90 days", expiring_mous),
                "active": ("In force", lambda today: Q(status="signed", starts_on__lte=today, expires_on__gte=today)),
                "expired": ("Expired", lambda today: Q(status="signed", expires_on__lt=today)),
                "unsigned": ("Not yet signed", lambda today: Q(status__in=["draft", "in_review"])),
            },
        ),
        Area(
            slug="engagements", model=StudentEngagement, one="Student engagement", many="Student engagements",
            intro="Internships, placements, projects and training", icon="graduation-cap", group="On campus",
            columns=(("Title", "title"), ("College", "college"), ("Type", "kind"), ("Starts", "starts_on"),
                     ("Taking part", "participated"), ("Hired or certified", "selected"), ("Status", "status")),
            search=("title", *COLLEGE_SEARCH),
            filters=("kind", "status"),
            fields=("title", "kind", "status", "starts_on", "ends_on", "applied", "participated", "selected",
                    "event", "notes"),
            views={"running": ("Running", lambda today: Q(status="running"))},
        ),
        Area(
            slug="events", model=Event, one="Event", many="Events",
            intro="Campus drives, guest lectures, hackathons, seminars and visits", icon="presentation", group="On campus",
            columns=(("Title", "title"), ("College", "college"), ("Type", "kind"), ("Starts", "starts_at"),
                     ("Registered", "registered"), ("Status", "status")),
            search=("title", "venue", "speaker", *COLLEGE_SEARCH),
            filters=("kind", "status", "mode"),
            fields=("title", "kind", *EVENT_FIELDS[1:]),
            views=EVENT_VIEWS, scope=~WORKSHOP,
        ),
        Area(
            slug="workshops", model=Event, one="Workshop", many="Workshops",
            intro="Hands-on sessions and what they teach", icon="wrench", group="On campus",
            columns=(("Title", "title"), ("College", "college"), ("Trainer", "speaker"), ("Skills", "skills"),
                     ("Starts", "starts_at"), ("Registered", "registered"), ("Status", "status")),
            search=("title", "skills", "speaker", *COLLEGE_SEARCH),
            filters=("status", "mode"),
            fields=("title", "skills", *EVENT_FIELDS[1:]),
            views=EVENT_VIEWS, scope=WORKSHOP, fixed={"kind": Event.Kind.WORKSHOP},
        ),
        Area(
            slug="enquiries", model=Enquiry, one="Enquiry", many="Enquiries",
            intro="What colleges have asked, and who is answering", icon="message-circle-question-mark", group="Promises",
            columns=(("Subject", "subject"), ("College", "college"), ("Priority", "priority"),
                     ("Received", "received_on"), ("Assigned to", "assigned_to"), ("Status", "status")),
            search=("subject", "details", *COLLEGE_SEARCH),
            filters=("status", "priority", "assigned_to"),
            fields=("subject", "details", "contact", "channel", "priority", "received_on", "assigned_to", "status",
                    "resolution"),
            views={
                "open": ("Open", lambda today: ~Q(status="closed")),
                "slow": ("Waiting over a week", lambda today: ~Q(status="closed") & Q(
                    received_on__lt=today - timedelta(days=7))),
            },
            default_view="open", extra_details=("closed_on",), related=("college", "contact", "assigned_to"),
        ),
        Area(
            slug="followups", model=FollowUp, one="Follow-up", many="Follow-ups",
            intro="What was promised, to whom and by when", icon="list-checks", group="Promises",
            columns=(("Subject", "subject"), ("College", "college"), ("Type", "kind"), ("Due", "due_on"),
                     ("Assigned to", "assigned_to"), ("Status", "standing")),
            search=("subject", "outcome", *COLLEGE_SEARCH),
            filters=("kind", "assigned_to"),
            fields=("subject", "kind", "due_on", "assigned_to", "contact", "enquiry", "mou", "status", "outcome"),
            views={
                "open": ("Open", lambda today: Q(status="open")),
                "overdue": ("Overdue", lambda today: Q(status="open", due_on__lt=today)),
                "week": ("Due in 7 days", lambda today: Q(
                    status="open", due_on__range=(today, today + timedelta(days=7)))),
                "done": ("Done", lambda today: Q(status="done")),
            },
            default_view="open", extra_details=("completed_on",),
            related=("college", "contact", "enquiry", "mou", "assigned_to"),
        ),
    )
}


def get_area(slug):
    try:
        return AREAS[slug]
    except KeyError:
        raise Http404("No such area") from None


def navigation(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    groups = {}
    for area in AREAS.values():
        if area.allows(user, "view"):
            groups.setdefault(area.group, []).append(area)
    return {"nav_groups": groups}
