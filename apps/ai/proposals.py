"""AI proposals: the only way the AI can change anything, and only once the user confirms.

The chat model may call a propose tool (`kinds.KINDS`: add, change or end income and recurring
expenses, add a detected recurring charge, set a category's budget, add or change a savings
goal, add or change a term, turn term mode on or off, set a year's tuition, contribution room
or the FHSA details) with
arguments under a strict schema. Its kind parses them (money as text into Decimal, dates,
category names into the user's own categories, opaque refs into the user's own rows) and
validates them with the model's own `full_clean`; anything missing or invalid goes back to the
model as an error to ask the user about, never filled in by guessing. A valid call becomes a
pending `AIProposal` with a summary and a preview computed in Python. The user confirms, tweaks
(the app's own form) or rejects it. Confirming applies it through the app's services in one
transaction, audited with actor AI and a link to the proposal.

The proposals from one chat answer form a `ProposalBundle` ("new co-op Jan-April plus rent until
April" is two proposals, one bundle) whose preview is the effect on projected monthly savings,
worked out by the monthly plan (`planning.plan.compare`: gross pay after estimated deductions)
as if they were all confirmed. Confirm all applies every pending one in one transaction.

Deletes (`delete_` kinds) are apart: each is confirmed on its own, never by Confirm all, and
left out of the bundle's effect (each delete's own preview has the plan's change without it).

No kind moves money or writes anything on `kinds.NEVER_AVAILABLE`; confirming checks what was
written against the kind's own `writes`."""

import json
from dataclasses import dataclass, field
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.budgets.models import Budget, SinkingFund
from apps.core import services as core_services
from apps.core.audit import Actor
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.planning.plan import compare

from . import scanner
from .kinds import KINDS, NEVER_AVAILABLE, TOOLS, Kind, ProposalError
from .kinds.base import SECOND_ONE, cad, drafting_on, errors_text, signed
from .models import AIProposal, ProposalBundle, ProposalStatus, ProposalVerb

__all__ = ["KINDS", "TOOLS", "ProposalError", "cad", "signed"]

# Proposals one chat turn may make.
MAX_PER_TURN = 10
# Days a proposal waits for a decision before it expires.
EXPIRY_DAYS = 7

# --- Drafts (during a chat turn) and saved proposals ---


@dataclass
class Draft:
    """A propose call that passed every check, before the turn's answer saves it."""

    kind: Kind
    values: dict
    summary: str
    preview: dict
    obj: object = None  # the unsaved object it describes
    model_summary: str = ""  # the summary as the model is told it (no goal names)
    # The ids of the chat's earlier cards the model was told about with it (`about_earlier`).
    earlier: list = field(default_factory=list)

    def tool_result(self):
        """What the model is told: the proposal waits for the user, with its preview."""
        return {
            "status": "Proposed. Nothing has changed yet: the user confirms, tweaks or "
            "rejects it on the card under your answer. The card has these figures, so answer in "
            "a sentence or two.",
            "summary": self.model_summary or self.summary,
            "preview": {
                "rows": self.preview["rows"],
                "notes": self.preview.get("warnings", []) + self.preview["notes"],
            },
        }


def dump_draft(found):
    """A Draft as JSON-ready data, kept with a chat turn that waits between requests."""
    return {
        "tool": found.kind.name,
        "values": found.kind.dump(found.values),
        "summary": found.summary,
        "preview": found.preview,
        "earlier": found.earlier,
    }


def load_draft(user, data):
    """The Draft `dump_draft` kept, checked again against today's data; None when it no
    longer holds (its category was deleted since, say), so it's left out of the bundle."""
    kind = KINDS.get(data.get("tool"))
    if kind is None:
        return None
    try:
        values = kind.load(user, data["values"])
        obj = kind.check(user, values)
    except ProposalError:
        return None
    told, earlier = kind.model_summary(obj), data.get("earlier", [])
    return Draft(kind, values, data["summary"], data["preview"], obj, told, earlier)


