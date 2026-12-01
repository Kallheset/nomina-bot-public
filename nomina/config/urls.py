from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView

from nomina.accounts.views import ProductLoginView, ProductLogoutView, ProductSignupView
from nomina.bot.views import telegram_webhook
from nomina.core.views import healthcheck
from nomina.dashboard import views as dashboard_views


urlpatterns = [
    path(
        "",
        RedirectView.as_view(url="/dashboard/", permanent=False),
        name="root-redirect",
    ),
    path("admin/", admin.site.urls),
    path("health/", healthcheck, name="health"),
    # Auth Routes
    path("auth/login/", ProductLoginView.as_view(), name="login"),
    path("auth/signup/", ProductSignupView.as_view(), name="signup"),
    path("auth/logout/", ProductLogoutView.as_view(), name="logout"),
    # Dashboard Routes
    path("dashboard/", dashboard_views.dashboard_page, name="dashboard"),
    path(
        "dashboard/link-telegram/",
        dashboard_views.link_telegram,
        name="dashboard-link-telegram",
    ),
    path(
        "dashboard/partials/overview/",
        dashboard_views.overview_partial,
        name="dashboard-overview-partial",
    ),
    path(
        "dashboard/partials/weekly/",
        dashboard_views.weekly_partial,
        name="dashboard-weekly-partial",
    ),
    path(
        "dashboard/partials/period/",
        dashboard_views.period_partial,
        name="dashboard-period-partial",
    ),
    path(
        "dashboard/partials/monthly/",
        dashboard_views.monthly_partial,
        name="dashboard-monthly-partial",
    ),
    path(
        "dashboard/partials/verifications/",
        dashboard_views.verifications_partial,
        name="dashboard-verifications-partial",
    ),
    path(
        "dashboard/exports/verifications.csv",
        dashboard_views.verifications_export,
        name="dashboard-verifications-export",
    ),
    path(
        "dashboard/monthly/export/<int:year>/<int:month>/<int:user_id>/",
        dashboard_views.monthly_export,
        name="dashboard-monthly-export",
    ),
    path(
        "dashboard/partials/cargar-datos/",
        dashboard_views.cargar_datos_partial,
        name="dashboard-cargar-datos-partial",
    ),
    path(
        "dashboard/sync-fliits/",
        dashboard_views.sync_fliits_action,
        name="dashboard-sync-fliits",
    ),
    path(
        "dashboard/delete-daily-record/<int:user_id>/<str:fecha>/",
        dashboard_views.delete_daily_record,
        name="dashboard-delete-daily-record",
    ),
    path("webhook/telegram/", telegram_webhook, name="telegram-webhook"),
]
