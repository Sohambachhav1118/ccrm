"""The three staff roles. An administrator is a Django superuser and needs no group."""

EVERYTHING = ("college", "contact", "mou", "event", "studentengagement", "enquiry", "followup")
DAY_TO_DAY = ("contact", "event", "studentengagement", "enquiry", "followup")


def codenames(writable):
    return {f"view_{m}" for m in EVERYTHING} | {f"{verb}_{m}" for verb in ("add", "change") for m in writable}


ROLES = {
    "Manager": codenames(EVERYTHING) | {"view_auditlog"},
    "Coordinator": codenames(DAY_TO_DAY),
    "Viewer": codenames(()),
}


def create_roles(using="default", **kwargs):
    """Runs after every migrate. An existing group is left alone so local changes to it survive."""
    from django.contrib.auth.models import Group, Permission

    for name, wanted in ROLES.items():
        group, created = Group.objects.using(using).get_or_create(name=name)
        if created:
            group.permissions.set(
                Permission.objects.using(using).filter(content_type__app_label="crm", codename__in=wanted)
            )


def drop_token(instance, **kwargs):
    """A new password ends API access gained with the old one."""
    from rest_framework.authtoken.models import Token

    if instance._password is not None:  # set only while a new password is being saved
        Token.objects.filter(user=instance).delete()
