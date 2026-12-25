"""Proposal kinds for categories: add one, rename one and archive one (categories are never
deleted by the AI: deleting moves their transactions, which the Categories page asks about).
Category names already reach the AI (get_categories); a row is named by its "cat-" ref."""

from apps.transactions import services as transaction_services
from apps.transactions.models import Category, CategoryKind

from .. import refs
from .base import Kind, ProposalError, ref_property, typed_name

CATEGORY_REF = ref_property("get_categories")
NAME = {
    "type": "string",
    "minLength": 1,
    "maxLength": 60,
    "description": "The category's name, in the user's words, e.g. \"Coffee\".",
}


def find_category(user, value, what="category"):
    category = refs.find(user, "category", value)
    if category is None:
        raise ProposalError(
            f"There's no active {what} with that ref. Call get_categories for the categories' "
            "refs, or ask the user which one they mean."
        )
    return category


def category_name(value):
    return typed_name(value, "category")


def _once(kind, obj, earlier, what):
    if any(d.kind.name == kind.name and d.obj.pk == obj.pk for d in earlier):
        raise ProposalError(f"You already proposed {what} this category in this answer.")


class AddCategory(Kind):
    name = "add_category"
    label = "Add a category"
    description = (
        "Propose a new category (or a subcategory under a top-level one, by its ref from "
        "get_categories). It's only a proposal: the user confirms it in the app."
    )
    properties = {
        "name": NAME,
        "kind": {
            "type": "string",
            "enum": list(CategoryKind.values),
            "description": "Optional. expense (default), income or transfer; a subcategory's "
            "is its parent's.",
        },
        "parent_ref": {
            **CATEGORY_REF,
            "description": "Optional. The top-level category it goes under (its ref from "
            "get_categories).",
        },
    }
    required = ("name",)
    fields = {"name": "text", "kind": "text", "parent": "category"}
    writes = (Category,)
    about = ("name",)

    def parse(self, user, arguments):
        parent = None
        if arguments.get("parent_ref"):
            parent = find_category(user, arguments["parent_ref"], "parent category")
        kind = arguments.get("kind") or (parent.kind if parent else CategoryKind.EXPENSE)
        return {"name": category_name(arguments["name"]), "kind": kind, "parent": parent}

    def build(self, user, values):
        return Category(
            user=user,
            name=values["name"],
            kind=values.get("kind") or CategoryKind.EXPENSE,
            parent=values.get("parent"),
        )

    def check_draft(self, obj, earlier, today):
        if any(
            isinstance(d.obj, Category) and d.obj.name.casefold() == obj.name.casefold()
            for d in earlier
        ):
            raise ProposalError("You already proposed a category with this name in this answer.")

    def summary(self, obj):
        under = f" under {obj.parent.name}" if obj.parent_id else ""
        return f"Add the {obj.get_kind_display().lower()} category “{obj.name}”{under}"

    def preview(self, obj):
        rows = [
            ["Category", obj.name],
            ["Kind", obj.get_kind_display()],
            ["Under", obj.parent.name if obj.parent_id else "Top level"],
        ]
        notes = ["It's empty to start: move transactions into it, or give it a budget."]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        fields = {
            "user": user,
            "name": values["name"],
            "kind": values.get("kind") or CategoryKind.EXPENSE,
            "parent": values.get("parent"),
        }
        return [("create", transaction_services.create_category(actor, **fields))]

    def form(self, user, obj, data=None):
        from ..forms import CategoryProposalForm

        return CategoryProposalForm(data, instance=obj, user=user)


class UpdateCategory(Kind):
    name = "update_category"
    label = "Rename a category"
    description = (
        "Propose a new name for one of the user's categories, named by its ref from "
        "get_categories. Its transactions, rules and budget go with it. It's only a "
        "proposal: the user confirms it in the app."
    )
    properties = {"ref": CATEGORY_REF, "name": {**NAME, "description": "Its new name."}}
    required = ("ref", "name")
    fields = {"category": "named_category", "name": "text"}
    writes = (Category,)
    about = ("category",)

    def parse(self, user, arguments):
        category = find_category(user, arguments["ref"])
        name = category_name(arguments["name"])
        if name == category.name:
            raise ProposalError(f"The category is already called {name}.")
        return {"category": category, "name": name}

    def build(self, user, values):
        category = Category.objects.get(pk=values["category"].pk)
        category.current = category.name
        category.name = values["name"]
        return category

    def check_draft(self, obj, earlier, today):
        _once(self, obj, earlier, "renaming")

    def summary(self, obj):
        return f"Rename the category “{obj.current}” to “{obj.name}”"

    def preview(self, obj):
        rows = [
            ["Category", f"{obj.name} (now {obj.current})"],
            ["Kind", obj.get_kind_display()],
            ["Transactions", str(obj.transactions.count())],
        ]
        notes = ["Its transactions, merchant rules, subcategories and budget keep it."]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        category = Category.objects.get(pk=values["category"].pk)
        updated = transaction_services.update_category(actor, category, name=values["name"])
        return [("update", updated)]

    def form(self, user, obj, data=None):
        from ..forms import CategoryRenameForm

        return CategoryRenameForm(data, instance=obj, user=user)


class EndCategory(Kind):
    name = "end_category"
    label = "Archive a category"
    description = (
        "Propose archiving one of the user's categories (no longer used), named by its ref "
        "from get_categories. Its transactions keep it. It's only a proposal: the user "
        "confirms it in the app."
    )
    properties = {"ref": CATEGORY_REF}
    required = ("ref",)
    fields = {"category": "named_category"}
    writes = (Category,)
    about = ("category",)

    def parse(self, user, arguments):
        return {"category": find_category(user, arguments["ref"])}

    def build(self, user, values):
        category = Category.objects.get(pk=values["category"].pk)
        category.archived = True
        return category

    def check_draft(self, obj, earlier, today):
        _once(self, obj, earlier, "archiving")

    def summary(self, obj):
        return f"Archive the category “{obj.name}”"

    def preview(self, obj):
        rows = [
            ["Category", obj.name],
            ["Transactions", f"{obj.transactions.count()} (they keep it)"],
        ]
        notes = [
            "An archived category leaves the pickers, and new transactions from its merchants "
            "aren't put in it. It can be restored from the Categories page."
        ]
        if obj.budgets.exists():
            notes.append("Its budget stays until you delete it on the Budgets page.")
        children = obj.children.filter(archived=False).count()
        if children:
            plural = "y" if children == 1 else "ies"
            notes.append(f"Its {children} subcategor{plural} stay active.")
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        category = Category.objects.get(pk=values["category"].pk)
        return [("update", transaction_services.set_category_archived(actor, category, True))]

    def form(self, user, obj, data=None):
        from ..forms import CategoryPickForm

        return CategoryPickForm(data, user=user, initial={"category": obj.pk})
