import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import django
from django.template.loader import render_to_string

from nomina.dashboard.summaries import (
    AnticipoPeriodSummary,
    MonthlyDashboardSummary,
    WeeklyDailyRecord,
    WeeklySummary,
    build_executive_overview,
)


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()


class _EmptyForm:
    non_field_errors = ""

    def __iter__(self):
        return iter(())


def _weekly(**overrides) -> WeeklySummary:
    data = {
        "semana_inicio": date(2026, 5, 18),
        "domingo": date(2026, 5, 24),
        "dias_cargados": 2,
        "dias_transcurridos": 3,
        "total_pedidos": 20,
        "pedidos_reto": 25,
        "bruto_pedidos": Decimal("50.00"),
        "bruto_total": Decimal("59.00"),
        "retenciones": Decimal("6.54"),
        "neto": Decimal("52.46"),
        "dist_bonus": Decimal("7.00"),
        "propinas": Decimal("2.00"),
        "target_tiers": (),
        "bonus": None,
        "records": (),
    }
    data.update(overrides)
    return WeeklySummary(**data)


def _anticipo(**overrides) -> AnticipoPeriodSummary:
    data = {
        "dias_cargados": 4,
        "bruto_pedidos": Decimal("100.00"),
        "dist_bonus": Decimal("12.00"),
        "propinas": Decimal("4.00"),
        "reto": Decimal("50.00"),
        "reto_estimado": True,
        "bruto_total": Decimal("166.00"),
        "retenciones": Decimal("18.00"),
        "neto": Decimal("148.00"),
        "weeks": (),
        "historial": (),
        "total_pedidos": 90,
    }
    data.update(overrides)
    return AnticipoPeriodSummary(**data)


def _monthly(**overrides) -> MonthlyDashboardSummary:
    data = {
        "empty": False,
        "mes_inicio": date(2026, 5, 1),
        "mes_fin": date(2026, 5, 31),
        "dias_trabajados": 7,
        "dist": Decimal("20.00"),
        "propinas": Decimal("8.00"),
        "reto_semanal": Decimal("50.00"),
        "reto_mes": Decimal("0"),
        "ajuste": Decimal("0"),
        "bruto_total": Decimal("320.00"),
        "retenciones": Decimal("32.00"),
        "anticipos": Decimal("50.00"),
        "neto": Decimal("238.00"),
        "weeks": (),
        "total_pedidos": 155,
    }
    data.update(overrides)
    return MonthlyDashboardSummary(**data)


def test_executive_overview_reuses_existing_summary_values_for_metrics():
    overview = build_executive_overview(
        weekly=_weekly(),
        anticipo=_anticipo(),
        monthly=_monthly(),
        verifications=(),
        payment_date=date(2026, 5, 29),
        payment_period_start=date(2026, 5, 18),
        payment_period_end=date(2026, 5, 31),
    )

    assert [metric.label for metric in overview.metrics] == [
        "Generado este mes",
        "Neto mensual estimado",
        "Cobro estimado calendario",
        "Semana actual",
    ]
    assert overview.metrics[0].value == Decimal("320.00")
    assert (
        overview.metrics[0].detail
        == "155 pedidos – Bruto generado antes de retenciones y anticipos"
    )
    assert overview.metrics[1].value == Decimal("238.00")
    assert overview.metrics[1].detail == "Estimación mensual; no es el próximo pago"
    assert overview.metrics[2].value == Decimal("148.00")
    assert (
        overview.metrics[2].detail
        == "90 pedidos – Periodo anterior: 18/05/2026 al 31/05/2026 · 4 días cargados · Cobro 29/05/2026"
    )
    assert overview.metrics[3].value == 20
    assert overview.metrics[3].detail == "2/3 días cargados · generación, no cobro"


def test_executive_overview_formats_order_count_singular_and_none_fallback():
    overview = build_executive_overview(
        weekly=_weekly(),
        anticipo=_anticipo(total_pedidos=None),
        monthly=_monthly(total_pedidos=1),
        verifications=(object(),),
        payment_date=date(2026, 5, 29),
        payment_period_start=date(2026, 5, 18),
        payment_period_end=date(2026, 5, 31),
    )

    assert (
        overview.metrics[0].detail
        == "1 pedido – Bruto generado antes de retenciones y anticipos"
    )
    assert overview.metrics[2].detail.startswith("0 pedidos – Periodo anterior:")


