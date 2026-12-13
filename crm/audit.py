"""Audit trail and score refresh, hung on model signals so the app, the admin and scripts all get them.

Queryset.update() and bulk_create() skip signals. Only the demo loader and the score refresh use them.
"""
from contextvars import ContextVar

from django.contrib.auth.models import AbstractBaseUser
from django.db.models.signals import post_delete, post_save, pre_save

_request = ContextVar("request", default=None)

IGNORED = {"id", "document_name", "created_at", "updated_at", "pulse", "pulse_factors", "pulse_on"}


class ActorMiddleware:
    """Remembers the request, not the user: an API token is only checked later, inside the view."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _request.set(request)
        try:
            return self.get_response(request)
        finally:
            _request.reset(token)


def actor():
    user = getattr(_request.get(), "user", None)
    return user if user is not None and user.is_authenticated else None


def shown(obj, field):
    if field.name == "document":
        return obj.document_name
    if field.choices:
        return str(getattr(obj, f"get_{field.name}_display")())
    value = getattr(obj, field.name)
    if isinstance(value, AbstractBaseUser):
        return value.get_full_name() or value.username
    return "" if value is None else str(value)


def changes_between(before, after):
    changes = []
    for field in after._meta.concrete_fields:
        if field.name in IGNORED:
            continue
        if before is None:
            if getattr(after, field.attname) not in (None, ""):
                changes.append([str(field.verbose_name), "", shown(after, field)])
        elif getattr(before, field.attname) != getattr(after, field.attname):
            changes.append([str(field.verbose_name), shown(before, field), shown(after, field)])
    return changes


def write(action, obj, changes):
    from .models import AuditLog

    AuditLog.objects.create(
        actor=actor(),
        action=action,
        model=obj._meta.model_name,
        object_id=obj.pk,
        object_label=str(obj)[:200],
        changes=changes,
    )


def refresh_score(obj):
    from . import pulse
    from .models import College, Event

    college_ids = [obj.pk if isinstance(obj, College) else obj.college_id]
    if isinstance(obj, Event) and obj.pk:
        college_ids += obj.guests.values_list("college_id", flat=True)
    for college in College.objects.filter(pk__in=college_ids):
        pulse.refresh(college)


def remember(sender, instance, raw=False, **kwargs):
    instance._before = None
    if instance.pk and not raw:
        instance._before = sender._base_manager.filter(pk=instance.pk).first()


def saved(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changes = changes_between(None if created else instance._before, instance)
    if created or changes:
        write("created" if created else "changed", instance, changes)
        refresh_score(instance)


def deleted(sender, instance, **kwargs):
    write("deleted", instance, [])
    refresh_score(instance)


def connect():
    from .models import TRACKED

    for model in TRACKED:
        pre_save.connect(remember, sender=model, dispatch_uid=f"remember-{model.__name__}")
        post_save.connect(saved, sender=model, dispatch_uid=f"saved-{model.__name__}")
        post_delete.connect(deleted, sender=model, dispatch_uid=f"deleted-{model.__name__}")
