"""Search, filters and saved views. The list screens, the CSV downloads and the API all come through here."""
from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone

from .forms import form_for
from .models import College, Event


@dataclass
class Listing:
    rows: object
    view: str
    filters: list
    text: str
    college: College | None

    @property
    def filtering(self):
        return bool(self.text or any(f["chosen"] for f in self.filters))


def search(rows, fields, text):
    """Every word must appear somewhere, so "kaveri principal" finds the principal at Kaveri."""
    for word in text.replace("\x00", "").split()[:6]:  # Postgres rejects NUL bytes
        match = Q()
        for field in fields:
            match |= Q(**{f"{field}__icontains": word})
        rows = rows.filter(match)
    return rows


def filter_choices(area):
    """What each filter offers, as (name, label, [(value, label)])."""
    form = form_for(area)()
    for name in area.filters:
        field = form.fields[name]
        choices = [("True", "Yes"), ("False", "No")] if name.startswith("is_") else [
            (str(value), label) for value, label in field.choices if str(value)
        ]
        yield name, area.model._meta.get_field(name).verbose_name, choices


def narrow(area, params, default_view=None):
    """Apply the query string to an area's rows. Anything not on offer is ignored, never passed on."""
    rows = area.rows()
    college = None
    if area.slug != "colleges" and params.get("college", "").isdecimal():
        college = College.objects.filter(pk=params["college"][:20]).first()
        rows = area.rows_for(college) if college else rows.none()

    view = params.get("view", default_view or area.default_view)
    if view in area.views:
        rows = rows.filter(area.views[view][1](timezone.localdate()))
    else:
        view = "all"
    if area.slug == "colleges" and view == "at_risk":
        rows = rows.order_by("pulse", "pk")

    filters = []
    for name, label, choices in filter_choices(area):
        chosen = params.get(name, "")
        if chosen in dict(choices):
            rows = rows.filter(**{name: chosen})
        else:
            chosen = ""
        filters.append({"name": name, "label": label, "choices": choices, "chosen": chosen})

    text = params.get("q", "").strip()
    return Listing(search(rows, area.search, text), view, filters, text, college)


def as_seen_by(college, rows):
    """One college's events: the ones it only joins name their host and show its own numbers, not the host's."""
    rows = list(rows)
    if rows and isinstance(rows[0], Event):
        joined = {g.event_id: g for g in college.guest_events.filter(event__in=rows)}
        for event in rows:
            if guest := joined.get(event.pk):
                event.host = event.college
                event.registered, event.attended = guest.registered, guest.attended
    return rows
