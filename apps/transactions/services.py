"""Writes to categories, transactions and merchant rules. Every function takes an Actor and audits
through core; views never save these models themselves."""

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction

from apps.banking import cash
from apps.core import crypto, services
from apps.imports.cleaning import PERSON_TRANSFER_MERCHANTS, UNKNOWN_MERCHANT, clean_merchant

from . import labels
from .models import (
    REGISTERED_TYPES,
    Category,
    CategoryKind,
    CategorySource,
    Color,
    MerchantAlias,
    MerchantLabel,
    MerchantRule,
    OneOff,
    RegisteredFlow,
    RuleSource,
    Transaction,
    TransactionKind,
    TransactionSource,
    TransferDismissal,
    auto_registered_flow,
    merchant_key,
    transfer_candidates,
)
from .signals import transactions_added

# The registered-flow picker's "work it out" choice (set_registered_flow).
AUTO_FLOW = "auto"

# Copied to every new user (apps/transactions/signals.py). Users rename, archive or delete them.
DEFAULT_CATEGORIES = [
    ("Dining", CategoryKind.EXPENSE, Color.ORANGE),
    ("Groceries", CategoryKind.EXPENSE, Color.GREEN),
    ("Rent", CategoryKind.EXPENSE, Color.INDIGO),
    ("Utilities", CategoryKind.EXPENSE, Color.SLATE),
    ("Phone & internet", CategoryKind.EXPENSE, Color.BLUE),
    ("Transit", CategoryKind.EXPENSE, Color.TEAL),
    ("Car", CategoryKind.EXPENSE, Color.SLATE),
    ("Subscriptions", CategoryKind.EXPENSE, Color.PURPLE),
    ("Shopping", CategoryKind.EXPENSE, Color.PINK),
    ("Travel", CategoryKind.EXPENSE, Color.AMBER),
    ("Health", CategoryKind.EXPENSE, Color.RED),
    ("Personal care", CategoryKind.EXPENSE, Color.PINK),
    ("Entertainment", CategoryKind.EXPENSE, Color.PURPLE),
    ("Education", CategoryKind.EXPENSE, Color.BLUE),
    ("Gifts & donations", CategoryKind.EXPENSE, Color.RED),
    ("Fees & interest", CategoryKind.EXPENSE, Color.SLATE),
    ("Other", CategoryKind.EXPENSE, Color.SLATE),
    ("Pay", CategoryKind.INCOME, Color.GREEN),
    ("Interest & dividends", CategoryKind.INCOME, Color.TEAL),
    ("Refunds", CategoryKind.INCOME, Color.BLUE),
    ("Other income", CategoryKind.INCOME, Color.GREEN),
    ("Transfer", CategoryKind.TRANSFER, Color.SLATE),
]


# --- Categories ---


@db_transaction.atomic
def create_default_categories(actor, user):
    """Adds the default categories the user doesn't already have a category named like. Saved
    together: one at a time made a sign-up slower for a new address than for a taken one, which
    told a stranger who has an account."""
    taken = _taken_names(user)
    new = [
        Category(name=name, kind=kind, color=color)
        for name, kind, color in DEFAULT_CATEGORIES
        if name.casefold() not in taken
    ]
    return services.create_many(actor, user, new)


def create_category(actor, **fields):
    return services.create(actor, Category, **fields)


def update_category(actor, category, **fields):
    stored = Category.objects.get(pk=category.pk)
    if "kind" in fields and fields["kind"] != stored.kind and stored.transactions.exists():
        raise ValidationError({"kind": "This category has transactions, so its kind can't change."})
    if "kind" in fields and fields["kind"] != stored.kind and stored.budgets.exists():
        raise ValidationError({"kind": "This category has a budget, so its kind can't change."})
    return services.update(actor, category, **fields)


def set_category_archived(actor, category, archived):
    """Archived categories leave the pickers but keep their transactions."""
    return services.update(actor, category, archived=archived)


