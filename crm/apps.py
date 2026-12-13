from django.apps import AppConfig
from django.db.models.signals import post_migrate, post_save


class CrmConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "crm"
    verbose_name = "College relationships"

    def ready(self):
        from . import audit, roles

        audit.connect()
        post_migrate.connect(roles.create_roles, sender=self)
        post_save.connect(roles.drop_token, sender="auth.User")
