"""Proposal kinds for manual accounts: add one, change its name, type or whether it counts in
net worth, archive it, and record a balance. A Plaid account has no ref (its details and
balances come from the bank), so none of these can reach one. The AI never sees an account's
name: it passes on the user's own words for one, matched here (`banking.lookup`), or a ref
("acct-…") from get_accounts, which lists accounts by type, currency and balance. A new
account's name comes from what the user typed (scanner-checked like chat text) and the model is
told summaries without it."""

from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.lookup import account_meant
from apps.banking.models import Account, AccountType, BalanceSnapshot
from apps.banking.models import Source as AccountSource
from apps.core.money import Currency

from .. import refs
from .base import (
    DATE,
    LABEL,
    MONEY,
    Kind,
    ProposalError,
    day_text,
    money_in,
    optional,
    parse_date,
    parse_signed_money,
    typed_name,
)

# An account the user named: their words for it, or a ref when they described one from the list.
ACCOUNT_SAID = {
    "type": "string",
    "maxLength": 60,
    "description": 'The user\'s own words for the account, e.g. "BMO savings" (no need to look '
    "it up), or its ref from get_accounts.",
}
SIGNED_MONEY = {
    **MONEY,
    "description": 'In its currency: "2500.00"; for a card or loan the amount owed.',
}
DEBT_NOTE = "For a credit card, line of credit or loan the balance is the amount owed."


def _type_label(value):
    return AccountType(value).label.lower() if value in AccountType.values else value


def find_account(user, said, among=None):
    """The one account kept by hand that `said` means: a ref from get_accounts, or the user's
    own words. Never a guess: none, several or a linked one is an error that says what to do,
    without their accounts' names (the AI isn't told them). `among` leaves out accounts it
    can't be."""
    if said.strip("{} ").lower().startswith("acct-"):
        account = refs.find(user, "account", said)
        if account is None:
            raise ProposalError(
                "There's no manual account with that ref. Pass the user's own words for the "
                "account, or ask them which one they mean."
            )
        return account
    found = account_meant(user, said, among)
    if not found:
        raise ProposalError(
            f"None of the user's accounts goes by \"{said}\" in the app. Don't pick another: "
            "say so and ask what the app calls it."
        )
    if len(found) > 1:
        raise ProposalError(
            f"{len(found)} of the user's accounts could be \"{said}\". Don't pick one: ask "
            "which, by the name the app shows for it."
        )
    if found[0].source != AccountSource.MANUAL:
        raise ProposalError(
            "That account is linked to its bank, which sends its transactions, balance and "
            "details, so nothing is entered by hand there. Tell the user that."
        )
    return found[0]


def _no_future_balance(day, today):
    if day is not None and day > today:
        raise ProposalError(
            f"A balance is for today or a day already past: today is {today.isoformat()}."
        )


def _once(kind, obj, earlier, what):
    if any(d.kind.name == kind.name and _account_of(d.obj) == _account_of(obj) for d in earlier):
        raise ProposalError(f"You already proposed {what} for this account in this answer.")


def _account_of(obj):
    return obj.pk if isinstance(obj, Account) else obj.account_id


class AddAccount(Kind):
    name = "add_account"
    label = "Add an account"
    description = (
        "Propose a manual account the user told you about. It's only a proposal: the user "
        "confirms it in the app. Use only what they said; never an account or card number."
    )
    properties = {
        "name": {**LABEL, "description": "What the user calls it."},
        "type": {"type": "string", "enum": list(AccountType.values)},
        "currency": {"type": "string", "enum": list(Currency.values)},
        "opening_balance": {
            **SIGNED_MONEY,
            "description": "Optional. " + SIGNED_MONEY["description"],
        },
        "balance_date": {**DATE, "description": "Optional, default today."},
    }
    required = ("name", "type")
    fields = {
        "name": "text",
        "type": "text",
        "currency": "text",
        "opening_balance": "money",
        "balance_date": "date",
    }
    writes = (Account, BalanceSnapshot)
    about = ("name",)

    def parse(self, user, arguments):
        return {
            "name": typed_name(arguments["name"], "account"),
            "type": arguments["type"],
            "currency": arguments.get("currency") or Currency.CAD,
            "opening_balance": optional(arguments, "opening_balance", parse_signed_money),
            "balance_date": optional(arguments, "balance_date", parse_date, "balance_date"),
        }

    def check_values(self, values, today):
        if values.get("opening_balance") is not None and values.get("balance_date") is None:
            values["balance_date"] = today
        _no_future_balance(values.get("balance_date"), today)

    def build(self, user, values):
        account = Account(
            user=user,
            source=AccountSource.MANUAL,
            name=values["name"],
            type=values["type"],
            currency=values.get("currency") or Currency.CAD,
        )
        account.opening_balance = values.get("opening_balance")
        account.balance_date = values.get("balance_date") or timezone.localdate()
        return account

    def summary(self, obj):
        return f"Add the {_type_label(obj.type)} account “{obj.name}” ({obj.currency})"

    def model_summary(self, obj):
        return f"Add a {_type_label(obj.type)} account ({obj.currency})"

    def preview(self, obj):
        rows = [
            ["Account", obj.name],
            ["Type", obj.get_type_display()],
            ["Currency", obj.currency],
        ]
        if obj.opening_balance is None:
            rows.append(["Balance", "None yet (add one on the account's page)"])
        else:
            balance = money_in(obj.opening_balance, obj.currency)
            rows.append(["Balance", f"{balance} on {day_text(obj.balance_date)}"])
        notes = ["It counts in net worth. Add its transactions by hand or import a statement."]
        if obj.is_debt:
            notes.append(DEBT_NOTE)
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        account = banking_services.create_account(
            actor,
            user=user,
            source=AccountSource.MANUAL,
            name=values["name"],
            type=values["type"],
            currency=values.get("currency") or Currency.CAD,
            opening_balance=values.get("opening_balance"),
            balance_date=values.get("balance_date"),
        )
        written = [("create", account)]
        written += [("create", snapshot) for snapshot in account.balances.all()]
        return written

    def form(self, user, obj, data=None):
        from ..forms import AccountProposalForm

        initial = {"opening_balance": obj.opening_balance, "balance_date": obj.balance_date}
        return AccountProposalForm(data, instance=obj, user=user, initial=initial)