def test_dashboard_summary_dataclasses_default_order_totals_to_zero():
    anticipo = AnticipoPeriodSummary(
        dias_cargados=0,
        bruto_pedidos=Decimal("0"),
        dist_bonus=Decimal("0"),
        propinas=Decimal("0"),
        reto=Decimal("0"),
        reto_estimado=False,
        bruto_total=Decimal("0"),
        retenciones=Decimal("0"),
        neto=Decimal("0"),
    )
    monthly = MonthlyDashboardSummary(
        empty=True,
        mes_inicio=date(2026, 5, 1),
        mes_fin=date(2026, 5, 31),
        dias_trabajados=0,
        dist=Decimal("0"),
        propinas=Decimal("0"),
        reto_semanal=Decimal("0"),
        reto_mes=Decimal("0"),
        ajuste=Decimal("0"),
        bruto_total=Decimal("0"),
        retenciones=Decimal("0"),
        anticipos=Decimal("0"),
        neto=Decimal("0"),
    )

    assert anticipo.total_pedidos == 0
    assert monthly.total_pedidos == 0


def test_executive_overview_preserves_existing_week_metric_contract_for_empty_week():
    overview = build_executive_overview(
        weekly=_weekly(
            dias_cargados=0,
            dias_transcurridos=7,
            total_pedidos=0,
            pedidos_reto=0,
            bruto_total=Decimal("0.00"),
        ),
        anticipo=_anticipo(),
        monthly=_monthly(),
        verifications=(),
        payment_date=date(2026, 5, 29),
        payment_period_start=date(2026, 5, 18),
        payment_period_end=date(2026, 5, 31),
    )

    assert overview.metrics[3].label == "Semana actual"
    assert overview.metrics[3].value == 0
    assert overview.metrics[3].detail == "0/7 días cargados · generación, no cobro"


def test_executive_overview_surfaces_review_alerts_without_new_calculations():
    overview = build_executive_overview(
        weekly=_weekly(dias_cargados=1, dias_transcurridos=4),
        anticipo=_anticipo(reto_estimado=True),
        monthly=_monthly(empty=True),
        verifications=(),
        payment_date=date(2026, 5, 29),
        payment_period_start=date(2026, 5, 18),
        payment_period_end=date(2026, 5, 31),
    )

    assert [(alert.level, alert.title) for alert in overview.alerts] == [
        ("warning", "Mes sin registros"),
        ("warning", "Faltan días por cargar"),
        ("info", "Hay reto estimado"),
        ("info", "Sin verificación guardada"),
    ]


def test_executive_overview_confirms_when_there_are_no_visible_alerts():
    overview = build_executive_overview(
        weekly=_weekly(dias_cargados=3, dias_transcurridos=3),
        anticipo=_anticipo(reto_estimado=False),
        monthly=_monthly(),
        verifications=(object(),),
        payment_date=date(2026, 5, 29),
        payment_period_start=date(2026, 5, 18),
        payment_period_end=date(2026, 5, 31),
    )

    assert len(overview.alerts) == 1
    assert overview.alerts[0].level == "success"
    assert overview.alerts[0].title == "Sin pendientes visibles"


def test_dashboard_overview_template_exposes_metric_cards_with_existing_bindings():
    overview = SimpleNamespace(
        metrics=(
            SimpleNamespace(
                label="Generado este mes",
                value="320.00",
                detail="Bruto generado antes de retenciones y anticipos",
            ),
            SimpleNamespace(
                label="Semana actual",
                value=20,
                detail="2/3 días cargados · generación, no cobro",
            ),
        ),
        alerts=(),
    )

    html = render_to_string("partials/dashboard/overview.html", {"overview": overview})

    assert 'aria-label="Métricas principales"' in html
    assert 'aria-label="Generado este mes"' in html
    assert "Generado este mes" in html
    assert "320.00" in html
    assert "Bruto generado antes de retenciones y anticipos" in html
    assert "Separá generación de cobro" in html
    assert 'aria-label="Semana actual"' in html
    assert "Semana actual" in html
    assert "20" in html
    assert "2/3 días cargados · generación, no cobro" in html
    assert "Pendiente o raro" not in html


def test_executive_overview_uses_reference_date_for_next_payment(user_factory):
    from nomina.dashboard.views import get_user_executive_overview

    user = user_factory("overview_selected_date_payment")

    overview = get_user_executive_overview(
        user_id=user.id,
        year=2026,
        month=6,
        reference_date=date(2026, 6, 3),
    )

    next_payment = overview.metrics[2]
    assert next_payment.label == "Cobro estimado calendario"
    # No final record: the May nomina is projected from the whole month.
    assert "Periodo anterior: 01/05/2026 al 31/05/2026" in next_payment.detail
    assert "Cobro 04/06/2026" in next_payment.detail
    assert "29/06/2026 al 30/06/2026" not in next_payment.detail