def draft(user, name, arguments, earlier=(), today=None):
    """A Draft for one propose call, or ProposalError saying what's wrong. `earlier` holds the
    turn's drafts so far (one bundle): a second budget for the same category is refused. With
    `today` (a chat turn), a date that's already over (income, an expense, a goal's target) is
    refused too: it's almost always the wrong year."""
    kind = KINDS.get(name)
    if kind is None:
        raise ProposalError("Unknown tool.")
    with drafting_on(today):
        values = kind.parse(user, arguments)
        if today is not None:
            kind.check_values(values, today)
        obj = kind.check(user, values)
        kind.check_draft(obj, earlier, today)
        preview = kind.preview_on(obj, today)
    return Draft(kind, values, kind.summary(obj), preview, obj, kind.model_summary(obj))


def is_delete(found):
    """Whether a Draft, a Kind or an AIProposal deletes."""
    kind = getattr(found, "kind", None)
    return (kind.verb if isinstance(kind, Kind) else found.verb) == "delete"


# --- The bundle's effect on projected monthly savings ---

EFFECT_NOTE = (
    "Projected savings is what the monthly plan leaves over each month: income after "
    "estimated tax, CPP and EI, less recurring expenses, budgets, sinking funds and goals."
)


# What the monthly plan counts: other proposals (a term, a setting, room) change none of it.
PLAN_MODELS = (IncomePeriod, RecurringExpense, Budget, SinkingFund)


def plan_objects(objects):
    """The plan rows `objects` would change: each object's own `plan_changes` when it has them
    (a term's template items, an item split by a change from a date), else itself, keeping
    only what the monthly plan counts."""
    found = []
    for obj in objects:
        found += [o for o in getattr(obj, "plan_changes", [obj]) if isinstance(o, PLAN_MODELS)]
    return found


def effect(user, objects, today=None):
    """What confirming `objects` (unsaved, validated) would do to the monthly plan's projected
    left over, month by month and on average, as preview rows; None when there's nothing the
    plan counts."""
    objects = plan_objects(objects)
    if not objects:
        return None
    result = compare(user, objects, today or timezone.localdate())
    months = result.months
    window = f"{months[0].span.start:%b %Y} to {months[-1].span.start:%b %Y}"
    rows = [
        [
            "Projected savings a month",
            f"{cad(result.average_before)} now, {cad(result.average_after)} with "
            f"{'this change' if len(objects) == 1 else 'these changes'} (average, {window})",
        ],
        ["Change a month", signed(result.average_change)],
        [f"Change over {len(months)} months", signed(result.total_change)],
    ]
    notes = [EFFECT_NOTE]
    changed = result.changed
    average = result.average_change
    line = f"{cad(abs(average))} {'less' if average < 0 else 'more'} a month"
    if not average:
        line = "No change"
    elif {cad(m.change) for m in months} != {cad(average)}:
        line += " on average"
    if not changed:
        notes.insert(0, "This doesn't change projected savings in these months.")
    elif len(changed) < len(months):
        notes.append("Other months don't change.")
    return {
        "line": line,
        "rows": rows,
        "months": [
            [f"{m.span.start:%b %Y}", cad(m.before), cad(m.after), signed(m.change)]
            for m in changed
        ],
        "notes": notes,
    }


def bundle_result(user, drafts, today=None):
    """The turn's bundle so far, for the model after each propose call: the summaries and the
    effect of confirming them all (without the page's explanatory notes)."""
    found = effect(user, [d.obj for d in drafts if not is_delete(d)], today)
    if found:
        found = {"rows": found["rows"], "months_changed": found["months"]}
    result = {
        "bundle": [d.model_summary or d.summary for d in drafts],
        "effect_on_projected_monthly_savings": found,
    }
    if any(is_delete(d) for d in drafts):
        result["note"] = (
            "Deletes aren't in the effect: the user confirms each one on its own, and its "
            "preview has the plan's change."
        )
    return result


def save(user, conversation, message, drafts, today=None):
    """Saves a turn's drafts as one bundle of pending proposals, with the bundle's effect
    (written by the system, not audited: they change nothing until confirmed)."""
    if not drafts:
        return []
    kept = [d for d in drafts if not is_delete(d)]
    found = effect(user, [d.obj or d.kind.check(user, d.values) for d in kept], today)
    bundle = ProposalBundle.objects.create(
        user=user,
        conversation=conversation,
        message=message,
        effect=json.dumps(found) if found else "",
    )
    saved = [
        AIProposal.objects.create(
            user=user,
            bundle=bundle,
            conversation=conversation,
            message=message,
            tool=d.kind.name,
            verb=d.kind.verb,
            summary=d.summary,
            args=json.dumps(d.kind.dump(d.values)),
            preview=_stored(d.preview, d.model_summary or d.summary),
        )
        for d in drafts
    ]
    replace_earlier(conversation, bundle, saved, [d.earlier for d in drafts])
    return saved


