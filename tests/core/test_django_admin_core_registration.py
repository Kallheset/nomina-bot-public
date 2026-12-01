import os

import django
from django.contrib import admin


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()


def test_core_models_are_registered_in_django_admin():
    from nomina.core.models import (
        Anticipo,
        DailyRecord,
        MonthlyRanking,
        NominaRecord,
        NominaRecordLine,
        TelegramProfile,
        WeeklyBonus,
        WeeklyTarget,
    )

    for model in (
        TelegramProfile,
        DailyRecord,
        WeeklyBonus,
        MonthlyRanking,
        WeeklyTarget,
        Anticipo,
        NominaRecord,
        NominaRecordLine,
    ):
        assert admin.site.is_registered(model)
