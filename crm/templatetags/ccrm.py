from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from django import template
from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Model
from django.templatetags.static import static
from django.urls import reverse
from django.utils import formats, timezone
from django.utils.html import format_html, linebreaks

from crm import pulse

register = template.Library()

TONES = {
    "bad": {"Overdue", "Expired", "Terminated", "At risk", "High"},
    "warn": {"Expiring", "Due today", "Steady", "In review", "New"},
    "good": {"Active", "Signed", "Partner", "Strong", "Completed", "Done", "Confirmed", "Running"},
}
BADGES = {"status", "standing", "stage", "priority"}
FIGURES = {"registered", "participated", "selected"}


@register.simple_tag
def icon(name):
    return format_html('<svg class="icon" aria-hidden="true"><use href="{}#{}"></use></svg>', static("crm/icons.svg"), name)


@register.filter
def is_figure(name):
    """Columns of numbers line up on the right."""
    return name in FIGURES


@register.filter
def due(value):
    """A due date, said the way you would say it."""
    days = (value - timezone.localdate()).days
    if days == 0:
        return "Today"
    if days < 0:
        return f"{-days} day{'' if days == -1 else 's'} late"
    return "Tomorrow" if days == 1 else f"In {days} days"


@register.filter
def badge(text):
    tone = next((name for name, words in TONES.items() if text in words), "plain")
    return format_html('<span class="badge {}">{}</span>', tone, text)


@register.filter
def person(user):
    return (user.get_full_name() or user.username) if user else "Nobody"


@register.filter
def day(value):
    """Joined with no-break spaces, so a date never splits across two lines of a table."""
    if isinstance(value, datetime):
        text = formats.date_format(timezone.localtime(value), "j M Y, g:i a")
    else:
        text = formats.date_format(value, "j M Y")
    return text.replace(" ", "\u00a0")


@register.filter
def midsentence(name):
    """An area name inside a sentence: "Add contact", but "Add MoU"."""
    return name if name.startswith("MoU") else name.lower()


@register.filter
def band(score):
    return pulse.band(score)


@register.filter
def stored_name(record):
    """The name of the file that is really kept: a save that failed leaves the new name on the record."""
    return type(record).objects.values_list("document_name", flat=True).get(pk=record.pk)


@register.simple_tag
def value(record, name):
    """One field of a record, written the way a person would."""
    display = getattr(record, f"get_{name}_display", None)
    found = display() if display else getattr(record, name)
    if name in BADGES:
        return badge(found)
    if name == "document":
        return format_html(
            '<a href="{}">{}</a>', reverse("document", args=[record.pk]), record.document_name
        ) if found else format_html('<span class="none">{}</span>', "Not uploaded")
    if isinstance(found, bool):
        return "Yes" if found else "No"
    if found in (None, ""):
        return format_html('<span class="none">{}</span>', "Not set")
    if isinstance(found, date):
        return day(found)
    if isinstance(found, AbstractBaseUser):
        return person(found)
    if isinstance(found, Model):
        return format_html('<a href="{}">{}</a>', found.get_absolute_url(), found)
    if isinstance(found, int):
        return formats.number_format(found, force_grouping=True)
    if name in {"website", "document_url"}:
        return format_html('<a href="{}" rel="noopener noreferrer" target="_blank">{}</a>', found, found)
    if name == "email":
        return format_html('<a href="mailto:{}">{}</a>', found, found)
    if "\n" in found:
        return linebreaks(found, autoescape=True)
    return found


@register.inclusion_tag("crm/_strip.html")
def strip(college):
    """The five-part pulse bar. Each part is as wide as the points it can earn."""
    return {
        "score": college.pulse,
        "band": pulse.band(college.pulse),
        "factors": [{**f, "fill": round(100 * f["points"] / f["max"])} for f in college.pulse_factors],
    }


@register.simple_tag
def step_url(college, factor):
    """Where a suggested next step leads: the late follow-up itself, or a pre-filled new one."""
    action = factor["action"]
    if "open_followup" in action:
        return reverse("detail", args=["followups", action["open_followup"]])
    due = timezone.localdate() + timedelta(days=3)
    return f"{reverse('create', args=['followups'])}?{urlencode({'college': college.pk, 'due_on': due, **action})}"