# What a waiting proposal's preview keeps about the others in its chat (`replace_earlier`):
# whose place it took, the ones like it the user kept, that the user kept this one, and the ones
# the model was told it would replace or wait beside when saving did neither (`_since_told`).
MARKS = ("replaces", "also_kept", "kept", "differs")


def _stored(preview, told, earlier=None):
    """A preview as saved, with what the model was `told` the proposal is, without the names it
    mustn't see: it hears later what became of it (`what_became`). `earlier`: the preview it's
    written over, whose `MARKS` stay."""
    marks = {key: earlier[key] for key in MARKS if key in earlier} if earlier else {}
    return json.dumps({**preview, "told": told, **marks})


# --- Correcting one: a later proposal about the same thing takes its place ---


def _day_proposed(proposal):
    return timezone.localdate(proposal.created_at)


def _waiting_in(conversation):
    """The chat's proposals still waiting, oldest first."""
    return (
        AIProposal.objects.for_user(conversation.user)
        .filter(conversation=conversation, status=ProposalStatus.PENDING)
        .order_by("created_at")
    )


def _corrected(new, waiting):
    """For each of the `new` proposals of one answer, as (kind, stored args) in order: the one of
    the chat's `waiting` ones it takes the place of (`Kind.likeness`), or None, and those like it
    the user chose to keep. One is replaced only once."""
    waiting, today, found = list(waiting), timezone.localdate(timezone.now()), []
    for kind, args in new:
        alike = [
            (kind.likeness(args, old.args_data), order, old)
            for order, old in enumerate(waiting)
            if old.tool == kind.name
            and (not kind.corrected_same_day or _day_proposed(old) == today)
        ]
        alike = sorted(each for each in alike if each[0])  # the likeliest, then latest, last
        kept = [old for *_, old in alike if old.preview_data.get("kept")]
        others = [old for *_, old in alike if old not in kept]
        if others:
            waiting.remove(others[-1])
        found.append((others[-1] if others else None, kept))
    return found


def about_earlier(user, conversation, drafts):
    """What saving the turn's `drafts` will do to the chat's earlier cards because of the last
    one, for the model before it writes its answer (what_became still calls them waiting): which
    stops waiting, and which waits as well because the user kept it. {} when none does. The last
    draft remembers which they were: by the time it's saved, that may have changed."""
    if conversation is None or conversation.pk is None or conversation.user_id != user.pk:
        return {}
    new = [(d.kind, d.kind.dump(d.values)) for d in drafts]
    replaced, kept = _corrected(new, _waiting_in(conversation))[-1]
    drafts[-1].earlier = [str(old.pk) for old in (replaced, *kept) if old]
    said = []
    if replaced:
        said.append(
            f"This takes the place of the earlier “{_told(replaced)}”, which stops waiting by "
            "itself: say so."
        )
    if kept:
        names = " and ".join(f"“{_told(old)}”" for old in kept)
        said.append(
            f"The user kept {names}, so {'that waits' if len(kept) == 1 else 'those wait'} as well."
        )
    return {"earlier": " ".join(said)} if said else {}


def replace_earlier(conversation, bundle, saved, told):
    """Each of these new proposals takes the place of the one it corrects (`_corrected`), so
    there's one card to confirm, not two. Both cards say so and offer to keep both (`restore`):
    two purchases at one shop on one day look the same as a correction. One the user chose to keep
    is never replaced; the new card names it. `told`: for each, the ids of the ones the model was
    told about; any that saving leaves alone (confirmed since, say) is marked on the new card."""
    if conversation is None:
        return
    # Locked: one the user confirms at this very moment stays confirmed.
    waiting = _waiting_in(conversation).select_for_update().exclude(bundle=bundle)
    found = _corrected([(KINDS[new.tool], new.args_data) for new in saved], waiting)
    for new, (old, kept), earlier in zip(saved, found, told, strict=True):
        marks = {"also_kept": [each.summary for each in kept]} if kept else {}
        if differs := set(earlier) - {str(each.pk) for each in (old, *kept) if each}:
            marks["differs"] = sorted(differs)
        if old:
            old.status, old.decided_at = ProposalStatus.REJECTED, timezone.now()
            old.preview = json.dumps({**old.preview_data, "replaced_by": str(new.pk)})
            old.save(update_fields=["status", "decided_at", "preview", "updated_at"])
            marks["replaces"] = {"id": str(old.pk), "summary": old.summary}
        if marks:
            new.preview = json.dumps({**new.preview_data, **marks})
            new.save(update_fields=["preview", "updated_at"])