@db_transaction.atomic
def delete_category(actor, category, move_to=None):
    """Moves the category's transactions and rules to `move_to` (or leaves the transactions
    uncategorized and drops the rules), makes its subcategories top-level, deletes its budget,
    then deletes it."""
    services.check_can_write(actor, category.user)
    if move_to is not None:
        services.check_can_write(actor, move_to.user)
        if move_to.pk == category.pk:
            raise ValidationError("Pick a different category to move its transactions to.")
    for transaction in category.transactions.all():
        _set_category(actor, transaction, move_to, transaction.category_source)
    for rule in category.rules.all():
        if move_to is None:
            services.delete(actor, rule)
        else:
            services.update(actor, rule, category=move_to)
    for child in category.children.all():
        services.update(actor, child, parent=None)
    for budget in category.budgets.all():
        services.delete(actor, budget)
    services.delete(actor, category)


def transfer_category(actor, user):
    """The user's transfer category for marked transfers, recreated if they deleted them all."""
    category = (
        Category.objects.filter(user=user, kind=CategoryKind.TRANSFER, archived=False)
        .order_by("created_at")
        .first()
    )
    if category:
        return category
    return services.create(
        actor, Category, user=user, name=_free_name(user, "Transfer"), kind=CategoryKind.TRANSFER
    )


def _free_name(user, name):
    taken = _taken_names(user)
    candidate, number = name, 2
    while candidate.casefold() in taken:
        candidate, number = f"{name} {number}", number + 1
    return candidate


def _taken_names(user):
    names = Category.objects.filter(user=user).values_list("name", flat=True)
    return {name.casefold() for name in names}


# --- Merchant rules ---


def learned_category(user, merchant_name):
    """The category a rule assigns to this merchant, unless that category is archived."""
    rule = (
        MerchantRule.objects.filter(
            user=user, merchant_key=merchant_key(merchant_name), category__archived=False
        )
        .select_related("category")
        .first()
    )
    return rule.category if rule else None


def learn_rule(actor, user, merchant_name, category, source=RuleSource.LEARNED):
    """Remembers that this merchant goes in `category` (or forgets it when category is None).
    An accepted AI suggestion (`source` ai) never replaces a rule the user taught."""
    key = merchant_key(merchant_name)
    if not key:
        return None
    rule = MerchantRule.objects.filter(user=user, merchant_key=key).first()
    if category is None:
        if rule:
            services.delete(actor, rule)
        return None
    if rule:
        if source == RuleSource.AI and rule.source == RuleSource.LEARNED:
            return rule
        return services.update(actor, rule, category=category, source=source)
    return services.create(
        actor, MerchantRule, user=user, merchant_key=key, category=category, source=source
    )


class RuleBook:
    """`learn_rule` for the many rows of an import: the user's rules are read once, one that
    says the same already costs nothing, and the new ones are saved together (`save`)."""

    def __init__(self, actor, user):
        self.actor = actor
        self.user = user
        self.rules = {rule.merchant_key: rule for rule in MerchantRule.objects.filter(user=user)}
        self.new = []

    def learn(self, merchant_name, category, source=RuleSource.LEARNED):
        key = merchant_key(merchant_name)
        rule = self.rules.get(key)
        if not key or (rule is None and category is None):
            return
        if rule is None:
            rule = MerchantRule(user=self.user, merchant_key=key, category=category, source=source)
            self.rules[key] = rule
            self.new.append(rule)
            return
        kept = source == RuleSource.AI and rule.source == RuleSource.LEARNED
        same = category is not None and (rule.category_id, rule.source) == (category.pk, source)
        if same or (kept and category is not None):
            return
        self.save()
        self.rules[key] = learn_rule(self.actor, self.user, merchant_name, category, source)

    def save(self):
        services.create_many(self.actor, self.user, self.new)
        self.new = []


def set_alias(actor, user, merchant_name, name):
    """Later rows whose cleaned merchant is `merchant_name` show `name` (an accepted AI
    suggestion). Returns the alias, or None when the two names are the same."""
    key = merchant_key(merchant_name)
    if not key or key == merchant_key(name):
        return None
    alias = MerchantAlias.objects.filter(user=user, merchant_key=key).first()
    if alias:
        return services.update(actor, alias, name=name)
    return services.create(actor, MerchantAlias, user=user, merchant_key=key, name=name)


def delete_alias(actor, alias):
    """Forgets the alias: later rows keep their cleaned name. Rows already renamed stay."""
    services.delete(actor, alias)


