from django.contrib.messages import get_messages
from django.template.loader import render_to_string


class HtmxToastMessageMiddleware:
    """Append Django messages as HTMX OOB toast fragments for HTMX HTML responses."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if request.headers.get("HX-Request") != "true":
            return response

        if not response.get("Content-Type", "").startswith("text/html"):
            return response

        messages = list(get_messages(request))
        if not messages:
            return response

        fragment = render_to_string(
            "partials/toasts/toast.html",
            {"messages": messages, "oob": True},
            request=request,
        )
        response.write(fragment)
        return response