def restore(user, proposal):
    """Puts back a proposal a later one replaced, waiting for the user again: they meant both.
    The EXPIRY_DAYS of both start again, from `decided_at`: keeping them was a decision. Returns
    whether the later one still waits too."""
    with transaction.atomic():
        locked = AIProposal.objects.select_for_update().get(pk=proposal.pk)
        if locked.user_id != user.pk:
            raise ValidationError("This proposal isn't yours.")
        preview = locked.preview_data
        by = preview.pop("replaced_by", None)
        if locked.status != ProposalStatus.REJECTED or not by:
            raise ValidationError("Both changes are there already.")
        now, both = timezone.now(), False
        for later in AIProposal.objects.for_user(user).filter(pk=by):
            if later.status == ProposalStatus.PENDING:
                later.decided_at, both = now, True
            later.preview = json.dumps(
                {k: v for k, v in later.preview_data.items() if k != "replaces"}
            )
            later.save(update_fields=["preview", "decided_at", "updated_at"])
        core_services.update(
            Actor.for_user(user),
            locked,
            status=ProposalStatus.PENDING,
            decided_at=now,
            preview=json.dumps({**preview, "kept": True}),
        )
    return both


# What the model hears a proposal's state is.
BECAME = {
    ProposalStatus.PENDING: "still waiting for the user to confirm",
    ProposalStatus.CONFIRMED: "confirmed: it's done, and the tools' figures include it",
    ProposalStatus.REJECTED: "rejected: nothing changed",
    ProposalStatus.EXPIRED: "expired: nothing changed",
}


def _told(proposal):
    """A proposal as the model was told it, never a name on the card, and only what kind it is
    when that would be blocked (an email address typed in a label while adjusting it)."""
    kind, told = KINDS.get(proposal.tool), proposal.preview_data.get("told")
    if not told or scanner.scan_text(told):
        return kind.label if kind else "A change"
    return told


def what_became(user, conversation):
    """What became of the changes proposed in a chat, for the model: earlier answers in the
    history still call them waiting. "" when the chat has none."""
    if conversation is None or conversation.pk is None:
        return ""
    recent = AIProposal.objects.for_user(user).filter(conversation=conversation)
    lines = []
    for proposal in reversed(recent.order_by("-created_at")[:MAX_PER_TURN]):
        replaced = proposal.preview_data.get("replaced_by")
        state = "replaced by a later one" if replaced else BECAME[proposal.status]
        lines.append(f"- {_told(proposal)}: {state}.")
    if not lines:
        return ""
    return (
        "\n\nWhere the changes proposed in this chat are now, whatever earlier answers say:\n"
        + "\n".join(lines)
    )


def _pending(user):
    """The user's pending proposals, each with when its EXPIRY_DAYS began: proposed, or kept
    (`restore`)."""
    return (
        AIProposal.objects.for_user(user)
        .filter(status=ProposalStatus.PENDING)
        .alias(since=Coalesce("decided_at", "created_at"))
    )


def expire_stale(user, now=None):
    """Marks the user's proposals left pending for EXPIRY_DAYS as expired."""
    now = now or timezone.now()
    stale = _pending(user).filter(since__lt=now - timedelta(days=EXPIRY_DAYS))
    return stale.update(status=ProposalStatus.EXPIRED, decided_at=now)


def waiting(user, now=None):
    """The user's proposals still waiting for a decision: pending and not yet past
    EXPIRY_DAYS (those are about to be marked expired by `expire_stale`). Reads nothing else,
    so it's cheap enough for every page (the Assistant item's count)."""
    now = now or timezone.now()
    return _pending(user).filter(since__gte=now - timedelta(days=EXPIRY_DAYS))