# --- Transactions ---


def kind_for(amount, category):
    """A category decides the kind; an uncategorized row is spending if money left."""
    if category is not None:
        return TransactionKind(category.kind)
    return TransactionKind.EXPENSE if amount < 0 else TransactionKind.INCOME


def usual_account(user, accounts):
    """Which of `accounts` a typed-in entry starts from: the one the user last typed one for,
    else the only one there is, else None."""
    choices = {account.pk: account for account in accounts}
    last = (
        Transaction.objects.for_user(user)
        .filter(source=TransactionSource.MANUAL, account__in=choices)
        .order_by("-created_at")
        .first()
    )
    if last:
        return choices[last.account_id]
    return next(iter(choices.values())) if len(choices) == 1 else None


@db_transaction.atomic
def create_transaction(actor, *, account, merchant_name, amount, category=None, **fields):
    """Saves a manual transaction, with the Cash account it's for when that isn't saved yet
    (`banking.cash`). A chosen category teaches the merchant rule; without one, the
    rule (if any) picks the category."""
    services.check_can_write(actor, account.user)
    account = cash.opened(actor, account)
    if category is not None:
        source = CategorySource.USER
        learn_rule(actor, account.user, merchant_name, category)
    else:
        category = learned_category(account.user, merchant_name)
        source = CategorySource.LEARNED if category else ""
    return services.create(
        actor,
        Transaction,
        user=account.user,
        account=account,
        currency=account.currency,
        merchant_name=merchant_name,
        amount=amount,
        category=category,
        category_source=source,
        kind=kind_for(amount, category),
        source=TransactionSource.MANUAL,
        **fields,
    )


def imported_transaction(
    *,
    import_batch,
    date,
    amount,
    merchant_name,
    raw_description,
    category,
    category_source,
    confidence=None,
    label_book,
):
    """A confirmed import row as a transaction, not saved yet (create_imported_transactions).
    The caller has stripped identifiers from the description and decided the category, its
    source and confidence; learning rules from review choices is theirs too. A row still named
    "E-transfer (sent)" takes its person's label, in case the label was set while the file
    waited for review."""
    account = import_batch.account
    return Transaction(
        user=account.user,
        account=account,
        import_batch=import_batch,
        date=date,
        amount=amount,
        currency=account.currency,
        merchant_name=label_book.merchant(raw_description, merchant_name),
        raw_description=raw_description,
        description_hash=description_hash(raw_description),
        counterparty_hash=labels.counterparty_hash(raw_description),
        category=category,
        category_source=category_source if category else "",
        confidence=confidence if category else None,
        kind=kind_for(amount, category),
        source=TransactionSource.IMPORT,
    )


def create_imported_transactions(actor, user, rows):
    """Saves an import's transactions together, so a file of 2,000 rows takes a few queries."""
    for row in rows:
        row.fill_in()
    created = services.create_many(actor, user, rows)
    if created:
        day = min(row.date for row in created)
        transactions_added.send(Transaction, user_id=user.pk, day=day)
    return created


def create_synced_transaction(
    actor,
    *,
    account,
    plaid_transaction_id,
    date,
    amount,
    pending,
    merchant_name,
    raw_description,
    category,
    category_source,
    confidence=None,
):
    """Saves a transaction from a Plaid sync. The caller has stripped identifiers from the
    description, applied the person's label and decided the category, its source and
    confidence."""
    return services.create(
        actor,
        Transaction,
        user=account.user,
        account=account,
        plaid_transaction_id=plaid_transaction_id,
        date=date,
        amount=amount,
        currency=account.currency,
        pending=pending,
        merchant_name=merchant_name,
        raw_description=raw_description,
        description_hash=description_hash(raw_description),
        counterparty_hash=labels.counterparty_hash(raw_description),
        category=category,
        category_source=category_source if category else "",
        confidence=confidence if category else None,
        kind=kind_for(amount, category),
        source=TransactionSource.PLAID,
    )


