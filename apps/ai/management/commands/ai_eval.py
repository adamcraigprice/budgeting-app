"""DEBUG only: runs the AI eval (`apps/ai/evals/cases.json`) against one provider and model and
prints a scorecard. Each case is the first turn of a new chat run by `chat.dry_run`: the app's
own prompt, profile and tools, through the gateway with the given user's own saved key for that
provider (no key from the environment; `seed_dev_credentials` saves yours), saving no chat or
proposal (a case's own plan rows are added for it and deleted after). Calls are logged and
counted against the user's monthly tokens like any other. Waits for the provider's rate limits
are slept through, so a run on a free tier takes a few minutes."""

import time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.ai import chat, evals, gateway, keycheck, services
from apps.ai.models import CredentialStatus, LLMCredential, Provider
from apps.transactions.models import Category, CategoryKind
from apps.users.models import User


class Command(BaseCommand):
    help = "DEBUG only: score a provider's model on the AI eval's natural-language updates."

    def add_arguments(self, parser):
        parser.add_argument("--provider", required=True, choices=Provider.values)
        parser.add_argument("--model", required=True, help="The provider's model ID.")
        parser.add_argument("--email", required=True, help="The dev user whose keys to use.")
        parser.add_argument(
            "--case", action="append", default=[], help="Run only this case (repeatable)."
        )
        parser.add_argument(
            "--skip-model-check",
            action="store_true",
            help="Don't check the model ID against the provider's live model list first.",
        )

    def handle(self, *args, provider, model, email, case, skip_model_check, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to run: ai_eval only runs with DEBUG on.")
        user = User.objects.filter(email=email.lower()).first()
        if user is None:
            raise CommandError(f"No user with the email {email}.")
        if not services.settings_for(user).enabled:
            raise CommandError(f"AI is off for {user.email}. Turn it on in AI settings.")
        label = Provider(provider).label
        credential = (
            LLMCredential.objects.for_user(user)
            .filter(provider=provider, status=CredentialStatus.CONNECTED)
            .first()
        )
        if credential is None:
            raise CommandError(
                f"{user.email} has no working {label} key. Save one in AI settings "
                "(or with seed_dev_credentials)."
            )
        if not skip_model_check:
            self.check_model(provider, label, model, credential)

        today, cases = evals.load()
        if case:
            unknown = sorted(set(case) - {c.id for c in cases})
            if unknown:
                raise CommandError(f"No case called {', '.join(unknown)}.")
            cases = [c for c in cases if c.id in case]
        self.warn_categories(user, cases)

        self.stdout.write(
            f"AI eval: {label} {model} as {user.email}, {len(cases)} case"
            f"{'s' * (len(cases) != 1)}, today {today.isoformat()}"
        )
        scores = []
        totals = {"in": 0, "out": 0, "calls": 0, "seconds": 0.0, "waited": 0.0, "waits": 0}
        with gateway.model_override(provider, model):
            for number, item in enumerate(cases, 1):
                try:
                    scores.append(self.run_case(user, item, today, number, totals))
                except chat.LimitReached as error:
                    # A daily limit: every case left would fail the same way.
                    left = cases[number - 1 :]
                    self.stdout.write(
                        f"Stopped at case {number}: {error.message} Run the {len(left)} left "
                        "later with: " + " ".join(f"--case {c.id}" for c in left)
                    )
                    break
        self.summary(scores, totals)

    def check_model(self, provider, label, model, credential):
        try:
            live = keycheck.list_models(provider, credential.api_key, credential.account_id)
        except keycheck.Rejected:
            raise CommandError(f"{label} rejected the saved key.") from None
        except keycheck.Unreachable:
            raise CommandError(
                f"Couldn't reach {label} to check the model ID (--skip-model-check skips it)."
            ) from None
        if model not in live:
            raise CommandError(f"{label} doesn't offer {model} to this key.")

    def warn_categories(self, user, cases):
        names = {
            c.name.casefold()
            for c in Category.objects.for_user(user).filter(
                kind=CategoryKind.EXPENSE, archived=False
            )
        }
        for item in cases:
            for expected in item.proposals:
                category = expected.arguments.get("category")
                if (
                    category
                    and category.casefold() not in names
                    and (
                        expected.tool == "set_category_budget" or "category" not in expected.ignore
                    )
                ):
                    self.stdout.write(
                        f"Note: {user.email} has no expense category called {category}, "
                        f"which {item.id} expects."
                    )

    def run_case(self, user, item, today, number, totals):
        started = time.monotonic()
        try:
            # A case's own rows (an expense its message changes) exist only while it runs.
            with evals.seeded(user, item) as item:
                turn = evals.run(user, item, today)
                quotes = evals.expected_quotes(user, item, today)
                result = evals.score(
                    item, turn.drafts, turn.answer, turns=turn.turns, quotes=quotes
                )
        except chat.LimitReached:
            raise
        except (chat.ChatError, ValidationError) as error:
            message = getattr(error, "message", None) or " ".join(error.messages)
            self.stdout.write(f"{number:>2} {item.id:<24} ERROR  {message}")
            return evals.errored(item, message)
        seconds = time.monotonic() - started
        totals["in"] += turn.tokens_in
        totals["out"] += turn.tokens_out
        totals["calls"] += turn.rounds
        totals["seconds"] += seconds
        totals["waited"] += turn.waited
        totals["waits"] += turn.waits
        verdict = "PASS" if result.passed else "FAIL"
        turns = f"{len(item.steps)} turns, " if len(item.steps) > 1 else ""
        waited = f", waited {turn.waited:.0f}s" if turn.waited else ""
        self.stdout.write(
            f"{number:>2} {item.id:<24} {verdict}   {turns}{len(turn.drafts)} proposed, "
            f"{turn.rounds} call{'s' * (turn.rounds != 1)}, "
            f"{turn.tokens_in + turn.tokens_out:,} tokens, {seconds:.1f}s{waited}"
        )
        for problem in result.problems:
            self.stdout.write(f"     - {problem}")
        for name, error in turn.errors:
            self.stdout.write(f"     · {name} came back with an error: {error}")
        if turn.unverified:
            self.stdout.write(f"     · numbers not from the app: {', '.join(turn.unverified)}")
        return result

    def summary(self, scores, totals):
        passed = sum(s.passed for s in scores)
        expected = sum(len(s.case.proposals) for s in scores)
        matched = sum(s.matched for s in scores)
        fields = sum(s.fields for s in scores)
        right = sum(s.fields_right for s in scores)
        asks = [s for s in scores if s.case.expect == "none"]
        self.by_tool(scores)
        scripted = [s for s in scores if s.case.topic]
        if scripted:
            self.stdout.write(
                f"Setup cases: {sum(s.passed for s in scripted)}/{len(scripted)} passed."
            )
        rate = f" ({100 * passed / len(scores):.0f}%)" if scores else ""
        self.stdout.write(
            f"Score: {passed}/{len(scores)} cases passed{rate}; proposals made "
            f"{matched}/{expected}; fields right {right}/{fields}; asked or explained when it "
            f"should {sum(s.passed for s in asks)}/{len(asks)}."
        )
        calls = totals["calls"]
        per_call = f" (about {(totals['in'] + totals['out']) // calls:,} a call)" if calls else ""
        self.stdout.write(
            f"Used {totals['in']:,} tokens in and {totals['out']:,} out over "
            f"{calls} model calls{per_call} in {totals['seconds']:.0f}s; waited "
            f"{totals['waited']:.0f}s for rate limits over {totals['waits']} "
            f"wait{'s' * (totals['waits'] != 1)}."
        )

    def by_tool(self, scores):
        """Per propose tool: the cases expecting it that passed, its proposals made and its
        fields right."""
        tools = {}
        for result in scores:
            for tool, counts in result.by_tool.items():
                found = tools.setdefault(tool, [0, 0, 0, 0, 0, 0])
                for index, value in enumerate(counts):
                    found[index] += value
            for tool in dict.fromkeys(e.tool for e in result.case.proposals):
                found = tools.setdefault(tool, [0, 0, 0, 0, 0, 0])
                found[4] += 1
                found[5] += result.passed
        if not tools:
            return
        self.stdout.write("By tool (cases passed, proposals made, fields right):")
        for tool in sorted(tools):
            expected, made, fields, right, cases, passed = tools[tool]
            self.stdout.write(
                f"  {tool:<26} {passed}/{cases} cases, {made}/{expected} proposals, "
                f"{right}/{fields} fields"
            )
