from datetime import UTC, date, datetime
from pathlib import PurePath

from django import forms
from django.contrib.auth import get_user_model
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils import timezone

from .models import Event, EventGuest, FollowUp, takes_part

MAX_UPLOAD_MB = 10
# Years outside this range cannot be moved between time zones.
SENSIBLE_TIMES = (
    MinValueValidator(datetime(1900, 1, 1, tzinfo=UTC), "Enter a date after 1900."),
    MaxValueValidator(datetime(2200, 1, 1, tzinfo=UTC), "Enter a date before 2200."),
)
# What a file of each kind starts with. The name alone proves nothing.
SIGNATURES = {
    ".pdf": b"%PDF-", ".docx": b"PK\x03\x04", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff",
}


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class FileInput(forms.ClearableFileInput):
    template_name = "crm/_file.html"


class RecordForm(forms.ModelForm):
    """Base for every area. The college is set by the view, never by the form."""

    # The version of the record this form was opened on.
    seen = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        college_id = getattr(self.instance, "college_id", None)
        for name, field in self.fields.items():
            if isinstance(field, forms.DateTimeField):
                field.widget = DateTimeInput()
                field.validators = [*field.validators, *SENSIBLE_TIMES]
            elif isinstance(field, forms.DateField):
                field.widget = DateInput()
            elif isinstance(field, forms.FileField):
                field.widget = FileInput(attrs={"accept": ",".join(SIGNATURES)})
                field.error_messages["contradiction"] = "Choose a new file or tick Remove, not both."
            elif isinstance(field, forms.ModelChoiceField):
                if field.queryset.model is get_user_model():
                    current = getattr(self.instance, f"{name}_id")
                    users = field.queryset.filter(is_active=True)
                    field.queryset = (users | field.queryset.filter(pk=current)).order_by("first_name", "username")
                    field.label_from_instance = lambda user: user.get_full_name() or user.username
                elif field.queryset.model is Event:
                    field.queryset = field.queryset.filter(takes_part(college_id))
                else:
                    field.queryset = field.queryset.filter(college_id=college_id)
        if isinstance(self.instance, Event) and "kind" in self.fields:
            # Workshops have their own area, so Events does not offer them.
            kind = self.fields["kind"]
            kind.choices = [choice for choice in kind.choices if choice[0] != Event.Kind.WORKSHOP]
        if self.instance.pk:
            self.fields["seen"].initial = self.instance.updated_at.isoformat()

    def clean_document(self):
        upload = self.cleaned_data["document"]
        if upload is False:  # the "remove" box was ticked
            self.instance.document_name = ""
        elif "document" in self.files:
            signature = SIGNATURES.get(PurePath(upload.name).suffix.lower())
            if signature is None:
                raise forms.ValidationError("Choose a PDF, Word (.docx), PNG or JPEG file.")
            if upload.size > MAX_UPLOAD_MB * 1024 * 1024:
                raise forms.ValidationError(f"This file is larger than {MAX_UPLOAD_MB} MB.")
            start = upload.read(len(signature))
            upload.seek(0)
            if start != signature:
                raise forms.ValidationError("The contents of this file do not match its name.")
            self.instance.document_name = upload.name[-200:]
        return upload

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and cleaned.get("seen") != self.instance.updated_at.isoformat():
            raise forms.ValidationError(
                "Someone else saved this record while you were editing. Nothing of yours has been saved. "
                "Open the record again to see their version, then make your change.",
                code="conflict",
            )
        if isinstance(self.instance, FollowUp) and not self.instance.pk:
            due = cleaned.get("due_on")
            if due and due < timezone.localdate() and cleaned.get("status") == FollowUp.Status.OPEN:
                self.add_error("due_on", "Choose today or a later date.")
        return cleaned


def form_for(area):
    return forms.modelform_factory(area.model, form=RecordForm, fields=area.fields)


class GuestForm(RecordForm):
    class Meta:
        model = EventGuest
        fields = ("registered", "attended")


class PeriodForm(forms.Form):
    start = forms.DateField(label="From", widget=DateInput(), validators=[MinValueValidator(date(1900, 1, 1))])
    end = forms.DateField(label="To", widget=DateInput(), validators=[MaxValueValidator(date(2200, 1, 1))])

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("start") and cleaned.get("end") and cleaned["start"] > cleaned["end"]:
            raise forms.ValidationError("The first date must come before the last.")
        return cleaned
