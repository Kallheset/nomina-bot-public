from __future__ import annotations

from datetime import date
from typing import Any

from django.core.cache import cache
from django.core.exceptions import ValidationError


LOCK_ERROR_MESSAGE = "This record belongs to a closed payroll period."


def is_period_locked(user_id: int, target_date: date) -> bool:
    if not user_id or target_date is None:
        return False

    cache_key = f"period_locks_user_{user_id}"
    user_locks = cache.get(cache_key)

    if user_locks is None:
        from nomina.core.models import NominaRecord

        user_locks = list(
            NominaRecord.objects.filter(
                user_id=user_id,
                tipo="period_lock",
                estado="closed",
            ).values_list("periodo_inicio", "periodo_fin")
        )
        cache.set(cache_key, user_locks, 86400)

    for start, end in user_locks:
        if start <= target_date <= end:
            return True

    return False


def is_period_range_locked(user_id: int, start_date: date, end_date: date) -> bool:
    if not user_id or start_date is None or end_date is None:
        return False

    if start_date > end_date:
        start_date, end_date = end_date, start_date

    cache_key = f"period_locks_user_{user_id}"
    user_locks = cache.get(cache_key)

    if user_locks is None:
        from nomina.core.models import NominaRecord

        user_locks = list(
            NominaRecord.objects.filter(
                user_id=user_id,
                tipo="period_lock",
                estado="closed",
            ).values_list("periodo_inicio", "periodo_fin")
        )
        cache.set(cache_key, user_locks, 86400)

    for lock_start, lock_end in user_locks:
        if lock_start <= end_date and lock_end >= start_date:
            return True

    return False


def clear_period_lock_cache(user_id: int | None = None) -> None:
    if user_id:
        cache.delete(f"period_locks_user_{user_id}")
    else:
        # Fallback if called without user_id, primarily used by tests to flush state
        cache.clear()


def validate_period_unlocked(instance: Any, **kwargs: Any) -> None:
    if not hasattr(instance, "get_period_lock_date"):
        return

    start_date, end_date = instance.get_period_lock_range()

    # 1. Check if the incoming (new) state is locked
    if is_period_range_locked(instance.user_id, start_date, end_date):
        raise ValidationError(LOCK_ERROR_MESSAGE)

    # 2. Check if the original state was locked (prevent mutation bypass)
    if instance.pk:
        original = instance.__class__.objects.filter(pk=instance.pk).first()
        if original:
            original_start, original_end = original.get_period_lock_range()
            if (original.user_id, original_start, original_end) != (
                instance.user_id,
                start_date,
                end_date,
            ):
                if is_period_range_locked(
                    original.user_id, original_start, original_end
                ):
                    raise ValidationError(LOCK_ERROR_MESSAGE)
