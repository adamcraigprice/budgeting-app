"""Re-encrypts every encrypted value under the first FIELD_ENCRYPTION_KEY.

Rotation: put a new key first in FIELD_ENCRYPTION_KEY (keep the old ones after it), deploy, run
this command, then remove the old keys. It's safe to re-run: old keys still decrypt until removed.
"""

from cryptography.fernet import InvalidToken
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import TextField, Value
from django.db.models.functions import Cast

from apps.core import crypto
from apps.core.fields import EncryptedTextField

# allauth MFA data (apps/users/adapters.py encrypts it): JSON keys holding a token or a list.
MFA_TOKEN_KEYS = ("secret", "seed", "migrated_codes")


class Command(BaseCommand):
    help = "Re-encrypt all encrypted fields and allauth MFA secrets with the first key."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Check every value decrypts; write nothing."
        )
        parser.add_argument("--batch-size", type=int, default=500)

    def handle(self, *args, dry_run, batch_size, **options):
        for model in apps.get_models():
            fields = [f for f in model._meta.concrete_fields if isinstance(f, EncryptedTextField)]
            if fields:
                count = self.rotate_model(model, fields, dry_run, batch_size)
                self.report(model._meta.label, count, dry_run)
        self.report("mfa.Authenticator", self.rotate_mfa(dry_run), dry_run)

    def report(self, label, count, dry_run):
        verb = "would be re-encrypted" if dry_run else "re-encrypted"
        self.stdout.write(f"{label}: {count} row(s) {verb}")

    def rotate_token(self, token, label, failures):
        try:
            return crypto.rotate(token)
        except InvalidToken:
            failures.append(label)
            return token

    def fail(self, label, failures):
        raise CommandError(
            f"{label}: {len(failures)} value(s) don't decrypt with any configured key; nothing "
            "written for this model. Restore the missing key to FIELD_ENCRYPTION_KEY and re-run."
        )

    def rotate_model(self, model, fields, dry_run, batch_size):
        # Read the stored tokens, not the decrypted values the field would return.
        raw = {f"raw_{f.attname}": Cast(f.attname, TextField()) for f in fields}
        manager, label = model._default_manager, model._meta.label
        failures, count, last_pk = [], 0, None
        with transaction.atomic():
            while True:
                page = manager.annotate(**raw).order_by("pk")
                if last_pk is not None:
                    page = page.filter(pk__gt=last_pk)
                rows = list(page.values_list("pk", *raw)[:batch_size])
                if not rows:
                    break
                updated = []
                for pk, *tokens in rows:
                    obj = model(pk=pk)
                    for field, token in zip(fields, tokens, strict=True):
                        if token is not None:
                            new = self.rotate_token(token, label, failures)
                            # A Value with a plain TextField skips the field's own encryption.
                            setattr(obj, field.attname, Value(new, output_field=TextField()))
                        else:
                            setattr(obj, field.attname, None)
                    updated.append(obj)
                if failures:
                    self.fail(label, failures)
                if not dry_run:
                    manager.bulk_update(updated, [f.attname for f in fields])
                count += len(rows)
                last_pk = rows[-1][0]
        return count

    def rotate_mfa(self, dry_run):
        from allauth.mfa.models import Authenticator

        label, failures, count = "mfa.Authenticator", [], 0
        with transaction.atomic():
            for authenticator in Authenticator.objects.order_by("pk"):
                data = authenticator.data
                for key in MFA_TOKEN_KEYS:
                    value = data.get(key)
                    if isinstance(value, str):
                        data[key] = self.rotate_token(value, label, failures)
                    elif isinstance(value, list):
                        data[key] = [self.rotate_token(v, label, failures) for v in value]
                if failures:
                    self.fail(label, failures)
                if not dry_run:
                    authenticator.save(update_fields=["data"])
                count += 1
        return count