def kind_of(proposal):
    kind = KINDS.get(proposal.tool)
    if kind is None:
        raise ProposalError("This kind of proposal can't be applied any more.")
    return kind


def review(proposal):
    """(object, summary, preview) for the proposal against today's data, or ProposalError
    (a category deleted since, a budget that changed, and so on)."""
    kind = kind_of(proposal)
    values = kind.load(proposal.user, proposal.args_data)
    obj = kind.check(proposal.user, values)
    return obj, kind.summary(obj), kind.preview(obj)


class AlreadyDone(ValidationError):
    """The user already decided it just this way (a second press): nothing went wrong."""


def _closed(closed, wanted):
    """The error when none of the `closed` proposals waits any more; `wanted` is what this press
    was for."""
    statuses = [proposal.status for proposal in closed]
    if any("replaced_by" in proposal.preview_data for proposal in closed):
        return ValidationError(
            "A later change in the chat took this one's place, so nothing changed. To have both, "
            "press Keep this one too."
        )
    if wanted in statuses:
        return AlreadyDone(f"You've already {wanted} this.")
    if ProposalStatus.EXPIRED in statuses:
        return ValidationError(
            f"This waited more than {EXPIRY_DAYS} days, so it has expired. Ask the assistant for "
            "it again."
        )
    was = statuses[0] if statuses else "decided"
    return ValidationError(f"You've already {was} this, so nothing changed.")


def _decide(proposal, user, wanted=ProposalStatus.PENDING):
    """The proposal, locked, if `user` may still decide it; else ValidationError."""
    locked = AIProposal.objects.select_for_update().get(pk=proposal.pk)
    if locked.user_id != user.pk:
        raise ValidationError("This proposal isn't yours.")
    if locked.status != ProposalStatus.PENDING:
        raise _closed([locked], wanted)
    return locked


def _check_written(kind, written):
    """Raises ProposalError (rolling the confirm back) when `apply` wrote a model its kind
    doesn't list in `writes`, or one the AI may never reach."""
    for _, obj in written:
        label = obj._meta.label
        if label in NEVER_AVAILABLE or not isinstance(obj, kind.writes):
            raise ProposalError("This proposal tried to change something it can't.")


def _apply(user, locked):
    """Applies one locked pending proposal as the AI and records the user's confirmation;
    returns the object it describes (as checked just before)."""
    kind = kind_of(locked)
    values = kind.load(user, locked.args_data)
    obj = kind.check(user, values)
    # A delete's summary and preview are what it was confirmed as: the row is gone after.
    shown = (kind.summary(obj), kind.preview(obj)) if is_delete(kind) else None
    written = kind.apply(Actor.ai(user, locked), user, values)
    _check_written(kind, written)
    summary, preview = shown or (kind.summary(obj), kind.preview(obj))
    preview.pop("warnings", None)  # they're about deciding; the row they'd find now is this one
    told = locked.preview_data.get("told") or kind.label
    core_services.update(
        Actor.for_user(user),
        locked,
        status=ProposalStatus.CONFIRMED,
        decided_at=timezone.now(),
        summary=summary,
        preview=_stored(preview, told),
        applied=[
            {"type": o._meta.label_lower, "id": str(o.pk), "action": action}
            for action, o in written
        ],
    )
    return obj


def confirm(user, proposal):
    """Applies the proposal through the services in one transaction, as the AI (each write's
    AuditEvent links the proposal), and records the user's confirmation. Raises
    ValidationError (nothing changed) when it can't be applied."""
    expire_stale(user)
    try:
        with transaction.atomic():
            locked = _decide(proposal, user, ProposalStatus.CONFIRMED)
            _apply(user, locked)
    except AlreadyDone:
        raise
    except ProposalError as error:
        raise ValidationError(error.message) from None
    except ValidationError as error:
        raise ValidationError(errors_text(error)) from None
    return locked


def reject(user, proposal):
    with transaction.atomic():
        locked = _decide(proposal, user, ProposalStatus.REJECTED)
        return core_services.update(
            Actor.for_user(user),
            locked,
            status=ProposalStatus.REJECTED,
            decided_at=timezone.now(),
        )


def tweak_form(proposal, data=None):
    """The app's own form for the proposal's object, filled with the proposal's values."""
    kind = kind_of(proposal)
    values = kind.load(proposal.user, proposal.args_data)
    return kind.form(proposal.user, kind.build(proposal.user, values), data)


