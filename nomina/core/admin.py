from django.contrib import admin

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


@admin.register(TelegramProfile)
class TelegramProfileAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        if obj:
            return ("telegram_chat_id", "telegram_username", "link_uuid", "user")
        return ("telegram_chat_id", "telegram_username", "link_uuid")


for model in (
    DailyRecord,
    WeeklyBonus,
    MonthlyRanking,
    WeeklyTarget,
    Anticipo,
    NominaRecord,
    NominaRecordLine,
):
    admin.site.register(model)
