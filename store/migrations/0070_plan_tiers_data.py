# প্যাকেজের নাম বদল আলাদা migration-এ — একই transaction-এ টেবিলের সারি বদলে পরে index/FK বানালে PostgreSQL
# "pending trigger events" বলে থেমে যায় (0069-এ referred_by-এর FK আর index)।
from django.db import migrations


def forwards(apps, schema_editor):
    """
    চার প্যাকেজের নতুন নাম (ডিসেম্বর ২০২৬): আগের Premium → Platinum, আগের Standard → Premium (একই দাম), আগের
    'Free' (৩০ দিনের ট্রায়াল) → 'Trial'। নতুন 'Free' হলো চিরকালের ফ্রি প্যাকেজ। লক তুলে দেওয়া — এখন আর কিছু লক হয় না;
    মেয়াদ শেষ দোকান দৈনিক কাজে (plans.downgrade_expired) ফ্রি-তে নামে, তার আগেও effective_plan ফ্রি-র নিয়ম মানে।
    অসম্পূর্ণ পেমেন্ট (callback দেরিতে এলে) আর পুরনো হাতে-দেওয়া অনুরোধের নামও একইভাবে, যেন দাম আর প্যাকেজ মেলে।
    """
    Shop = apps.get_model('store', 'Shop')
    Shop.objects.filter(subscription_plan='Premium').update(subscription_plan='Platinum')
    Shop.objects.filter(subscription_plan='Standard').update(subscription_plan='Premium')
    Shop.objects.filter(subscription_plan='Free').update(subscription_plan='Trial')
    Shop.objects.filter(is_locked=True).update(is_locked=False)
    OnlinePayment = apps.get_model('store', 'OnlinePayment')
    PaymentRequest = apps.get_model('store', 'PaymentRequest')
    for model in (OnlinePayment, PaymentRequest):
        pending = model.objects.filter(status='Pending')
        pending.filter(plan_name='Premium').update(plan_name='Platinum')
        pending.filter(plan_name='Standard').update(plan_name='Premium')
    PlatformNotice = apps.get_model('store', 'PlatformNotice')
    PlatformNotice.objects.filter(audience='locked').update(audience='free')


def backwards(apps, schema_editor):
    Shop = apps.get_model('store', 'Shop')
    Shop.objects.filter(subscription_plan__in=('Trial', 'Free')).update(subscription_plan='Free')
    Shop.objects.filter(subscription_plan='Premium').update(subscription_plan='Standard')
    Shop.objects.filter(subscription_plan='Platinum').update(subscription_plan='Premium')
    PlatformNotice = apps.get_model('store', 'PlatformNotice')
    PlatformNotice.objects.filter(audience='free').update(audience='locked')



class Migration(migrations.Migration):

    dependencies = [
        ("store", "0069_plan_tiers"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