class UpdateAccount(Kind):
    name = "update_account"
    label = "Change an account"
    description = (
        "Propose a new name, type or net worth choice for a manual account. It's only a "
        "proposal: the user confirms it in the app."
    )
    properties = {
        "account": ACCOUNT_SAID,
        "name": {**LABEL, "description": "Optional. Its new name."},
        "type": {"type": "string", "enum": list(AccountType.values)},
        "include_in_net_worth": {"type": "boolean"},
    }
    required = ("account",)
    fields = {
        "account": "manual_account",
        "name": "text",
        "type": "text",
        "include_in_net_worth": "bool",
    }
    writes = (Account,)
    about = ("account",)
    changes = ("name", "type", "include_in_net_worth")

    def parse(self, user, arguments):
        values = {
            "account": find_account(user, arguments["account"]),
            "name": optional(arguments, "name", typed_name, "account"),
            "type": arguments.get("type") or None,
            "include_in_net_worth": arguments.get("include_in_net_worth"),
        }
        if all(values[name] is None for name in self.changes):
            raise ProposalError("Give a new name, type or include_in_net_worth.")
        return values

    def build(self, user, values):
        account = Account.objects.get(pk=values["account"].pk)
        account.current = (account.name, account.type, account.include_in_net_worth)
        for name in self.changes:
            if values.get(name) is not None:
                setattr(account, name, values[name])
        return account

    def check_draft(self, obj, earlier, today):
        _once(self, obj, earlier, "a change")

    def _changes(self, obj, named):
        name, kind, included = obj.current
        parts = []
        if obj.name != name:
            parts.append(f"rename it “{obj.name}”" if named else "a new name")
        if obj.type != kind:
            parts.append(f"type {_type_label(obj.type)} (was {_type_label(kind)})")
        if obj.include_in_net_worth != included:
            parts.append(
                "counted in net worth" if obj.include_in_net_worth else "left out of net worth"
            )
        return " and ".join(parts) or "no change"

    def summary(self, obj):
        return f"Change the account “{obj.current[0]}”: {self._changes(obj, True)}"

    def model_summary(self, obj):
        return f"Change account {refs.ref(obj)}: {self._changes(obj, False)}"

    def preview(self, obj):
        name, kind, included = obj.current
        rows = []
        if obj.name != name:
            rows.append(["Name", "Renamed, as above"])
        if obj.type != kind:
            rows.append(["Type", f"{obj.get_type_display()} (now {AccountType(kind).label})"])
        if obj.include_in_net_worth != included:
            rows.append(
                [
                    "In net worth",
                    f"{'Yes' if obj.include_in_net_worth else 'No'} (now "
                    f"{'yes' if included else 'no'})",
                ]
            )
        notes = []
        if obj.type != kind:
            notes.append(
                "Its type decides its group in net worth and, for a TFSA, FHSA or RRSP, which of "
                "its transactions count as contributions."
            )
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        account = Account.objects.get(pk=values["account"].pk)
        fields = {name: values[name] for name in self.changes if values.get(name) is not None}
        return [("update", banking_services.update_account(actor, account, **fields))]

    def form(self, user, obj, data=None):
        from ..forms import AccountChangeForm

        return AccountChangeForm(data, instance=obj, user=user)


