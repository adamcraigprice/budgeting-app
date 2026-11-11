"""Production logging that can't carry user data or secrets (decisions.md, "Hardening pass").

Vercel keeps what the function writes to stderr. Two things in Django's usual log lines could
put data there, so the production handler changes both:

- An exception's message can quote what it choked on (a row's values in a database error, a
  provider's response body, a key that wasn't found). `SafeFormatter` logs the exception's
  class and where it happened (file, line, function, our own source line) and never its text.
- A request's path can hold an invite code, an email-confirmation key or a password-reset key.
  `RoutePath` rewrites request log lines to the status, method and URL pattern
  (`invite/<str:code>/`), never the path that was asked for.

Our own log calls follow the same rule by hand: IDs, counts and job names only.
"""

import logging
import traceback


def _frames(error):
    return "".join(traceback.format_tb(error.__traceback__)).rstrip()


class SafeFormatter(logging.Formatter):
    """Tracebacks without exception messages, for the whole chain of causes."""

    def formatException(self, ei):
        error, parts, seen = ei[1], [], set()
        while error is not None and id(error) not in seen:
            seen.add(id(error))
            name = f"{type(error).__module__}.{type(error).__qualname__}"
            parts.append(f"{name} (message withheld)\n{_frames(error)}".rstrip())
            error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
        return "\ncaused by: ".join(parts)


class RoutePath(logging.Filter):
    """Django's request log lines ("Not Found: /invite/abc/", "Internal Server Error: /x/",
    "Forbidden (CSRF token missing): /x/") become "404 GET invite/<str:code>/"."""

    def filter(self, record):
        request = getattr(record, "request", None)
        if hasattr(request, "resolver_match"):
            match = request.resolver_match
            route = match.route if match is not None else "(no route)"
            record.msg = "%s %s %s"
            record.args = (getattr(record, "status_code", "-"), request.method, route)
        return True
