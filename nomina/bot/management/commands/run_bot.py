import httpx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from nomina.bot.application import build_application


def registered_webhook_url() -> str:
    """Return the webhook URL Telegram has registered for the bot ('' if none).

    The request URL contains the bot token, so failures are re-raised without
    it (and without the chained httpx error) to keep it out of the logs.
    """
    try:
        response = httpx.get(
            f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/getWebhookInfo",
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise CommandError(
            f"Telegram getWebhookInfo failed with HTTP {exc.response.status_code}"
        ) from None
    except httpx.HTTPError as exc:
        raise CommandError(
            f"Telegram getWebhookInfo failed: {type(exc).__name__}"
        ) from None
    return response.json()["result"].get("url", "")


class Command(BaseCommand):
    help = (
        "Run the Telegram bot using python-telegram-bot polling. "
        "Does nothing when Telegram has a webhook registered, because polling "
        "deletes it."
    )

    def handle(self, *args, **options):
        if registered_webhook_url():
            self.stdout.write(
                "Telegram has a webhook registered; updates arrive through it, "
                "so polling is skipped."
            )
            return

        application = build_application(polling=True)
        application.run_polling()
