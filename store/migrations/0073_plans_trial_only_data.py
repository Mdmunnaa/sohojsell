# চিরকালের ফ্রি প্যাকেজ উঠে গেল (মুন্নার সিদ্ধান্ত, ১৩ ডিসেম্বর ২০২৬) — শুধু ৩০ দিনের ফ্রি ট্রায়াল, তারপর পেইড প্যাকেজ।
import datetime

from django.db import migrations
from django.db.models import Q
from django.utils import timezone

GRACE_TRIAL_DAYS = 30


def forwards(apps, schema_editor):
    """
    যারা এখন ফ্রি প্যাকেজে (ডেটাবেসে 'Free'), আর যাদের ট্রায়াল বা পেইড মেয়াদ আজকের আগে শেষ কিন্তু দৈনিক কাজ এখনো
    ফ্রি-তে নামায়নি — তাদের হঠাৎ লক না করে আজ থেকে ৩০ দিনের নতুন ট্রায়াল (Premium-এর সব সুবিধা), দিনের শেষ পর্যন্ত।
    তারপর বাকি সবার মতো: বিল না দিলে লক। মেয়াদ শেষের SMS-এর হিসাব নতুন করে শুরু।
    ফ্রি প্যাকেজের দোকানে পাঠানো HQ নোটিশ এখন "যাদের মেয়াদ শেষ"-দের কাছে যায়।
    """
    Shop = apps.get_model('store', 'Shop')
    today = timezone.localdate()
    day_start = timezone.make_aware(datetime.datetime.combine(today, datetime.time.min))
    ends = timezone.make_aware(datetime.datetime.combine(today + datetime.timedelta(days=GRACE_TRIAL_DAYS),
                                                         datetime.time(23, 59)))
    expired = (Q(subscription_plan='Free')
               | Q(subscription_plan='Trial', trial_ends_at__lt=day_start)
               | (~Q(subscription_plan='Trial') & Q(valid_until__lt=today)))
    (Shop.objects.filter(expired, is_demo=False)
     .update(subscription_plan='Trial', trial_ends_at=ends, is_locked=False,
             expiry_warn_end=None, expiry_warn_stage=0, expiry_warn_sent_on=None))
    # পুরনো কোনো অজানা নাম থাকলে (হওয়ার কথা না) সেটাও ট্রায়ালে, যেন প্যাকেজের তালিকায় মেলে
    (Shop.objects.exclude(subscription_plan__in=('Trial', 'Basic', 'Premium', 'Platinum'))
     .update(subscription_plan='Trial', trial_ends_at=ends))
    PlatformNotice = apps.get_model('store', 'PlatformNotice')
    PlatformNotice.objects.filter(audience='free').update(audience='locked')


def backwards(apps, schema_editor):
    PlatformNotice = apps.get_model('store', 'PlatformNotice')
    PlatformNotice.objects.filter(audience='locked').update(audience='free')


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0072_plans_trial_only"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
