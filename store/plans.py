# store/plans.py
"""
প্যাকেজের নিয়ম এক জায়গায় (মুন্নার সিদ্ধান্ত, ১৩ ডিসেম্বর ২০২৬)।

- চিরকালের ফ্রি প্যাকেজ নেই। নতুন দোকান ৩০ দিনের ফ্রি ট্রায়ালে (ডেটাবেসে subscription_plan = 'Trial') —
  Premium-এর সব সুবিধা। তারপর তিনটা পেইড প্যাকেজ: Basic ৳৪৯৯, Premium ৳৯৯৯, Platinum ৳১,৯৯৯ (দাম store/payments.py-তে)।
- ট্রায়াল বা পেইড মেয়াদ শেষের পরদিন থেকে ড্যাশবোর্ড লক: মালিক শুধু প্যাকেজ ও বিল, সব ডাটা নামানো আর অনলাইন
  পেমেন্টের টাকা তোলার পাতা খুলতে পারেন, স্টাফ ঢুকতে পারে না (store/subscription_middleware.py)।
- কাস্টমারের ওয়েবসাইট মেয়াদ শেষের পর আরও ৭ দিন চালু থাকে, তারপর বন্ধ। ডাটা থাকে ৯০ দিন, মাঝে SMS (store/retention.py)।
  প্যাকেজ কিনলেই সব আগের মতো চালু — কিছু হারায় না।
- প্যাকেজে যতটা প্রোডাক্ট রাখা যায়, ওয়েবসাইটে ততটাই দেখায় — নতুনগুলো আগে (বড় থেকে ছোট প্যাকেজে নামলে)। বাকিগুলো
  শুধু ওয়েবসাইটে লুকানো থাকে (ড্যাশবোর্ড, POS-এ আগের মতো), প্যাকেজ বড় করলে আবার দেখায়।
- দোকানের ওয়েবসাইটের নিচে SellPunch-এর ছোট লিংক: Platinum ছাড়া সব প্যাকেজে আর ট্রায়ালে।
- Facebook অটোমেশন: Premium, Platinum আর ট্রায়ালে কোডে চালু, কিন্তু Meta অনুমোদন না দেওয়া পর্যন্ত ওয়েবসাইটে এর কথা নেই।
- লাইভে বিক্রি (store/live.py): Premium, Platinum আর ট্রায়ালে; Basic-এ না (মুন্নার সিদ্ধান্ত, ২৪ ডিসেম্বর ২০২৬)।
"""
import datetime

from django.utils import timezone

TRIAL_PLAN = 'Trial'
PAID_PLANS = ('Basic', 'Premium', 'Platinum')
TRIAL_DAYS = 30
STOREFRONT_GRACE_DAYS = 7          # মেয়াদ শেষের পর কাস্টমারের ওয়েবসাইট আর কত দিন চালু থাকে

# None = সীমাহীন। credit = দোকানের ওয়েবসাইটের নিচে SellPunch-এর ছোট লিংক ('link') বা কিছু না (None)
_PREMIUM = {'products': 1000, 'staff': 3, 'facebook': True, 'custom_domain': True, 'credit': 'link', 'live': True}
PLAN_LIMITS = {
    'Basic':    {'products': 200,  'staff': 1,  'facebook': False, 'custom_domain': False, 'credit': 'link', 'live': False},
    'Premium':  _PREMIUM,
    'Platinum': {'products': None, 'staff': 10, 'facebook': True,  'custom_domain': True,  'credit': None, 'live': True},
    'Trial':    dict(_PREMIUM),     # ৩০ দিনের ট্রায়াল = Premium-এর সব
}

PLAN_LABELS = {
    'Trial': 'ফ্রি ট্রায়াল',
    'Basic': 'Basic',
    'Premium': 'Premium',
    'Platinum': 'Platinum',
}


def _today(today=None):
    return today or timezone.localdate()


def effective_plan(shop, today=None):
    """কোন প্যাকেজের সীমা খাটে। অজানা বা পুরনো কোনো নাম হলে Basic (সবচেয়ে ছোট পেইড প্যাকেজ)।"""
    plan = getattr(shop, 'subscription_plan', '') or ''
    return plan if plan in PLAN_LIMITS else 'Basic'


def subscription_end(shop):
    """মেয়াদ কোন দিন শেষ (সেদিন পর্যন্ত চালু)। ট্রায়ালে trial_ends_at, পেইডে valid_until।"""
    if shop.subscription_plan == TRIAL_PLAN:
        return timezone.localtime(shop.trial_ends_at).date() if shop.trial_ends_at else None
    return shop.valid_until


def is_expired(shop, today=None):
    """ট্রায়াল বা পেইড মেয়াদ পার হয়ে গেছে। পুরনো কোনো পেইড দোকানের মেয়াদের তারিখ না থাকলে চালু ধরা হয় (আগের নিয়মও তাই)।"""
    end = subscription_end(shop)
    return end is not None and end < _today(today)


def is_locked(shop, today=None):
    """ড্যাশবোর্ড লক কিনা — মেয়াদ শেষ হলে (ডেমো দোকান কখনো না)।"""
    return not getattr(shop, 'is_demo', False) and is_expired(shop, today)


def storefront_closes_on(shop):
    """মেয়াদ শেষ হলে কাস্টমারের ওয়েবসাইট কোন দিন পর্যন্ত চালু (সেদিনের পর বন্ধ)।"""
    end = subscription_end(shop)
    return end + datetime.timedelta(days=STOREFRONT_GRACE_DAYS) if end else None


