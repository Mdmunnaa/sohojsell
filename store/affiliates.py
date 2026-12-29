"""
অ্যাফিলিয়েট প্রোগ্রাম — যে কেউ (দোকান না থাকলেও) যোগ দিয়ে নিজের লিংক পান: sellpunch.com/a/<কোড>/।

নিয়ম (পাবলিক পাতা /affiliate/-এ একই কথা লেখা — এখানে বদলালে store/affiliate_content.py-ও দেখুন):
- লিংকে ক্লিক করলে ব্রাউজারে ৬০ দিন মনে থাকে (শেষ যার লিংকে ক্লিক, সে)। সেই সময়ে দোকান খুললে দোকানটা স্থায়ীভাবে
  ওই অ্যাফিলিয়েটের, আর নতুন দোকানের ফ্রি ট্রায়াল ৩০-এর বদলে ৪৫ দিন।
- দোকান প্যাকেজের টাকা দিলে (PayStation বা Master HQ-তে হাতে নেওয়া) প্রতিটা পেমেন্টের ২৫% কমিশন — প্রথম পেমেন্ট থেকে
  ১২ মাস পর্যন্ত। SMS কেনা আর কাস্টমারের অনলাইন পেমেন্টে কমিশন নেই। sandbox (পরীক্ষার) পেমেন্টেও না।
- কমিশন ৩০ দিন আটকে থাকে (রিফান্ড হলে বাতিল), তারপর তোলার যোগ্য। মাসে একবার (১–৭ তারিখ) bKash/Nagad/Rocket-এ,
  জমা কমপক্ষে ৳৫০০ হলে। Master HQ লেনদেন নম্বর দিয়ে লিখলে AffiliatePayout হয়।
- নিজের দোকান নিজে রেফার করা যায় না (একই অ্যাকাউন্ট বা একই মোবাইল নম্বর)। নিয়ম ভাঙলে অ্যাকাউন্ট বন্ধ, না-পাঠানো
  কমিশন বাতিল।

পুরনো store/referrals.py (?ref=<দোকানের সাবডোমেইন>) আলাদা জিনিস — কোন দোকানের ওয়েবসাইট থেকে এলো, তার হিসাব।
"""
import datetime
import re
import secrets
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

RATE = Decimal('25')                # শতাংশ
COMMISSION_MONTHS = 12
COMMISSION_DAYS = 365               # প্রথম কমিশনের দিন থেকে ১২ মাস
HOLD_DAYS = 30
MIN_PAYOUT = Decimal('500')
PAYOUT_LAST_DAY = 7                 # প্রতি মাসের ১–৭ তারিখে টাকা পাঠানো
COOKIE_NAME = 'sp_aff'
COOKIE_DAYS = 60
EXTRA_TRIAL_DAYS = 15               # লিংকে এলে ৩০ + ১৫ = ৪৫ দিন ফ্রি

CODE_RE = re.compile(r'^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$')
RESERVED_CODES = {
    'admin', 'sellpunch', 'sohojsell', 'edumi', 'support', 'help', 'official', 'team', 'staff', 'master', 'hq',
    'affiliate', 'affiliates', 'partner', 'api', 'www', 'app', 'login', 'signup', 'test', 'demo',
}
# লিংকের প্রিভিউ বানাতে আসা বট (Facebook, WhatsApp…) আর সার্চ ইঞ্জিন — এদের ক্লিক গোনা হয় না
BOT_RE = re.compile(r'bot|crawl|spider|slurp|facebookexternalhit|facebookcatalog|preview|whatsapp|telegram|'
                    r'skype|discord|curl|wget|python-|headless|lighthouse', re.I)


def _models():
    from .models import Affiliate, AffiliateClickDay, AffiliateCommission, AffiliatePayout, Shop
    return Affiliate, AffiliateClickDay, AffiliateCommission, AffiliatePayout, Shop


def trial_days():
    from .plans import TRIAL_DAYS
    return TRIAL_DAYS + EXTRA_TRIAL_DAYS


