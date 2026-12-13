"""The reports page and the CSV downloads."""
import csv
import re
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Count, Q, Sum
from django.http import StreamingHttpResponse
from django.utils import timezone
from django.utils.text import capfirst

from .audit import shown
from .listing import as_seen_by
from .models import College, Enquiry, Event, EventGuest, FollowUp, MoU, StudentEngagement, expiring_mous

PHONE = re.compile(r"^\+[0-9][0-9 ()-]*$")


def safe(text):
    """A spreadsheet runs a cell that starts like a formula, and people type into these records."""
    text = str(text)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") and not PHONE.match(text) else text


class Echo:
    """A file that hands back what is written to it, so rows can be sent one at a time."""

    def write(self, value):
        return value


def csv_response(filename, rows):
    writer = csv.writer(Echo())

    def lines():
        yield "\ufeff"  # tells Excel the file is UTF-8
        for row in rows:
            yield writer.writerow([safe(cell) for cell in row])

    response = StreamingHttpResponse(lines(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}-{timezone.localdate():%Y-%m-%d}.csv"'
    return response


def cell(record, name):
    value = getattr(record, name)
    if isinstance(value, datetime):
        return f"{timezone.localtime(value):%Y-%m-%d %H:%M}"
    try:
        return shown(record, record._meta.get_field(name))
    except FieldDoesNotExist:  # a property such as "standing"
        return "" if value is None else value


def list_rows(area, rows, college=None):
    """Every field of every matching record, with the college first."""
    model = area.model._meta
    of_college = area.slug != "colleges"
    names = [*area.fields, *area.extra_details]
    if any(name == "standing" for _, name in area.columns):
        names.append("standing")
    if not of_college:
        names.append("pulse")
    links = {f.name for f in model.concrete_fields if f.is_relation and f.name in {*names, "college"}}
    labels = {f.name: capfirst(f.verbose_name) for f in model.concrete_fields}
    yield (["College code", "College"] if of_college else []) + [labels.get(n, n.capitalize()) for n in names]
    rows = rows.select_related(*links)
    # One college's list is short enough to hold, and shows its own numbers at events it joined.
    for record in as_seen_by(college, rows) if college else rows.iterator(chunk_size=500):
        first = [record.college.code, record.college.name] if of_college else []
        yield first + [cell(record, name) for name in names]


def summary(start, end):
    """The report's tables, as (title, note, headings, rows). The last row of a table may be a total."""
    today = timezone.localdate()
    from_, to = (timezone.make_aware(datetime.combine(d, time())) for d in (start, end + timedelta(days=1)))

    stages = dict(College.objects.order_by().values_list("stage").annotate(n=Count("pk")))
    stage_rows = [[label, stages.get(value, 0)] for value, label in College.Stage.choices]

    mous = MoU.objects.aggregate(
        active=Count("pk", Q(status="signed", starts_on__lte=today, expires_on__gte=today)),
        ending=Count("pk", expiring_mous(today)),
        expired=Count("pk", Q(status="signed", expires_on__lt=today)),
        unsigned=Count("pk", Q(status__in=["draft", "in_review"])),
    )

    kinds = dict(StudentEngagement.Kind.choices)
    programmes = [
        [kinds[kind], *(n or 0 for n in numbers)]
        for kind, *numbers in StudentEngagement.objects.filter(starts_on__range=(start, end))
        .exclude(status="cancelled").order_by("kind").values_list("kind")
        .annotate(Count("pk"), Sum("applied"), Sum("participated"), Sum("selected"))
    ]

    held = Event.objects.filter(status="completed", starts_at__gte=from_, starts_at__lt=to)
    guests = {
        kind: numbers for kind, *numbers in EventGuest.objects.filter(event__in=held).order_by()
        .values_list("event__kind").annotate(Count("pk"), Sum("registered"), Sum("attended"))
    }
    kinds = dict(Event.Kind.choices)
    events = []
    for kind, count, registered, attended in (
        held.order_by("kind").values_list("kind").annotate(Count("pk"), Sum("registered"), Sum("attended"))
    ):
        joined, more_registered, more_attended = guests.get(kind, (0, 0, 0))
        events.append([kinds[kind], count, count + joined, registered + more_registered, attended + more_attended])

    # Counted one table at a time: joining them would multiply the rows.
    def per_person(rows, field):
        return dict(rows.order_by().values_list(field).annotate(n=Count("pk")))

    open_followups = FollowUp.objects.filter(status="open")
    work = [
        per_person(College.objects.all(), "owner"),
        per_person(FollowUp.objects.filter(status="done", completed_on__range=(start, end)), "assigned_to"),
        per_person(open_followups, "assigned_to"),
        per_person(open_followups.filter(due_on__lt=today), "assigned_to"),
        per_person(Enquiry.objects.exclude(status="closed"), "assigned_to"),
    ]
    people = get_user_model().objects.filter(pk__in={pk for counts in work for pk in counts if pk})
    staff = [
        [person.get_full_name() or person.username, *(counts.get(person.pk, 0) for counts in work)]
        for person in people.order_by("first_name", "username")
    ]
    return [
        ("Partnerships", "Today", ["Stage", "Colleges"], stage_rows),
        ("MoUs", "Today", ["Standing", "MoUs"], [
            ["In force", mous["active"]], ["Of those, ending within 90 days", mous["ending"]],
            ["Expired", mous["expired"]], ["Not yet signed", mous["unsigned"]]]),
        ("Student programmes", "Started in this period",
         ["Type", "Programmes", "Applied", "Took part", "Hired or certified"], with_total(programmes)),
        ("Events and workshops", "Completed in this period",
         ["Type", "Held", "College visits", "Registered", "Attended"], with_total(events)),
        ("Team", "Work in hand today, and follow-ups finished in this period",
         ["Person", "Colleges looked after", "Follow-ups finished", "Follow-ups open", "Overdue", "Open enquiries"], staff),
    ]


def with_total(rows):
    return [*rows, ["Total", *(sum(column) for column in list(zip(*rows))[1:])]] if rows else rows


def summary_rows(start, end):
    yield ["Report period", start, end]
    for title, note, headings, rows in summary(start, end):
        yield []
        yield [title, note]
        yield headings
        yield from rows
