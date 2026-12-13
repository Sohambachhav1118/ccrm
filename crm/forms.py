from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from .models import Event, FollowUp


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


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
            elif isinstance(field, forms.DateField):
                field.widget = DateInput()
            elif isinstance(field, forms.ModelChoiceField):
                if field.queryset.model is get_user_model():
                    current = getattr(self.instance, f"{name}_id")
                    users = field.queryset.filter(is_active=True)
                    field.queryset = (users | field.queryset.filter(pk=current)).order_by("first_name", "username")
                    field.label_from_instance = lambda user: user.get_full_name() or user.username
                else:
                    field.queryset = field.queryset.filter(college_id=college_id)
        if isinstance(self.instance, Event) and "kind" in self.fields:
            # Workshops have their own area, so Events does not offer them.
            kind = self.fields["kind"]
            kind.choices = [choice for choice in kind.choices if choice[0] != Event.Kind.WORKSHOP]
        if self.instance.pk:
            self.fields["seen"].initial = self.instance.updated_at.isoformat()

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
