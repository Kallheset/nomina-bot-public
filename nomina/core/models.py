from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User  # noqa: F401 - backward-compatible import.
from django.db import models
from django.db.models import F, Value
from django.utils import timezone
from django.core.exceptions import ValidationError


class PeriodLockableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError(
            "Bulk updates are disabled on period-locked models to enforce business rules. Iterate and use .save() instead."
        )

    def bulk_create(self, objs, **kwargs):
        raise ValidationError(
            "Bulk creation is disabled on period-locked models to enforce business rules. Iterate and use .save() instead."
        )

    def bulk_update(self, objs, fields, **kwargs):
        raise ValidationError(
            "Bulk updates are disabled on period-locked models to enforce business rules. Iterate and use .save() instead."
        )


PeriodLockableManager = models.Manager.from_queryset(PeriodLockableQuerySet)


class PeriodLockableMixin(models.Model):
    """Abstract base class providing period lock validation capabilities."""

    objects = PeriodLockableManager()

    class Meta:
        abstract = True

    def get_period_lock_date(self):
        raise NotImplementedError("Subclasses must implement get_period_lock_date()")

    def get_period_lock_range(self):
        lock_date = self.get_period_lock_date()
        return lock_date, lock_date

    def clean(self):
        super().clean()
        from nomina.core.period_locks import validate_period_unlocked

        validate_period_unlocked(self)


class TelegramProfile(models.Model):
    id = models.AutoField(primary_key=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="telegram_profile",
    )
    telegram_chat_id = models.BigIntegerField(unique=True, null=True, blank=True)
    telegram_username = models.CharField(max_length=64, null=True, blank=True)
    link_uuid = models.UUIDField(unique=True, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "telegram_profiles"


class DailyRecord(PeriodLockableMixin):
    """Daily work record protected by closed payroll period locks."""

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="daily_records"
    )
    fecha = models.DateField()
    total_pedidos = models.IntegerField()
    agrupados = models.DecimalField(max_digits=6, decimal_places=1)
    simples = models.DecimalField(max_digits=6, decimal_places=1)
    dist_t1 = models.IntegerField(default=0)
    dist_t2 = models.IntegerField(default=0)
    dist_t3 = models.IntegerField(default=0)
    dist_bonus = models.GeneratedField(
        expression=F("dist_t1") * Value(Decimal("1.00"))
        + F("dist_t2") * Value(Decimal("2.00"))
        + F("dist_t3") * Value(Decimal("3.00")),
        output_field=models.DecimalField(max_digits=8, decimal_places=2),
        db_persist=True,
        null=True,
        blank=True,
    )
    propinas = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0"), null=True, blank=True
    )
    horas = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    notas = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = "daily_records"
        unique_together = (("user", "fecha"),)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(total_pedidos__gte=0)
                    & models.Q(agrupados__gte=0)
                    & models.Q(simples__gte=0)
                    & models.Q(dist_t1__gte=0)
                    & models.Q(dist_t2__gte=0)
                    & models.Q(dist_t3__gte=0)
                    & (models.Q(propinas__gte=0) | models.Q(propinas__isnull=True))
                    & (models.Q(horas__gte=0) | models.Q(horas__isnull=True))
                ),
                name="daily_records_non_negative_values",
            ),
            models.CheckConstraint(
                condition=models.Q(agrupados__lte=models.F("total_pedidos") / 2),
                name="daily_records_grouped_orders_fit_total",
            ),
        ]

    def get_period_lock_date(self):
        return self.fecha


