"""Keeps settled rollover periods matching the data: a transaction added, edited, deleted or
undone in a settled period (from any path: imports, Plaid sync, manual edits, merges, category
deletes) marks the user's budgets for re-settling from its date (`rollover.mark_changed`). A
category moving to another parent marks everything, since it changes which budget counts it."""

from datetime import date

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from apps.transactions.models import Category, Transaction
from apps.transactions.signals import transactions_added

from . import rollover

# The fields that decide which budget and period a transaction counts in, and how much.
COUNTED = ("date", "amount", "currency", "kind", "category_id")


def _counted(row):
    return tuple(getattr(row, name) for name in COUNTED)


@receiver(pre_save, sender=Transaction, dispatch_uid="rollover_transaction_before")
def remember_counted(sender, instance, raw=False, **kwargs):
    instance._rollover_before = None
    if raw or instance._state.adding:
        return
    instance._rollover_before = (
        Transaction.objects.filter(pk=instance.pk).values_list(*COUNTED).first()
    )


@receiver(post_save, sender=Transaction, dispatch_uid="rollover_transaction_saved")
def transaction_saved(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    before = getattr(instance, "_rollover_before", None)
    if not created and before is not None and tuple(before) == _counted(instance):
        return  # a merchant name, notes or link changed: nothing counted moved
    days = [instance.date] + ([before[0]] if before else [])
    rollover.mark_changed(instance.user_id, min(days))


@receiver(transactions_added, dispatch_uid="rollover_transactions_added")
def transactions_saved_together(sender, user_id, day, **kwargs):
    rollover.mark_changed(user_id, day)


@receiver(post_delete, sender=Transaction, dispatch_uid="rollover_transaction_deleted")
def transaction_deleted(sender, instance, origin=None, **kwargs):
    # Deleting many at once (an undone import, an account) marks a day only if it's earlier than
    # the ones that delete has marked already.
    marked = vars(origin).setdefault("_rollover_marked", {}) if origin is not None else {}
    if instance.date < marked.get(instance.user_id, date.max):
        rollover.mark_changed(instance.user_id, instance.date)
        marked[instance.user_id] = instance.date


@receiver(pre_save, sender=Category, dispatch_uid="rollover_category_moved")
def category_moved(sender, instance, raw=False, **kwargs):
    if raw or instance._state.adding:
        return
    parent = Category.objects.filter(pk=instance.pk).values_list("parent_id", flat=True).first()
    if parent != instance.parent_id:
        rollover.mark_changed(instance.user_id, date.min)
