"""Every URL is either checked against cross-user access or exempted with a reason.

A new route with neither fails `test_every_route_has_a_case_or_an_exemption`. A case creates an
object for user A, checks A can open the URL (so a 404 can't come from a broken route), then
has user B read and post to it: B must get 404 or 403 (405 for a post to a read-only view) and
A's object must be unchanged.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from django.forms.models import model_to_dict
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.users.models import User


@dataclass
class Case:
    make: Callable  # (owner) -> the owned object the URL points at
    kwargs: Callable = lambda obj: {"pk": obj.pk}  # noqa: E731
    post_data: dict = field(default_factory=dict)  # a valid-looking write from user B


def make_account(owner):
    from apps.banking.models import Account

    return Account.objects.create(user=owner, name="Chequing", type="chequing")


def make_tfsa(owner):
    from apps.banking.models import Account

    return Account.objects.create(user=owner, name="TFSA", type="tfsa")


def make_balance(owner):
    from apps.banking.models import BalanceSnapshot

    account = make_account(owner)
    return BalanceSnapshot.objects.create(
        user=owner, account=account, date="2026-10-01", balance="10.00"
    )


def make_category(owner):
    from apps.transactions.models import Category

    return Category.objects.create(user=owner, name="Owner's category")


def make_transaction(owner):
    from apps.transactions.models import Transaction

    return Transaction.objects.create(
        user=owner,
        account=make_account(owner),
        date="2026-10-01",
        amount="-12.50",
        merchant_name="Pizza Nova",
        kind="expense",
    )


def make_tfsa_deposit(owner):
    from apps.banking.models import Account
    from apps.transactions.models import Transaction

    return Transaction.objects.create(
        user=owner,
        account=Account.objects.create(user=owner, name="TFSA", type="tfsa"),
        date="2026-10-01",
        amount="500.00",
        merchant_name="Deposit",
        kind="income",
    )


def make_room(owner):
    from apps.planning.models import ContributionRoom

    return ContributionRoom.objects.create(user=owner, kind="tfsa", year=2026, room="7000.00")


def make_e_transfer(owner):
    from apps.transactions.labels import counterparty_hash
    from apps.transactions.models import Transaction

    raw = "INTERAC E-TRANSFER SENT JANE EXAMPLE"
    return Transaction.objects.create(
        user=owner,
        account=make_account(owner),
        date="2026-10-01",
        amount="-1500.00",
        merchant_name="E-transfer (sent)",
        raw_description=raw,
        counterparty_hash=counterparty_hash(raw),
        kind="expense",
        source="import",
    )


def make_label(owner):
    from apps.transactions.models import MerchantLabel

    return MerchantLabel.objects.create(
        user=owner, counterparty_hash=make_e_transfer(owner).counterparty_hash, label="Rent"
    )


def make_budget(owner):
    from apps.budgets.models import Budget

    return Budget.objects.create(user=owner, category=make_category(owner), amount="250.00")


def make_fund(owner):
    from apps.budgets.models import SinkingFund

    return SinkingFund.objects.create(
        user=owner, name="Owner's trip", target_amount="1200.00", target_date="2027-06-30"
    )


def make_goal(owner):
    from apps.budgets.models import FundKind, SinkingFund

    return SinkingFund.objects.create(
        user=owner,
        kind=FundKind.GOAL,
        name="Owner's car",
        target_amount="10000.00",
        target_date="2027-08-31",
    )


FUND_POST = {
    "name": "taken",
    "target_amount": "1",
    "target_date": "2027-01-01",
    "frequency": "once",
}


def make_income(owner):
    from apps.planning.models import IncomePeriod

    return IncomePeriod.objects.create(user=owner, label="Owner's job", amount="2000.00")


def make_tuition(owner):
    from apps.planning.models import TuitionYear

    return TuitionYear.objects.create(user=owner, year=2026, tuition="6000.00")


def make_term(owner):
    from apps.planning.models import Term

    return Term.objects.create(
        user=owner,
        kind="school",
        name="Owner's term",
        start_date="2027-01-05",
        end_date="2027-04-24",
    )


def make_trip(owner):
    from apps.planning.models import Trip

    return Trip.objects.create(
        user=owner, name="Owner's trip", start_date="2026-07-01", end_date="2026-07-10"
    )


def make_recurring_expense(owner):
    from apps.planning.models import RecurringExpense

    return RecurringExpense.objects.create(user=owner, label="Owner's rent", amount="795.00")


def make_dismissal(owner):
    from apps.planning.models import RecurringDismissal

    return RecurringDismissal.objects.create(
        user=owner, merchant_key="netflix", merchant_name="Netflix"
    )


def make_group(owner):
    from apps.imports.models import ImportGroup

    return ImportGroup.objects.create(user=owner)


def make_batch(owner):
    from apps.imports.models import ImportBatch

    return ImportBatch.objects.create(
        user=owner,
        group=make_group(owner),
        account=make_account(owner),
        parser="bmo_bank",
        file_sha256="0" * 64,
    )


def make_mapping(owner):
    from apps.imports.models import ColumnMapping

    mapping = ColumnMapping(
        user=owner,
        header_hash="0" * 64,
        column_count=3,
        date_column=0,
        date_format="%Y-%m-%d",
        description_column=1,
        amount_style="negative_out",
        amount_column=2,
    )
    mapping.names = ["Date", "Details", "Amount"]
    mapping.save()
    return mapping


MAPPING_POST = {
    "map-date_column": "1",
    "map-date_format": "%Y%m%d",
    "map-description_column": "0",
    "map-amount_style": "positive_out",
    "map-amount_column": "2",
}


def make_group_with_batch(owner):
    return make_batch(owner).group


def make_committed_batch(owner):
    batch = make_batch(owner)
    batch.status = "committed"
    batch.save()
    return batch


def make_plaid_credentials(owner):
    from django.utils import timezone

    from apps.plaid_sync.models import PlaidCredentials

    return PlaidCredentials.objects.create(
        user=owner,
        environment="sandbox",
        client_id="aaaaaaaaaaaaaaaaaaaa1234",
        secret="ssssssssssssssssssssssssssabcd",
        status="connected",
        validated_at=timezone.now(),
    )


def make_llm_credential(owner):
    from django.utils import timezone

    from apps.ai.models import LLMCredential

    return LLMCredential.objects.create(
        user=owner, provider="groq", api_key="gsk_" + "a" * 48 + "1234", validated_at=timezone.now()
    )


def make_plaid_item(owner):
    from apps.plaid_sync.models import PlaidItem

    credentials = make_plaid_credentials(owner)
    return PlaidItem.objects.create(
        user=owner,
        credentials=credentials,
        item_id=f"item-{credentials.pk}",
        access_token="access-sandbox-owner",
        institution_name="Owner's bank",
    )


def make_suggestion(owner):
    from apps.ai.models import Suggestion

    transaction = make_transaction(owner)
    return Suggestion.objects.create(
        user=owner,
        transaction=transaction,
        category=make_category(owner),
        merchant_name="Pizza Nova Express",
    )


def make_alias(owner):
    from apps.transactions.models import MerchantAlias

    return MerchantAlias.objects.create(user=owner, merchant_key="amzn mktp", name="Amazon")


def make_pending_turn(owner):
    from django.utils import timezone

    from apps.ai.models import PendingTurn

    return PendingTurn.objects.create(
        user=owner,
        conversation=make_conversation(owner),
        question="Owner's waiting question",
        state="{}",
        resume_at=timezone.now(),
    )


def make_conversation(owner):
    from apps.ai.models import ChatMessage, Conversation

    conversation = Conversation.objects.create(user=owner, title="Owner's question")
    ChatMessage.objects.create(
        user=owner, conversation=conversation, role="user", content="Owner's question"
    )
    return conversation


def make_proposal(owner):
    import json

    from apps.ai.models import AIProposal, ProposalBundle

    conversation = make_conversation(owner)
    bundle = ProposalBundle.objects.create(user=owner, conversation=conversation)
    return AIProposal.objects.create(
        user=owner,
        bundle=bundle,
        conversation=conversation,
        tool="add_recurring_expense",
        summary="Add the expense “Owner's rent”: $795.00 monthly",
        args=json.dumps(
            {
                "label": "Owner's rent",
                "amount": "795.00",
                "frequency": "monthly",
                "start_date": "2027-01-01",
                "end_date": None,
                "category": None,
                "is_subscription": False,
            }
        ),
        preview=json.dumps({"rows": [], "months": [], "notes": []}),
    )


def make_proposal_bundle(owner):
    return make_proposal(owner).bundle


def make_checkin(owner):
    """Already read, so the owner opening it changes nothing the checker compares."""
    from django.utils import timezone

    from apps.insights.models import CheckIn

    return CheckIn.objects.create(
        user=owner,
        kind="weekly",
        period_start="2026-10-19",
        period_end="2026-10-25",
        numbers="{}",
        text="Owner's check-in",
        written_by="template",
        read_at=timezone.now(),
    )


PLAID_KEYS_POST = {
    "client_id": "bbbbbbbbbbbbbbbbbbbb5678",
    "secret": "ttttttttttttttttttttttttttwxyz",
    "disconnect": "on",
}

ACCOUNT_POST = {"name": "taken", "type": "savings", "currency": "CAD", "last4": "9999"}

INCOME_POST = {
    "label": "taken",
    "kind": "salary",
    "amount": "1",
    "basis": "net",
    "frequency": "monthly",
    "start_date": "2026-10-01",
}

EXPENSE_POST = {"label": "taken", "amount": "1", "frequency": "monthly", "start_date": "2026-10-01"}

# Owned-data routes, by URL name. Each new view over user data adds a case here.
CASES: dict[str, Case] = {
    "account_detail": Case(make_account),
    "account_update": Case(make_account, post_data=ACCOUNT_POST),
    "account_archive": Case(make_account),
    "account_merge": Case(make_account),
    # apps/banking/tests/test_views.py also checks no balance was added.
    "balance_create": Case(make_account, post_data={"date": "2026-10-02", "balance": "1"}),
    "balance_delete": Case(make_balance),
    # apps/banking/tests/test_manual_holdings.py also checks nothing was saved.
    "holdings_edit": Case(
        make_tfsa,
        post_data={
            "date": "2026-10-02",
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "0",
            "form-0-ticker": "XEQT",
            "form-0-type": "etf",
            "form-0-value": "1",
            "form-0-currency": "CAD",
        },
    ),
    "category_update": Case(make_category, post_data={"name": "taken", "kind": "income"}),
    "category_archive": Case(make_category),
    "category_delete": Case(make_category),
    "transaction_detail": Case(make_transaction),
    "transaction_update": Case(
        make_transaction, post_data={"date": "2026-10-02", "amount": "1", "direction": "in"}
    ),
    "transaction_delete": Case(make_transaction),
    "transaction_recategorize": Case(make_transaction),
    "transaction_apply_category": Case(make_transaction),
    "transaction_transfer": Case(make_transaction),
    "transaction_unmark_transfer": Case(make_transaction),
    "transaction_label": Case(make_e_transfer, post_data={"label": "Taken"}),
    "transaction_registered_flow": Case(make_tfsa_deposit, post_data={"flow": "none"}),
    "transaction_one_off": Case(make_transaction, post_data={"one_off": "yes"}),
    "room_update": Case(
        make_room, post_data={"kind": "tfsa", "year": "2026", "room": "1.00", "note": ""}
    ),
    "room_delete": Case(make_room),
    "label_update": Case(make_label, post_data={"label": "Taken"}),
    "label_delete": Case(make_label),
    # apps/imports/tests/test_services.py also checks B can't confirm, discard or undo.
    "import_group": Case(make_group_with_batch),
    "import_detail": Case(make_committed_batch),
    "import_discard": Case(make_batch),
    "import_undo": Case(make_committed_batch),
    "column_mapping_update": Case(make_mapping, post_data=MAPPING_POST),
    "column_mapping_delete": Case(make_mapping),
    "budget_update": Case(
        make_budget, post_data={"amount": "1", "period": "daily", "start_date": "2026-10-01"}
    ),
    "budget_delete": Case(make_budget),
    "fund_detail": Case(make_fund),
    "fund_update": Case(make_fund, post_data={**FUND_POST, "start_date": "2026-10-01"}),
    "fund_add": Case(make_fund, post_data={"amount": "5", "date": "2026-10-01"}),
    "fund_take_out": Case(make_fund, post_data={"amount": "5", "date": "2026-10-01"}),
    "fund_archive": Case(make_fund),
    "fund_delete": Case(make_fund),
    "goal_detail": Case(make_goal),
    "goal_update": Case(make_goal, post_data={**FUND_POST, "start_date": "2026-10-01"}),
    "goal_add": Case(make_goal, post_data={"amount": "5", "date": "2026-10-01"}),
    "goal_take_out": Case(make_goal, post_data={"amount": "5", "date": "2026-10-01"}),
    "goal_archive": Case(make_goal),
    "goal_delete": Case(make_goal),
    "income_update": Case(make_income, post_data=INCOME_POST),
    "income_delete": Case(make_income),
    "expense_update": Case(make_recurring_expense, post_data=EXPENSE_POST),
    "expense_delete": Case(make_recurring_expense),
    "recurring_restore": Case(make_dismissal),
    "tuition_update": Case(make_tuition, post_data={"year": "2027", "tuition": "1"}),
    "tuition_delete": Case(make_tuition),
    "term_detail": Case(make_term),
    "term_update": Case(
        make_term,
        post_data={
            "kind": "coop",
            "name": "Taken",
            "start_date": "2027-01-01",
            "end_date": "2027-02-01",
        },
    ),
    "term_delete": Case(make_term),
    "trip_update": Case(
        make_trip,
        post_data={"name": "Taken", "start_date": "2026-08-01", "end_date": "2026-08-02"},
    ),
    "trip_delete": Case(make_trip),
    "plaid_credentials_replace": Case(make_plaid_credentials, post_data=PLAID_KEYS_POST),
    "plaid_credentials_check": Case(make_plaid_credentials),
    "plaid_credentials_delete": Case(make_plaid_credentials),
    # plaid_sync/tests/test_link_views.py also checks B's token and exchange steps reach no Plaid.
    "plaid_link": Case(
        make_plaid_credentials, post_data={"step": "exchange", "public_token": "public-x"}
    ),
    "plaid_item_refresh": Case(make_plaid_item),
    "ai_key_replace": Case(make_llm_credential, post_data={"api_key": "gsk_" + "b" * 48}),
    "ai_key_delete": Case(make_llm_credential),
    # apps/ai/tests/test_suggestion_views.py also checks B's run can't name A's review.
    "ai_suggestion_accept": Case(make_suggestion),
    "ai_suggestion_dismiss": Case(make_suggestion),
    "ai_alias_delete": Case(make_alias),
    # apps/ai/tests/test_chat_views.py also checks B's question reaches no AI.
    "ai_chat_conversation": Case(make_conversation, post_data={"message": "Taken?"}),
    "ai_chat_delete": Case(make_conversation),
    # apps/ai/tests/test_chat_views.py also checks B can't resume or cancel A's waiting turn.
    "ai_chat_turn": Case(make_pending_turn, post_data={"action": "cancel"}),
    # The assistant panel's route for the same turns.
    "ai_panel_turn": Case(make_pending_turn, post_data={"action": "cancel"}),
    # apps/ai/tests/test_proposal_views.py also checks B's confirm writes nothing.
    "ai_proposal": Case(make_proposal, post_data={"decision": "confirm"}),
    "ai_proposal_bundle": Case(make_proposal_bundle, post_data={"decision": "confirm"}),
    # The assistant panel's routes for the same (apps/ai/tests/test_panel_proposals.py also
    # checks B's htmx posts from a panel write nothing and show nothing of A's).
    "ai_panel_proposal": Case(make_proposal, post_data={"decision": "confirm"}),
    "ai_panel_bundle": Case(make_proposal_bundle, post_data={"decision": "confirm"}),
    "ai_proposal_tweak": Case(
        make_proposal,
        post_data={
            "label": "Taken",
            "amount": "1.00",
            "frequency": "monthly",
            "start_date": "2027-01-01",
        },
    ),
    "checkin_detail": Case(make_checkin),
    "checkin_read": Case(make_checkin),
    # apps/insights/tests/test_checkin_views.py also checks B's delete leaves A's check-in.
    "checkin_delete": Case(make_checkin),
    "plaid_item_disconnect": Case(make_plaid_item),
    "plaid_item_sync": Case(make_plaid_item),
    # plaid_sync/tests/test_reconnect.py also checks B's token step reaches no Plaid.
    "plaid_reconnect": Case(make_plaid_item, post_data={"step": "exchange", "public_token": "p"}),
}

# Routes with no owned object in the URL, and why.
EXEMPT_ROUTES = {
    "home": "dashboard of request.user's numbers only (apps/insights/tests/test_views.py)",
    "chart_category_breakdown": "request.user's numbers only (insights/tests/test_views.py)",
    "chart_spending_over_time": "request.user's numbers only (insights/tests/test_views.py)",
    "chart_income_expenses": "request.user's numbers only (insights/tests/test_views.py)",
    "insights": "request.user's cards and check-ins only (insights/tests/test_card_views.py)",
    "insight_dismiss": "POST only; finds the card in request.user's own numbers (same tests)",
    "trends": "request.user's numbers only (apps/insights/tests/test_trends_views.py)",
    "chart_month_over_month": "request.user's numbers only (insights/tests/test_trends_views.py)",
    "chart_week_over_week": "request.user's numbers only (insights/tests/test_trends_views.py)",
    "chart_savings_rate": "request.user's numbers only (insights/tests/test_trends_views.py)",
    "chart_top_merchants": "request.user's numbers only (insights/tests/test_trends_views.py)",
    "chart_projection": "request.user's numbers only (insights/tests/test_trends_views.py)",
    "net_worth": "request.user's accounts only (apps/insights/tests/test_net_worth.py)",
    "investment_returns": "request.user's accounts only (banking/tests/test_returns.py)",
    "chart_net_worth": "request.user's numbers only (insights/tests/test_net_worth.py)",
    "chart_allocation": "request.user's numbers only (insights/tests/test_net_worth.py)",
    "accept_invite": "public; takes an invite code, not an owned object",
    "manifest": "public; the app's name, icons and shortcuts, nobody's data",
    "set_theme": "sets the theme cookie on request.user's own browser; no owned object",
    "cron_daily": "CRON_SECRET only, no session or owned object (apps/core/tests/test_cron.py)",
    "account_list": "lists request.user's accounts only (apps/banking/tests/test_views.py)",
    "account_create": "creates an account for request.user; no owned object in the URL",
    "category_list": "lists request.user's categories only (apps/transactions/tests/test_views.py)",
    "category_create": "creates a category for request.user; no owned object in the URL",
    "transaction_list": "lists request.user's transactions only (transactions/tests/test_views.py)",
    "transaction_create": "creates a transaction in one of request.user's accounts (test_views.py)",
    "label_list": "lists request.user's labels only (apps/transactions/tests/test_views.py)",
    "transfer_list": "acts only on request.user's own pairs (transactions/tests/test_transfers.py)",
    "one_off_list": "lists request.user's one-offs only (transactions/tests/test_oneoffs.py)",
    "import_list": "lists request.user's imports only (apps/imports/tests/test_views.py)",
    "import_check": "matches request.user's accounts only (imports/tests/test_intake.py)",
    "import_intake": "the upload form alone; offers request.user's accounts (test_intake.py)",
    "import_upload": "imports into one of request.user's accounts (imports/tests/test_views.py)",
    "import_upload_file": "the same, in JSON; the group must be request.user's (test_views.py)",
    "column_mapping_list": "lists request.user's mappings only (imports/tests/test_mappings.py)",
    "budget_list": "shows request.user's budgets and spending only (budgets/tests/test_views.py)",
    "budget_create": "creates a budget for one of request.user's categories (test_views.py)",
    "fund_list": "lists request.user's sinking funds only (budgets/tests/test_funds.py)",
    "fund_create": "creates a fund for request.user, own accounts only (test_funds.py)",
    "goal_list": "lists request.user's goals only (budgets/tests/test_goals.py)",
    "goal_create": "creates a goal for request.user, own accounts only (test_goals.py)",
    "plan": "plans request.user's income, expenses and budgets only (planning/tests/test_views.py)",
    "plan_items": "lists request.user's income and expenses only (planning/tests/test_views.py)",
    "income_create": "creates income for request.user (planning/tests/test_views.py)",
    "expense_create": "creates an expense for request.user's categories (test_views.py)",
    "net_pay": "estimates request.user's income and tuition only (planning/tests/test_views.py)",
    "recurring": "audits request.user's transactions and expenses only (test_recurring.py)",
    "recurring_confirm": "POST only; finds the merchant in request.user's own charges (same)",
    "recurring_dismiss": "POST only; finds the merchant in request.user's own charges (same)",
    "runway": "counts request.user's accounts, spending and income only (test_runway.py)",
    "scenarios": "GET only; choices list request.user's own rows only (test_scenarios.py)",
    "tuition_create": "creates tuition for request.user (planning/tests/test_views.py)",
    "terms": "plans request.user's terms only (planning/tests/test_term_views.py)",
    "trip_list": "lists request.user's trips only (planning/tests/test_trips.py)",
    "trip_create": "creates a trip for request.user (planning/tests/test_trips.py)",
    "term_create": "creates a term and its items for request.user; the URL names a kind only",
    "settings": "shows request.user's own settings only (users/tests/test_settings.py)",
    "account_login": (
        "public: allauth's sign-in page with the repeat-press guard (users/login.py); "
        "shows only the visitor's own tries left"
    ),
    "account_email_verification_sent": (
        "allauth's page: names only the address this browser itself signed up or in with"
    ),
    "account_confirm_email": "the signed link in the email is the permission, for its address only",
    "signup_pending": "public and static: the waiting page says the same to everyone",
    "signup_review": "public; the signed admin link is the permission, not an owned object "
    "(apps/users/tests/test_signup_review.py)",
    "privacy": "public and static: the privacy note shows nothing about any user",
    "checklist_toggle": "hides or shows request.user's own checklist; no owned object in the URL",
    "plaid_guide": "static setup guide; shows nothing about any user",
    "term_mode_toggle": "turns request.user's own term mode on or off; no owned object in the URL",
    "fhsa_settings": "edits request.user's own FHSA settings; no owned object in the URL",
    "your_data": "links to request.user's own export and delete; nothing owned in the URL",
    "audit_log": "lists request.user's own audit events only (core/tests/test_audit_log.py)",
    "data_export": "exports request.user's rows only (users/tests/test_export.py)",
    "account_delete": "deletes request.user after re-auth (users/tests/test_deletion.py)",
    "contribution_room": "request.user's room and contributions only (test_contributions.py)",
    "room_create": "creates room for request.user (planning/tests/test_contributions.py)",
    "plaid_connections": "shows request.user's Plaid keys only (plaid_sync/tests/test_views.py)",
    "plaid_credentials_create": "saves keys for request.user; the URL names an environment only",
    "plaid_sync_stale": "syncs request.user's own items only (plaid_sync/tests/test_sync_views.py)",
    "plaid_webhook": "public; Plaid-signed webhooks only (plaid_sync/tests/test_webhooks.py)",
    "ai_settings": "shows request.user's AI settings and key hints only (ai/tests/test_views.py)",
    "ai_toggle": "turns request.user's own AI on or off; no owned object in the URL",
    "ai_use": "switches request.user's own settings to a key of theirs, named by provider only",
    "ai_models": "saves request.user's own model choices; no owned object in the URL",
    "ai_key_connect": "saves a key for request.user; the form names a provider only",
    "ai_key_create": "saves a key for request.user; the URL names a provider only",
    "ai_activity": "lists request.user's AI calls and usage only (ai/tests/test_activity.py)",
    "ai_token_cap": "saves request.user's own monthly AI limit; no owned object in the URL",
    "ai_chat": "starts a chat for request.user; no owned object in the URL (test_chat_views.py)",
    "ai_chat_wait": "reads request.user's own wait for a page's key (cache key holds the user)",
    "ai_panel": "the panel's chat id is in the session, checked as request.user's own on every "
    "request (test_the_panel_never_loads_another_users_chat below, ai/tests/test_panel.py)",
    "ai_panel_new": "forgets the session's panel chat; no owned object in the URL",
    "ai_setup": "request.user's own setup chat, found by owner, no id in the URL "
    "(apps/ai/tests/test_setup.py)",
    "ai_setup_start": "starts request.user's own setup chat; no owned object in the URL",
    "ai_setup_move": "moves request.user's own setup chat, found by owner; no id in the URL",
    "ai_suggestions": "lists request.user's suggestions only (ai/tests/test_suggestion_views.py)",
    "ai_suggestion_run": "runs request.user's own queue; a group must be theirs (same tests)",
    "ai_suggestion_accept_all": "accepts request.user's own suggestions only (same tests)",
    "ai_proposals": "lists request.user's proposals only (ai/tests/test_proposal_views.py)",
}

# Whole includes, by urlconf module (or app_name), and why.
EXEMPT_INCLUDES = {
    "allauth.urls": "allauth acts only on request.user's own login, email and MFA data",
    "admin": "staff only, with a 2FA code each session, registers users and invites only "
    "(apps/users/tests/test_auth.py, test_admin_mfa.py)",
}


def include_key(resolver):
    return getattr(resolver.urlconf_name, "__name__", None) or resolver.app_name


def walk(patterns, prefix=""):
    """Yields (route, name) for every pattern outside the exempt includes."""
    for pattern in patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            if include_key(pattern) not in EXEMPT_INCLUDES:
                yield from walk(pattern.url_patterns, route)
        elif isinstance(pattern, URLPattern):
            yield route, pattern.name


def uncovered(patterns, cases):
    return [
        f"{route} (name={name})"
        for route, name in walk(patterns)
        if name is None or (name not in cases and name not in EXEMPT_ROUTES)
    ]


def snapshot(obj):
    obj = type(obj)._default_manager.filter(pk=obj.pk).first()
    return obj and model_to_dict(obj, fields=[f.name for f in obj._meta.concrete_fields])


def check_case(client, name, case):
    owner = User.objects.create_user(f"owner-{name}@example.com", "x-password-123")
    other = User.objects.create_user(f"other-{name}@example.com", "x-password-123")
    obj = case.make(owner)
    url = reverse(name, kwargs=case.kwargs(obj))
    before = snapshot(obj)

    client.force_login(owner)
    assert client.get(url).status_code == 200, f"{name}: the owner can't open it"

    client.force_login(other)
    status = client.get(url).status_code
    assert status in (403, 404), f"{name}: another user got {status} on get"
    # 405 is fine for a write: the view doesn't take one, and the object is checked below.
    status = client.post(url, case.post_data).status_code
    assert status in (403, 404, 405), f"{name}: another user got {status} on post"
    assert snapshot(obj) == before, f"{name}: another user changed the object"


def test_every_route_has_a_case_or_an_exemption():
    missing = uncovered(get_resolver().url_patterns, CASES)
    assert not missing, "Add a cross-user case or an exemption for: " + ", ".join(missing)


def test_no_stale_entries():
    names = {name for _, name in walk(get_resolver().url_patterns)}
    stale = (CASES.keys() | EXEMPT_ROUTES.keys()) - names
    assert not stale, f"Entries for routes that no longer exist: {sorted(stale)}"


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(CASES))
def test_another_user_cannot_read_or_write(client, name):
    check_case(client, name, CASES[name])


@pytest.mark.django_db
def test_the_panel_never_loads_another_users_chat(client):
    """The assistant panel keeps its chat's id in the session, not the URL: another user's id
    there shows nothing of theirs, is forgotten, and a question starts a chat of one's own
    (which, with AI off here, is refused before any AI call)."""
    from apps.ai.models import ChatMessage, Conversation, PendingTurn
    from apps.ai.views import PANEL_CHAT

    owner = User.objects.create_user("owner-panel@example.com", "x-password-123")
    other = User.objects.create_user("other-panel@example.com", "x-password-123")
    conversation = make_conversation(owner)
    turn = PendingTurn.objects.get(pk=make_pending_turn(owner).pk)
    htmx = {"HTTP_HX_REQUEST": "true"}

    client.force_login(other)
    for planted in (conversation.pk, turn.conversation_id):
        session = client.session
        session[PANEL_CHAT] = str(planted)
        session.save()
        response = client.get(reverse("ai_panel"), **htmx)
        assert response.status_code == 200
        assert "Owner" not in response.content.decode()
        assert PANEL_CHAT not in client.session

        session = client.session
        session[PANEL_CHAT] = str(planted)
        session.save()
        response = client.post(reverse("ai_panel"), {"message": "Taken?"}, **htmx)
        assert "Owner" not in response.content.decode()
        assert PANEL_CHAT not in client.session
        # Without htmx the panel sends you to a new chat, never to theirs.
        session = client.session
        session[PANEL_CHAT] = str(planted)
        session.save()
        assert client.get(reverse("ai_panel")).url == reverse("ai_chat")
    assert ChatMessage.objects.filter(conversation=conversation).count() == 1
    assert not Conversation.objects.filter(user=other).exists()
    assert PendingTurn.objects.filter(pk=turn.pk).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["ai_panel_proposal", "ai_panel_bundle"])
@pytest.mark.parametrize("decision", ["confirm", "reject"])
def test_the_panel_never_decides_another_users_proposal(client, name, decision):
    """From the assistant panel (htmx) another user's proposal or bundle is not found: it is
    never confirmed, rejected or shown."""
    from apps.ai.models import AIProposal, ProposalStatus

    owner = User.objects.create_user("owner-decide@example.com", "x-password-123")
    other = User.objects.create_user("other-decide@example.com", "x-password-123")
    proposal = make_proposal(owner)
    target = proposal if name == "ai_panel_proposal" else proposal.bundle
    client.force_login(other)
    response = client.post(
        reverse(name, kwargs={"pk": target.pk}), {"decision": decision}, HTTP_HX_REQUEST="true"
    )
    assert response.status_code == 404
    assert "Owner" not in response.content.decode()
    assert "HX-Refresh" not in response
    assert AIProposal.objects.get(pk=proposal.pk).status == ProposalStatus.PENDING


# --- The checker itself, run on the owned views in tests/testapp ---


def make_note(owner):
    from tests.testapp.models import Note

    return Note.objects.create(user=owner, title="mine", body="secret")


TESTAPP_CASES = {
    "note_detail": Case(make_note),
    "note_update": Case(make_note, post_data={"title": "taken", "amount": "1"}),
    "note_delete": Case(make_note),
}


def test_checker_flags_routes_without_a_case():
    patterns = get_resolver("tests.testapp.urls").url_patterns
    assert uncovered(patterns, {}) == [
        "notes/<uuid:pk>/ (name=note_detail)",
        "notes/<uuid:pk>/edit/ (name=note_update)",
        "notes/<uuid:pk>/delete/ (name=note_delete)",
    ]
    assert uncovered(patterns, TESTAPP_CASES) == []


@pytest.mark.django_db
@pytest.mark.urls("tests.testapp.urls")
@pytest.mark.parametrize("name", sorted(TESTAPP_CASES))
def test_checker_passes_scoped_views(client, name):
    check_case(client, name, TESTAPP_CASES[name])


@pytest.mark.django_db
@pytest.mark.urls("tests.testapp.urls")
def test_checker_catches_an_unscoped_view(client, monkeypatch):
    from apps.core.views import OwnedObjectMixin

    # Simulate a view that forgot to scope its queryset.
    monkeypatch.setattr(
        OwnedObjectMixin, "get_queryset", lambda self: self.model._default_manager.all()
    )
    with pytest.raises(AssertionError, match="another user got 200"):
        check_case(client, "note_detail", TESTAPP_CASES["note_detail"])
