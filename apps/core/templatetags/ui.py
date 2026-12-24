from datetime import timedelta

from django import template
from django.templatetags.static import static
from django.utils import timezone
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def icon(name):
    """A line icon from the vendored sprite (scripts/vendor_assets.sh, ICONS). It's decoration:
    whatever it stands beside has to say the same thing in words."""
    return format_html(
        '<svg class="icon" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
        static("vendor/icons.svg"),
        name,
    )


@register.filter
def day_heading(day):
    """A day as a list's heading: Today, Yesterday, "Tuesday, December 22" (and the year when
    it isn't this one)."""
    today = timezone.localdate()
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    year = "" if day.year == today.year else f", {day.year}"
    return f"{day:%A}, {day:%B} {day.day}{year}"
