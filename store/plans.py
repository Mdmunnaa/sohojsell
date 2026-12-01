# store/plans.py
"""
প্যাকেজের নিয়ম এক জায়গায় (মুন্নার সিদ্ধান্ত, ডিসেম্বর ২০২৬)।

- চারটা প্যাকেজ: Free (চিরকাল ফ্রি), Basic ৳৪৯৯, Premium ৳৯৯৯, Platinum ৳১,৯৯৯ (দাম store/payments.py-তে)।
- নতুন সেলার ৩০ দিনের ট্রায়ালে (ডেটাবেসে subscription_plan = 'Trial') — Premium-এর সব সুবিধা।
- ট্রায়াল বা পেইড মেয়াদ শেষ হলে দোকান ফ্রি প্যাকেজে নেমে যায়: ড্যাশবোর্ড লক হয় না, ওয়েবসাইট বন্ধ হয় না,
  কিছু মোছা হয় না। ডেটাবেসে বদলায় দৈনিক কাজে (downgrade_expired), কিন্তু তার আগেও সব হিসাব effective_plan
  দিয়ে হয় — তাই মেয়াদ শেষের দিন থেকেই ফ্রি-র নিয়ম খাটে।
- প্যাকেজে যতটা প্রোডাক্ট রাখা যায়, ওয়েবসাইটে ততটাই দেখায় — নতুনগুলো আগে। বেশি থাকলে বাকিগুলো শুধু
  ওয়েবসাইটে লুকানো থাকে (ড্যাশবোর্ড, POS-এ আগের মতো), প্যাকেজ বড় করলে আবার দেখায়।
- ফ্রি-তে মাসে ৫০টা ওয়েবসাইট অর্ডার — নরম সীমা: অর্ডার কখনো আটকায় না, ৪০ আর ৫০-এ সেলারকে জানানো হয়।
- দোকানের ওয়েবসাইটের নিচে SellPunch-এর নাম: ফ্রি-তে বড় ব্যানার (সাইনআপ লিংক, কোন দোকান থেকে এলো সেটা ধরা হয়),
  Basic/Premium/ট্রায়ালে ছোট লিংক, Platinum-এ কিছু না।
- Facebook অটোমেশন: Premium, Platinum আর ট্রায়ালে কোডে চালু, কিন্তু Meta অনুমোদন না দেওয়া পর্যন্ত ওয়েবসাইটে এর কথা নেই।
"""
import logging

from django.utils import timezone

logger = logging.getLogger(__name__)

TRIAL_PLAN = 'Trial'
FREE_PLAN = 'Free'
PAID_PLANS = ('Basic', 'Premium', 'Platinum')
TRIAL_DAYS = 30
ORDER_WARN_AT = (40, 50)           # ফ্রি-তে এই মাসের কত নম্বর ওয়েবসাইট অর্ডারে সেলারকে জানানো হয়

# None = সীমাহীন। web_orders = মাসে কয়টা ওয়েবসাইট অর্ডার (নরম সীমা)। credit = দোকানের ওয়েবসাইটের নিচে SellPunch-এর নাম
_PREMIUM = {'products': 1000, 'staff': 3, 'web_orders': None, 'facebook': True, 'custom_domain': True, 'credit': 'link'}
PLAN_LIMITS = {
    'Free':     {'products': 20,   'staff': 0,  'web_orders': 50,   'facebook': False, 'custom_domain': False,
                 'credit': 'banner'},
    'Basic':    {'products': 200,  'staff': 1,  'web_orders': None, 'facebook': False, 'custom_domain': False,
                 'credit': 'link'},
    'Premium':  _PREMIUM,
    'Platinum': {'products': None, 'staff': 10, 'web_orders': None, 'facebook': True,  'custom_domain': True,
                 'credit': None},
    'Trial':    dict(_PREMIUM),     # ৩০ দিনের ট্রায়াল = Premium-এর সব
}

PLAN_LABELS = {
    'Trial': 'ফ্রি ট্রায়াল',
    'Free': 'ফ্রি',
    'Basic': 'Basic',
    'Premium': 'Premium',
    'Platinum': 'Platinum',
}


