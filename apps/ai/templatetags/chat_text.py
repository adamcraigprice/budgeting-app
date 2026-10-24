"""Shows an AI answer safely: everything is escaped first, then blank lines make paragraphs,
lines starting with "- ", "* " or "1. " make lists, and **text** is bold. No other markup, links
or HTML from the model ever renders."""

import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
BOLD = re.compile(r"\*\*(.+?)\*\*")
HEADING = re.compile(r"^\s*#{1,6}\s+")


def _inline(line):
    return BOLD.sub(r"<strong>\1</strong>", escape(HEADING.sub("", line)))


@register.filter
def chat_text(value):
    blocks, items, lines = [], [], []

    def flush():
        if items:
            blocks.append("<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>")
            items.clear()
        if lines:
            blocks.append("<p>" + "<br>".join(lines) + "</p>")
            lines.clear()

    for raw in str(value).splitlines():
        if not raw.strip():
            flush()
        elif BULLET.match(raw):
            if lines:
                flush()
            items.append(_inline(BULLET.sub("", raw, count=1)))
        else:
            if items:
                flush()
            lines.append(_inline(raw))
    flush()
    return mark_safe("".join(blocks))