@db_transaction.atomic
def update_synced_transaction(
    actor, transaction, *, plaid_transaction_id, date, amount, pending, raw_description
):
    """Applies Plaid's changes to a synced row: a pending row posting (it takes the posted ID)
    or a correction. The merchant, category and notes stay as they are; a transfer half whose
    date or amount moved is unlinked, as on a manual edit."""
    stored = Transaction.objects.select_related("category").get(pk=transaction.pk)
    fields = {
        "plaid_transaction_id": plaid_transaction_id,
        "date": date,
        "amount": amount,
        "pending": pending,
        "raw_description": raw_description,
        "description_hash": description_hash(raw_description),
        "counterparty_hash": labels.counterparty_hash(raw_description),
        "kind": kind_for(amount, stored.category),
    }
    moved = (date, amount) != (stored.date, stored.amount)
    if stored.transfer_pair_id and (moved or fields["kind"] != TransactionKind.TRANSFER):
        _unlink(actor, stored)
        fields["transfer_pair"] = None
    return services.update(actor, transaction, **fields)


@db_transaction.atomic
def merge_duplicate(actor, synced, imported):
    """One movement read from both Plaid and a statement becomes one row (see dedupe.py).
    The imported row usually stays and takes over the synced row's Plaid ID, date, pending
    flag and bank text, so Plaid's later changes reach it; it becomes a Plaid row that undoing
    its import no longer removes. Only when the synced row alone carries something the user
    gave it (their category, notes or a transfer link) does it stay instead. Returns the row
    kept."""
    synced = Transaction.objects.get(pk=synced.pk)
    imported = Transaction.objects.get(pk=imported.pk)
    services.check_can_write(actor, imported.user)
    if _has_user_input(synced) and not _has_user_input(imported):
        delete_imported_transaction(actor, imported)
        return synced
    fields = {
        "plaid_transaction_id": synced.plaid_transaction_id,
        "date": synced.date,
        "pending": synced.pending,
        "raw_description": synced.raw_description,
        "description_hash": synced.description_hash,
        "counterparty_hash": synced.counterparty_hash,
        "source": TransactionSource.PLAID,
        "import_batch": None,
    }
    # The Plaid ID is unique per account, so the synced row goes first.
    delete_imported_transaction(actor, synced)
    return services.update(actor, imported, **fields)


def _has_user_input(transaction):
    return bool(
        transaction.category_source == CategorySource.USER
        or transaction.notes
        or transaction.transfer_pair_id
    )


@db_transaction.atomic
def move_transactions(actor, source, target):
    """Moves every transaction from account `source` to `target` (merging a manual account into
    a Plaid one). A transfer whose two halves would end up in the same account is unlinked.
    Returns the moved transactions."""
    services.check_can_write(actor, source.user)
    services.check_can_write(actor, target.user)
    moved = list(Transaction.objects.filter(account=source))
    for transaction in moved:
        pair_account = (
            Transaction.objects.filter(pk=transaction.transfer_pair_id)
            .values_list("account", flat=True)
            .first()
        )
        if pair_account == target.pk:
            _unlink(actor, transaction)
        services.update(actor, transaction, account=target)
    return moved


def description_hash(raw_description):
    """Blind index of the stripped bank text, for dedupe and e-transfer labels."""
    if not raw_description:
        return ""
    return crypto.blind_index(merchant_key(raw_description), "transaction.raw_description")


@db_transaction.atomic
def delete_imported_transactions(actor, import_batch):
    """Undoing an import: deletes its transactions together. The other half of a transfer stays,
    unlinked."""
    for transaction in import_batch.transactions.filter(transfer_pair__isnull=False):
        _unlink(actor, transaction)
    services.delete_many(actor, import_batch.user, import_batch.transactions.all())


def delete_imported_transaction(actor, transaction):
    """Plaid removing a synced row calls this; the transaction's other half stays, unlinked."""
    if transaction.transfer_pair_id:
        _unlink(actor, transaction)
    services.delete(actor, transaction)


