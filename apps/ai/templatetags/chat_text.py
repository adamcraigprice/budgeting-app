"""Shows an AI answer safely: everything is escaped first, then blank lines make paragraphs,
lines starting with "- " or "* " make a list, "1. " a numbered one, and **text** is bold. No
other markup, links or HTML from the model ever renders."""

import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

BULLET = re.compile(r"^\s*(?:[-*•]|(\d{1,3})[.)])\s+")
BOLD = re.compile(r"\*\*(.+?)\*\*")
HEADING = re.compile(r"^\s*#{1,6}\s+")


def _inline(line):
    return BOLD.sub(r"<strong>\1</strong>", escape(HEADING.sub("", line)))


@register.filter
def chat_text(value):
    blocks, items, lines = [], [], []
    first = None  # the number the open list starts at; None for a bulleted one

    def flush():
        if items:
            # Numbered steps with blank lines between them are separate lists that count on.
            tag = "ul" if first is None else "ol"
            start = f' start="{first}"' if first not in (None, 1) else ""
            rows = "".join(f"<li>{item}</li>" for item in items)
            blocks.append(f"<{tag}{start}>{rows}</{tag}>")
            items.clear()
        if lines:
            blocks.append("<p>" + "<br>".join(lines) + "</p>")
            lines.clear()

    for raw in str(value).splitlines():
        if not raw.strip():
            flush()
        elif found := BULLET.match(raw):
            number = int(found[1]) if found[1] else None
            if lines or (items and (number is None) != (first is None)):
                flush()
            if not items:
                first = number
            items.append(_inline(BULLET.sub("", raw, count=1)))
        else:
            if items:
                flush()
            lines.append(_inline(raw))
    flush()
    return mark_safe("".join(blocks))