class WeeklyBonus(PeriodLockableMixin):
    """Weekly bonus record protected by closed payroll period locks."""

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="weekly_bonuses",
    )
    semana_inicio = models.DateField()
    realizados = models.IntegerField(default=0, null=True, blank=True)
    tier = models.IntegerField(null=True, blank=True)
    bonus_importe = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0"), null=True, blank=True
    )
    logrado = models.BooleanField(default=False, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = "weekly_bonuses"
        unique_together = (("user", "semana_inicio"),)
        constraints = [
            models.CheckConstraint(
                condition=(
                    (models.Q(realizados__gte=0) | models.Q(realizados__isnull=True))
                    & (models.Q(tier__gte=0) | models.Q(tier__isnull=True))
                    & (
                        models.Q(bonus_importe__gte=0)
                        | models.Q(bonus_importe__isnull=True)
                    )
                ),
                name="weekly_bonuses_non_negative_values",
            ),
        ]

    def get_period_lock_date(self):
        return self.semana_inicio

    def get_period_lock_range(self):
        if self.semana_inicio is None:
            return None, None
        return self.semana_inicio, self.semana_inicio + timedelta(days=6)


class MonthlyRanking(PeriodLockableMixin):
    """Monthly ranking record protected by closed payroll period locks."""

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="monthly_ranking",
    )
    anio_mes = models.DateField()
    puesto = models.IntegerField(null=True, blank=True)
    premio = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0"), null=True, blank=True
    )
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)

    class Meta:
        db_table = "monthly_ranking"
        unique_together = (("user", "anio_mes"),)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(puesto__in=(1, 2, 3))
                | models.Q(puesto__isnull=True),
                name="monthly_ranking_valid_position",
            ),
            models.CheckConstraint(
                condition=models.Q(premio__gte=0) | models.Q(premio__isnull=True),
                name="monthly_ranking_non_negative_prize",
            ),
        ]

    def get_period_lock_date(self):
        return (
            date(self.anio_mes.year, self.anio_mes.month, 1) if self.anio_mes else None
        )

    def get_period_lock_range(self):
        start_date = self.get_period_lock_date()
        if start_date is None:
            return None, None
        return start_date, date(
            start_date.year,
            start_date.month,
            monthrange(start_date.year, start_date.month)[1],
        )


class WeeklyTarget(PeriodLockableMixin):
    """Weekly target record protected by closed payroll period locks."""

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="weekly_targets",
    )
    semana_inicio = models.DateField()
    tier1_pedidos = models.IntegerField()
    tier2_pedidos = models.IntegerField()
    tier3_pedidos = models.IntegerField()
    tier1_premio = models.DecimalField(max_digits=8, decimal_places=2)
    tier2_premio = models.DecimalField(max_digits=8, decimal_places=2)
    tier3_premio = models.DecimalField(max_digits=8, decimal_places=2)
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = "weekly_targets"
        unique_together = (("user", "semana_inicio"),)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(tier1_pedidos__gte=0)
                    & models.Q(tier2_pedidos__gte=0)
                    & models.Q(tier3_pedidos__gte=0)
                    & models.Q(tier1_premio__gte=0)
                    & models.Q(tier2_premio__gte=0)
                    & models.Q(tier3_premio__gte=0)
                ),
                name="weekly_targets_non_negative_values",
            ),
        ]

    def get_period_lock_date(self):
        return self.semana_inicio

    def get_period_lock_range(self):
        if self.semana_inicio is None:
            return None, None
        return self.semana_inicio, self.semana_inicio + timedelta(days=6)


class Anticipo(PeriodLockableMixin):
    """Advance payment record protected by closed payroll period locks."""

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="anticipos"
    )
    fecha_cobro = models.DateField()
    importe = models.DecimalField(max_digits=10, decimal_places=2)
    periodo_inicio = models.DateField()
    periodo_fin = models.DateField()
    notas = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)

    class Meta:
        db_table = "anticipos"
        unique_together = (("user", "fecha_cobro"),)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(periodo_inicio__lte=models.F("periodo_fin")),
                name="anticipos_valid_period",
            ),
            models.CheckConstraint(
                condition=models.Q(importe__gte=0),
                name="anticipos_non_negative_amount",
            ),
        ]

    def get_period_lock_date(self):
        return self.fecha_cobro

    def get_period_lock_range(self):
        if self.periodo_inicio is None or self.periodo_fin is None:
            return None, None
        return self.periodo_inicio, self.periodo_fin