def test_executive_overview_prefers_final_payroll_record_for_next_payment(user_factory):
    from nomina.core.models import NominaRecord
    from nomina.dashboard.views import get_user_executive_overview

    user = user_factory("overview_final_next_payment")
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 5, 18),
        periodo_fin=date(2026, 5, 31),
        tipo="nomina",
        estado="paid",
        bruto=Decimal("900.00"),
        retenciones=Decimal("110.00"),
        anticipos_pagados=Decimal("25.00"),
        neto=Decimal("765.00"),
        source="dashboard",
    )

    overview = get_user_executive_overview(
        user_id=user.id,
        year=2026,
        month=6,
        reference_date=date(2026, 6, 3),
    )

    next_payment = overview.metrics[2]
    assert next_payment.label == "Cobro final calendario"
    assert next_payment.value == Decimal("765.00")
    assert "Nómina final registrada" in next_payment.detail
    assert "Cobro 04/06/2026" in next_payment.detail


def test_executive_overview_prefers_month_final_payroll_for_nomina_payment(
    user_factory,
):
    from nomina.core.models import NominaRecord
    from nomina.dashboard.views import get_user_executive_overview

    user = user_factory("overview_month_final_next_payment")
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2026, 5, 1),
        periodo_fin=date(2026, 5, 31),
        tipo="nomina",
        estado="paid",
        bruto=Decimal("2394.47"),
        retenciones=Decimal("237.59"),
        anticipos_pagados=Decimal("1143.44"),
        neto=Decimal("1013.44"),
        source="receipt",
    )

    overview = get_user_executive_overview(
        user_id=user.id,
        year=2026,
        month=5,
        reference_date=date(2026, 5, 28),
    )

    next_payment = overview.metrics[2]
    assert next_payment.label == "Cobro final calendario"
    assert next_payment.value == Decimal("1013.44")
    assert "Periodo anterior: 01/05/2026 al 31/05/2026" in next_payment.detail
    assert "Cobro 04/06/2026" in next_payment.detail


def test_dashboard_overview_template_groups_active_alerts_semantically():
    overview = SimpleNamespace(
        metrics=(
            SimpleNamespace(
                label="Cobro estimado calendario",
                value="148.00",
                detail="Periodo anterior: 18/05/2026 al 31/05/2026 · 4 días cargados · Cobro 29/05/2026",
            ),
        ),
        alerts=(
            SimpleNamespace(title="Mes sin registros", detail="Cargá al menos un día"),
            SimpleNamespace(
                title="Faltan días por cargar", detail="Revisá esta semana"
            ),
        ),
    )

    html = render_to_string("partials/dashboard/overview.html", {"overview": overview})

    assert 'aria-label="Alertas del resumen"' in html
    assert "Pendiente o raro" in html
    assert 'role="status"' in html
    assert "Mes sin registros" in html
    assert "Cargá al menos un día" in html
    assert "Faltan días por cargar" in html
    assert "Revisá esta semana" in html


def test_weekly_template_explains_effective_orders_and_cumulative_distance():
    weekly = _weekly(
        total_pedidos=59,
        pedidos_reto=83,
        dist_bonus=Decimal("36.00"),
        records=(
            WeeklyDailyRecord(
                fecha=date(2026, 5, 25),
                total_pedidos=21,
                simples=Decimal("15.0"),
                agrupados=Decimal("3.0"),
                dist_t1=6,
                dist_t2=3,
                dist_t3=0,
                dist_bonus=Decimal("12.00"),
                propinas=Decimal("8.69"),
            ),
            WeeklyDailyRecord(
                fecha=date(2026, 5, 29),
                total_pedidos=17,
                simples=Decimal("11.0"),
                agrupados=Decimal("3.0"),
                dist_t1=11,
                dist_t2=11,
                dist_t3=1,
                dist_bonus=Decimal("36.00"),
                propinas=Decimal("0.00"),
                is_distance_used=True,
            ),
            WeeklyDailyRecord(
                fecha=date(2026, 5, 31),
                total_pedidos=21,
                simples=Decimal("17.0"),
                agrupados=Decimal("2.0"),
                dist_t1=0,
                dist_t2=0,
                dist_t3=0,
                dist_bonus=Decimal("0.00"),
                propinas=Decimal("5.47"),
            ),
        ),
    )

    html = render_to_string("partials/dashboard/weekly.html", {"weekly": weekly})

    assert "Pedidos entregados" in html
    assert "Pedidos efectivos para reto" in html
    assert "Incluye ponderaci&oacute;n de distancia acumulada." in html
    assert "Distancia acumulada pagada" in html
    assert "FLiiTS informa distancia como acumulado semanal" in html
    assert "T1 11 &middot; T2 11 &middot; T3 1" in html
    assert (
        "T1 0 &middot; T2 0 &middot; T3 0 <small>&uacute;ltimo acumulado usado</small>"
        not in html
    )
    assert "&uacute;ltimo acumulado usado" in html


