from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.AutoField"
    name = "nomina.core"
    label = "core"

    def ready(self):
        from nomina.core import audit  # noqa: F401
        from nomina.core import signals  # noqa: F401
