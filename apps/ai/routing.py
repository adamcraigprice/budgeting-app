"""Which model each AI task uses. Every task has a size; each provider has a default model per
size, and a user may pick any offered model of a provider they hold a key for, per task
(`AISettings.task_models`). The gateway resolves a task through `resolve()`.

Each task also caps the output tokens of one request (`max_tokens`); a caller may ask for
less, never more. Reasoning models (GPT-OSS, Claude) spend part of it thinking, so the caps leave
room for that. A task may cap one provider lower (`provider_max_tokens`): Groq charges a call its
whole max_tokens against the minute's tokens up front, so the chat asks Groq for 1,200, not
4,000 (decisions.md, "AI rate limits: pacing").

The model IDs are the providers' own. Groq's were checked against its live model list
(2026-10-24); Anthropic's against its models overview; Cloudflare's against its live list
(2026-11-18: Llama 3.1 8B fast was gone, so the small default is GPT-OSS 20B, Groq's
weights). OpenCode Go's are the bare IDs its docs use (the "opencode-go/" prefix is
OpenCode's config form, not part of the API's model ID), not yet checked live, and offered only
where its Go page says 0 days of retention (decisions.md, "OpenCode Go, zero-retention models
only"). `manage.py check_ai_models --email <you>` compares these IDs with each provider's live
list using your own saved keys (decisions.md, "LLM gateway").
"""

from dataclasses import dataclass

LARGE = "large"
SMALL = "small"

GROQ = "groq"
CLOUDFLARE = "cloudflare"
ANTHROPIC = "anthropic"
OPENCODE_GO = "opencode_go"


@dataclass(frozen=True)
class Task:
    key: str
    label: str
    size: str
    max_tokens: int
    # (provider, cap) pairs where this task's cap is lower than `max_tokens`.
    provider_max_tokens: tuple = ()

    def cap_for(self, provider=None):
        return dict(self.provider_max_tokens).get(provider, self.max_tokens)


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    size: str


GROQ_CHAT_MAX_TOKENS = 1200

TASKS = (
    Task("categorize", "Category suggestions", SMALL, 2000),
    Task("merchant_names", "Tidier merchant names", SMALL, 2000),
    Task("chat", "Chat answers", LARGE, 4000, ((GROQ, GROQ_CHAT_MAX_TOKENS),)),
    Task("proposals", "Proposals from chat", LARGE, 4000),
    Task("scenarios", "Scenarios", LARGE, 3000),
    Task("summaries", "Check-ins and monthly summaries", LARGE, 3000),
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
    ),
    ANTHROPIC: (
        Model("claude-opus-5-5", "Claude Opus 5.5", LARGE),
        Model("claude-sonnet-5-5", "Claude Sonnet 5.5", LARGE),
        Model("claude-haiku-5-5", "Claude Haiku 5.5", SMALL),
    ),
    # Only models OpenCode's Go page lists with 0 days of retention (read 2026-12-22). Left
    # out on purpose: models kept 30 days or more or used for training (Claude Haiku, the GPT
    # and Grok models, Gemini, Muse Ember, Beam Contributor, the free models), DeepSeek (its
    # zero-retention agreement is renewed month to month), the "-fast" variants (not in the
    # retention table) and LongCat (needs a region setting in the OpenCode workspace).
    OPENCODE_GO: (
        Model("glm-5.4", "GLM-5.4", LARGE),
        Model("kimi-k3", "Kimi K3", LARGE),
        Model("qwen4-max", "Qwen4 Max", LARGE),
        Model("minimax-m4", "MiniMax M4", LARGE),
        Model("glm-5.3-flash", "GLM-5.3 Flash", SMALL),
        Model("minimax-m3.1-flash", "MiniMax M3.1 Flash", SMALL),
    ),
}

DEFAULTS = {
    GROQ: {LARGE: "openai/gpt-oss-120b", SMALL: "openai/gpt-oss-20b"},
    CLOUDFLARE: {LARGE: "@cf/openai/gpt-oss-120b", SMALL: "@cf/openai/gpt-oss-20b"},
    ANTHROPIC: {LARGE: "claude-opus-5-5", SMALL: "claude-haiku-5-5"},
    OPENCODE_GO: {LARGE: "glm-5.4", SMALL: "glm-5.3-flash"},
}


