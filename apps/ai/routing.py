"""Which model each AI task uses: the best one the user's key offers, for every task, unless
they picked another for it on the Advanced page (`AISettings.task_models`; decisions.md, "The best
model your key offers, for every task"). `MODELS` ranks each provider's models, best first, and
`offered` is what the key's own model list had when it was saved (`LLMCredential.offered_models`),
so a model the key can't use is never the default. The gateway resolves a task through `pick()`.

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
    max_tokens: int
    # What the task does, in the Advanced page's words. Blank: no call uses the task yet, so the
    # page doesn't offer a choice that would do nothing.
    hint: str = ""
    # (provider, cap) pairs where this task's cap is lower than `max_tokens`.
    provider_max_tokens: tuple = ()

    def cap_for(self, provider=None):
        return dict(self.provider_max_tokens).get(provider, self.max_tokens)


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    size: str


# Room for a chat answer or a summary from a model that thinks first (THINKS_UNASKED): 4,000 cut
# answers off mid-sentence, and only the tokens used are charged. Much more than this wouldn't
# arrive within the providers' timeout.
THINKING_MAX_TOKENS = 6000
WORKERS_AI_CHAT_MAX_TOKENS = 4000
GROQ_CHAT_MAX_TOKENS = 1200
# The quick jobs' cap: room to think for a big model that does (THINKS_UNASKED), and the size
# their batches were measured at on Groq.
QUICK_MAX_TOKENS = 4000
GROQ_QUICK_MAX_TOKENS = 2000

TASKS = (
    Task(
        "chat",
        "Chat answers",
        THINKING_MAX_TOKENS,
        "Your questions, and the changes it suggests.",
        ((GROQ, GROQ_CHAT_MAX_TOKENS), (CLOUDFLARE, WORKERS_AI_CHAT_MAX_TOKENS)),
    ),
    Task(
        "categorize",
        "Category suggestions",
        QUICK_MAX_TOKENS,
        "A quick job a lighter model does well.",
        ((GROQ, GROQ_QUICK_MAX_TOKENS),),
    ),
    Task(
        "merchant_names",
        "Tidier merchant names",
        QUICK_MAX_TOKENS,
        "A quick job. On the same model as categories, both are asked in one go.",
        ((GROQ, GROQ_QUICK_MAX_TOKENS),),
    ),
    Task(
        "summaries",
        "Check-ins and monthly summaries",
        THINKING_MAX_TOKENS,
        "The words around the numbers.",
    ),
    Task("proposals", "Proposals from chat", 4000),
    Task("scenarios", "Scenarios", 3000),
)
# The tasks a user may pick a model for.
PICKABLE = tuple(task for task in TASKS if task.hint)
TASKS_BY_KEY = {task.key: task for task in TASKS}

# Best first: the first one a key offers runs every task the user hasn't picked a model for.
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

# Each user's monthly token budget (input + output) unless they set their own on the AI
# activity page, and the range they may pick from.
DEFAULT_MONTHLY_TOKEN_CAP = 3_000_000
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


# Providers whose models may think before answering without taking an effort from us
# (`reasoning_effort`). A caller sizes max_tokens to its answer because Groq charges the whole
# cap up front; here that size would cut the answer off mid-thought, and only tokens used are
# charged, so the task's own cap applies.
THINKS_UNASKED = (ANTHROPIC, OPENCODE_GO)


def max_tokens(task_key, requested=None, provider=None):
    """The output-token cap for one request of this task on `provider`: the caller's ask,
    never above the task's own cap (for that provider)."""
    cap = TASKS_BY_KEY[task_key].cap_for(provider)
    if requested is None or provider in THINKS_UNASKED:
        return cap
    return max(1, min(int(requested), cap))


# Reasoning efforts a caller may ask for, and the (provider, model) pairs that take one.
# Groq and Cloudflare take `reasoning_effort` (low/medium/high) for their GPT-OSS models
# (checked live: "low" cut a short answer's reasoning from 68 to 37 tokens on Groq, and from
# 59 to 19 on Cloudflare's gpt-oss-120b, 2026-11-18). The others aren't sent one.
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


def usable_models(provider, offered=None):
    """The provider's models this key can use, best first: those in `offered` (model IDs), or
    all of them when that isn't known or names none of the app's."""
    found = [model for model in MODELS[provider] if model.id in (offered or ())]
    return found or list(MODELS[provider])


def best_model(provider, offered=None):
    """The ID of the best model this key can use."""
    return usable_models(provider, offered)[0].id


# Interactive tasks go first to the faster provider when the user's default is Groq, they hold
# a working key for it and didn't pick a model for the task: Groq's free tier allows 8,000
# tokens a minute, so a chat turn of 2-4 calls waited 30-110s for it, while Cloudflare answered
# in about 2.3s a call with no minute's limit (live, 2026-11-18). Same weights, and Groq takes
# over when Cloudflare's day is used up (the fallback). Background tasks (suggestions,
# summaries) stay on Groq so they don't use up Cloudflare's day.
FAST_FIRST = {"chat": CLOUDFLARE, "proposals": CLOUDFLARE}


def pick(provider, task_models, task_key, connected):
    """(provider, model id) for a task. `connected`: the providers the user holds a working key
    for, each with the model IDs that key offers (None: not known), as
    `services.connected_models` gives them. The user's own pick wins while its key works and
    offers it. Otherwise it's the best model of the default provider, except that an
    interactive task goes to FAST_FIRST's provider when the default is Groq and that key is
    connected."""
    picked = parse_choice(task_models.get(task_key, ""))
    if picked and picked[0] in connected:
        usable = {model.id for model in usable_models(picked[0], connected[picked[0]])}
        if picked[1] in usable:
            return picked
    fast = FAST_FIRST.get(task_key)
    if provider == GROQ and fast in connected:
        return fast, best_model(fast, connected[fast])
    return provider, best_model(provider, connected.get(provider))


# Provider fallback (decisions.md, "Provider fallback on a daily limit"): when a call is refused
# for a daily limit, it goes once to the other free provider, with the same weights where both
# serve them. Anthropic and OpenCode Go (paid) are never a fallback, and never fall back.
FALLBACKS = {GROQ: CLOUDFLARE, CLOUDFLARE: GROQ}
SAME_WEIGHTS = (
    ("openai/gpt-oss-120b", "@cf/openai/gpt-oss-120b"),
    ("openai/gpt-oss-20b", "@cf/openai/gpt-oss-20b"),
)


def fallback(provider, model_id, connected):
    """(provider, model id) to retry a daily-limited call on: the other free provider's model
    with the same weights when that key offers it, else the best it does. None for a provider
    without a fallback, or without a working key for it (`connected`, as `pick` takes it)."""
    other = FALLBACKS.get(provider)
    if other is None or other not in connected:
        return None
    usable = {model.id for model in usable_models(other, connected[other])}
    for groq_id, cloudflare_id in SAME_WEIGHTS:
        pair = {GROQ: groq_id, CLOUDFLARE: cloudflare_id}
        if pair[provider] == model_id and pair[other] in usable:
            return other, pair[other]
    return other, best_model(other, connected[other])
