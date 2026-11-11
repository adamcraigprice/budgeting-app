from django.utils.cache import add_never_cache_headers


class NoStoreMiddleware:
    """`Cache-Control: no-store` (and private, no-cache) on every page and JSON answer that
    doesn't set its own, so a browser or proxy never keeps a copy of someone's finances: the
    Back button after signing out asks the server again. Static files never get here (WhiteNoise
    answers them first, with their own long-lived headers)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not response.has_header("Cache-Control"):
            add_never_cache_headers(response)
        return response