def _today(today=None):
    return today or timezone.localdate()


def subscription_end(shop):
    """মেয়াদ কোন দিন শেষ (সেদিন পর্যন্ত চালু)। ট্রায়ালে trial_ends_at, পেইডে valid_until, ফ্রি-র কোনো শেষ নেই (None)।"""
    if shop.subscription_plan == TRIAL_PLAN:
        return timezone.localtime(shop.trial_ends_at).date() if shop.trial_ends_at else None
    if shop.subscription_plan in PAID_PLANS:
        return shop.valid_until
    return None


def effective_plan(shop, today=None):
    """
    এখন আসলে কোন প্যাকেজের নিয়ম খাটে: মেয়াদ পার হয়ে গেলে 'Free' (ডেটাবেসে এখনো না বদলালেও)।
    পুরনো কোনো পেইড দোকানের মেয়াদের তারিখ না থাকলে সেটা চালু ধরা হয় (আগের নিয়মও তাই ছিল)।
    """
    plan = getattr(shop, 'subscription_plan', '') or FREE_PLAN
    if plan not in PLAN_LIMITS:
        return FREE_PLAN
    if plan == FREE_PLAN:
        return plan
    end = subscription_end(shop)
    if end is not None and end < _today(today):
        return FREE_PLAN
    return plan


def is_expired(shop, today=None):
    """ট্রায়াল বা পেইড মেয়াদ শেষ, কিন্তু ডেটাবেসে এখনো ফ্রি-তে নামানো হয়নি।"""
    return shop.subscription_plan != FREE_PLAN and effective_plan(shop, today) == FREE_PLAN


def limits_for(shop):
    return PLAN_LIMITS[effective_plan(shop)]


def storefront_is_open(shop, today=None):
    """কাস্টমাররা ওয়েবসাইট দেখতে পাবে কিনা — সব প্যাকেজে সবসময় চালু, শুধু Master HQ থেকে বন্ধ করা দোকান ছাড়া।"""
    return not getattr(shop, 'is_suspended', False)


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


def staff_can_login(shop):
    """ফ্রি প্যাকেজে স্টাফ নেই — আগে যোগ করা স্টাফরা প্যাকেজ নিলে আবার ঢুকতে পারবে (কিছু মোছা হয় না)।"""
    return staff_limit(shop) > 0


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


def has_custom_domain(shop):
    return bool(limits_for(shop)['custom_domain'])


def credit_style(shop):
    """দোকানের ওয়েবসাইটের নিচে SellPunch-এর নাম: 'banner' (ফ্রি), 'link' (ছোট লিংক) বা None (Platinum)।"""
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


# ---------------------------------------------------------------- ফ্রি-তে মাসে ৫০টা ওয়েবসাইট অর্ডার (নরম সীমা)
def web_orders_this_month(shop, today=None):
    from .models import Order
    from .hq import month_start
    return Order.objects.filter(shop=shop, source='storefront', created_at__gte=month_start(_today(today))).count()


def web_order_status(shop, today=None):
    """ড্যাশবোর্ডের সতর্কবার্তার জন্য: ফ্রি-তে ৪০টা পার হলে {'count', 'limit', 'over'}; নাহলে None।"""
    limit = limits_for(shop)['web_orders']
    if limit is None:
        return None
    count = web_orders_this_month(shop, today)
    if count < ORDER_WARN_AT[0]:
        return None
    return {'count': count, 'limit': limit, 'over': count >= limit}


def web_order_milestone_text(count, limit):
    from django.conf import settings
    site = getattr(settings, 'SITE_NAME', 'SellPunch')
    domain = getattr(settings, 'STORE_BASE_DOMAIN', '') or 'sellpunch.com'
    bn = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')
    n, m = str(count).translate(bn), str(limit).translate(bn)
    if count >= limit:
        return (f'{site}: এই মাসে ওয়েবসাইটে {n}টা অর্ডার এসেছে, ফ্রি প্যাকেজের {m}টা পূর্ণ। অর্ডার আসা বন্ধ হবে না। '
                f'সীমা ছাড়া অর্ডার নিতে Basic নিন: {domain}/billing/')
    return (f'{site}: এই মাসে ওয়েবসাইটে {n}টা অর্ডার এসেছে, ফ্রি প্যাকেজে মাসে {m}টা পর্যন্ত। '
            f'সীমা ছাড়া অর্ডার নিতে: {domain}/billing/')


