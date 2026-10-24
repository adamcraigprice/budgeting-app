"""Writes to categories, transactions and merchant rules. Every function takes an Actor and audits
through core; views never save these models themselves."""

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction

from apps.core import crypto, services

from .models import (
    Category,
    CategoryKind,
    CategorySource,
    Color,
    MerchantRule,
    Transaction,
    TransactionKind,
    TransactionSource,
    merchant_key,
    transfer_candidates,
)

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
    """Adds the default categories the user doesn't already have a category named like."""
    taken = _taken_names(user)
    return [
        services.create(actor, Category, user=user, name=name, kind=kind, color=color)
        for name, kind, color in DEFAULT_CATEGORIES
        if name.casefold() not in taken
    ]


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


def learn_rule(actor, user, merchant_name, category):
    """Remembers that this merchant goes in `category` (or forgets it when category is None)."""
    key = merchant_key(merchant_name)
    if not key:
        return None
    rule = MerchantRule.objects.filter(user=user, merchant_key=key).first()
    if category is None:
        if rule:
            services.delete(actor, rule)
        return None
    if rule:
        return services.update(actor, rule, category=category)
    return services.create(actor, MerchantRule, user=user, merchant_key=key, category=category)


# --- Transactions ---


def kind_for(amount, category):
    """A category decides the kind; an uncategorized row is spending if money left."""
    if category is not None:
        return TransactionKind(category.kind)
    return TransactionKind.EXPENSE if amount < 0 else TransactionKind.INCOME


@db_transaction.atomic
def create_transaction(actor, *, account, merchant_name, amount, category=None, **fields):
    """Saves a manual transaction. A chosen category teaches the merchant rule; without one, the
    rule (if any) picks the category."""
    services.check_can_write(actor, account.user)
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


def create_imported_transaction(
    actor,
    *,
    import_batch,
    date,
    amount,
    merchant_name,
    raw_description,
    category,
    category_source,
    confidence=None,
):
    """Saves a confirmed import row. The caller has stripped identifiers from the description and
    decided the category, its source and confidence; learning rules from review choices is
    theirs too."""
    account = import_batch.account
    return services.create(
        actor,
        Transaction,
        user=account.user,
        account=account,
        import_batch=import_batch,
        date=date,
        amount=amount,
        currency=account.currency,
        merchant_name=merchant_name,
        raw_description=raw_description,
        description_hash=description_hash(raw_description),
        category=category,
        category_source=category_source if category else "",
        confidence=confidence if category else None,
        kind=kind_for(amount, category),
        source=TransactionSource.IMPORT,
    )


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
    description and decided the category, its source and confidence."""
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
def delete_imported_transaction(actor, transaction):
    """Undoing an import, or Plaid removing a synced row, calls this; the transaction's other
    half stays, unlinked."""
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
    for half, other in ((transaction, pair), (pair, transaction)):
        if half is not None:
            _set_category(actor, half, category, source, transfer_pair=other)
    return transaction


@db_transaction.atomic
def unmark_transfer(actor, transaction):
    """Unlinks both halves and leaves them uncategorized, counted by their sign again."""
    services.check_can_write(actor, transaction.user)
    pair = transaction.transfer_pair
    if pair is not None:
        _unlink(actor, transaction)
        _set_category(actor, Transaction.objects.get(pk=pair.pk), None, "")
    _set_category(actor, transaction, None, "")
    return transaction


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
