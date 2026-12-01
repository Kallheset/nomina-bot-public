from django.contrib.messages import constants as message_constants
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.messages.storage.base import Message
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.test import RequestFactory


def _request_with_messages(*messages: Message, htmx: bool = True):
    headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}
    request = RequestFactory().get("/dashboard/partials/overview/", **headers)
    request.session = {}
    storage = FallbackStorage(request)
    for message in messages:
        storage.add(message.level, message.message, extra_tags=message.extra_tags)
    request._messages = storage
    return request


def test_toast_template_renders_oob_wrapper_for_htmx_messages():
    html = render_to_string(
        "partials/toasts/toast.html",
        {
            "messages": [
                Message(message_constants.SUCCESS, "Datos cargados correctamente."),
                Message(message_constants.ERROR, "Por favor, corrige los errores."),
            ],
            "oob": True,
        },
    )

    assert 'id="toast-container"' in html
    assert 'hx-swap-oob="beforeend:#toast-container"' in html
    assert 'class="toast-message toast-success"' in html
    assert 'class="toast-message toast-error"' in html
    assert 'role="status"' in html
    assert 'role="alert"' in html
    assert "data-toast-close" in html
    assert "Datos cargados correctamente." in html
    assert "Por favor, corrige los errores." in html


def test_toast_template_renders_full_page_children_without_oob_wrapper():
    html = render_to_string(
        "partials/toasts/toast.html",
        {
            "messages": [Message(message_constants.WARNING, "Revisá los datos.")],
            "oob": False,
        },
    )

    assert "hx-swap-oob=" not in html
    assert 'id="toast-container"' not in html
    assert 'class="toast-message toast-warning"' in html
    assert 'role="status"' in html
    assert "Revisá los datos." in html


def test_htmx_toast_middleware_appends_oob_fragment_to_html_response():
    from nomina.dashboard.middleware import HtmxToastMessageMiddleware

    request = _request_with_messages(
        Message(message_constants.SUCCESS, "Primer mensaje."),
        Message(message_constants.ERROR, "Segundo mensaje."),
    )
    response = HttpResponse(
        "<section>Original content</section>", content_type="text/html"
    )

    middleware = HtmxToastMessageMiddleware(lambda received: response)
    result = middleware(request)
    html = result.content.decode()

    assert "<section>Original content</section>" in html
    assert 'hx-swap-oob="beforeend:#toast-container"' in html
    assert "Primer mensaje." in html
    assert "Segundo mensaje." in html
    assert html.index("<section>Original content</section>") < html.index(
        "Primer mensaje."
    )


def test_htmx_toast_middleware_skips_non_htmx_html_response():
    from nomina.dashboard.middleware import HtmxToastMessageMiddleware

    request = _request_with_messages(
        Message(message_constants.SUCCESS, "No debe renderizarse."), htmx=False
    )
    response = HttpResponse(
        "<section>Original content</section>", content_type="text/html"
    )

    result = HtmxToastMessageMiddleware(lambda received: response)(request)

    assert result.content.decode() == "<section>Original content</section>"


def test_htmx_toast_middleware_skips_non_html_response():
    from nomina.dashboard.middleware import HtmxToastMessageMiddleware

    request = _request_with_messages(Message(message_constants.SUCCESS, "No HTML."))
    response = JsonResponse({"ok": True})

    result = HtmxToastMessageMiddleware(lambda received: response)(request)

    assert result.content == b'{"ok": true}'
    assert result["Content-Type"] == "application/json"


def test_htmx_toast_middleware_skips_empty_message_storage():
    from nomina.dashboard.middleware import HtmxToastMessageMiddleware

    request = _request_with_messages()
    response = HttpResponse(
        "<section>Original content</section>", content_type="text/html"
    )

    result = HtmxToastMessageMiddleware(lambda received: response)(request)

    assert result.content.decode() == "<section>Original content</section>"


def test_htmx_toast_middleware_is_registered_after_django_message_middleware(settings):
    middleware = list(settings.MIDDLEWARE)

    assert "nomina.dashboard.middleware.HtmxToastMessageMiddleware" in middleware
    assert middleware.index(
        "django.contrib.messages.middleware.MessageMiddleware"
    ) < middleware.index("nomina.dashboard.middleware.HtmxToastMessageMiddleware")
