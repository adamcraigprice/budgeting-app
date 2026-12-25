"""What the AI settings page says about a user's keys: which one the AI uses, what each one runs,
and which tasks the user picked a model for. Worked out from `routing.pick`, the same choice the
gateway makes, so the page can't say one thing and the calls do another."""

from collections import OrderedDict
from dataclasses import dataclass, field

from . import routing, services
from .models import CredentialStatus, LLMCredential, Provider


def label(provider):
    return Provider(provider).label


def listed(words):
    """ "a", "a and b", "a, b and c"."""
    words = list(words)
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _lower(text):
    return text[:1].lower() + text[1:]


@dataclass
class Row:
    """One saved key as the settings page lists it."""

    credential: LLMCredential
    provider: str
    label: str
    working: bool
    in_use: bool  # AI is on and this is the default key
    does: str  # one sentence: what the AI does with it
    can_use: bool  # the "Use this key" button makes sense


@dataclass
class Overview:
    settings: object
    rows: list
    addable: list  # providers with no key saved: [{"provider", "label", "article"}]
    picks: list  # tasks with a model of their own: [{"label", "model", "provider"}]
    ignored: list  # labels of tasks whose picked model isn't available, so it's automatic
    broken: bool  # AI is on but the key in use has stopped working
    model: str = ""  # the model that answers the chat, when AI is on
    answers: str = ""  # whose key the chat uses, when AI is on
    connected: dict = field(default_factory=dict)


def tasks(current, connected):
    """{task: (provider, model id)} for every task a user may pick a model for."""
    return {
        task: routing.pick(current.provider, current.task_models, task.key, connected)
        for task in routing.PICKABLE
    }


def automatic(current, connected):
    """{task key: (provider, model id)} with no picks: what "Automatic" means right now."""
    return {
        task.key: routing.pick(current.provider, {}, task.key, connected)
        for task in routing.PICKABLE
    }


def picked(current, chosen):
    """The tasks running on a model the user picked themselves."""
    return [
        task
        for task, (provider, model_id) in chosen.items()
        if current.task_models.get(task.key) == routing.choice_value(provider, model_id)
    ]


def _runs(provider, chosen):
    """What `provider` runs: "Runs everything with GLM-5.4.", or its tasks by model."""
    by_model = OrderedDict()
    for task, (other, model_id) in chosen.items():
        if other == provider:
            by_model.setdefault(model_id, []).append(_lower(task.label))
    if not by_model:
        return ""
    names = [(routing.model_label(provider, model_id), jobs) for model_id, jobs in by_model.items()]
    if len(names) == 1 and len(names[0][1]) == len(chosen):
        return f"Runs everything with {names[0][0]}."
    parts = [f"{listed(jobs)} with {name}" for name, jobs in names]
    return f"Runs {'; '.join(parts)}."


def does(provider, current, connected, chosen):
    """What the AI does with this saved key, in one sentence."""
    if provider not in connected:
        refused = f"{label(provider)} no longer accepts this key"
        jobs = [_lower(task.label) for task, (other, _) in chosen.items() if other == provider]
        if current.enabled and jobs:
            return f"{refused}, so {listed(jobs)} wait. Replace it."
        return f"{refused}. Replace it."
    if not current.enabled:
        return "Saved. Nothing is sent to it while AI is off."
    runs = _runs(provider, chosen)
    if runs:
        return runs
    if routing.FALLBACKS.get(current.provider) == provider and current.provider in connected:
        return f"Takes over when {label(current.provider)}'s daily limit runs out."
    return "Saved, not in use."


def overview(user):
    current = services.settings_for(user)
    saved = {c.provider: c for c in LLMCredential.objects.for_user(user)}
    connected = services.connected_models(user)
    chosen = tasks(current, connected)
    mine = picked(current, chosen)
    # The key in use first, then the others in the providers' own order.
    order = sorted((p for p in Provider.values if p in saved), key=lambda p: p != current.provider)
    # The chat may answer with another key than the default provider's (`routing.pick`).
    chat_provider, chat_model = chosen[routing.TASKS_BY_KEY["chat"]]
    return Overview(
        settings=current,
        rows=[
            Row(
                credential=saved[provider],
                provider=provider,
                label=label(provider),
                working=saved[provider].status == CredentialStatus.CONNECTED,
                in_use=current.enabled and provider == current.provider,
                does=does(provider, current, connected, chosen),
                can_use=provider in connected
                and not (current.enabled and provider == current.provider),
            )
            for provider in order
        ],
        addable=[
            {"provider": p, "label": label(p), "article": services.a_key_from(p)}
            for p in Provider.values
            if p not in saved
        ],
        picks=[
            {
                "label": task.label,
                "model": routing.model_label(*chosen[task]),
                "provider": label(chosen[task][0]),
            }
            for task in mine
        ],
        ignored=[
            task.label
            for task in routing.PICKABLE
            if current.task_models.get(task.key) and task not in mine
        ],
        broken=current.enabled and chat_provider not in connected,
        model=routing.model_label(chat_provider, chat_model) if current.enabled else "",
        answers=label(chat_provider) if current.enabled else "",
        connected=connected,
    )


def answering(user, current=None):
    """ "GLM-5.4 on OpenCode Go": the model the chat answers with, for the line under its box.
    Blank while AI is off or its key isn't working."""
    current = current or services.settings_for(user)
    connected = services.connected_models(user)
    if not current.enabled:
        return ""
    provider, model_id = routing.pick(current.provider, current.task_models, "chat", connected)
    if provider not in connected:
        return ""
    return f"{routing.model_label(provider, model_id)} on {label(provider)}"