def test_cargar_datos_template_uses_collapsible_sections_to_reduce_noise():
    empty_form = _EmptyForm()
    context = {
        "success": False,
        "weekly": None,
        "daily_form": empty_form,
        "weekly_bonus_form": empty_form,
        "weekly_target_form": empty_form,
        "anticipo_form": empty_form,
        "nomina_verification_form": empty_form,
        "period_close_form": empty_form,
        "monthly_ranking_form": empty_form,
    }

    html = render_to_string("partials/dashboard/cargar_datos.html", context)

    assert 'class="data-entry-stack"' in html
    assert html.count('class="data-entry-panel"') == 7
    assert '<details class="data-entry-panel" open>' in html
    assert "Registro diario" in html
    assert "Abr&iacute; las operaciones puntuales solo cuando las necesites." in html
    assert "Verificar n&oacute;mina recibida" in html


def test_monthly_template_exposes_nomina_income_blocks():
    monthly = _monthly(
        simples=Decimal("284.0"),
        agrupados=Decimal("90.0"),
        dist=Decimal("317.00"),
        reto_semanal=Decimal("600.00"),
        reto_mes=Decimal("100.00"),
        vehiculo=Decimal("170.00"),
        propinas=Decimal("111.11"),
        ajuste=Decimal("2.50"),
        bruto_total=Decimal("2284.81"),
        retenciones=Decimal("229.38"),
        anticipos=Decimal("1268.56"),
        neto=Decimal("786.87"),
    )

    html = render_to_string("partials/dashboard/monthly.html", {"monthly": monthly})

    assert "Pedidos simples" in html
    assert "284,0 pedidos" in html
    assert "Pedidos agrupados" in html
    assert "90,0 pedidos" in html
    assert "Reto repartidor del mes" in html
    assert "Veh" in html
    assert "Ajuste" in html
    assert "2284,81" in html
    assert "786,87" in html


def test_monthly_summary_counts_only_paid_anticipos_as_month_progresses(user_factory):
    from nomina.core.services import save_anticipo
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("monthly_paid_anticipos_cutoff")
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 5, 7),
        importe=Decimal("287.59"),
        periodo_inicio=date(2099, 5, 1),
        periodo_fin=date(2099, 5, 3),
    )
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 5, 21),
        importe=Decimal("855.84"),
        periodo_inicio=date(2099, 5, 4),
        periodo_fin=date(2099, 5, 17),
    )

    monthly = get_user_monthly_summary(
        user_id=user.id, year=2099, month=5, today=date(2099, 5, 10)
    )

    assert monthly.anticipos == Decimal("287.59")


def test_monthly_summary_empty_month_does_not_add_vehicle_or_adjustment(user_factory):
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("empty_monthly_nomina")

    monthly = get_user_monthly_summary(user_id=user.id, year=2099, month=11)

    assert monthly.empty is True
    assert monthly.vehiculo == Decimal("0")
    assert monthly.ajuste == Decimal("0")
    assert monthly.bruto_total == Decimal("0.00")
    assert monthly.neto == Decimal("0.00")


def test_monthly_summary_with_only_distance_placeholders_adds_no_vehicle_or_minimum(
    user_factory,
):
    from nomina.core.services import DiaInput, create_or_update
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("monthly_distance_placeholders")
    create_or_update(
        user.id,
        date(2099, 10, 4),
        DiaInput(total_pedidos=0, agrupados=Decimal("0"), dist_t1=5),
    )

    monthly = get_user_monthly_summary(user_id=user.id, year=2099, month=10)

    assert monthly.dias_trabajados == 0
    assert monthly.vehiculo == Decimal("0")
    assert monthly.ajuste == Decimal("0")
    assert monthly.dist == Decimal("5.00")