def tweak(user, proposal, form):
    """Saves the user's changes from a valid `tweak_form` onto the pending proposal (audited
    as the user); it still waits for Confirm."""
    kind = kind_of(proposal)
    with transaction.atomic():
        locked = _decide(proposal, user)
        values = kind.load(user, locked.args_data)
        typed = {k: v for k, v in form.model_data().items() if k in kind.fields}
        # The form shows the saved thing whole: what neither the proposal nor the user changes
        # stays out, or a later change to it would take this one's place.
        for name in kind.changes:
            if values.get(name) is None and name in form.fields and name not in form.changed_data:
                typed.pop(name, None)
        values.update(typed)
        obj = kind.check(user, values)
        return core_services.update(
            Actor.for_user(user),
            locked,
            args=json.dumps(kind.dump(values)),
            summary=kind.summary(obj),
            preview=_stored(kind.preview(obj), kind.model_summary(obj), locked.preview_data),
            tweaked=True,
        )


def present(proposal):
    """Sets what a page shows for the proposal: a pending one is reviewed against today's
    data (`shown_summary`, `shown_preview`, or `problem` when it can't be applied as it is);
    a decided one shows what was stored."""
    proposal.problem = ""
    proposal.reviewed = None
    proposal.shown_summary = proposal.summary
    proposal.shown_preview = proposal.preview_data
    if proposal.status == ProposalStatus.PENDING:
        try:
            proposal.reviewed, proposal.shown_summary, proposal.shown_preview = review(proposal)
        except ProposalError as error:
            proposal.problem = error.message
    _lay_out(proposal)
    return proposal


def _minus(text):
    """Amounts below zero as the pages write them: −$1,234.50."""
    return text.replace("-$", "−$")


def _rows(rows):
    return [[_minus(text) for text in row] for row in rows]


# What confirming does when the earlier card it was to replace is confirmed already.
TWICE = (
    "Confirming this adds a second one, so you'd have both. If this corrects it, reject this and "
    "edit what you confirmed."
)
AGAIN = "Confirming this changes it again."


def _since_told(proposal):
    """What's true of the earlier cards the answer was wrong about (`differs`). Worked out each
    time the card shows, as the user may have decided or changed either one since."""
    ids, adds = proposal.preview_data.get("differs", []), proposal.verb == ProposalVerb.ADD
    lines = []
    for old in AIProposal.objects.for_user(proposal.user).filter(pk__in=ids).order_by("created_at"):
        if old.preview_data.get("replaced_by"):
            continue  # another answer took its place, so it did stop waiting
        state, then = f"Already {old.get_status_display().lower()}", "It changed nothing."
        if old.status == ProposalStatus.PENDING:
            both = "Confirm both and you'd have both. " if adds else ""
            state, then = "Still waiting too", f"{both}If this corrects it, reject that one."
        elif old.status == ProposalStatus.CONFIRMED:
            then = "" if proposal.problem else TWICE if adds else AGAIN
        lines.append(_minus(f"{state}: {old.summary}. {then}".strip()))
    return lines


def _lay_out(proposal):
    """The card's parts: `key_rows`, `warnings` and `notes` show, `more_rows`, `more_notes` and
    `months` fold. Once it's decided, all of it folds under what was decided."""
    preview, kind = proposal.shown_preview, KINDS.get(proposal.tool)
    waits = proposal.status == ProposalStatus.PENDING
    shows, said = (kind.key_rows, kind.said_rows) if kind else (None, ())
    whole = waits and shows is None
    rows = _rows(preview["rows"] + preview.get("private_rows", []))
    if whole:
        shown, folded = [row for row in rows if row[0] not in said], []
    else:
        shown = [row for row in rows if waits and row[0] in shows]
        folded = [row for row in rows if row not in shown]
    proposal.key_rows, proposal.more_rows = shown, folded
    proposal.shown_summary = _minus(proposal.shown_summary)
    proposal.notes = preview["notes"] if whole else []
    proposal.more_notes = [] if whole else preview["notes"]
    since = _since_told(proposal) if waits else []
    own = preview.get("warnings", []) if waits else []
    if any(line.endswith(TWICE) for line in since):  # the kind's own warning would repeat it
        own = [warning for warning in own if not warning.endswith(SECOND_ONE)]
    proposal.warnings = since + own
    proposal.months = preview["months"]
    stored = proposal.preview_data
    proposal.replaced_by = stored.get("replaced_by", "")
    proposal.replaces = stored.get("replaces") if waits else None
    proposal.also_kept = stored.get("also_kept", []) if waits else []
    proposal.has_more = bool(proposal.more_rows or proposal.more_notes or proposal.months)