@db_transaction.atomic
def update_transaction(actor, transaction, **fields):
    """Edits a transaction. Imported and synced rows only take merchant, category and notes."""
    stored = Transaction.objects.select_related("category").get(pk=transaction.pk)
    services.check_can_write(actor, stored.user)
    if not stored.is_editable_in_full:
        locked = {"date", "amount", "account"} & fields.keys()
        if any(fields[name] != getattr(stored, name) for name in locked):
            raise ValidationError(
                "Imported and synced transactions keep their date, amount and account."
            )
    account = fields.get("account", stored.account)
    amount = fields.get("amount", stored.amount)
    category = fields.get("category", stored.category)
    merchant = fields.get("merchant_name", stored.merchant_name)
    if account != stored.account:
        fields["currency"] = account.currency
    if category != stored.category:
        fields["category_source"] = CategorySource.USER if category else ""
        learn_rule(actor, stored.user, merchant, category)
    fields["kind"] = kind_for(amount, category)
    moved = (account, amount, fields.get("date", stored.date)) != (
        stored.account,
        stored.amount,
        stored.date,
    )
    if stored.transfer_pair_id and (moved or fields["kind"] != TransactionKind.TRANSFER):
        _unlink(actor, stored)
        fields["transfer_pair"] = None
    return services.update(actor, transaction, **fields)


@db_transaction.atomic
def set_registered_flow(actor, transaction, flow):
    """The user says how a TFSA, FHSA or RRSP row counts toward contribution room
    (contribution, withdrawal or neither); `AUTO_FLOW` hands it back to the automatic rule.
    Any row (manual, imported or synced) can take it."""
    stored = Transaction.objects.select_related("account").get(pk=transaction.pk)
    services.check_can_write(actor, stored.user)
    if not stored.is_registered:
        raise ValidationError("Only TFSA, FHSA and RRSP transactions count toward room.")
    if flow == AUTO_FLOW:
        return services.update(
            actor,
            transaction,
            registered_flow_set_by_user=False,
            registered_flow=auto_registered_flow(stored),
        )
    if flow not in RegisteredFlow.values:
        raise ValidationError("Pick contribution, withdrawal or neither.")
    return services.update(
        actor, transaction, registered_flow=flow, registered_flow_set_by_user=True
    )


def set_one_off(actor, transaction, choice):
    """The user says whether a row is one-off spending (yes), never one-off (no), or hands it
    back to the automatic rule (auto). Any row (manual, imported or synced) can take it."""
    services.check_can_write(actor, transaction.user)
    if choice not in OneOff.values:
        raise ValidationError("Pick automatic, always one-off or never one-off.")
    return services.update(actor, transaction, one_off=choice)


def refresh_registered_flows(user):
    """Works the automatic flow out again for the user's rows that don't have one they picked,
    after something the rule reads changed outside a transaction's own save (an account's
    type); a row no longer in a registered account loses the user's pick too. A derived field
    like `merchant_key`, so it isn't audited. Returns how many rows changed."""
    rows = Transaction.objects.filter(user=user).select_related("account", "category")
    changed = 0
    for row in rows.iterator():
        registered = row.account.type in REGISTERED_TYPES
        if registered and row.registered_flow_set_by_user:
            continue
        flow = auto_registered_flow(row)
        if flow != row.registered_flow or (row.registered_flow_set_by_user and not registered):
            Transaction.objects.filter(pk=row.pk).update(
                registered_flow=flow, registered_flow_set_by_user=False
            )
            changed += 1
    return changed


@db_transaction.atomic
def delete_transaction(actor, transaction):
    if not transaction.is_editable_in_full:
        raise ValidationError("Imported and synced transactions are removed by undoing the import.")
    if transaction.transfer_pair_id:
        _unlink(actor, transaction)
    services.delete(actor, transaction)


@db_transaction.atomic
def recategorize(actor, transaction, category):
    """The user picked a category: it sticks (rules never override it) and teaches the rule."""
    services.check_can_write(actor, transaction.user)
    _set_category(actor, transaction, category, CategorySource.USER)
    learn_rule(actor, transaction.user, transaction.merchant_name, category)
    return transaction


@db_transaction.atomic
def apply_ai_category(actor, transaction, category):
    """The user accepted the AI's suggested category for this row (apps/ai/suggestions.py)."""
    services.check_can_write(actor, transaction.user)
    return _set_category(actor, transaction, category, CategorySource.AI)


