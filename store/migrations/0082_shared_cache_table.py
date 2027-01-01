from django.core.management import call_command
from django.db import migrations


def create_table(apps, schema_editor):
    """settings.CACHES['shared']-এর টেবিল (sp_cache) — সব কন্টেইনারের একসাথে দেখা ক্যাশ; থাকলে কিছু করে না।"""
    call_command('createcachetable', database=schema_editor.connection.alias, verbosity=0)


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("store", "0081_hq_email"),
    ]

    operations = [migrations.RunPython(create_table, migrations.RunPython.noop)]
