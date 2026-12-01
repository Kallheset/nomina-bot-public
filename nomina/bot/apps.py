from django.apps import AppConfig


class BotConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "nomina.bot"

    def ready(self):
        from nomina.bot import services  # noqa: F401