def test_monthly_summary_prefers_final_payroll_record_amounts(user_factory):
    from nomina.core.models import NominaRecord
    from nomina.core.services import DiaInput, create_or_update, save_anticipo
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("monthly_final_payroll_amounts")
    create_or_update(
        user.id,
        date(2099, 5, 3),
        DiaInput(
            total_pedidos=52,
            agrupados=Decimal("12.5"),
            propinas=Decimal("20.75"),
            dist_t1=8,
            dist_t2=12,
            dist_t3=4,
        ),
    )
    save_anticipo(
        user.id,
        fecha_cobro=date(2099, 5, 7),
        importe=Decimal("287.59"),
        periodo_inicio=date(2099, 5, 1),
        periodo_fin=date(2099, 5, 3),
    )
    NominaRecord.objects.create(
        user=user,
        periodo_inicio=date(2099, 5, 1),
        periodo_fin=date(2099, 5, 31),
        tipo="nomina",
        estado="paid",
        source="receipt",
        ajuste_minimo=Decimal("2.50"),
        bruto=Decimal("2394.47"),
        retenciones=Decimal("237.59"),
        anticipos_pagados=Decimal("1143.44"),
        neto=Decimal("1013.44"),
    )

    monthly = get_user_monthly_summary(
        user_id=user.id, year=2099, month=5, today=date(2099, 5, 31)
    )

    assert monthly.ajuste == Decimal("2.50")
    assert monthly.bruto_total == Decimal("2394.47")
    assert monthly.retenciones == Decimal("237.59")
    assert monthly.anticipos == Decimal("1143.44")
    assert monthly.neto == Decimal("1013.44")


def test_projected_nomina_is_labelled_with_the_month_it_covers(user_factory):
    from nomina.core.services import DiaInput, create_or_update
    from nomina.dashboard.selectors import get_user_executive_overview

    user = user_factory("projected_nomina_label")
    for day in (3, 20):
        create_or_update(
            user.id,
            date(2026, 11, day),
            DiaInput(total_pedidos=20, agrupados=Decimal("2")),
        )

    # Next payment: the 10 Dec 2026 nomina (calendar period 16-30 Nov). With no
    # final record it is projected from the whole month, so the label must say so.
    overview = get_user_executive_overview(
        user_id=user.id, year=2026, month=11, reference_date=date(2026, 11, 20)
    )

    cobro = next(m for m in overview.metrics if m.label == "Cobro estimado calendario")
    assert "01/11/2026 al 30/11/2026" in cobro.detail
    assert "2 días cargados" in cobro.detail
    assert "Cobro 10/12/2026" in cobro.detail


def test_split_week_reto_is_paid_only_in_the_month_where_the_week_ends(user_factory):
    from nomina.core.models import WeeklyBonus
    from nomina.core.services import DiaInput, create_or_update
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("split_week_bonus")
    # Week 26 Oct - 1 Nov 2026 ends on Sunday 1 Nov.
    create_or_update(
        user.id, date(2026, 10, 30), DiaInput(total_pedidos=20, agrupados=Decimal("0"))
    )
    create_or_update(
        user.id, date(2026, 11, 1), DiaInput(total_pedidos=10, agrupados=Decimal("0"))
    )
    WeeklyBonus.objects.create(
        user=user,
        semana_inicio=date(2026, 10, 26),
        realizados=120,
        bonus_importe=Decimal("125.00"),
        logrado=True,
    )

    october = get_user_monthly_summary(user_id=user.id, year=2026, month=10)
    november = get_user_monthly_summary(user_id=user.id, year=2026, month=11)

    assert october.reto_semanal == Decimal("0")
    assert november.reto_semanal == Decimal("125.00")


def test_split_week_reto_is_derived_from_the_whole_week(user_factory):
    from nomina.core.models import WeeklyTarget
    from nomina.core.services import DiaInput, create_or_update
    from nomina.dashboard.views import get_user_monthly_summary

    user = user_factory("split_week_derived")
    WeeklyTarget.objects.create(
        user=user,
        semana_inicio=date(2026, 10, 26),
        tier1_pedidos=100,
        tier1_premio=Decimal("100.00"),
        tier2_pedidos=115,
        tier2_premio=Decimal("125.00"),
        tier3_pedidos=130,
        tier3_premio=Decimal("150.00"),
    )
    # 6 October days reach the target; the week ends on Sunday 1 Nov.
    for day in range(26, 32):
        create_or_update(
            user.id,
            date(2026, 10, day),
            DiaInput(total_pedidos=20, agrupados=Decimal("0")),
        )
    create_or_update(
        user.id, date(2026, 11, 1), DiaInput(total_pedidos=0, agrupados=Decimal("0"))
    )

    october = get_user_monthly_summary(user_id=user.id, year=2026, month=10)
    november = get_user_monthly_summary(user_id=user.id, year=2026, month=11)

    assert october.reto_semanal == Decimal("0")
    assert november.reto_semanal == Decimal("125.00")
