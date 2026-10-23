"""Owned models for testing core's encrypted fields, scoping, forms and audit. Test settings only;
no migrations, so the test database creates the tables directly."""

from django.db import models

from apps.core.fields import BlindIndexField, EncryptedTextField
from apps.core.models import OwnedModel


class Folder(OwnedModel):
    name = models.CharField(max_length=50)


class Note(OwnedModel):
    title = models.CharField(max_length=50)
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    folder = models.ForeignKey(Folder, null=True, blank=True, on_delete=models.SET_NULL)
    body = EncryptedTextField(blank=True)
    body_hash = BlindIndexField(blank=True)
    secret = EncryptedTextField(null=True, blank=True)
