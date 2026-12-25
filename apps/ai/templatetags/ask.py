"""Ways into the assistant from any page. With AI off neither shows anything.

- {% ask "Why was dining out so high in December?" %}: a button that asks that question. The app
  wrote it and it's shown on the button (or said by its label), so one press asks it, as the
  chat page's examples do.
- {% ask_about %}: the questions this page is good for (`toolsets.PAGE_QUESTIONS`), as buttons.
- {% ask_box questions %}: a question box, with a few of those buttons under it."""

from urllib.parse import urlencode

from django import template
from django.urls import reverse

from apps.ai import health, toolsets
from apps.ai.chat import MAX_QUESTION

register = template.Library()


def _page(context):
    """The page's key for the assistant (`core.navigation`), or ""."""
    return (context.get("nav") or {}).get("page", "")


@register.inclusion_tag("ai/partials/ask_button.html", takes_context=True)
def ask(context, question, label="", style="small"):
    """`label` is a shorter text for the button; the question is still its accessible name.
    static/js/dock.js opens the panel and asks; without it the link opens the Assistant page
    with the question typed in."""
    question = " ".join(str(question).split())
    page = _page(context)
    query = {"ask": question, **({"from": page} if page else {})}
    return {
        "on": bool(context.get("dock")),
        "question": question,
        "label": label or question,
        "style": style,
        "url": f"{reverse('ai_chat')}?{urlencode(query)}",
    }


@register.inclusion_tag("ai/partials/ask_about.html", takes_context=True)
def ask_about(context):
    return {
        "dock": context.get("dock"),
        "nav": context.get("nav"),
        "questions": toolsets.PAGE_QUESTIONS.get(_page(context), ()),
    }


@register.inclusion_tag("ai/partials/ask_box.html", takes_context=True)
def ask_box(context, questions=()):
    """It says so when the AI can't answer (`health.trouble`), and leaves the questions out."""
    trouble = health.trouble(context["request"].user) if context.get("dock") else None
    if trouble and trouble.stops:
        questions = ()
    return {
        "trouble": trouble,
        "dock": context.get("dock"),
        "nav": context.get("nav"),
        "page": _page(context),
        "csrf_token": context.get("csrf_token"),
        "questions": questions,
        "max_question": MAX_QUESTION,
    }
