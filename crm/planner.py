"""The year planner: what happened with a college, placed on twelve months around today.

A relationship that has gone quiet is hard to see in a list and obvious on a planner, because
nothing is drawn there. Lanes only place records that already exist; they never score anything.
"""
from collections import defaultdict
from datetime import date, datetime, time

from django.utils import timezone

from .models import Event, EventGuest, FollowUp, MoU, StudentEngagement, takes_part

MONTHS_BACK, MONTHS_AHEAD = 8, 3
QUIET_DAYS = 90


def day(value):
    return f"{value:%-d %b %Y}"


def month_start(today, offset):
    month = today.year * 12 + today.month - 1 + offset
    return date(month // 12, month % 12 + 1, 1)


class Planner:
    def __init__(self, today):
        self.today = today
        starts = [month_start(today, n) for n in range(-MONTHS_BACK, MONTHS_AHEAD + 2)]
        self.start, self.end = starts[0], starts[-1]
        self.last = starts[-2]
        self.months = [{"first": first, "left": self.place(first), "now": first == starts[MONTHS_BACK]} for first in starts[:-1]]
        self.today_left = self.place(today)

    def place(self, on):
        """Distance from the left edge, in percent, kept inside the planner."""
        share = (on - self.start).days / (self.end - self.start).days
        return f"{100 * min(max(share, 0), 1):.2f}"

    def holds(self, on):
        return self.start <= on < self.end

    def lane(self, marks=(), spans=(), show_quiet=False):
        """Marks are (date, kind, text). Spans are (start, end, text)."""
        marks = sorted((m for m in marks if self.holds(m[0])), key=lambda m: m[0])
        spans = [s for s in spans if s[0] < self.end and s[1] >= self.start]
        drawn = [
            {"left": self.place(start), "width": f"{float(self.place(end)) - float(self.place(start)):.2f}",
             "over": end < self.today, "ends": self.holds(end), "text": text}
            for start, end, text in spans
        ]
        quiet = self.quiet([on for on, kind, _ in marks if kind in {"contact", "event"}]) if show_quiet else None
        said = [quiet["text"]] if quiet else []
        return {
            "marks": [{"left": self.place(on), "kind": kind, "text": text} for on, kind, text in marks],
            "spans": drawn,
            "quiet": quiet,
            "summary": ". ".join(said + [text for *_, text in spans] + [text for *_, text in marks]) or "Nothing here",
        }

    def quiet(self, touched):
        """The stretch since anyone was last in touch, once it is long enough to matter."""
        since = max(touched, default=None)
        if since and (self.today - since).days < QUIET_DAYS:
            return None
        left = self.place(since or self.start)
        text = f"{(self.today - since).days} days quiet" if since else f"Quiet for over {MONTHS_BACK} months"
        return {"left": left, "width": f"{float(self.today_left) - float(left):.2f}", "text": text}


def records(planner, colleges):
    """Everything the planner can draw for these colleges, in five queries however many there are."""
    found = defaultdict(lambda: {"contact": [], "event": [], "student": [], "mou": []})
    first, last = (timezone.make_aware(datetime.combine(d, time())) for d in (planner.start, planner.end))

    done = FollowUp.objects.filter(
        college__in=colleges, status="done", completed_on__range=(planner.start, planner.today))
    still_open = FollowUp.objects.filter(
        college__in=colleges, status="open", due_on__gte=planner.start, due_on__lt=planner.end)
    for followup in done | still_open:
        if followup.status == FollowUp.Status.DONE:
            mark = (followup.completed_on, "contact", f"{followup.subject}, done {day(followup.completed_on)}")
        else:
            late = followup.is_overdue
            mark = (followup.due_on, "late" if late else "planned",
                    f"{followup.subject}, {'was due' if late else 'due'} {day(followup.due_on)}")
        found[followup.college_id]["contact"].append(mark)

    guests = defaultdict(list)
    for event_id, college_id in EventGuest.objects.filter(
        college__in=colleges, event__starts_at__gte=first, event__starts_at__lt=last
    ).values_list("event_id", "college_id"):
        guests[event_id].append(college_id)
    events = Event.objects.filter(takes_part(*colleges), starts_at__gte=first, starts_at__lt=last)
    for event in events.exclude(status="cancelled").select_related("college"):
        on = timezone.localdate(event.starts_at)
        kind = "event" if event.status == Event.Status.COMPLETED else "event-planned"
        # When only a guest was asked for, the host's entry is made but never read.
        for college_id in (event.college_id, *guests[event.pk]):
            host = "" if college_id == event.college_id else f", hosted by {event.college}"
            found[college_id]["event"].append((on, kind, f"{event.title}, {day(on)}{host}"))

    programmes = StudentEngagement.objects.filter(college__in=colleges, starts_on__lt=planner.end)
    for item in programmes.exclude(status="cancelled").exclude(ends_on__lt=planner.start):
        ends = item.ends_on or max(item.starts_on, planner.today)
        found[item.college_id]["student"].append((item.starts_on, ends, f"{item.title}, {item.participated} students"))

    for mou in MoU.objects.filter(
        college__in=colleges, status="signed", starts_on__lt=planner.end, expires_on__gte=planner.start
    ):
        verb = "ended" if mou.expires_on < planner.today else "ends"
        found[mou.college_id]["mou"].append((mou.starts_on, mou.expires_on, f"{mou.reference} {verb} {day(mou.expires_on)}"))
    return found


def overview(planner, colleges):
    """One combined lane per college, keyed by college id."""
    found = records(planner, colleges)
    return {
        c.pk: planner.lane(found[c.pk]["contact"] + found[c.pk]["event"], found[c.pk]["mou"], show_quiet=True)
        for c in colleges
    }


def tracks(planner, college):
    """One college, with a lane for each kind of record."""
    found = records(planner, [college])[college.pk]
    # Quiet counts events as contact too, so it is worked out on both and drawn on the contact lane.
    contact = planner.lane(found["contact"])
    contact["quiet"] = planner.lane(found["contact"] + found["event"], show_quiet=True)["quiet"]
    return [
        ("Contact", contact),
        ("On campus", planner.lane(found["event"])),
        ("Students", planner.lane(spans=found["student"])),
        ("MoUs", planner.lane(spans=found["mou"])),
    ]
