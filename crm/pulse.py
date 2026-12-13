"""Relationship Pulse: a 0-100 score for each partner college that always says why.

Five factors add up to 100. Each one carries the reason for its points and, when points are
missing, the follow-up that would win them back. The result is stored on the college so lists
can sort by it. It is recalculated whenever a linked record changes, when a college page is
opened on a new day, and by `manage.py refresh_pulse` overnight.
"""
from datetime import timedelta

from django.db.models import Max, Sum
from django.utils import timezone

from .models import (
    EXPIRY_WARNING_DAYS, College, Enquiry, Event, FollowUp, MoU, StudentEngagement, takes_part,
)

STRONG, STEADY = 70, 45
SLOW_ENQUIRY_DAYS = 7


def band(score):
    if score is None:
        return "Not scored"
    return "Strong" if score >= STRONG else "Steady" if score >= STEADY else "At risk"


def factor(key, label, points, out_of, reason, action=None):
    return {"key": key, "label": label, "points": points, "max": out_of, "reason": reason, "action": action}


def plural(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def plan(subject, kind, **links):
    return {"subject": subject, "kind": kind, **links}


def recent_contact(college, today, open_followups):
    # The last time the two sides actually dealt with each other.
    last_followup = college.followups.filter(status=FollowUp.Status.DONE).aggregate(d=Max("completed_on"))["d"]
    last_event = Event.objects.filter(takes_part(college.pk), status=Event.Status.COMPLETED).aggregate(d=Max("starts_at"))["d"]
    dates = [d for d in (last_followup, last_event and timezone.localdate(last_event)) if d]
    action = None
    if not any(f.due_on >= today for f in open_followups):
        action = plan("Check in with the college", "call")
    if not dates:
        return factor("contact", "Recent contact", 0, 30, "No completed follow-up or event yet", action)
    days = max((today - max(dates)).days, 0)
    points = 30 if days <= 30 else 20 if days <= 60 else 10 if days <= 120 else 0
    reason = "In touch today" if days == 0 else f"Last in touch {plural(days, 'day')} ago"
    return factor("contact", "Recent contact", points, 30, reason, action if points < 30 else None)


def agreement(college, today, open_followups):
    signed = college.mous.filter(status=MoU.Status.SIGNED, starts_on__lte=today)
    current = signed.filter(expires_on__gte=today).order_by("-expires_on").first()
    if current and (current.expires_on - today).days > EXPIRY_WARNING_DAYS:
        return factor("agreement", "Agreement", 25, 25, f"{current.reference} runs to {current.expires_on:%-d %b %Y}")
    latest = current or signed.order_by("-expires_on").first()
    if any(f.mou_id and (latest is None or f.mou_id == latest.pk) for f in open_followups):
        action = None
    elif latest:
        action = plan(f"Renew {latest.reference}", "meeting", mou=latest.pk)
    else:
        action = plan("Agree a first MoU", "meeting")
    if current:
        days = (current.expires_on - today).days
        when = "today" if days == 0 else f"in {plural(days, 'day')}"
        return factor("agreement", "Agreement", 12, 25, f"{current.reference} expires {when}", action)
    reason = f"{latest.reference} expired on {latest.expires_on:%-d %b %Y}" if latest else "No signed MoU"
    return factor("agreement", "Agreement", 0, 25, reason, action)


def student_outcomes(college, today, open_followups):
    recent = college.engagements.filter(starts_on__range=(today - timedelta(days=365), today)).exclude(
        status=StudentEngagement.Status.CANCELLED
    )
    total = recent.aggregate(joined=Sum("participated"), hired=Sum("selected"))
    joined, hired = total["joined"] or 0, total["hired"] or 0
    if hired:
        return factor("students", "Student outcomes", 20, 20, f"{plural(hired, 'student')} hired or certified this year")
    action = plan("Plan a student programme", "meeting")
    if joined:
        reason = f"{plural(joined, 'student')} took part this year, none hired or certified yet"
        return factor("students", "Student outcomes", 10, 20, reason, action)
    return factor("students", "Student outcomes", 0, 20, "No students took part in the last 12 months", action)


def promises_kept(college, today, open_followups):
    late = sorted((f for f in open_followups if f.due_on < today), key=lambda f: f.due_on)
    if not late:
        return factor("promises", "Promises kept", 15, 15, "No overdue follow-ups")
    points = 7 if len(late) == 1 else 0
    action = {"open_followup": late[0].pk, "subject": f"Finish “{late[0].subject}”"}
    return factor("promises", "Promises kept", points, 15, f"{plural(len(late), 'follow-up')} overdue", action)


def responsiveness(college, today, open_followups):
    cutoff = today - timedelta(days=SLOW_ENQUIRY_DAYS)
    slow = list(
        college.enquiries.filter(received_on__lt=cutoff).exclude(status=Enquiry.Status.CLOSED).order_by("received_on")
    )
    if not slow:
        return factor("response", "Responsiveness", 10, 10, "No enquiry has waited over a week")
    waiting = [e for e in slow if not any(f.enquiry_id == e.pk for f in open_followups)]
    action = plan(f"Answer: {waiting[0].subject}"[:160], "email", enquiry=waiting[0].pk) if waiting else None
    reason = f"{len(slow)} {'enquiry has' if len(slow) == 1 else 'enquiries have'} waited over a week"
    return factor("response", "Responsiveness", 0, 10, reason, action)


FACTORS = (recent_contact, agreement, student_outcomes, promises_kept, responsiveness)


def assess(college, today=None):
    today = today or timezone.localdate()
    open_followups = list(college.followups.filter(status=FollowUp.Status.OPEN))
    factors = [rate(college, today, open_followups) for rate in FACTORS]
    # Do not suggest something that is already planned.
    planned = {f.subject for f in open_followups}
    for item in factors:
        if item["action"] and "open_followup" not in item["action"] and item["action"]["subject"] in planned:
            item["action"] = None
    return factors


def refresh(college):
    """Recalculate and store. Uses update() so that it neither touches updated_at nor logs an edit."""
    partner = college.stage == College.Stage.PARTNER
    college.pulse_factors = assess(college) if partner else []
    college.pulse = sum(f["points"] for f in college.pulse_factors) if partner else None
    college.pulse_on = timezone.localdate()
    College.objects.filter(pk=college.pk).update(
        pulse=college.pulse, pulse_factors=college.pulse_factors, pulse_on=college.pulse_on
    )


def next_step(college):
    """The suggested action worth the most points, or None."""
    open_gaps = [f for f in college.pulse_factors if f["action"] and f["points"] < f["max"]]
    return max(open_gaps, key=lambda f: f["max"] - f["points"], default=None)
