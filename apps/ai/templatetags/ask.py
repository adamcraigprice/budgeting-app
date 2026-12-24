"""{% ask "Why was dining out so high in December?" %}: a button that asks the assistant that
question. The question is written by the app and shown on the button (or said by its label), so
one press asks it, as the chat page's examples do. With AI off there's no button."""

from urllib.parse import urlencode

from django import template
from django.urls import reverse

register = template.Library()


@register.inclusion_tag("ai/partials/ask_button.html", takes_context=True)
def ask(context, question, label="", style="small"):
    """`label` is a shorter text for the button; the question is still its accessible name.
    static/js/dock.js opens the panel and asks; without it the link opens the Assistant page
    with the question typed in."""
    question = " ".join(str(question).split())
    page = getattr(context.get("nav"), "page", "") or ""
    query = {"ask": question, **({"from": page} if page else {})}
    return {
        "on": bool(context.get("ai_on_page", context.get("dock"))),
        "question": question,
        "label": label or question,
        "style": style,
        "url": f"{reverse('ai_chat')}?{urlencode(query)}",
    }
