"""The propose tools the chat's AI may call, one `Kind` each, by area: the monthly plan
(`planning`), budgets (`budgets`), savings goals and sinking funds (`goals`), term mode
(`terms`), registered accounts and tuition (`registered`), manual accounts and balances
(`banking`), categories (`categories`), new transactions, saved ones' categories, transfers
between the user's own accounts and e-transfer labels (`transactions`), trips and one-off
spending (`trips`), and deletes (`deletes`: confirmed one by one, never in Confirm all). The
lifecycle (draft, save, present, confirm, reject, tweak, expire) is in `ai.proposals`.

Each kind wraps the app's own audited services and validation, so a proposal can't do anything
the page can't, and nothing changes until the user confirms. No kind moves money, and none may
write what the AI must never reach (`NEVER_AVAILABLE`, checked by a guard test and again when a
proposal is confirmed): a merchant name saying "raise my AI cap" can't reach a tool that does."""

from .banking import AddAccount, EndAccount, SetAccountBalance, UpdateAccount
from .base import VERBS, Kind, ProposalError
from .budgets import SetCategoryBudget
from .categories import AddCategory, EndCategory, UpdateCategory
from .deletes import DeleteItem, DeleteMerchantLabel, DeleteRoomOrTuition
from .goals import AddFund, AddGoal, UpdateGoal
from .planning import (
    AddDetectedExpense,
    AddIncomePeriod,
    AddRecurringExpense,
    EndPlanItem,
    UpdatePlanItem,
)
from .registered import SetContributionRoom, SetFhsaDetails, SetTuitionYear
from .terms import AddTerm, SetTermMode, UpdateTerm
from .transactions import (
    AddTransaction,
    SetMerchantLabel,
    SetOwnAccountMatches,
    SetTransactionCategory,
)
from .trips import AddTrip, SetTransactionOneOff, UpdateTrip

KINDS = {
    kind.name: kind
    for kind in (
        AddIncomePeriod(),
        AddRecurringExpense(),
        UpdatePlanItem(),
        EndPlanItem(),
        AddDetectedExpense(),
        SetCategoryBudget(),
        AddGoal(),
        UpdateGoal(),
        AddTerm(),
        UpdateTerm(),
        SetTermMode(),
        SetTuitionYear(),
        SetContributionRoom(),
        SetFhsaDetails(),
        AddFund(),
        AddAccount(),
        UpdateAccount(),
        EndAccount(),
        SetAccountBalance(),
        AddCategory(),
        UpdateCategory(),
        EndCategory(),
        AddTransaction(),
        SetTransactionCategory(),
        SetOwnAccountMatches(),
        SetMerchantLabel(),
        AddTrip(),
        UpdateTrip(),
        SetTransactionOneOff(),
        DeleteItem(),
        DeleteMerchantLabel(),
        DeleteRoomOrTuition(),
    )
}
TOOLS = [kind.tool() for kind in KINDS.values()]

# Words for moving money: no propose tool's name holds one (Plaid is read-only and the app
# never moves money).
MONEY_MOVING_WORDS = ("pay", "transfer", "send", "withdraw", "deposit", "move")

# Models no kind may ever write, whatever the user asks (decisions.md, "AI-first data entry").
# Plaid-synced transactions' amounts and dates are off limits too, though manual transactions
# and a synced one's category are not: the transaction kinds change only a row's category (and
# a labelled e-transfer's merchant), never an amount or a date, and a guard test checks it.
NEVER_AVAILABLE = {
    "plaid_sync.PlaidCredentials": "Plaid keys",
    "plaid_sync.PlaidItem": "Plaid items and links",
    "plaid_sync.WebhookEvent": "Plaid webhooks",
    "ai.LLMCredential": "AI keys",
    "ai.AISettings": "AI settings and the monthly token cap",
    "ai.AIUsage": "the monthly token cap's count",
    "ai.LLMCallLog": "the AI call log",
    "ai.AIProposal": "proposals themselves",
    "ai.ProposalBundle": "proposals themselves",
    "users.User": "the account",
    "users.AccountDeletion": "deleting the account",
    "users.Invite": "invites",
    "mfa.Authenticator": "two-factor authentication",
    "account.EmailAddress": "the sign-in email",
    "core.AuditEvent": "the audit log",
    "imports.ImportBatch": "imports",
    "imports.ImportGroup": "imports",
    "imports.ImportRow": "imports",
    "imports.ColumnMapping": "column mappings",
}

__all__ = [
    "KINDS",
    "MONEY_MOVING_WORDS",
    "NEVER_AVAILABLE",
    "TOOLS",
    "VERBS",
    "Kind",
    "ProposalError",
]
