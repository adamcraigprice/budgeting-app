# Separate from 0006 so Postgres doesn't alter the table in the transaction that filled it.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai", "0006_proposal_bundle"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aiproposal",
            name="bundle",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="proposals",
                to="ai.proposalbundle",
            ),
        ),
    ]