class NominaRecord(models.Model):
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="nomina_records",
    )
    periodo_inicio = models.DateField()
    periodo_fin = models.DateField()
    tipo = models.CharField(max_length=32)
    estado = models.CharField(max_length=32, null=True, blank=True)
    source = models.CharField(max_length=32, null=True, blank=True)
    simples = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    agrupados = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True
    )
    dist_t1 = models.IntegerField(default=0, null=True, blank=True)
    dist_t2 = models.IntegerField(default=0, null=True, blank=True)
    dist_t3 = models.IntegerField(default=0, null=True, blank=True)
    dist_bonus = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    reto_semanal = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    reto_mes = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    vehiculo = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    propinas = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    ajuste_minimo = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    bruto = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    retenciones = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    anticipos_pagados = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    neto = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    receipt_payload = models.JSONField(null=True, blank=True)
    expected_payload = models.JSONField(null=True, blank=True)
    diff_payload = models.JSONField(null=True, blank=True)
    notes = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)

    class Meta:
        db_table = "nomina_records"
        unique_together = (("user", "periodo_inicio", "periodo_fin", "tipo"),)
        indexes = [
            models.Index(
                fields=["user", "periodo_inicio", "periodo_fin"],
                name="nomina_records_lookup_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(periodo_inicio__lte=models.F("periodo_fin")),
                name="nomina_records_valid_period",
            ),
        ]


class NominaRecordLine(models.Model):
    id = models.AutoField(primary_key=True)
    nomina_record = models.ForeignKey(
        NominaRecord, on_delete=models.CASCADE, related_name="lines"
    )
    concept_code = models.CharField(max_length=64)
    label = models.CharField(max_length=160)
    quantity = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    unit_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    receipt_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    expected_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    diff_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    metadata_json = models.JSONField(null=True, blank=True)
    sort_order = models.IntegerField(default=0)
    notes = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, null=True, blank=True)

    class Meta:
        db_table = "nomina_record_lines"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(sort_order__gte=0),
                name="nomina_record_lines_non_negative_sort_order",
            ),
        ]


class ReportDispatchLog(models.Model):
    class ReportType(models.TextChoices):
        WEEKLY = "weekly", "Weekly"

    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="report_dispatch_logs",
    )
    period_start = models.DateField()
    report_type = models.CharField(max_length=32, choices=ReportType.choices)
    sent_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.SENT,
    )
    failure_reason = models.TextField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "report_dispatch_logs"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "period_start", "report_type"],
                name="report_dispatch_logs_unique_dispatch",
            )
        ]


class FailedWebhookLog(models.Model):
    id = models.AutoField(primary_key=True)
    payload = models.JSONField()
    error = models.TextField()
    is_resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "failed_webhook_logs"
        indexes = [
            models.Index(
                fields=["is_resolved", "created_at"],
                name="failed_webhooks_triage_idx",
            )
        ]


class TelegramConversationState(models.Model):
    id = models.AutoField(primary_key=True)
    handler_name = models.CharField(max_length=128)
    conversation_key = models.JSONField()
    conversation_key_text = models.CharField(max_length=255)
    state = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "telegram_conversation_states"
        constraints = [
            models.UniqueConstraint(
                fields=["handler_name", "conversation_key_text"],
                name="telegram_conversation_unique_key",
            )
        ]


class TelegramPersistenceData(models.Model):
    class Scope(models.TextChoices):
        USER = "user", "User"

    id = models.AutoField(primary_key=True)
    scope = models.CharField(max_length=16, choices=Scope.choices)
    scope_key = models.CharField(max_length=255)
    data = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "telegram_persistence_data"
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "scope_key"],
                name="telegram_persistence_unique_scope_key",
            )
        ]