def commission_for(amount):
    """দোকানের দেওয়া টাকার ২৫%, পুরো টাকায় (৪৯৯ → ১২৫)।"""
    return (Decimal(amount) * RATE / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def plan_examples():
    """পাবলিক পাতা আর ড্যাশবোর্ডের টেবিল: প্রতিটা প্যাকেজে মাসে/বছরে কত।"""
    from .payments import PLAN_PRICES, PLAN_YEAR_PRICES
    return [{'plan': key, 'month': int(PLAN_PRICES[key]), 'month_cut': int(commission_for(PLAN_PRICES[key])),
             'year': int(PLAN_YEAR_PRICES[key]), 'year_cut': int(commission_for(PLAN_YEAR_PRICES[key])),
             'twelve': int(commission_for(PLAN_PRICES[key]) * 12)}
            for key in ('Basic', 'Premium', 'Platinum')]


# ---------------------------------------------------------------------------------------------
# লিংকের কোড
# ---------------------------------------------------------------------------------------------
def normalize_code(value):
    return re.sub(r'\s+', '', str(value or '')).strip().lower()


def validate_code(value, exclude_pk=None):
    Affiliate = _models()[0]
    code = normalize_code(value)
    if not CODE_RE.match(code) or '--' in code:
        raise ValidationError('লিংকের নাম ৩–২৪ অক্ষরের: ছোট হাতের ইংরেজি অক্ষর, সংখ্যা আর মাঝে হাইফেন (-)।')
    if code in RESERVED_CODES:
        raise ValidationError('এই নামটা নেওয়া যাবে না, অন্য নাম দিন।')
    taken = Affiliate.objects.filter(code=code)
    if exclude_pk:
        taken = taken.exclude(pk=exclude_pk)
    if taken.exists():
        raise ValidationError('এই নামটা আগেই কেউ নিয়েছে, অন্য নাম দিন।')
    return code


def suggest_code(name=''):
    """নাম ইংরেজিতে হলে নাম থেকে (rahim-ahmed), নাহলে বা নেওয়া থাকলে পেছনে সংখ্যা; বাংলা নামে sp + সংখ্যা।"""
    Affiliate = _models()[0]
    base = re.sub(r'[^a-z0-9]+', '-', str(name or '').lower()).strip('-')[:16].strip('-')
    if len(base) < 3 or base in RESERVED_CODES:
        base = 'sp'
    candidates = [] if base == 'sp' else [base]
    candidates += [f'{base}{secrets.randbelow(900) + 100}' for _ in range(6)]
    candidates += [f'sp{secrets.randbelow(900000) + 100000}' for _ in range(4)]
    for code in candidates:
        if CODE_RE.match(code) and not Affiliate.objects.filter(code=code).exists():
            return code
    return f'sp{secrets.token_hex(5)}'


def link(affiliate, base='', to=''):
    from django.urls import reverse
    url = f"{base.rstrip('/')}{reverse('affiliate_go', args=[affiliate.code])}"
    return url + (f'?to={quote(to, safe="/")}' if to and to != '/' else '')


def get_active(code):
    Affiliate = _models()[0]
    code = normalize_code(code)
    if not code or not CODE_RE.match(code):
        return None
    return Affiliate.objects.filter(code=code, status=Affiliate.ACTIVE).select_related('user').first()


def for_user(user):
    """লগইন করা মানুষের অ্যাফিলিয়েট অ্যাকাউন্ট, না থাকলে None।"""
    if not getattr(user, 'is_authenticated', False):
        return None
    Affiliate = _models()[0]
    try:
        return user.affiliate
    except Affiliate.DoesNotExist:
        return None


def home_url(user):
    """দোকান নেই, শুধু অ্যাফিলিয়েট — লগইনের পর ড্যাশবোর্ডের বদলে অ্যাফিলিয়েটের পাতায়।"""
    from django.urls import reverse
    if hasattr(user, 'shop') or hasattr(user, 'staff_profile') or getattr(user, 'is_superuser', False):
        return None
    return reverse('affiliate_dashboard') if for_user(user) else None


# ---------------------------------------------------------------------------------------------
# ক্লিক আর কুকি
# ---------------------------------------------------------------------------------------------
def is_bot(request):
    agent = request.META.get('HTTP_USER_AGENT', '') or ''
    return not agent or bool(BOT_RE.search(agent))


def record_click(request, affiliate):
    """একই ব্রাউজারে একই লিংকে বারবার চাপলে একবারই গোনা; বট গোনা হয় না।"""
    Affiliate, AffiliateClickDay = _models()[:2]
    if is_bot(request) or request.COOKIES.get(COOKIE_NAME) == affiliate.code:
        return False
    Affiliate.objects.filter(pk=affiliate.pk).update(clicks=F('clicks') + 1)
    day = timezone.localdate()
    updated = AffiliateClickDay.objects.filter(affiliate=affiliate, day=day).update(count=F('count') + 1)
    if not updated:
        try:
            with transaction.atomic():
                AffiliateClickDay.objects.create(affiliate=affiliate, day=day, count=1)
        except IntegrityError:          # একই মুহূর্তে আরেকটা ক্লিক সারিটা বানিয়ে ফেলেছে
            AffiliateClickDay.objects.filter(affiliate=affiliate, day=day).update(count=F('count') + 1)
    return True


def remember(response, request, affiliate):
    response.set_cookie(COOKIE_NAME, affiliate.code, max_age=COOKIE_DAYS * 86400, samesite='Lax',
                        secure=request.is_secure(), httponly=True)


def from_request(request):
    """ব্রাউজারে মনে রাখা চালু অ্যাফিলিয়েট (নিজের লিংক নিজে চাপলে None)।"""
    affiliate = get_active(request.COOKIES.get(COOKIE_NAME))
    user = getattr(request, 'user', None)
    if affiliate is not None and getattr(user, 'is_authenticated', False) and affiliate.user_id == user.pk:
        return None
    return affiliate


def _phones(*values):
    from accounts.forms import normalize_bd_mobile
    return {p for p in (normalize_bd_mobile(v) for v in values if v) if p}


def is_self_referral(affiliate, shop):
    if shop.user_id == affiliate.user_id:
        return True
    shop_phones = _phones(shop.phone, getattr(shop.user, 'phone_number', ''))
    return bool(shop_phones & _phones(affiliate.phone, affiliate.user.phone_number))


def _end_of_day(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(23, 59)))