# Each user's monthly token budget (input + output) unless they set their own on the AI
# activity page, and the range they may pick from.
DEFAULT_MONTHLY_TOKEN_CAP = 1_000_000
MIN_MONTHLY_TOKEN_CAP = 10_000
MAX_MONTHLY_TOKEN_CAP = 20_000_000


def all_model_ids(provider):
    return {model.id for model in MODELS[provider]}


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


def max_tokens(task_key, requested=None, provider=None):
    """The output-token cap for one request of this task on `provider`: the caller's ask,
    never above the task's own cap (for that provider)."""
    cap = TASKS_BY_KEY[task_key].cap_for(provider)
    return cap if requested is None else max(1, min(int(requested), cap))


# Reasoning efforts a caller may ask for, and the (provider, model) pairs that take one.
# Groq and Cloudflare take `reasoning_effort` (low/medium/high) for their GPT-OSS models
# (checked live: "low" cut a short answer's reasoning from 68 to 37 tokens on Groq, and from
# 59 to 19 on Cloudflare's gpt-oss-120b, 2026-11-18). Claude doesn't reason unless asked to,
# so it isn't sent one.
REASONING_EFFORTS = ("low", "medium", "high")


def reasoning_effort(provider, model_id, requested):
    """The effort to send for this model: the caller's ask where the provider takes one, else
    "" (the provider's default)."""
    if requested not in REASONING_EFFORTS:
        return ""
    if provider == GROQ and model_id.startswith("openai/gpt-oss-"):
        return requested
    if provider == CLOUDFLARE and model_id.startswith("@cf/openai/gpt-oss-"):
        return requested
    return ""


def default_model(provider, task_key):
    return DEFAULTS[provider][TASKS_BY_KEY[task_key].size]


# Interactive tasks go first to the faster provider when the user's default is Groq, they hold
# a working key for it and didn't pick a model for the task: Groq's free tier allows 8,000
# tokens a minute, so a chat turn of 2-4 calls waited 30-110s for it, while Cloudflare answered
# in about 2.3s a call with no minute's limit (live, 2026-11-18). Same weights, and Groq takes
# over when Cloudflare's day is used up (the fallback). Background tasks (suggestions,
# summaries) stay on Groq so they don't use up Cloudflare's day.
FAST_FIRST = {"chat": CLOUDFLARE, "proposals": CLOUDFLARE}


def pick(provider, task_models, task_key, connected):
    """(provider, model id) for a task given the providers the user holds a working key for:
    `resolve`, except an interactive task without a pick goes to FAST_FIRST's provider when
    the default is Groq and that key is connected."""
    fast = FAST_FIRST.get(task_key)
    if (
        provider == GROQ
        and fast in connected
        and parse_choice(task_models.get(task_key, "")) is None
    ):
        return fast, default_model(fast, task_key)
    return resolve(provider, task_models, task_key)


def resolve(provider, task_models, task_key):
    """(provider, model id) for a task: the user's pick when it's still offered and its provider
    is one of theirs (the caller checks the key), else the default provider's model for the
    task's size."""
    picked = parse_choice(task_models.get(task_key, ""))
    return picked or (provider, default_model(provider, task_key))


# Provider fallback (decisions.md, "Provider fallback on a daily limit"): when a call is refused
# for a daily limit, it goes once to the other free provider, with the same weights where both
# serve them. Anthropic and OpenCode Go (paid) are never a fallback, and never fall back.
FALLBACKS = {GROQ: CLOUDFLARE, CLOUDFLARE: GROQ}
SAME_WEIGHTS = (
    ("openai/gpt-oss-120b", "@cf/openai/gpt-oss-120b"),
    ("openai/gpt-oss-20b", "@cf/openai/gpt-oss-20b"),
)


def model_size(provider, model_id):
    for model in MODELS.get(provider, ()):
        if model.id == model_id:
            return model.size
    return None


def fallback(provider, model_id, task_key):
    """(provider, model id) to retry a daily-limited call on: the other free provider's model
    with the same weights, else its default for the model's size (the task's when the model
    isn't an offered one). None for a provider without a fallback."""
    other = FALLBACKS.get(provider)
    if other is None:
        return None
    for groq_id, cloudflare_id in SAME_WEIGHTS:
        pair = {GROQ: groq_id, CLOUDFLARE: cloudflare_id}
        if pair[provider] == model_id:
            return other, pair[other]
    size = model_size(provider, model_id) or TASKS_BY_KEY[task_key].size
    return other, DEFAULTS[other][size]