# --- Bundles ---


def _pending_in(bundle, user, wanted, deletes=True):
    """The bundle's pending proposals (without deletes unless `deletes`), locked, oldest
    first; ValidationError when none."""
    if bundle.user_id != user.pk:
        raise ValidationError("This proposal isn't yours.")
    pending = list(
        AIProposal.objects.select_for_update()
        .filter(bundle=bundle, user=user, status=ProposalStatus.PENDING)
        .order_by("created_at")
    )
    if not deletes:
        if pending and all(is_delete(p) for p in pending):
            raise ValidationError("Confirm each delete on its own.")
        pending = [p for p in pending if not is_delete(p)]
    if not pending:
        raise _closed(list(bundle.proposals.all()), wanted)
    return pending


def confirm_bundle(user, bundle):
    """Applies every pending proposal in the bundle but the deletes (each is confirmed on its
    own) in one transaction (all or none), as `confirm` does each, and stores the bundle's
    effect as confirmed. Returns the confirmed proposals; raises ValidationError naming the
    one that can't be applied."""
    expire_stale(user)
    with transaction.atomic():
        pending = _pending_in(bundle, user, ProposalStatus.CONFIRMED, deletes=False)
        objects = []
        for locked in pending:
            try:
                kind = kind_of(locked)
                objects.append(kind.check(user, kind.load(user, locked.args_data)))
            except ProposalError as error:
                raise ValidationError(f"“{locked.summary}”: {error.message}") from None
        found = effect(user, objects)
        for locked in pending:
            try:
                _apply(user, locked)
            except ProposalError as error:
                raise ValidationError(f"“{locked.summary}”: {error.message}") from None
            except ValidationError as error:
                raise ValidationError(f"“{locked.summary}”: {errors_text(error)}") from None
        ProposalBundle.objects.filter(pk=bundle.pk).update(
            effect=json.dumps(found) if found else ""
        )
    return pending


def reject_bundle(user, bundle):
    """Rejects every pending proposal in the bundle (audited user updates)."""
    with transaction.atomic():
        pending = _pending_in(bundle, user, ProposalStatus.REJECTED)
        for locked in pending:
            core_services.update(
                Actor.for_user(user),
                locked,
                status=ProposalStatus.REJECTED,
                decided_at=timezone.now(),
            )
    return pending


def present_bundle(bundle, today=None):
    """Sets what a page shows for the bundle: each proposal `present`ed (`shown`), `waiting`
    (how many wait), `pending` (how many Confirm all would apply: deletes are confirmed one by
    one), `problems` (those of them that can't be applied as they are) and `shown_effect`: while
    any of them wait, the effect of confirming the ones that can be applied, from today's data;
    once none wait, the effect stored when it was saved or confirmed."""
    bundle.shown = [present(p) for p in bundle.proposals.all()]
    everything = [p for p in bundle.shown if p.status == ProposalStatus.PENDING]
    waiting = [p for p in everything if not p.is_delete]
    bundle.waiting = len(everything)
    bundle.pending = len(waiting)
    bundle.problems = sum(1 for p in waiting if p.problem)
    bundle.effect_is_live = bool(waiting)
    if waiting:
        objects = [p.reviewed for p in waiting if not p.problem]
        found = effect(bundle.user, objects, today)
    else:
        found = bundle.effect_data
    bundle.shown_effect = found and {
        **found,
        "rows": _rows(found["rows"]),
        "months": [[_minus(text) for text in month] for month in found["months"]],
    }
    # The one change of a bundle is its card. What it does to the plan leads when that's the
    # number that matters, or when there are several.
    bundle.only = bundle.shown[0] if len(bundle.shown) == 1 else None
    kind = KINDS.get(bundle.only.tool) if bundle.only else None
    leads = kind is None or kind.leads_with_plan
    bundle.effect_line = found.get("line", "") if found and waiting and leads else ""
    return bundle