def apply(request, shop):
    """নতুন দোকান তৈরির পর: অ্যাফিলিয়েটের লিংকে এসে থাকলে দোকানটা তার নামে, আর ট্রায়াল ৪৫ দিন। রিটার্ন: অ্যাফিলিয়েট বা None।"""
    affiliate = from_request(request)
    if affiliate is None or is_self_referral(affiliate, shop):
        return None
    Shop = _models()[4]
    from .plans import TRIAL_PLAN
    changes = {'affiliate': affiliate}
    if shop.subscription_plan == TRIAL_PLAN:
        start = timezone.localtime(shop.created_at).date() if shop.created_at else timezone.localdate()
        changes['trial_ends_at'] = _end_of_day(start + datetime.timedelta(days=trial_days()))
    if not Shop.objects.filter(pk=shop.pk, affiliate__isnull=True).update(**changes):
        return None
    for field, value in changes.items():
        setattr(shop, field, value)
    return affiliate


def attach_shop(affiliate, shop):
    """Master HQ থেকে হাতে: লিংক ট্র্যাক হয়নি এমন দোকান অ্যাফিলিয়েটের নামে (ট্রায়াল বদলায় না)।"""
    Shop = _models()[4]
    if shop.affiliate_id:
        raise ValidationError('এই দোকান আগে থেকেই একজন অ্যাফিলিয়েটের নামে আছে।')
    if shop.is_demo:
        raise ValidationError('ডেমো দোকান যোগ করা যায় না।')
    if is_self_referral(affiliate, shop):
        raise ValidationError('এটা অ্যাফিলিয়েটের নিজের দোকান (একই অ্যাকাউন্ট বা মোবাইল নম্বর)।')
    Shop.objects.filter(pk=shop.pk, affiliate__isnull=True).update(affiliate=affiliate)
    shop.affiliate = affiliate


# ---------------------------------------------------------------------------------------------
# কমিশন
# ---------------------------------------------------------------------------------------------
def window_start(affiliate, shop):
    """এই দোকান থেকে প্রথম কমিশনের দিন (বাতিলগুলো বাদে) — সেখান থেকে ১২ মাস। এখনো না হলে None।"""
    AffiliateCommission = _models()[2]
    first = (AffiliateCommission.objects.filter(affiliate=affiliate, shop=shop)
             .exclude(status=AffiliateCommission.CANCELLED).order_by('created_at').first())
    return timezone.localtime(first.created_at).date() if first else None


def window_end(affiliate, shop):
    start = window_start(affiliate, shop)
    return start + datetime.timedelta(days=COMMISSION_DAYS) if start else None


