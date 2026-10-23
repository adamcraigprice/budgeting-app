# Separate from 0002 so Postgres doesn't alter the table in the transaction that filled it.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("imports", "0002_import_group"),
    ]

    operations = [
        migrations.AlterField(
            model_name="importbatch",
            name="group",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="batches",
                to="imports.importgroup",
            ),
        ),
    ]
