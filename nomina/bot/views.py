import json
import secrets

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from nomina.bot.tasks import process_telegram_update


@csrf_exempt
def telegram_webhook(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    configured_secret = settings.SECRET_TOKEN
    secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if (
        not configured_secret
        or secret is None
        or not secrets.compare_digest(secret, configured_secret)
    ):
        return HttpResponse(status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return HttpResponse("Invalid Telegram update payload", status=400)

    process_telegram_update.delay(payload)
    return JsonResponse({"ok": True, "queued": True})
