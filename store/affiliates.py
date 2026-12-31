"""
অ্যাফিলিয়েট প্রোগ্রাম — যে কেউ (দোকান না থাকলেও) যোগ দিয়ে নিজের লিংক পান: sellpunch.com/a/<কোড>/।

নিয়ম (পাবলিক পাতা /affiliate/-এ একই কথা লেখা — এখানে বদলালে store/affiliate_content.py-ও দেখুন):
- লিংকে ক্লিক করলে ব্রাউজারে ৬০ দিন মনে থাকে (শেষ যার লিংকে ক্লিক, সে)। সেই সময়ে দোকান খুললে দোকানটা স্থায়ীভাবে
  ওই অ্যাফিলিয়েটের, আর নতুন দোকানের ফ্রি ট্রায়াল ৩০-এর বদলে ৪৫ দিন।
- দোকান প্যাকেজের টাকা দিলে (PayStation বা Master HQ-তে হাতে নেওয়া) প্রতিটা পেমেন্টের ২৫% কমিশন — প্রথম পেমেন্ট থেকে
  ১২ মাস পর্যন্ত। SMS কেনা আর কাস্টমারের অনলাইন পেমেন্টে কমিশন নেই। sandbox (পরীক্ষার) পেমেন্টেও না।
- দোকানের টাকা ঢুকলেই কমিশন তোলার যোগ্য। জমা ৳৫০০ বা বেশি হলে অ্যাফিলিয়েট নিজের পাতা থেকে "টাকা তুলুন" চাপেন
  (AffiliatePayout, pending); Master HQ bKash/Nagad/Rocket-এ পাঠিয়ে লেনদেন নম্বর লিখলে "পাঠানো"।
- রিফান্ড হলে কমিশন বাতিল; আগেই তোলা হয়ে গেলে একই টাকা পরের কমিশন থেকে কেটে নেওয়া হয় (ঋণাত্মক সারি)।
- নিজের দোকান নিজে রেফার করা যায় না (একই অ্যাকাউন্ট বা একই মোবাইল নম্বর)। নিয়ম ভাঙলে অ্যাকাউন্ট বন্ধ, না-পাঠানো
  কমিশন আর তোলার অনুরোধ বাতিল।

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
HOLD_DAYS = 0                       # টাকা ঢুকলেই কমিশন তোলার যোগ্য (২৯ ডিসেম্বর ২০২৬ থেকে; আগে ৩০ দিন)
MIN_PAYOUT = Decimal('500')         # এর বেশি জমা হলেই অ্যাফিলিয়েট নিজে তোলার অনুরোধ করেন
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
    """কোড ছোট হাতের অক্ষরে, ফাঁকা বাদ। কেউ পুরো লিংক লিখে/পেস্ট করলে (sellpunch.com/a/munna/) শুধু কোডটা নেওয়া হয়।"""
    text = re.sub(r'\s+', '', str(value or '')).strip().lower()
    found = re.search(r'/a/([a-z0-9-]+)', text)
    if found:
        return found.group(1)
    return text.lstrip('@')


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


def from_code(code, request=None):
    """সাইনআপে টাইপ করা রেফারেল কোড -> চালু অ্যাফিলিয়েট বা None (নিজের কোড নিজে দিলে None)।"""
    affiliate = get_active(code)
    user = getattr(request, 'user', None) if request is not None else None
    if affiliate is not None and getattr(user, 'is_authenticated', False) and affiliate.user_id == user.pk:
        return None
    return affiliate


def apply(request, shop, code=''):
    """
    নতুন দোকান তৈরির পর: অ্যাফিলিয়েটের লিংকে এসে থাকলে, বা সাইনআপে তার রেফারেল কোড লিখলে, দোকানটা তার নামে আর
    ট্রায়াল ৪৫ দিন। দুটোই থাকলে লেখা কোডটা — সেলার নিজে যেটা লিখেছেন। রিটার্ন: অ্যাফিলিয়েট বা None।
    """
    affiliate = from_code(code, request) if code else from_request(request)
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
    """তোলা যাবে (অনুরোধ করা হয়নি), অনুরোধ করা (Master HQ পাঠাবে), পাঠানো, মোট আয়। রিফান্ডের কাটা ঋণাত্মক হয়ে বাদ যায়।"""
    AffiliateCommission, AffiliatePayout = _models()[2], _models()[3]
    today = today or timezone.localdate()
    rows = AffiliateCommission.objects.filter(affiliate=affiliate)
    zero = Decimal('0')
    earned = Q(status=AffiliateCommission.EARNED, available_on__lte=today)
    totals = rows.aggregate(
        available=Sum('amount', filter=earned & Q(payout__isnull=True), default=zero),
        requested=Sum('amount', filter=earned & Q(payout__status=AffiliatePayout.PENDING), default=zero),
        paid=Sum('amount', filter=Q(status=AffiliateCommission.PAID), default=zero),
        cancelled=Sum('amount', filter=Q(status=AffiliateCommission.CANCELLED), default=zero),
    )
    totals['earned'] = totals['available'] + totals['requested'] + totals['paid']
    return totals


def pending_withdrawal(affiliate):
    AffiliatePayout = _models()[3]
    return AffiliatePayout.objects.filter(affiliate=affiliate, status=AffiliatePayout.PENDING).first()


def can_withdraw(affiliate, money=None):
    money = money or balances(affiliate)
    return (affiliate.is_active and bool(affiliate.payout_method and affiliate.payout_account)
            and money['available'] >= MIN_PAYOUT and pending_withdrawal(affiliate) is None)


def request_withdrawal(affiliate):
    """অ্যাফিলিয়েট "টাকা তুলুন" চাপলে: তোলার যোগ্য সব কমিশন একটা অনুরোধে। ৳৫০০-এর কম, নম্বর নেই বা আগের অনুরোধ ঝুলে থাকলে ValidationError।"""
    Affiliate, _, AffiliateCommission, AffiliatePayout, _ = _models()
    today = timezone.localdate()
    with transaction.atomic():
        person = Affiliate.objects.select_for_update().get(pk=affiliate.pk)
        if not person.is_active:
            raise ValidationError('আপনার অ্যাফিলিয়েট অ্যাকাউন্ট বন্ধ আছে।')
        if not person.payout_method or not person.payout_account:
            raise ValidationError('আগে টাকা নেওয়ার bKash, Nagad বা Rocket নম্বর দিন।')
        if AffiliatePayout.objects.filter(affiliate=person, status=AffiliatePayout.PENDING).exists():
            raise ValidationError('আগের অনুরোধটা এখনো পাঠানো হয়নি। সেটা পাঠানো হলে আবার তুলতে পারবেন।')
        rows = list(AffiliateCommission.objects.select_for_update().filter(
            affiliate=person, status=AffiliateCommission.EARNED, available_on__lte=today, payout__isnull=True))
        total = sum((row.amount for row in rows), Decimal('0'))
        if total < MIN_PAYOUT:
            raise ValidationError(f'তোলার যোগ্য জমা ৳{int(MIN_PAYOUT)} হলে তুলতে পারবেন (এখন ৳{int(total)})।')
        payout = AffiliatePayout.objects.create(
            affiliate=person, amount=total, method=person.payout_method, account=person.payout_account,
            account_name=person.payout_account_name, status=AffiliatePayout.PENDING)
        AffiliateCommission.objects.filter(pk__in=[row.pk for row in rows]).update(payout=payout)
    return payout


def pending_withdrawals():
    """Master HQ: যাদের টাকা পাঠাতে হবে (পুরনো অনুরোধ আগে)।"""
    AffiliatePayout = _models()[3]
    return (AffiliatePayout.objects.filter(status=AffiliatePayout.PENDING).select_related('affiliate')
            .order_by('requested_at'))


def complete_withdrawal(payout, reference, by_user=None):
    """Master HQ টাকা পাঠিয়ে লেনদেন নম্বর লিখলে — অনুরোধের কমিশনগুলো "পাঠানো"।"""
    AffiliateCommission, AffiliatePayout = _models()[2], _models()[3]
    reference = (reference or '').strip()[:64]
    if not reference:
        raise ValidationError('bKash/Nagad/Rocket-এর লেনদেন নম্বর লিখুন।')
    with transaction.atomic():
        payout = AffiliatePayout.objects.select_for_update().get(pk=payout.pk)
        if payout.status != AffiliatePayout.PENDING:
            raise ValidationError('এই অনুরোধ আগেই মীমাংসা হয়েছে।')
        payout.status, payout.reference, payout.paid_at, payout.created_by = (
            AffiliatePayout.PAID, reference, timezone.now(), by_user)
        payout.save(update_fields=['status', 'reference', 'paid_at', 'created_by'])
        AffiliateCommission.objects.filter(payout=payout, status=AffiliateCommission.EARNED).update(
            status=AffiliateCommission.PAID)
    return payout


def reject_withdrawal(payout, note):
    """ভুল নম্বর ইত্যাদি — অনুরোধ ফেরত, কমিশনগুলো আবার তোলার যোগ্য।"""
    AffiliateCommission, AffiliatePayout = _models()[2], _models()[3]
    with transaction.atomic():
        payout = AffiliatePayout.objects.select_for_update().get(pk=payout.pk)
        if payout.status != AffiliatePayout.PENDING:
            raise ValidationError('এই অনুরোধ আগেই মীমাংসা হয়েছে।')
        payout.status = AffiliatePayout.REJECTED
        payout.note = (note or '').strip()[:200] or 'Master HQ থেকে ফেরত'
        payout.save(update_fields=['status', 'note'])
        AffiliateCommission.objects.filter(payout=payout, status=AffiliateCommission.EARNED).update(payout=None)
    return payout


def cancel(commission, reason):
    """
    রিফান্ড বা ভুয়া পেমেন্ট: না-পাঠানো কমিশন বাতিল (তোলার অনুরোধে থাকলে অনুরোধের টাকাও কমে)।
    আগেই পাঠানো হয়ে গেলে একই টাকার ঋণাত্মক সারি — পরের কমিশন থেকে কেটে যায়।
    """
    AffiliateCommission, AffiliatePayout = _models()[2], _models()[3]
    reason = (reason or '').strip()[:200] or 'Master HQ থেকে বাতিল'
    with transaction.atomic():
        commission = AffiliateCommission.objects.select_for_update().get(pk=commission.pk)
        if commission.status == AffiliateCommission.CANCELLED or commission.amount <= 0:
            raise ValidationError('এই কমিশন আগেই বাতিল, বা এটা নিজেই কাটার সারি।')
        if commission.status == AffiliateCommission.PAID:
            if AffiliateCommission.objects.filter(affiliate=commission.affiliate, shop_name=commission.shop_name,
                                                  amount=-commission.amount, cancel_reason__endswith=f'#{commission.pk}').exists():
                raise ValidationError('এই কমিশন আগেই কেটে নেওয়া হয়েছে।')
            return AffiliateCommission.objects.create(
                affiliate=commission.affiliate, shop=commission.shop, shop_name=commission.shop_name,
                plan_name=commission.plan_name, base_amount=Decimal('0'), rate=commission.rate,
                amount=-commission.amount, available_on=timezone.localdate(),
                cancel_reason=f'{reason} — আগে পাঠানো কমিশন কাটা #{commission.pk}'[:200])
        if commission.payout_id:
            AffiliatePayout.objects.filter(pk=commission.payout_id, status=AffiliatePayout.PENDING).update(
                amount=F('amount') - commission.amount)
        commission.status, commission.cancel_reason, commission.payout = AffiliateCommission.CANCELLED, reason, None
        commission.save(update_fields=['status', 'cancel_reason', 'payout'])
    return commission


def block(affiliate, reason):
    """অ্যাকাউন্ট বন্ধ: লিংক আর কাজ করে না, নতুন কমিশন হয় না, না-পাঠানো কমিশন আর তোলার অনুরোধ বাতিল। রিটার্ন: কয়টা কমিশন বাতিল।"""
    Affiliate, _, AffiliateCommission, AffiliatePayout, _ = _models()
    reason = (reason or '').strip()[:200] or 'নিয়ম ভাঙা'
    with transaction.atomic():
        Affiliate.objects.filter(pk=affiliate.pk).update(status=Affiliate.BLOCKED, blocked_reason=reason)
        AffiliatePayout.objects.filter(affiliate=affiliate, status=AffiliatePayout.PENDING).update(
            status=AffiliatePayout.REJECTED, note=f'অ্যাকাউন্ট বন্ধ: {reason}'[:200])
        cancelled = AffiliateCommission.objects.filter(affiliate=affiliate, status=AffiliateCommission.EARNED).update(
            status=AffiliateCommission.CANCELLED, payout=None, cancel_reason=f'অ্যাকাউন্ট বন্ধ: {reason}'[:200])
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
