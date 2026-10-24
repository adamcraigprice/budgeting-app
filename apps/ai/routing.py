"""Which model each AI task uses. Every task has a size; each provider has a default model per
size, and a user may pick any offered model of a provider they hold a key for, per task
(`AISettings.task_models`). The gateway resolves a task through `resolve()`.

The model IDs are the providers' own. Groq's were checked against its live model list on
2026-10-24; Cloudflare's and Anthropic's come from their documentation until the gateway task
checks them live (decisions.md).
"""

from dataclasses import dataclass

LARGE = "large"
SMALL = "small"

GROQ = "groq"
CLOUDFLARE = "cloudflare"
ANTHROPIC = "anthropic"


@dataclass(frozen=True)
class Task:
    key: str
    label: str
    size: str


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    size: str


TASKS = (
    Task("categorize", "Category suggestions", SMALL),
    Task("merchant_names", "Tidier merchant names", SMALL),
    Task("chat", "Chat answers", LARGE),
    Task("proposals", "Proposals from chat", LARGE),
    Task("scenarios", "Scenarios", LARGE),
    Task("summaries", "Check-ins and monthly summaries", LARGE),
)
TASKS_BY_KEY = {task.key: task for task in TASKS}

MODELS = {
    GROQ: (
        Model("openai/gpt-oss-120b", "GPT-OSS 120B", LARGE),
        Model("qwen/qwen3.8-27b", "Qwen3.8 27B", LARGE),
        Model("openai/gpt-oss-20b", "GPT-OSS 20B", SMALL),
    ),
    CLOUDFLARE: (
        Model("@cf/openai/gpt-oss-120b", "GPT-OSS 120B", LARGE),
        Model("@cf/meta/llama-3.3-70b-instruct-fp8-fast", "Llama 3.3 70B Instruct (fast)", LARGE),
        Model("@cf/openai/gpt-oss-20b", "GPT-OSS 20B", SMALL),
        Model("@cf/meta/llama-3.1-8b-instruct-fast", "Llama 3.1 8B Instruct (fast)", SMALL),
    ),
    ANTHROPIC: (
        Model("claude-opus-5-5", "Claude Opus 5.5", LARGE),
        Model("claude-sonnet-5-5", "Claude Sonnet 5.5", LARGE),
        Model("claude-haiku-5-5", "Claude Haiku 5.5", SMALL),
    ),
}

DEFAULTS = {
    GROQ: {LARGE: "openai/gpt-oss-120b", SMALL: "openai/gpt-oss-20b"},
    CLOUDFLARE: {LARGE: "@cf/openai/gpt-oss-120b", SMALL: "@cf/meta/llama-3.1-8b-instruct-fast"},
    ANTHROPIC: {LARGE: "claude-opus-5-5", SMALL: "claude-haiku-5-5"},
}


def choice_value(provider, model_id):
    """How a per-task pick is stored: "provider:model id" (model IDs may contain "/" and "@")."""
    return f"{provider}:{model_id}"


def parse_choice(value):
    """(provider, model id) for a stored pick, or None when it isn't an offered model."""
    provider, _, model_id = value.partition(":")
    if any(model.id == model_id for model in MODELS.get(provider, ())):
        return provider, model_id
    return None


def model_label(provider, model_id):
    for model in MODELS.get(provider, ()):
        if model.id == model_id:
            return model.label
    return model_id


def default_model(provider, task_key):
    return DEFAULTS[provider][TASKS_BY_KEY[task_key].size]


def resolve(provider, task_models, task_key):
    """(provider, model id) for a task: the user's pick when it's still offered and its provider
    is one of theirs (the caller checks the key), else the default provider's model for the
    task's size."""
    picked = parse_choice(task_models.get(task_key, ""))
    return picked or (provider, default_model(provider, task_key))