class EndAccount(Kind):
    name = "end_account"
    label = "Archive an account"
    description = (
        "Propose archiving a manual account that's closed or unused; its history stays. It's "
        "only a proposal: the user confirms it."
    )
    properties = {"account": ACCOUNT_SAID}
    required = ("account",)
    fields = {"account": "manual_account"}
    writes = (Account,)
    about = ("account",)

    def parse(self, user, arguments):
        return {"account": find_account(user, arguments["account"])}

    def build(self, user, values):
        account = Account.objects.get(pk=values["account"].pk)
        account.archived = True
        return account

    def check_draft(self, obj, earlier, today):
        _once(self, obj, earlier, "archiving")

    def summary(self, obj):
        return f"Archive the account “{obj.name}”"

    def model_summary(self, obj):
        return f"Archive account {refs.ref(obj)}"

    def preview(self, obj):
        rows = [
            ["Type", obj.get_type_display()],
            ["Transactions", f"{obj.transactions.count()} (they stay)"],
        ]
        notes = [
            "An archived account leaves net worth, the accounts list and the pickers. Its "
            "transactions and balances stay, and it can be restored from its page."
        ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        account = Account.objects.get(pk=values["account"].pk)
        return [("update", banking_services.set_archived(actor, account, True))]

    def form(self, user, obj, data=None):
        from ..forms import AccountPickForm

        return AccountPickForm(data, user=user, initial={"account": obj.pk})


class SetAccountBalance(Kind):
    name = "set_account_balance"
    label = "Record a balance"
    description = (
        "Propose a manual account's balance on a day. It's only a proposal: the user confirms "
        "it in the app. Use only the amount the user gave."
    )
    properties = {
        "account": ACCOUNT_SAID,
        "balance": SIGNED_MONEY,
        "date": {**DATE, "description": "Optional, default today."},
    }
    required = ("account", "balance")
    fields = {"account": "manual_account", "balance": "money", "date": "date"}
    writes = (BalanceSnapshot,)
    about = ("account",)
    changes = ("balance",)
    starts = "date"

    def parse(self, user, arguments):
        return {
            "account": find_account(user, arguments["account"]),
            "balance": parse_signed_money(arguments["balance"]),
            "date": optional(arguments, "date", parse_date, "date"),
        }

    def check_values(self, values, today):
        # On a chat turn a balance without a date is the turn's today.
        if values.get("date") is None:
            values["date"] = today
        _no_future_balance(values.get("date"), today)

    def build(self, user, values):
        account = values["account"]
        day = values.get("date") or timezone.localdate()
        snapshot = BalanceSnapshot.objects.filter(account=account, date=day).first()
        if snapshot is None:
            snapshot = BalanceSnapshot(
                user=user, account=account, date=day, currency=account.currency
            )
            snapshot.current = None
        else:
            snapshot.current = snapshot.balance
        snapshot.balance = values["balance"]
        snapshot.latest = (
            BalanceSnapshot.objects.filter(account=account, date__lt=day).order_by("-date").first()
        )
        return snapshot

    def check_draft(self, obj, earlier, today):
        if any(
            d.kind.name == self.name
            and d.obj.account_id == obj.account_id
            and d.obj.date == obj.date
            for d in earlier
        ):
            raise ProposalError("You already proposed this account's balance for that day.")

    def _text(self, obj):
        return f"{money_in(obj.balance, obj.currency)} on {day_text(obj.date)}"

    def summary(self, obj):
        return f"Record {self._text(obj)} as the balance of “{obj.account.name}”"

    def model_summary(self, obj):
        return f"Record {self._text(obj)} as account {refs.ref(obj.account)}'s balance"

    def preview(self, obj):
        rows = [
            ["Balance", money_in(obj.balance, obj.currency)],
            ["Date", day_text(obj.date)],
        ]
        if obj.current is not None:
            rows.append(["Replaces", money_in(obj.current, obj.currency)])
        if obj.latest is not None:
            rows.append(
                [
                    "Before that",
                    f"{money_in(obj.latest.balance, obj.currency)} on {day_text(obj.latest.date)}",
                ]
            )
        notes = [DEBT_NOTE] if obj.account.is_debt else []
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        account = Account.objects.get(pk=values["account"].pk)
        day = values.get("date") or timezone.localdate()
        existed = BalanceSnapshot.objects.filter(account=account, date=day).exists()
        snapshot = banking_services.record_balance(actor, account, day, values["balance"])
        return [("update" if existed else "create", snapshot)]

    def form(self, user, obj, data=None):
        from ..forms import BalanceProposalForm

        return BalanceProposalForm(
            data, user=user, initial={"balance": obj.balance, "date": obj.date}
        )
