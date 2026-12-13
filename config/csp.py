"""Tells the browser to run only this app's own scripts. Django 6 has this built in; 5.2 does not."""

# data: is for the arrow on drop-down boxes in app.css.
POLICY = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


def middleware(get_response):
    def answer(request):
        response = get_response(request)
        response["Content-Security-Policy"] = POLICY
        return response

    return answer