def storefront_is_open(shop, today=None):
    """কাস্টমাররা ওয়েবসাইট দেখতে পাবে কিনা: মেয়াদ চলাকালে আর মেয়াদ শেষের পর ৭ দিন। Master HQ থেকে বন্ধ করা দোকান বন্ধ।"""
    if getattr(shop, 'is_suspended', False):
        return False
    if getattr(shop, 'is_demo', False):
        return True
    closes = storefront_closes_on(shop)
    return closes is None or _today(today) <= closes


def days_left(shop, today=None):
    """মেয়াদের আর কত দিন (শেষ হয়ে গেলে ০)।"""
    end = subscription_end(shop)
    if end is None:
        return 0
    return max(0, (end - _today(today)).days)


def limits_for(shop):
    return PLAN_LIMITS[effective_plan(shop)]


# ---------------------------------------------------------------- লিমিট যাচাই
def product_limit(shop):
    return limits_for(shop)['products']


def products_remaining(shop):
    """আর কয়টা প্রোডাক্ট যোগ করা যাবে (সীমাহীন হলে None)।"""
    limit = product_limit(shop)
    if limit is None:
        return None
    from .models import Product
    return max(0, limit - Product.objects.filter(shop=shop).count())


def staff_limit(shop):
    return limits_for(shop)['staff']


def can_add_staff(shop):
    # বন্ধ করা স্টাফ (চাকরি ছেড়ে গেছে) সীমায় ধরা হয় না — তার জায়গায় নতুন কাউকে রাখা যায়
    return shop.staff_members.filter(user__is_active=True).count() < staff_limit(shop)


def has_facebook(shop):
    return bool(limits_for(shop)['facebook'])


def show_facebook_menu(shop):
    """
    ড্যাশবোর্ডের বাঁ পাশে "Facebook বট" মেনু, Messenger-এর অপেক্ষার সংখ্যা আর কাজের তালিকা — প্যাকেজে থাকলেও শুধু
    Meta অনুমোদন দিয়ে HQ → সেটিংসে "Facebook চালু" করার পর (মুন্নার সিদ্ধান্ত, ডিসেম্বর ২০২৬)। সেটিংসের Facebook
    ট্যাব থাকে — Meta-র রিভিউয়াররা সেখান থেকেই পেইজ যুক্ত করে দেখেন।
    """
    if not has_facebook(shop):
        return False
    from .marketing import _facebook_shown
    return _facebook_shown()


def has_live(shop):
    """লাইভে বিক্রি (store/live.py) — Basic ছাড়া সব প্যাকেজে আর ট্রায়ালে।"""
    return bool(limits_for(shop).get('live'))


def has_custom_domain(shop):
    return bool(limits_for(shop)['custom_domain'])


def credit_style(shop):
    """দোকানের ওয়েবসাইটের নিচে SellPunch-এর নাম: 'link' (ছোট লিংক) বা None (Platinum)।"""
    if getattr(shop, 'is_demo', False):
        return 'link'
    return limits_for(shop)['credit']


def plan_label(shop):
    return PLAN_LABELS.get(effective_plan(shop), shop.subscription_plan)


def upgrade_message(feature):
    return f'{feature} আপনার এখনকার প্যাকেজে নেই। প্যাকেজ ও বিল থেকে প্যাকেজ বড় করুন।'


# ---------------------------------------------------------------- ওয়েবসাইটে কোন প্রোডাক্ট দেখায়
def storefront_product_ids(shop):
    """
    প্যাকেজের সীমার চেয়ে বেশি চালু প্রোডাক্ট থাকলে ওয়েবসাইটে যেগুলো দেখাবে তাদের id (নতুনগুলো আগে); নাহলে None (সব দেখায়)।
    এক কোয়েরি: সীমার চেয়ে একটা বেশি তুলে দেখা হয় সীমা পার হয়েছে কিনা।
    """
    cached = getattr(shop, '_storefront_ids', False)      # একই অনুরোধে বারবার ডাকলে একবারই কোয়েরি
    if cached is not False:
        return cached
    limit = product_limit(shop)
    ids = None
    if limit is not None:
        from .models import Product
        rows = list(Product.objects.filter(shop=shop, is_active=True).order_by('-created_at', '-id')
                    .values_list('id', flat=True)[:limit + 1])
        if len(rows) > limit:
            ids = rows[:limit]
    shop._storefront_ids = ids
    return ids


def limit_storefront(shop, products, ids=None, field='pk'):
    """ওয়েবসাইটের প্রোডাক্ট queryset-এ প্যাকেজের সীমা বসানো। field — প্রোডাক্টের id কোন কলামে (যেমন 'product')।"""
    ids = storefront_product_ids(shop) if ids is None else ids
    if ids is None:
        return products
    return products.filter(**{f'{field}__in': ids})


def shown_on_storefront(shop, product_id):
    ids = storefront_product_ids(shop)
    return ids is None or product_id in ids


def hidden_product_count(shop):
    """প্যাকেজের সীমার জন্য ওয়েবসাইটে লুকানো চালু প্রোডাক্ট কয়টা (০ হলে সব দেখাচ্ছে)।"""
    limit = product_limit(shop)
    if limit is None:
        return 0
    from .models import Product
    return max(0, Product.objects.filter(shop=shop, is_active=True).count() - limit)


def owner_phones(shop):
    from . import sms
    out = []
    for value in (getattr(shop.user, 'phone_number', ''), shop.phone):
        phone = sms.normalize(value)
        if phone and phone not in out:
            out.append(phone)
    return out