def similar_transactions(transaction):
    """The user's other transactions from this merchant that would take its category: not ones
    the user categorized themselves, and not ones already in it."""
    if transaction.category_id is None:
        return Transaction.objects.none()
    return (
        Transaction.objects.filter(user=transaction.user_id, merchant_key=transaction.merchant_key)
        .exclude(pk=transaction.pk)
        .exclude(category_source=CategorySource.USER)
        .exclude(category=transaction.category_id)
    )


@db_transaction.atomic
def apply_category_to_similar(actor, transaction):
    """Gives the transaction's category to `similar_transactions`, returning how many changed."""
    services.check_can_write(actor, transaction.user)
    others = list(similar_transactions(transaction))
    for other in others:
        _set_category(actor, other, transaction.category, CategorySource.LEARNED)
    return len(others)


@db_transaction.atomic
def mark_transfer(actor, transaction, pair=None, source=CategorySource.USER):
    """Moves the transaction (and its other half, if picked) to the transfer category, so it
    stops counting as spending or income, and links the two halves. A sync links halves it
    found itself with `source` rule, so they don't count as the user's choice."""
    services.check_can_write(actor, transaction.user)
    already_paired = pair is not None and pair.pk == transaction.transfer_pair_id
    candidates = transfer_candidates(transaction)
    if pair is not None and not already_paired and not candidates.filter(pk=pair.pk).exists():
        raise ValidationError(
            "The other half needs the opposite amount, in another account, within 5 days."
        )
    category = transfer_category(actor, transaction.user)
    if transaction.transfer_pair_id and transaction.transfer_pair_id != getattr(pair, "pk", None):
        _unlink(actor, transaction)
    if pair is not None:
        for dismissal in _dismissals(transaction, pair):
            services.delete(actor, dismissal)
    for half, other in ((transaction, pair), (pair, transaction)):
        if half is not None:
            _set_category(actor, half, category, source, transfer_pair=other)
    return transaction


@db_transaction.atomic
def unmark_transfer(actor, transaction):
    """Unlinks both halves and leaves them uncategorized, counted by their sign again. The two
    aren't offered as a transfer again."""
    services.check_can_write(actor, transaction.user)
    pair = transaction.transfer_pair
    if pair is not None:
        _unlink(actor, transaction)
        _set_category(actor, Transaction.objects.get(pk=pair.pk), None, "")
        dismiss_transfer(actor, transaction, pair)
    _set_category(actor, transaction, None, "")
    return transaction


@db_transaction.atomic
def dismiss_transfer(actor, transaction, pair):
    """The user said these two aren't one transfer: the app stops offering and linking them."""
    services.check_can_write(actor, transaction.user)
    found = _dismissals(transaction, pair).first()
    if found:
        return found
    out, into = sorted((transaction, pair), key=lambda half: half.amount)
    return services.create(
        actor, TransferDismissal, user=transaction.user, money_out=out, money_in=into
    )


def _dismissals(transaction, pair):
    halves = (transaction.pk, pair.pk)
    return TransferDismissal.objects.filter(
        user=transaction.user_id, money_out__in=halves, money_in__in=halves
    )


def _set_category(actor, transaction, category, source, **fields):
    kind = kind_for(transaction.amount, category)
    if transaction.transfer_pair_id and kind != TransactionKind.TRANSFER:
        _unlink(actor, transaction)
    return services.update(
        actor,
        transaction,
        category=category,
        category_source=source if category else "",
        kind=kind,
        **fields,
    )


def _unlink(actor, transaction):
    """Clears both halves' links. Reads the pair from the stored row, since a form may have
    already changed the instance."""
    pair_id = Transaction.objects.filter(pk=transaction.pk).values_list("transfer_pair", flat=True)[
        0
    ]
    for half_id in filter(None, (transaction.pk, pair_id)):
        half = Transaction.objects.get(pk=half_id)
        if half.transfer_pair_id:
            services.update(actor, half, transfer_pair=None)
    transaction.transfer_pair = None


# --- E-transfer labels ---


def clean_label(text):
    """The label text, checked: not empty, not the default wording."""
    text = " ".join((text or "").split())
    if not text:
        raise ValidationError({"label": "Enter a label, such as Rent."})
    if text in PERSON_TRANSFER_MERCHANTS or text == UNKNOWN_MERCHANT:
        raise ValidationError({"label": "Pick a label of your own, such as Rent."})
    return text


