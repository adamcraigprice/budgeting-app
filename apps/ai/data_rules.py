"""What the AI may and may never see, word for word as approved (decisions.md, "AI data rules
wording"). The AI settings page shows these exactly, and a test checks that decisions.md holds the
same lines."""

ALLOWED = (
    "Transactions: date, cleaned merchant name, amount and category.",
    "Totals and budgets: spending by category and period, budget progress, income and expenses.",
    "Accounts: type (chequing, credit card, TFSA, …), currency and balance, but never names or "
    "numbers.",
    "Your financial profile: goals, income periods, planned expenses and preferences you've "
    "entered.",
    "The messages you type in the AI chat.",
)

NEVER = (
    "Account, card, transit or institution numbers.",
    "Names, addresses, emails or phone numbers. Don't type them in chat either; a message that "
    "contains one is blocked.",
    "Plaid tokens or any API keys.",
    "Statement files, or their headers and footers.",
)

# Shown with the lists (decisions.md, "Only LLM providers that don't train on prompts").
NO_TRAINING = (
    "Only providers whose terms say they don't train on your prompts are offered: Groq, "
    "Cloudflare Workers AI, the Anthropic API and OpenCode Go, where only the models OpenCode "
    "lists with zero data retention are offered. A provider, plan or model that allows "
    "training on prompts is never added, and their terms are checked again whenever they "
    "change."
)