def on_plan_payment(payment):
    """
    প্যাকেজের টাকা এলে (payments.complete_payment, আর Master HQ-র "মেয়াদ বাড়ান"-এ টাকা নিলে) — একই transaction-এ।
    শর্ত মিললে কমিশন তৈরি; একই পেমেন্টে দুবার না। রিটার্ন: কমিশন বা None।
    """
    Affiliate, _, AffiliateCommission, _, Shop = _models()
    from .models import OnlinePayment
    if (payment.kind != OnlinePayment.KIND_PLAN or payment.status != OnlinePayment.STATUS_COMPLETED
            or payment.environment == 'sandbox' or not payment.amount or payment.amount <= 0):
        return None
    shop = Shop.objects.filter(pk=payment.shop_id).select_related('affiliate', 'user').first()
    affiliate = shop.affiliate if shop else None
    if affiliate is None or shop.is_demo or affiliate.status != Affiliate.ACTIVE:
        return None
    if AffiliateCommission.objects.filter(payment=payment).exists():
        return None
    today = timezone.localdate()
    start = window_start(affiliate, shop)
    if start is not None and (today - start).days >= COMMISSION_DAYS:
        return None
    try:
        with transaction.atomic():
            return AffiliateCommission.objects.create(
                affiliate=affiliate, shop=shop, shop_name=shop.name[:200], payment=payment,
                plan_name=payment.plan_name[:50], days=payment.days, base_amount=payment.amount, rate=RATE,
                amount=commission_for(payment.amount), available_on=today + datetime.timedelta(days=HOLD_DAYS))
    except IntegrityError:
        return None


def balances(affiliate, today=None):
    AffiliateCommission = _models()[2]
    today = today or timezone.localdate()
    rows = AffiliateCommission.objects.filter(affiliate=affiliate)
    zero = Decimal('0')
    totals = rows.aggregate(
        available=Sum('amount', filter=Q(status=AffiliateCommission.EARNED, available_on__lte=today), default=zero),
        on_hold=Sum('amount', filter=Q(status=AffiliateCommission.EARNED, available_on__gt=today), default=zero),
        paid=Sum('amount', filter=Q(status=AffiliateCommission.PAID), default=zero),
        cancelled=Sum('amount', filter=Q(status=AffiliateCommission.CANCELLED), default=zero),
    )
    totals['earned'] = totals['available'] + totals['on_hold'] + totals['paid']
    totals['next_release'] = (rows.filter(status=AffiliateCommission.EARNED, available_on__gt=today)
                              .order_by('available_on').values_list('available_on', flat=True).first())
    return totals


