from __future__ import annotations

from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from nomina.core.models import (
    Anticipo,
    DailyRecord,
    MonthlyRanking,
    NominaRecord,
    WeeklyBonus,
    WeeklyTarget,
)
from nomina.core.period_locks import clear_period_lock_cache, validate_period_unlocked


PROTECTED_PERIOD_LOCK_MODELS = (
    DailyRecord,
    Anticipo,
    WeeklyTarget,
    WeeklyBonus,
    MonthlyRanking,
)


for protected_model in PROTECTED_PERIOD_LOCK_MODELS:
    pre_save.connect(
        validate_period_unlocked,
        sender=protected_model,
        dispatch_uid=f"nomina.period_lock.{protected_model.__name__}.pre_save",
    )
    pre_delete.connect(
        validate_period_unlocked,
        sender=protected_model,
        dispatch_uid=f"nomina.period_lock.{protected_model.__name__}.pre_delete",
    )


@receiver(
    post_save, sender=NominaRecord, dispatch_uid="nomina.period_lock.cache.post_save"
)
@receiver(
    post_delete,
    sender=NominaRecord,
    dispatch_uid="nomina.period_lock.cache.post_delete",
)
def clear_period_lock_cache_on_nomina_record_change(sender, instance, **kwargs) -> None:
    if instance.tipo == "period_lock":
        clear_period_lock_cache(user_id=instance.user_id)
