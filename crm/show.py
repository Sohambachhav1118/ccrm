"""Turns records into what a screen shows. React draws these; it never decides how a date or a status reads."""
from datetime import date, datetime

from django import forms
from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Model
from django.urls import reverse
from django.utils import formats, timezone
from django.utils.text import capfirst

from . import pulse

TONES = {
    "bad": {"Overdue", "Expired", "Terminated", "At risk", "High"},
    "warn": {"Expiring", "Due today", "Steady", "In review", "New"},
    "good": {"Active", "Signed", "Partner", "Strong", "Completed", "Done", "Confirmed", "Running"},
}
BADGES = {"status", "standing", "stage", "priority"}
FIGURES = {"registered", "participated", "selected"}


def midsentence(name):
    """An area name inside a sentence: "Add contact", but "Add MoU"."""
    return name if name.startswith("MoU") else name.lower()


def person(user):
    return user.get_full_name() or user.username


def day(value):
    """Joined with no-break spaces, so a date never splits across two lines of a table."""
    if isinstance(value, datetime):
        text = formats.date_format(timezone.localtime(value), "j M Y, g:i a")
    else:
        text = formats.date_format(value, "j M Y")
    return text.replace(" ", " ")


def due(value):
    """A due date, said the way you would say it."""
    days = (value - timezone.localdate()).days
    if days == 0:
        return "Today"
    if days < 0:
        return f"{-days} day{'' if days == -1 else 's'} late"
    return "Tomorrow" if days == 1 else f"In {days} days"


def badge(text):
    return {"text": text, "tone": next((tone for tone, words in TONES.items() if text in words), "plain")}


def link(record):
    return {"text": str(record), "to": record.get_absolute_url()}


def cell(record, name):
    """One field, as {text} with a "to" inside the app, an "href" outside it, a "tone", or "empty"."""
    if name == "pulse":
        return {"pulse": strip(record)}
    if name == "document":
        return {"text": record.document_name, "href": reverse("document", args=[record.pk])} if record.document else {
            "text": "Not uploaded", "empty": True}
    display = getattr(record, f"get_{name}_display", None)
    found = display() if display else getattr(record, name)
    if name in BADGES:
        return badge(found)
    if isinstance(found, bool):
        return {"text": "Yes" if found else "No"}
    if found in (None, ""):
        return {"text": "Not set", "empty": True}
    if isinstance(found, date):
        return {"text": day(found)}
    if isinstance(found, AbstractBaseUser):
        return {"text": person(found)}
    if isinstance(found, Model):
        return link(found)
    if isinstance(found, int):
        return {"text": formats.number_format(found, force_grouping=True)}
    if name in {"website", "document_url"}:
        return {"text": found, "href": found, "outside": True}
    if name == "email":
        return {"text": found, "href": f"mailto:{found}"}
    return {"text": found}


def strip(college):
    if college.pulse is None:
        return None
    return {
        "score": college.pulse, "band": pulse.band(college.pulse),
        "factors": [{"max": f["max"], "fill": round(100 * f["points"] / f["max"]),
                     "title": f"{f['label']}: {f['points']} of {f['max']}. {f['reason']}"} for f in college.pulse_factors],
    }


def table(columns, rows, for_college=None):
    """Rows for the shared table. An event someone else hosts says so."""
    shown = []
    for row in rows:
        cells = [cell(row, name) for _, name in columns]
        if host := getattr(row, "host", None):
            if for_college:
                cells[[name for _, name in columns].index("college")]["note"] = "Host"
            else:
                cells[0]["under"] = f"Hosted by {host}"
        shown.append({"id": row.pk, "to": row.get_absolute_url(), "cells": cells})
    return {"columns": [{"text": heading, "figure": name in FIGURES} for heading, name in columns], "rows": shown}


INPUTS = {
    forms.Textarea: "textarea", forms.CheckboxInput: "checkbox", forms.ClearableFileInput: "file", forms.Select: "select",
}

# Limits the browser can hold people to while they type, by Django's name and React's.
LIMITS = {"maxlength": "maxLength", "min": "min", "max": "max"}


def form_fields(form):
    """What React needs to draw a form, with the errors if it was sent back."""
    fields = []
    for bound in form.visible_fields():
        widget = bound.field.widget
        kind = next((kind for cls, kind in INPUTS.items() if isinstance(widget, cls)), widget.input_type
                    if hasattr(widget, "input_type") else "text")
        value = bound.value()
        field = {
            "name": bound.html_name, "label": capfirst(bound.label), "type": kind, "required": bound.field.required,
            "help": str(bound.field.help_text), "errors": list(bound.errors),
            "limits": {to: widget.attrs[attr] for attr, to in LIMITS.items() if attr in widget.attrs},
        }
        if kind == "select":
            field["choices"] = [[str(v), str(label)] for v, label in bound.field.choices]
            field["value"] = "" if value is None else str(value)
        elif kind == "checkbox":
            field["value"] = bool(value)
        elif kind == "file":
            field["accept"] = widget.attrs.get("accept", "")
            # What is really kept. A save that failed leaves the new name on the record in memory.
            field["kept"] = type(form.instance).objects.filter(pk=form.instance.pk).values_list(
                "document_name", flat=True).first() or ""
        else:
            field["value"] = widget.format_value(value) or ""
        fields.append(field)
    return fields
