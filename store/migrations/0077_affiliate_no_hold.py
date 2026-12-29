# ২৯ ডিসেম্বর ২০২৬: কমিশনের ৩০ দিনের অপেক্ষা বাদ — আগের নিয়মে সামনের তারিখে রাখা কমিশন এখনই তোলার যোগ্য।
# (আলাদা migration, কারণ একই migration-এ টেবিল বদল আর ডাটা বদল করলে PostgreSQL "pending trigger events" বলে থামে — 0070 দেখুন)
from django.db import migrations
from django.utils import timezone


def release_held(apps, schema_editor):
    Commission = apps.get_model('store', 'AffiliateCommission')
    Commission.objects.filter(status='earned', available_on__gt=timezone.localdate()).update(
        available_on=timezone.localdate())


class Migration(migrations.Migration):
    dependencies = [('store', '0076_affiliate_withdrawals')]
    operations = [migrations.RunPython(release_held, migrations.RunPython.noop)]