@db_transaction.atomic
def set_label(actor, transaction, text):
    """Labels the person on the other side of this e-transfer: their transfers, sent and
    received, past and future, show `text` as the merchant. Only the blind index of the
    person's name is stored. Renames the person's label if they already have one. Returns
    (label, rows relabelled)."""
    services.check_can_write(actor, transaction.user)
    user = transaction.user
    text = clean_label(text)
    stored = Transaction.objects.get(pk=transaction.pk)
    chash = labels.counterparty_hash(stored.raw_description)
    if not chash:
        raise ValidationError("Only a transfer to or from a person can be labelled.")
    fill_counterparty_hashes(actor, user)
    existing = MerchantLabel.objects.filter(user=user, counterparty_hash=chash).first()
    if existing is not None:
        return existing, rename_label(actor, existing, text, also=stored)
    label = services.create(actor, MerchantLabel, user=user, counterparty_hash=chash, label=text)
    rows = _labelled_rows(label, old=None, also=stored)
    for row in rows:
        services.update(actor, row, merchant_name=text)
    return label, len(rows)


@db_transaction.atomic
def rename_label(actor, label, text, also=None):
    """Renames a label and the merchant of the rows that carry it. The merchant rule learned
    for the old name is copied to the new one (if it has none), so categories keep coming.
    Returns how many rows changed."""
    stored = MerchantLabel.objects.get(pk=label.pk)
    services.check_can_write(actor, stored.user)
    text = clean_label(text)
    rows = _labelled_rows(stored, old=stored.label, also=also)
    services.update(actor, label, label=text)
    old_rule = MerchantRule.objects.filter(
        user=stored.user, merchant_key=merchant_key(stored.label)
    ).first()
    if (
        old_rule
        and not MerchantRule.objects.filter(
            user=stored.user, merchant_key=merchant_key(text)
        ).exists()
    ):
        services.create(
            actor,
            MerchantRule,
            user=stored.user,
            merchant_key=merchant_key(text),
            category=old_rule.category,
            source=old_rule.source,
        )
    changed = [row for row in rows if row.merchant_name != text]
    for row in changed:
        services.update(actor, row, merchant_name=text)
    return len(changed)


@db_transaction.atomic
def delete_label(actor, label):
    """Deletes a label; its rows go back to "E-transfer (sent)" or the matching wording.
    Returns how many rows changed."""
    stored = MerchantLabel.objects.get(pk=label.pk)
    services.check_can_write(actor, stored.user)
    rows = list(label_rows(stored))
    for row in rows:
        services.update(actor, row, merchant_name=clean_merchant(row.raw_description, row.amount))
    services.delete(actor, label)
    return len(rows)


def label_rows(label):
    """The transactions that carry this label: its person's, still named by it."""
    return Transaction.objects.filter(
        user=label.user_id,
        counterparty_hash=label.counterparty_hash,
        merchant_key=merchant_key(label.label),
    )


def _labelled_rows(label, old, also):
    """The person's rows a (new or renamed) label applies to: still on the default wording,
    or on the old label; plus `also`, the row the user labelled from."""
    names = set(PERSON_TRANSFER_MERCHANTS) | ({old} if old else set())
    rows = list(
        Transaction.objects.filter(
            user=label.user_id,
            counterparty_hash=label.counterparty_hash,
            merchant_name__in=names,
        )
    )
    if also is not None and all(row.pk != also.pk for row in rows):
        rows.append(also)
    return rows


def fill_counterparty_hashes(actor, user):
    """Sets the counterparty hash on rows saved before labels existed that still carry the
    default e-transfer wording (`backfill_merchants` does every row). Returns how many."""
    services.check_can_write(actor, user)
    filled = 0
    rows = Transaction.objects.filter(
        user=user, counterparty_hash="", merchant_name__in=PERSON_TRANSFER_MERCHANTS
    )
    for row in rows:
        chash = labels.counterparty_hash(row.raw_description)
        if chash:
            services.update(actor, row, counterparty_hash=chash)
            filled += 1
    return filled