def after_web_order(shop):
    """ওয়েবসাইটে অর্ডার হওয়ার পর: ফ্রি-তে এই মাসের ৪০ বা ৫০ নম্বর অর্ডার হলে মালিককে একটা SMS (অর্ডার আটকায় না)।"""
    try:
        limit = limits_for(shop)['web_orders']
        if limit is None:
            return
        count = web_orders_this_month(shop)
        if count not in ORDER_WARN_AT:
            return
        from . import sms
        if not sms.gateway_ready():
            return
        for phone in owner_phones(shop):
            sms.notify(phone, web_order_milestone_text(count, limit))
    except Exception:       # noqa: BLE001 — জানানো না গেলেও অর্ডার ঠিক থাকে
        logger.exception('Web order milestone notice failed for shop %s', getattr(shop, 'pk', None))


def owner_phones(shop):
    from . import sms
    out = []
    for value in (getattr(shop.user, 'phone_number', ''), shop.phone):
        phone = sms.normalize(value)
        if phone and phone not in out:
            out.append(phone)
    return out


# ---------------------------------------------------------------- মেয়াদ শেষে ফ্রি-তে নামানো
def downgrade_text(was_trial):
    from django.conf import settings
    site = getattr(settings, 'SITE_NAME', 'SellPunch')
    domain = getattr(settings, 'STORE_BASE_DOMAIN', '') or 'sellpunch.com'
    what = 'ফ্রি ট্রায়াল' if was_trial else 'প্যাকেজের মেয়াদ'
    return (f'{site}: আপনার {what} শেষ, দোকান এখন ফ্রি প্যাকেজে চলছে। ওয়েবসাইট চালু আছে, কোনো তথ্য মোছা হয়নি। '
            f'ওয়েবসাইটে সব প্রোডাক্ট দেখাতে প্যাকেজ নিন: {domain}/billing/')


def downgrade_expired(today=None, notify=True):
    """
    দৈনিক কাজ: যাদের ট্রায়াল বা পেইড মেয়াদ শেষ, তাদের ডেটাবেসে ফ্রি-তে নামানো আর মালিককে একটা SMS।
    শর্তসহ update — দুটো প্রসেস একসাথে চললেও একই দোকানে SMS একবারই যায়। ফেরত: কয়টা দোকান নামানো হলো।
    """
    from django.db.models import Q
    from .hq import day_start
    from .models import Shop
    today = _today(today)
    expired = ((Q(subscription_plan=TRIAL_PLAN) & Q(trial_ends_at__lt=day_start(today)))
               | (Q(subscription_plan__in=PAID_PLANS) & Q(valid_until__lt=today)))
    count = 0
    for shop in Shop.objects.filter(expired, is_demo=False).select_related('user'):
        if not is_expired(shop, today):          # সময়-অঞ্চলের কিনারায় মোটা দাগের filter ভুল ধরলে
            continue
        old = shop.subscription_plan
        claimed = Shop.objects.filter(pk=shop.pk, subscription_plan=old).update(
            subscription_plan=FREE_PLAN, is_locked=False, downgraded_on=today)
        if not claimed:
            continue
        count += 1
        if not notify or shop.is_suspended:
            continue
        from . import sms
        if not sms.gateway_ready():
            continue
        for phone in owner_phones(shop):
            try:
                sms.notify(phone, downgrade_text(old == TRIAL_PLAN))
            except Exception:       # noqa: BLE001 — একটা দোকানে আটকালেও বাকিরা পাবে
                logger.exception('Downgrade SMS failed for shop %s', shop.pk)
    return count
