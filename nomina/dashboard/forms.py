from datetime import timedelta

from django import forms

from nomina.core import services
from nomina.core.models import Anticipo, DailyRecord, WeeklyBonus, WeeklyTarget


def _monday(day):
    return day - timedelta(days=day.weekday())


_DISTANCE_FIELDS = ("dist_t1", "dist_t2", "dist_t3")


class _DashboardFormIdMixin:
    html_id_prefix = ""

    def __init__(self, *args, **kwargs):
        if self.html_id_prefix:
            kwargs.setdefault("auto_id", f"id_{self.html_id_prefix}_%s")
        super().__init__(*args, **kwargs)


class DailyRecordForm(_DashboardFormIdMixin, forms.ModelForm):
    html_id_prefix = "daily_record"

    class Meta:
        model = DailyRecord
        fields = [
            "user",
            "fecha",
            "total_pedidos",
            "agrupados",
            "dist_t1",
            "dist_t2",
            "dist_t3",
            "propinas",
            "horas",
            "notas",
        ]
        widgets = {
            "fecha": forms.DateInput(attrs={"type": "date"}),
            "notas": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        cleaned_data = super().clean()
        user = cleaned_data.get("user")
        fecha = cleaned_data.get("fecha")
        total_pedidos = cleaned_data.get("total_pedidos")
        agrupados = cleaned_data.get("agrupados")
        if user and fecha and services.is_date_locked(user.id, fecha):
            raise forms.ValidationError(
                "No se puede modificar un registro dentro de un periodo cerrado."
            )
        if total_pedidos is not None and agrupados is not None:
            simples = services.calcular_simples(total_pedidos, agrupados)
            if simples < 0:
                raise forms.ValidationError(
                    "Los agrupados son demasiados para el total de pedidos."
                )
            cleaned_data["simples"] = simples
        if user and fecha and _distance_was_submitted_as_zero(cleaned_data):
            previous_distance = _previous_weekly_distance(user.id, fecha, self.instance)
            if previous_distance is not None:
                (
                    cleaned_data["dist_t1"],
                    cleaned_data["dist_t2"],
                    cleaned_data["dist_t3"],
                ) = previous_distance
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.simples = self.cleaned_data["simples"]
        if commit:
            instance.save()
            self.save_m2m()
        return instance


def _distance_was_submitted_as_zero(cleaned_data) -> bool:
    return all((cleaned_data.get(field) or 0) == 0 for field in _DISTANCE_FIELDS)


def _previous_weekly_distance(user_id: int, fecha, current_instance):
    if (
        current_instance
        and current_instance.pk
        and any(getattr(current_instance, field, 0) for field in _DISTANCE_FIELDS)
    ):
        return tuple(getattr(current_instance, field, 0) for field in _DISTANCE_FIELDS)

    week_start = _monday(fecha)
    previous_record = (
        DailyRecord.objects.filter(
            user_id=user_id,
            fecha__gte=week_start,
            fecha__lt=fecha,
        )
        .order_by("-fecha")
        .first()
    )
    if previous_record is None:
        return None
    return previous_record.dist_t1, previous_record.dist_t2, previous_record.dist_t3


class WeeklyBonusForm(_DashboardFormIdMixin, forms.ModelForm):
    html_id_prefix = "weekly_bonus"

    importe = forms.DecimalField(max_digits=8, decimal_places=2, required=False)

    class Meta:
        model = WeeklyBonus
        fields = ["user", "semana_inicio", "realizados", "tier", "importe"]
        widgets = {
            "semana_inicio": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.bonus_importe is not None:
            self.fields["importe"].initial = self.instance.bonus_importe

    def clean_semana_inicio(self):
        return _monday(self.cleaned_data["semana_inicio"])

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.bonus_importe = self.cleaned_data.get("importe") or 0
        instance.logrado = instance.bonus_importe > 0
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class WeeklyTargetForm(_DashboardFormIdMixin, forms.ModelForm):
    html_id_prefix = "weekly_target"

    def clean_semana_inicio(self):
        return _monday(self.cleaned_data["semana_inicio"])

    class Meta:
        model = WeeklyTarget
        fields = [
            "user",
            "semana_inicio",
            "tier1_pedidos",
            "tier1_premio",
            "tier2_pedidos",
            "tier2_premio",
            "tier3_pedidos",
            "tier3_premio",
        ]
        widgets = {
            "semana_inicio": forms.DateInput(attrs={"type": "date"}),
        }


class AnticipoForm(_DashboardFormIdMixin, forms.ModelForm):
    html_id_prefix = "anticipo"

    class Meta:
        model = Anticipo
        fields = [
            "user",
            "fecha_cobro",
            "importe",
            "periodo_inicio",
            "periodo_fin",
            "notas",
        ]
        widgets = {
            "fecha_cobro": forms.DateInput(attrs={"type": "date"}),
            "periodo_inicio": forms.DateInput(attrs={"type": "date"}),
            "periodo_fin": forms.DateInput(attrs={"type": "date"}),
            "notas": forms.Textarea(attrs={"rows": 3}),
        }


class NominaVerificationForm(_DashboardFormIdMixin, forms.Form):
    html_id_prefix = "nomina_verification"

    user = forms.ModelChoiceField(queryset=services.User.objects.all())
    periodo_inicio = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    periodo_fin = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    simples = forms.DecimalField(max_digits=6, decimal_places=1)
    agrupados = forms.DecimalField(max_digits=6, decimal_places=1)
    bruto = forms.DecimalField(max_digits=10, decimal_places=2)

    def clean(self):
        cleaned_data = super().clean()
        inicio = cleaned_data.get("periodo_inicio")
        fin = cleaned_data.get("periodo_fin")
        if inicio and fin and inicio > fin:
            raise forms.ValidationError(
                "El inicio del periodo no puede ser posterior al fin."
            )
        return cleaned_data

    def save(self):
        user = self.cleaned_data["user"]
        inicio = self.cleaned_data["periodo_inicio"]
        fin = self.cleaned_data["periodo_fin"]
        records = services.get_periodo(user.id, inicio, fin)
        totals = (
            services.calcular_totales(records)
            if records
            else {"simples": 0, "agrupados": 0, "propinas": 0}
        )
        dist_bonus = (
            services.get_period_dist_bonus(records, on=inicio) if records else 0
        )
        expected_bruto = services.calcular_bruto(
            totals["simples"],
            totals["agrupados"],
            dist_bonus=dist_bonus,
            propinas=totals["propinas"],
            vehiculo=0,
            on=inicio,
        )
        return services.save_nomina_verification(
            user.id,
            inicio,
            fin,
            self.cleaned_data["simples"],
            self.cleaned_data["agrupados"],
            self.cleaned_data["bruto"],
            expected_simples=totals["simples"],
            expected_agrupados=totals["agrupados"],
            expected_bruto=expected_bruto,
            dist_bonus=dist_bonus,
            propinas=totals["propinas"],
            source="dashboard",
        )


class PeriodCloseForm(_DashboardFormIdMixin, forms.Form):
    html_id_prefix = "period_close"

    user = forms.ModelChoiceField(queryset=services.User.objects.all())
    periodo_inicio = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    periodo_fin = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def clean(self):
        cleaned_data = super().clean()
        inicio = cleaned_data.get("periodo_inicio")
        fin = cleaned_data.get("periodo_fin")
        if inicio and fin and inicio > fin:
            raise forms.ValidationError(
                "El inicio del periodo no puede ser posterior al fin."
            )
        return cleaned_data

    def save(self):
        user = self.cleaned_data["user"]
        return services.close_payroll_period(
            user.id,
            self.cleaned_data["periodo_inicio"],
            self.cleaned_data["periodo_fin"],
            source="dashboard",
            notes=self.cleaned_data.get("notes") or None,
        )


class MonthInput(forms.DateInput):
    input_type = "month"

    def format_value(self, value):
        if hasattr(value, "strftime"):
            return value.strftime("%Y-%m")
        return value


class MonthlyRankingForm(_DashboardFormIdMixin, forms.Form):
    html_id_prefix = "monthly_ranking"

    user = forms.ModelChoiceField(queryset=services.User.objects.all())
    anio_mes = forms.DateField(input_formats=["%Y-%m"], widget=MonthInput())
    puesto = forms.ChoiceField(choices=[(1, "1"), (2, "2"), (3, "3")])

    def clean_anio_mes(self):
        selected = self.cleaned_data["anio_mes"]
        return selected.replace(day=1)

    def save(self):
        puesto = int(self.cleaned_data["puesto"])
        premio = services.calcular_premio_ranking(
            puesto, on=self.cleaned_data["anio_mes"]
        )
        return services.save_monthly_ranking(
            self.cleaned_data["user"].id,
            self.cleaned_data["anio_mes"],
            puesto=puesto,
            premio=premio,
        )