def next_payout_day(today=None):
    """পরের টাকা পাঠানোর শেষ দিন: এই মাসের ৭ তারিখ (এখনো না পেরোলে), নাহলে পরের মাসের ৭ তারিখ।"""
    today = today or timezone.localdate()
    if today.day <= PAYOUT_LAST_DAY:
        return today.replace(day=PAYOUT_LAST_DAY)
    first_next = (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    return first_next.replace(day=PAYOUT_LAST_DAY)


def due_list(today=None):
    """Master HQ: যাদের তোলার যোগ্য জমা ৳৫০০ বা বেশি — [(affiliate, amount)]।"""
    Affiliate, _, AffiliateCommission = _models()[:3]
    today = today or timezone.localdate()
    totals = (AffiliateCommission.objects.filter(status=AffiliateCommission.EARNED, available_on__lte=today)
              .values('affiliate').annotate(total=Sum('amount')).filter(total__gte=MIN_PAYOUT))
    amounts = {row['affiliate']: row['total'] for row in totals}
    people = Affiliate.objects.filter(pk__in=amounts).select_related('user').order_by('name')
    return [(person, amounts[person.pk]) for person in people]


def pay(affiliate, reference, by_user=None, today=None):
    """তোলার যোগ্য সব কমিশন একসাথে পাঠানো হয়েছে বলে লেখা। ৳৫০০-এর কম বা টাকার নম্বর না থাকলে ValidationError।"""
    Affiliate, _, AffiliateCommission, AffiliatePayout, _ = _models()
    today = today or timezone.localdate()
    reference = (reference or '').strip()[:64]
    if not reference:
        raise ValidationError('bKash/Nagad-এর লেনদেন নম্বর লিখুন।')
    with transaction.atomic():
        person = Affiliate.objects.select_for_update().get(pk=affiliate.pk)
        if not person.payout_method or not person.payout_account:
            raise ValidationError('এই অ্যাফিলিয়েট টাকা নেওয়ার নম্বর দেননি।')
        rows = list(AffiliateCommission.objects.select_for_update()
                    .filter(affiliate=person, status=AffiliateCommission.EARNED, available_on__lte=today))
        total = sum((row.amount for row in rows), Decimal('0'))
        if total < MIN_PAYOUT:
            raise ValidationError(f'তোলার যোগ্য জমা ৳{int(MIN_PAYOUT)}-এর কম (এখন ৳{int(total)})।')
        payout = AffiliatePayout.objects.create(affiliate=person, amount=total, method=person.payout_method,
                                                account=person.payout_account, reference=reference, created_by=by_user)
        AffiliateCommission.objects.filter(pk__in=[row.pk for row in rows]).update(
            status=AffiliateCommission.PAID, payout=payout)
    return payout


def cancel(commission, reason):
    AffiliateCommission = _models()[2]
    if commission.status != AffiliateCommission.EARNED:
        raise ValidationError('শুধু না-পাঠানো কমিশন বাতিল করা যায়।')
    commission.status = AffiliateCommission.CANCELLED
    commission.cancel_reason = (reason or '').strip()[:200] or 'Master HQ থেকে বাতিল'
    commission.save(update_fields=['status', 'cancel_reason'])


def block(affiliate, reason):
    """অ্যাকাউন্ট বন্ধ: লিংক আর কাজ করে না, নতুন কমিশন হয় না, না-পাঠানো কমিশন বাতিল। রিটার্ন: কয়টা বাতিল হলো।"""
    Affiliate, _, AffiliateCommission = _models()[:3]
    reason = (reason or '').strip()[:200] or 'নিয়ম ভাঙা'
    with transaction.atomic():
        Affiliate.objects.filter(pk=affiliate.pk).update(status=Affiliate.BLOCKED, blocked_reason=reason)
        cancelled = AffiliateCommission.objects.filter(affiliate=affiliate, status=AffiliateCommission.EARNED).update(
            status=AffiliateCommission.CANCELLED, cancel_reason=f'অ্যাকাউন্ট বন্ধ: {reason}'[:200])
    affiliate.status, affiliate.blocked_reason = Affiliate.BLOCKED, reason
    return cancelled


def unblock(affiliate):
    Affiliate = _models()[0]
    Affiliate.objects.filter(pk=affiliate.pk).update(status=Affiliate.ACTIVE, blocked_reason='')
    affiliate.status, affiliate.blocked_reason = Affiliate.ACTIVE, ''


# ---------------------------------------------------------------------------------------------
# ড্যাশবোর্ডের হিসাব
# ---------------------------------------------------------------------------------------------
def shop_rows(affiliate, today=None):
    """অ্যাফিলিয়েটের আনা দোকান — অবস্থা, এই দোকান থেকে আয়, কমিশন কবে পর্যন্ত।"""
    Shop = _models()[4]
    AffiliateCommission = _models()[2]
    from .plans import TRIAL_PLAN, days_left, is_expired, plan_label
    from .templatetags.bangla import bn
    today = today or timezone.localdate()
    shops = (Shop.objects.filter(affiliate=affiliate)
             .annotate(earned=Sum('affiliate_commissions__amount',
                                  filter=Q(affiliate_commissions__affiliate=affiliate)
                                  & ~Q(affiliate_commissions__status=AffiliateCommission.CANCELLED)),
                       paid_count=Count('affiliate_commissions',
                                        filter=Q(affiliate_commissions__affiliate=affiliate)
                                        & ~Q(affiliate_commissions__status=AffiliateCommission.CANCELLED)))
             .order_by('-created_at'))
    rows = []
    for shop in shops:
        if shop.subscription_plan == TRIAL_PLAN and not is_expired(shop, today):
            state, tone = f'ট্রায়াল · {bn(days_left(shop))} দিন বাকি', 'trial'
        elif is_expired(shop, today):
            state, tone = 'মেয়াদ শেষ', 'off'
        else:
            state, tone = f'{plan_label(shop)} · পেইড', 'paid'
        end = window_end(affiliate, shop) if shop.paid_count else None
        rows.append({'pk': shop.pk, 'name': shop.name, 'slug': shop.slug, 'joined': shop.created_at, 'state': state, 'tone': tone,
                     'earned': shop.earned or Decimal('0'), 'until': end})
    return rows


def clicks_since(affiliate, days):
    AffiliateClickDay = _models()[1]
    since = timezone.localdate() - datetime.timedelta(days=days - 1)
    return AffiliateClickDay.objects.filter(affiliate=affiliate, day__gte=since).aggregate(
        n=Sum('count', default=0))['n']


def stats(affiliate):
    from .plans import PAID_PLANS
    shops = affiliate.shops.all()
    return {
        'clicks_30': clicks_since(affiliate, 30),
        'clicks': affiliate.clicks,
        'shops': shops.count(),
        'paying': shops.filter(subscription_plan__in=PAID_PLANS, is_paid=True).count(),
    }
