# store/live.py
"""
লাইভে বিক্রি — Facebook Live (বা যেকোনো লাইভ) চলার সময় কাস্টমার দোকানের /live/ পাতা থেকে কেনেন। Meta-র কিছু লাগে না।

কীভাবে চলে:
- সেলার লাইভ বানিয়ে পণ্য বাছেন; প্রতিটা পণ্য একটা কোড পায় (১, ২, ৩...)। লাইভে কোনো পণ্য দেখানোর সময় সহকারী
  আরেকটা ফোন থেকে "এখন দেখাচ্ছি" চাপেন — কাস্টমারের পাতায় সেই পণ্য নিজে থেকে উপরে চলে আসে।
- কাস্টমার "নিলাম" চাপলে একটা পিস hold_minutes মিনিট তাঁর জন্য আটকে থাকে (LiveClaim, status=held)। স্টক থেকে কাটা হয়
  না, কিন্তু ওয়েবসাইটের অন্য অর্ডারও আটকানো পিস কিনতে পারে না (store/storefront_orders.py → held_counts)।
- আটকানো সময়ের মধ্যে নাম-ঠিকানা দিয়ে অর্ডার, ওয়েবসাইটের অর্ডারের একই রাস্তায়। অনলাইনে টাকা দেওয়ার হলে PAY_MINUTES
  মিনিটের মধ্যে না দিলে (গেটওয়েতে আবার যাচাই করে) অর্ডার বাতিল হয়, পিস আবার খোলে।
- পিস শেষ হলে বাকিরা নাম-নম্বর দিয়ে লাইনে দাঁড়ান। কারও সময় শেষ হলে বা কেউ ছেড়ে দিলে লাইনের প্রথমজন পান, SMS যায়।
- একই সেকেন্ডে দুজন "নিলাম" চাপলেও একজনই পান: পিসের রো লক করে গোনা হয় (variants.resolve(lock=True))।
- সময় শেষের কাজ (sweep) আলাদা কোনো প্রসেস ছাড়াই হয়: কাস্টমার আর সহকারীর পাতা কয়েক সেকেন্ড পরপর অবস্থা জানতে চায়,
  তখন; আর Cloudflare-এর ৫ মিনিটের cron-এ (/internal/cron/live/), কেউ পাতা খোলা না রাখলেও।
- প্যাকেজ: Basic ছাড়া সব (store/plans.py → has_live)।
"""
import logging
import secrets
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache, caches
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from . import plans, sf_lang, units, variants
from .models import LiveClaim, LiveItem, LiveSession, Order, Product, ProductVariant

logger = logging.getLogger('store.live')

COOKIE = 'sp_live'                # কাস্টমারের ব্রাউজার চেনার কুকি (LiveClaim.token)
HOLD_CHOICES = (5, 10, 15, 20)
DEFAULT_HOLD = 10
PAY_MINUTES = 15                 # অর্ডারের পর অনলাইনে টাকা দেওয়ার সময়
MAX_HOLDS = 3                    # এক ব্রাউজারে একসাথে কয়টা পিস আটকে রাখা যায়
MAX_WAITS = 5                    # এক ব্রাউজার একসাথে কয়টা লাইনে
MAX_ITEMS = 200                  # এক লাইভে কয়টা পণ্য
SERVE_AFTER_END = timedelta(hours=1)     # লাইভ শেষের পরেও এতক্ষণ লাইনের পালা আসে, আটকানো পিসের অর্ডার নেওয়া হয়
STATE_CACHE_SECONDS = 2
SWEEP_EVERY_SECONDS = 2
PAY_CHECK_EVERY_SECONDS = 20


class LiveError(ValueError):
    """কাস্টমার বা সেলারকে দেখানোর মতো বার্তা। can_wait = পিস শেষ, লাইনে দাঁড়ানো যায়।"""

    def __init__(self, message, *, can_wait=False):
        super().__init__(message)
        self.can_wait = can_wait


def new_secret():
    return secrets.token_urlsafe(9)          # ১২ অক্ষর — SMS-এর লিংক ছোট থাকে


def new_token():
    return secrets.token_urlsafe(18)[:24]


# ---------------------------------------------------------------- কোন লাইভ, কোন পণ্য
def current_session(shop, now=None):
    """কাস্টমারের /live/ পাতায় যে লাইভ দেখাবে: চলমানটা, নইলে এক ঘণ্টার মধ্যে শেষ হওয়াটা, নইলে None।"""
    now = now or timezone.now()
    live = LiveSession.objects.filter(shop=shop, status=LiveSession.LIVE).order_by('-started_at', '-id').first()
    if live is not None:
        return live
    return (LiveSession.objects.filter(shop=shop, status=LiveSession.ENDED, ended_at__gte=now - SERVE_AFTER_END)
            .order_by('-ended_at').first())


def serving(session, now=None):
    """এই লাইভে এখনো পালা দেওয়া আর আটকানো পিসের অর্ডার নেওয়া চলে কিনা।"""
    now = now or timezone.now()
    if session.status == LiveSession.LIVE:
        return True
    return session.status == LiveSession.ENDED and session.ended_at is not None and session.ended_at >= now - SERVE_AFTER_END


def payment_choices(session):
    from . import shop_payments
    return shop_payments.choices_for_rule(session.shop, session.payment_rule or session.shop.payment_rule)


def live_product_ok(product):
    """লাইভে শুধু পিসে বিক্রি হওয়া, চালু প্রোডাক্ট (কেজি-লিটারের ভাঙা পরিমাণ লাইভে আটকানো যায় না)।"""
    return product.is_active and product.unit == units.PCS


def _sellable_ids(shop):
    """প্যাকেজের সীমার বাইরের প্রোডাক্ট ওয়েবসাইটে (তাই লাইভেও) বিক্রি হয় না। None = সব।"""
    return plans.storefront_product_ids(shop)


def _item(session, item_id):
    try:
        item_id = int(item_id or 0)
    except (TypeError, ValueError):
        item_id = 0
    item = LiveItem.objects.filter(session=session, pk=item_id).select_related('product').first() if item_id else None
    shown = _sellable_ids(session.shop) if item is not None else None
    if item is None or not item.product.is_active or (shown is not None and item.product_id not in shown):
        raise LiveError(sf_lang.t('এই কোডের পণ্য এই লাইভে নেই।', session.shop))
    return item


def _check_key(item, key):
    """item-এর কোন জিনিস: সাইজ/রং থাকলে অবশ্যই একটা ভ্যারিয়েন্ট (-id)।"""
    shop = item.session.shop
    try:
        key = int(key or 0)
    except (TypeError, ValueError):
        key = 0
    product = item.product
    if product.has_variants:
        if key >= 0 or not ProductVariant.objects.filter(pk=-key, product=product).exists():
            raise LiveError(sf_lang.t('আগে সাইজ/রং বেছে নিন।', shop))
        return key
    if key not in (0, product.id):
        raise LiveError(sf_lang.t('এই কোডের পণ্য এই লাইভে নেই।', shop))
    return product.id


# ---------------------------------------------------------------- কয়টা পিস খালি
def _whole(value):
    try:
        return max(0, int(Decimal(value or 0)))
    except Exception:   # noqa: BLE001
        return 0


def stocks(shop, keys):
    """{key: স্টক (পূর্ণ সংখ্যা)} — প্রোডাক্টের id বা -ভ্যারিয়েন্টের id।"""
    keys = {int(k) for k in keys}
    out = {}
    pids = [k for k in keys if k > 0]
    vids = [-k for k in keys if k < 0]
    if pids:
        out.update({pid: _whole(q) for pid, q in
                    Product.objects.filter(shop=shop, id__in=pids).values_list('id', 'stock_quantity')})
    if vids:
        out.update({-vid: _whole(q) for vid, q in
                    ProductVariant.objects.filter(product__shop=shop, id__in=vids).values_list('id', 'stock_quantity')})
    return out


def held_counts(shop, keys=None, now=None, exclude=None):
    """{key: কয়টা পিস এখন কারও জন্য আটকানো} — দোকানের সব লাইভ মিলিয়ে। exclude = এই আটকানোগুলো বাদে (নিজেরগুলো)।"""
    qs = LiveClaim.objects.filter(session__shop=shop, status=LiveClaim.HELD, expires_at__gt=now or timezone.now())
    if keys is not None:
        qs = qs.filter(key__in=[int(k) for k in keys])
    if exclude:
        qs = qs.exclude(pk__in=[row.pk for row in exclude])
    return dict(qs.values_list('key').annotate(n=Count('id')).order_by())


def available(shop, key, now=None):
    return stocks(shop, [key]).get(int(key), 0) - held_counts(shop, [key], now).get(int(key), 0)


# ---------------------------------------------------------------- কাস্টমারের কাজ
def claim(session, item_id, key, token, now=None):
    """"নিলাম": একটা পিস কিছুক্ষণের জন্য আটকানো। ফেরত দেয় LiveClaim (held)। না পারলে LiveError।"""
    now = now or timezone.now()
    shop = session.shop
    if session.status != LiveSession.LIVE:
        raise LiveError(sf_lang.t('লাইভ এখন চলছে না।', shop))
    item = _item(session, item_id)
    key = _check_key(item, key)
    mine = LiveClaim.objects.filter(session__shop=shop, token=token)
    already = mine.filter(key=key, status=LiveClaim.HELD, expires_at__gt=now).first()
    if already is not None:
        return already
    if mine.filter(status=LiveClaim.HELD, expires_at__gt=now).count() >= MAX_HOLDS:
        raise LiveError(sf_lang.t('একসাথে {n}টার বেশি পণ্য আটকে রাখা যায় না। আগেরগুলোর অর্ডার করুন বা ছেড়ে দিন।',
                                  shop, n=MAX_HOLDS))
    with transaction.atomic():
        variants.resolve(shop, [key], lock=True)     # এই জিনিসের রো লক — একসাথে চাপলেও একজনই পান
        already = mine.filter(key=key, status=LiveClaim.HELD, expires_at__gt=now).first()
        if already is not None:                      # একই ফোনে দুবার চাপা (লকের অপেক্ষায় ছিল)
            return already
        promoted = _promote_locked(shop, key, now)   # লাইনে কেউ থাকলে খালি পিস আগে তাঁর
        held = None
        if available(shop, key, now) > 0:
            held = LiveClaim.objects.create(session=session, item=item, key=key, token=token, secret=new_secret(),
                                            status=LiveClaim.HELD,
                                            expires_at=now + timedelta(minutes=session.hold_minutes))
    # ভুলের বার্তা ট্রানজ্যাকশনের বাইরে — নাহলে লাইনের মানুষকে দেওয়া পিসটাও ফিরে যেত
    if held is None:
        if promoted:
            _bump(session)
        raise LiveError(sf_lang.t('এই পণ্যটা এখন আর খালি নেই।', shop), can_wait=True)
    _bump(session)
    return held


def join_wait(session, item_id, key, token, name, phone, now=None):
    """লাইনে দাঁড়ানো। পিস এর মধ্যে খালি হয়ে থাকলে সরাসরি আটকানো হয়। ফেরত দেয় LiveClaim।"""
    now = now or timezone.now()
    shop = session.shop
    if session.status != LiveSession.LIVE:
        raise LiveError(sf_lang.t('লাইভ এখন চলছে না।', shop))
    item = _item(session, item_id)
    key = _check_key(item, key)
    name = ' '.join(str(name or '').split())[:150]
    if len(name) < 2:
        raise LiveError(sf_lang.t('আপনার নাম লিখুন।', shop))
    if not phone:
        raise LiveError(sf_lang.t('সঠিক মোবাইল নম্বর দিন (০১ দিয়ে শুরু, ১১ সংখ্যা)।', shop))
    active = (LiveClaim.objects.filter(session__shop=shop, key=key, status__in=(LiveClaim.WAITING, LiveClaim.HELD))
              .filter(Q(status=LiveClaim.WAITING) | Q(expires_at__gt=now)))
    same = active.filter(token=token).first()
    if same is not None:
        return same
    if active.filter(phone=phone).exists():
        raise LiveError(sf_lang.t('এই নম্বর দিয়ে এই পণ্যের লাইনে আগেই নাম আছে।', shop))
    if LiveClaim.objects.filter(session__shop=shop, token=token, status=LiveClaim.WAITING).count() >= MAX_WAITS:
        raise LiveError(sf_lang.t('একসাথে {n}টার বেশি লাইনে দাঁড়ানো যায় না।', shop, n=MAX_WAITS))
    with transaction.atomic():
        variants.resolve(shop, [key], lock=True)
        same = active.filter(token=token).first()
        if same is not None:
            return same
        _promote_locked(shop, key, now)
        free = available(shop, key, now) > 0 and not _waiting(shop, key).exists()
        claim_row = LiveClaim.objects.create(
            session=session, item=item, key=key, token=token, secret=new_secret(), name=name, phone=phone,
            status=LiveClaim.HELD if free else LiveClaim.WAITING,
            expires_at=now + timedelta(minutes=session.hold_minutes) if free else None)
    _bump(session)
    return claim_row


def leave(shop, claim_id, token, now=None):
    """কাস্টমার নিজে ছেড়ে দিলেন (আটকানো পিস বা লাইন)। পিসটা সাথে সাথে লাইনের পরের জনের।"""
    now = now or timezone.now()
    found = LiveClaim.objects.filter(pk=claim_id, token=token, session__shop=shop).values_list('key', flat=True).first()
    if found is None:
        return False
    with transaction.atomic():
        variants.resolve(shop, [found], lock=True)       # আগে পিসের রো, তারপর আটকানোর রো — অর্ডারের একই ক্রম
        row = (LiveClaim.objects.select_for_update().select_related('session')
               .filter(pk=claim_id, token=token, status__in=(LiveClaim.WAITING, LiveClaim.HELD)).first())
        if row is None:
            return False
        key = row.key
        row.status = LiveClaim.LEFT
        row.save(update_fields=['status', 'updated_at'])
        _promote_locked(shop, key, now)
    _bump(row.session)
    return True


def position(claim_row):
    """লাইনে কত নম্বরে (১ থেকে)।"""
    if claim_row.status != LiveClaim.WAITING:
        return 0
    return _waiting(claim_row.session.shop, claim_row.key).filter(id__lte=claim_row.id).count()


# ---------------------------------------------------------------- অর্ডারের সাথে যোগ (store/storefront_orders.py)
def claims_for_order(shop, claim_ids, token, quantities, now=None):
    """
    অর্ডারের ট্রানজ্যাকশনের ভেতরে (পিসের রো লক হয়ে গেছে): আটকানো পিসগুলো এই ব্রাউজারের, সময় আছে, আর কার্টে ঠিক
    ঐ পিসগুলোই একটা করে — তাহলে LiveClaim-এর তালিকা (লক করা)। নাহলে LiveError।
    """
    now = now or timezone.now()
    claim_ids = sorted({int(c) for c in claim_ids or []})
    rows = list(LiveClaim.objects.select_for_update().select_related('session', 'item')
                .filter(pk__in=claim_ids, token=token or '-', session__shop=shop).order_by('id')) if claim_ids else []
    if not rows or len(rows) != len(claim_ids):
        raise LiveError(sf_lang.t('এই পণ্যটা আপনার জন্য আটকানো নেই। লাইভের পাতা থেকে আবার "নিলাম" চাপুন।', shop))
    for row in rows:
        if row.status != LiveClaim.HELD or row.expires_at is None or row.expires_at <= now:
            raise LiveError(sf_lang.t('সময় শেষ হয়ে গেছে, পণ্যটা আর আপনার জন্য আটকানো নেই। লাইভের পাতা থেকে আবার চেষ্টা করুন।', shop))
        if not serving(row.session, now):
            raise LiveError(sf_lang.t('লাইভ এখন চলছে না।', shop))
    wanted = {row.key: 1 for row in rows}
    if len(wanted) != len(rows) or {int(k): int(q) for k, q in quantities.items()} != wanted:
        raise LiveError(sf_lang.t('অর্ডারের তথ্য ঠিক নেই, পেইজটা আবার খুলুন।', shop))
    return rows


def after_order(claim_row, order, pay_now, now=None):
    """অর্ডার হয়ে গেলে (একই ট্রানজ্যাকশনে)। অনলাইনে টাকা বাকি থাকলে PAY_MINUTES পর্যন্ত অপেক্ষা।"""
    now = now or timezone.now()
    claim_row.order = order
    if pay_now > 0:
        claim_row.status, claim_row.expires_at = LiveClaim.PAYING, now + timedelta(minutes=PAY_MINUTES)
    else:
        claim_row.status, claim_row.expires_at = LiveClaim.ORDERED, None
    claim_row.save(update_fields=['order', 'status', 'expires_at', 'updated_at'])
    transaction.on_commit(lambda: _bump(claim_row.session))


def order_note(claim_rows):
    codes = ', '.join(str(row.item.code) for row in sorted(claim_rows, key=lambda r: r.item.code))
    return f'লাইভ: {claim_rows[0].session.title} · কোড {codes}'


# ---------------------------------------------------------------- লাইন আর সময় শেষ
def _waiting(shop, key):
    """লাইনে যাঁরা — যে লাইভগুলোতে এখনো পালা দেওয়া চলে।"""
    cutoff = timezone.now() - SERVE_AFTER_END
    return (LiveClaim.objects.filter(session__shop=shop, key=key, status=LiveClaim.WAITING)
            .filter(Q(session__status=LiveSession.LIVE) | Q(session__status=LiveSession.ENDED, session__ended_at__gte=cutoff))
            .order_by('id'))


def _waiting_any(shop, keys):
    cutoff = timezone.now() - SERVE_AFTER_END
    return (LiveClaim.objects.filter(session__shop=shop, key__in=list(keys), status=LiveClaim.WAITING)
            .filter(Q(session__status=LiveSession.LIVE) | Q(session__status=LiveSession.ENDED, session__ended_at__gte=cutoff))
            .order_by().values_list('key', flat=True).distinct())


def _promote_locked(shop, key, now):
    """খালি পিস থাকলে লাইনের প্রথমজনদের দেওয়া। ডাকতে হবে ট্রানজ্যাকশনের ভেতরে, key-এর রো লক করার পর।"""
    free = available(shop, key, now)
    if free <= 0:
        return []
    promoted = []
    for row in _waiting(shop, key).select_related('session', 'item__product')[:free]:
        row.status, row.offered = LiveClaim.HELD, True
        row.expires_at = now + timedelta(minutes=row.session.hold_minutes)
        row.save(update_fields=['status', 'offered', 'expires_at', 'updated_at'])
        promoted.append(row)
    for row in promoted:
        transaction.on_commit(lambda row=row: _notify_turn(row))
    return promoted


def _notify_turn(row):
    """লাইনে পালা এসেছে — SMS (দোকানের SMS চালু আর ব্যালেন্স থাকলে)।"""
    if not row.phone:
        return
    from . import sms
    from .links import absolute_storefront_link
    shop = row.session.shop
    link = absolute_storefront_link(shop, 'storefront_live').split('://', 1)[-1] + f'?o={row.secret}'
    text = sf_lang.t('{shop}: কোড {code} এখন আপনার জন্য, {m} মিনিটে অর্ডার করুন: {link}', shop,
                     shop=shop.name, code=row.item.code, m=row.session.hold_minutes, link=link)
    sms.send_auto(shop, row.phone, text, f'লাইভ: কোড {row.item.code}')
    _bump(row.session)


def sweep(shop, now=None, check_payments=False):
    """
    সময় শেষের কাজ: আটকানোর সময় পার হলে expired, অনলাইনের টাকা না এলে অর্ডার বাতিল (check_payments=True হলে —
    গেটওয়েতে যাচাই লাগে বলে মাঝে মাঝে), তারপর খালি পিস লাইনের মানুষদের। ফেরত দেয় কতগুলো বদলাল।
    """
    now = now or timezone.now()
    changed = 0
    expired = LiveClaim.objects.filter(session__shop=shop, status=LiveClaim.HELD, expires_at__lte=now)
    keys = set(expired.values_list('key', flat=True))
    changed += expired.update(status=LiveClaim.EXPIRED, updated_at=now)

    outcomes = {}               # এক অর্ডারে কয়েকটা পিস — গেটওয়েতে একবারই জিজ্ঞেস
    for row in (LiveClaim.objects.filter(session__shop=shop, status=LiveClaim.PAYING)
                .select_related('order', 'session').order_by('id')[:50]):
        order = row.order
        if order is not None and order.pk in outcomes:
            outcome = outcomes[order.pk]
        elif order is None or order.status in ('Cancelled', 'Returned'):
            outcome = 'cancelled'
        elif order.online_payment_status == Order.ONLINE_PAID or order.status != 'Pending':
            outcome = 'paid'          # টাকা এসেছে, বা সেলার ফোনে কথা বলে কনফার্ম করেছেন
        elif row.expires_at and row.expires_at <= now and check_payments:
            outcome = _release_unpaid(order)
        else:
            outcome = None
        if order is not None:
            outcomes[order.pk] = outcome
        if outcome is None:
            continue
        row.status = LiveClaim.ORDERED if outcome == 'paid' else LiveClaim.EXPIRED
        row.save(update_fields=['status', 'updated_at'])
        changed += 1
        keys.add(row.key)

    # লাইভ শেষের এক ঘণ্টা পর লাইনের বাকিদের পালা আর আসবে না
    cutoff = now - SERVE_AFTER_END
    changed += (LiveClaim.objects.filter(session__shop=shop, status=LiveClaim.WAITING)
                .exclude(Q(session__status=LiveSession.LIVE) |
                         Q(session__status=LiveSession.ENDED, session__ended_at__gte=cutoff))
                .update(status=LiveClaim.EXPIRED, updated_at=now))
    keys |= set(LiveClaim.objects.filter(session__shop=shop, status=LiveClaim.WAITING).order_by()
                .values_list('key', flat=True).distinct())
    if keys:
        # লক নেওয়ার আগে একবারে গুনে দেখা কোথায় পিস খালি আর লাইনে লোক আছে — শুধু সেগুলোতে লক
        stock, held = stocks(shop, keys), held_counts(shop, keys, now)
        waiting = set(_waiting_any(shop, keys))
        for key in sorted(k for k in keys if k in waiting and stock.get(k, 0) - held.get(k, 0) > 0):
            with transaction.atomic():
                variants.resolve(shop, [key], lock=True)
                changed += len(_promote_locked(shop, key, now))
    if changed:
        for session in LiveSession.objects.filter(shop=shop, status__in=(LiveSession.LIVE, LiveSession.ENDED)).order_by('-id')[:3]:
            _bump(session)
    return changed


def _release_unpaid(order):
    """অনলাইনে টাকা দেওয়ার সময় পার: গেটওয়েতে আবার দেখে টাকা এলে 'paid', না এলে অর্ডার বাতিল করে 'cancelled',
    নিশ্চিত হওয়া না গেলে None (পরে আবার দেখা হবে)।"""
    from . import order_flow, paystation, shop_payments
    from .models import StorefrontPayment
    for payment in order.customer_payments.filter(status=StorefrontPayment.STATUS_PENDING).order_by('-created_at')[:2]:
        try:
            status, _payment, _msg = shop_payments.apply_successful(payment.invoice_number, timeout=4)
        except Exception:   # noqa: BLE001 — নিশ্চিত না হয়ে বাতিল না
            logger.exception('live unpaid recheck failed: %s', payment.invoice_number)
            return None
        if status in ('ok', 'already', 'amount_mismatch'):
            return 'paid'           # টাকা এসেছে (পরিমাণ না মিললে সেলার দেখবেন) — পিসটা বিক্রি
        if (status == 'unverified' and payment.environment == paystation.current_environment()
                and paystation.verify_transaction(payment.invoice_number, timeout=4) is None):
            return None             # গেটওয়ে উত্তর দিচ্ছে না
    order.refresh_from_db()
    if order.online_payment_status == Order.ONLINE_PAID:
        return 'paid'
    if order.status in ('Cancelled', 'Returned'):
        return 'cancelled'
    if order.status != 'Pending':
        return 'paid'               # সেলার এর মধ্যে কনফার্ম করেছেন
    try:
        order_flow.set_status(order, 'Cancelled', notify=False)
    except order_flow.FlowError:
        return None
    note = f'লাইভে {PAY_MINUTES} মিনিটে অনলাইনে টাকা না আসায় নিজে থেকে বাতিল'
    Order.objects.filter(pk=order.pk).update(note=f'{order.note} · {note}'[:500] if order.note else note)
    order.customer_payments.filter(status=StorefrontPayment.STATUS_PENDING).update(status=StorefrontPayment.STATUS_FAILED)
    return 'cancelled'


def sweep_if_due(shop, check_payments=False):
    """পাতা থেকে বারবার ডাকা যায় — কয়েক সেকেন্ডে একবারই আসল কাজ হয়।"""
    if not cache.add(f'live-sweep:{shop.pk}', 1, SWEEP_EVERY_SECONDS):
        return 0
    # টাকার খোঁজ গেটওয়েতে যায় — কন্টেইনার যতগুলোই হোক, দোকানপ্রতি ২০ সেকেন্ডে একবার (তাই 'shared')
    if check_payments and not caches['shared'].add(f'live-paycheck:{shop.pk}', 1, PAY_CHECK_EVERY_SECONDS):
        check_payments = False
    try:
        return sweep(shop, check_payments=check_payments)
    except Exception:   # noqa: BLE001 — পাতা খোলা আটকাবে না
        logger.exception('live sweep failed for shop %s', shop.pk)
        return 0


def sweep_all():
    """cron (৫ মিনিটে একবার): যে দোকানে লাইভ চলছে বা সদ্য শেষ, বা কারও টাকা দেওয়ার অপেক্ষা চলছে।"""
    cutoff = timezone.now() - SERVE_AFTER_END
    shop_ids = set(LiveSession.objects.filter(Q(status=LiveSession.LIVE) | Q(status=LiveSession.ENDED, ended_at__gte=cutoff))
                   .order_by().values_list('shop_id', flat=True))
    shop_ids |= set(LiveClaim.objects.filter(status__in=LiveClaim.ACTIVE).order_by()
                    .values_list('session__shop_id', flat=True).distinct())
    from .models import Shop
    done = 0
    for shop in Shop.objects.filter(pk__in=shop_ids):
        try:
            done += sweep(shop, check_payments=True)
        except Exception:   # noqa: BLE001
            logger.exception('live cron sweep failed for shop %s', shop.pk)
    return {'shops': len(shop_ids), 'changed': done}


# ---------------------------------------------------------------- সেলারের কাজ
def start(session, now=None):
    """লাইভ শুরু। দোকানের অন্য চলমান লাইভ থাকলে সেটা শেষ হয় (একসাথে একটাই)।"""
    now = now or timezone.now()
    if not plans.has_live(session.shop):
        raise LiveError('আপনার প্যাকেজে লাইভে বিক্রি নেই। Premium বা Platinum নিলে পাবেন।')
    if not session.items.exists():
        raise LiveError('আগে অন্তত একটা পণ্য যোগ করুন।')
    LiveSession.objects.filter(shop=session.shop, status=LiveSession.LIVE).exclude(pk=session.pk).update(
        status=LiveSession.ENDED, ended_at=now)
    session.status, session.started_at, session.ended_at = LiveSession.LIVE, session.started_at or now, None
    session.save(update_fields=['status', 'started_at', 'ended_at'])
    _bump(session)


def end(session, now=None):
    session.status, session.ended_at = LiveSession.ENDED, now or timezone.now()
    session.current_item = None
    session.save(update_fields=['status', 'ended_at', 'current_item'])
    _bump(session)


def show(session, item_id):
    """"এখন দেখাচ্ছি" — None দিলে কোনোটাই না।"""
    item = LiveItem.objects.filter(session=session, pk=item_id).first() if item_id else None
    session.current_item = item
    session.save(update_fields=['current_item'])
    _bump(session)
    return item


def set_items(session, product_ids):
    """
    সেলারের বাছাই করা পণ্য (এই ক্রমে)। আগের পণ্যের কোড বদলায় না, নতুনগুলো পরের নম্বর পায়। যে পণ্যে কেউ "নিলাম" চেপেছেন
    সেটা বাদ দেওয়া যায় না (বাদ দিলে LiveError)।
    """
    shop = session.shop
    wanted = []
    for pid in product_ids:
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            continue
        if pid not in wanted:
            wanted.append(pid)
    if len(wanted) > MAX_ITEMS:
        raise LiveError(f'এক লাইভে সর্বোচ্চ {MAX_ITEMS}টা পণ্য রাখা যায়।')
    products = {p.id: p for p in Product.objects.filter(shop=shop, id__in=wanted)}
    wanted = [pid for pid in wanted if pid in products and live_product_ok(products[pid])]
    existing = {item.product_id: item for item in session.items.all()}
    removing = [item for pid, item in existing.items() if pid not in wanted]
    busy = [item for item in removing if item.claims.exists()]
    if busy:
        raise LiveError(f'কোড {busy[0].code} ({busy[0].product.name}) বাদ দেওয়া যাবে না — কেউ এটা নিয়েছেন বা লাইনে আছেন।')
    with transaction.atomic():
        if session.current_item_id and session.current_item_id in [i.id for i in removing]:
            session.current_item = None
            session.save(update_fields=['current_item'])
        LiveItem.objects.filter(pk__in=[i.pk for i in removing]).delete()
        next_code = (session.items.order_by('-code').values_list('code', flat=True).first() or 0) + 1
        for pid in wanted:
            if pid not in existing:
                LiveItem.objects.create(session=session, product=products[pid], code=next_code)
                next_code += 1
    _bump(session)
    return session.items.count()


# ---------------------------------------------------------------- পাতার অবস্থা (JSON)
def _version(session):
    return cache.get(f'live-v:{session.pk}', 0)


def _bump(session):
    """অবস্থা বদলেছে — জমানো (cache) উত্তর আর চলবে না।"""
    key = f'live-v:{session.pk}'
    if not cache.add(key, 1, 3600):
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, 3600)


def _photo(product):
    return product.thumb_url or ''


def public_state(session, now=None):
    """কাস্টমারের পাতার জন্য: লাইভের অবস্থা, এখন কোনটা দেখানো হচ্ছে, প্রতিটা পণ্যের কয়টা খালি আর লাইনে কতজন।"""
    cache_key = f'live-state:{session.pk}:{_version(session)}'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    now = now or timezone.now()
    shop = session.shop
    items = list(session.items.select_related('product').prefetch_related('product__variants'))
    keys = set()
    for item in items:
        if item.product.has_variants:
            keys |= {-v.id for v in item.product.variants.all()}
        else:
            keys.add(item.product.id)
    stock = stocks(shop, keys)
    held = held_counts(shop, keys, now)
    waiting = dict(LiveClaim.objects.filter(session__shop=shop, key__in=keys, status=LiveClaim.WAITING)
                   .values_list('key').annotate(n=Count('id')).order_by())
    out_items = []
    shown = _sellable_ids(shop)
    for item in items:
        product = item.product
        if not product.is_active or (shown is not None and product.id not in shown):
            continue
        options = []
        if product.has_variants:
            for v in product.variants.all():
                k = -v.id
                options.append({'key': k, 'name': v.name, 'price': float(v.sell_price),
                                'free': max(0, stock.get(k, 0) - held.get(k, 0)), 'waiting': waiting.get(k, 0)})
        else:
            k = product.id
            options.append({'key': k, 'name': '', 'price': float(product.price),
                            'free': max(0, stock.get(k, 0) - held.get(k, 0)), 'waiting': waiting.get(k, 0)})
        out_items.append({
            'id': item.id, 'code': item.code, 'name': product.name, 'price': float(product.price),
            'compare': float(product.compare_price) if product.discount_percent else None,
            'photo': _photo(product), 'variants': product.has_variants, 'options': options,
            'free': sum(o['free'] for o in options), 'waiting': sum(o['waiting'] for o in options),
        })
    state = {'id': session.id, 'title': session.title, 'status': session.status,
             'open': session.status == LiveSession.LIVE, 'hold': session.hold_minutes,
             'current': session.current_item_id if session.status == LiveSession.LIVE else None,
             'items': out_items}
    cache.set(cache_key, state, STATE_CACHE_SECONDS)
    return state


def mine(shop, token, request=None, now=None):
    """এই ব্রাউজারের পিসগুলো (গত ১২ ঘণ্টার): আটকানো, লাইনে, অর্ডার হয়েছে।"""
    if not token:
        return []
    now = now or timezone.now()
    from . import order_flow
    rows = (LiveClaim.objects.filter(session__shop=shop, token=token, created_at__gte=now - timedelta(hours=12))
            .exclude(status=LiveClaim.LEFT).select_related('item__product', 'order', 'session').order_by('-id')[:20])
    rows = list(rows)
    variants = {v.id: v for v in ProductVariant.objects.filter(pk__in=[-r.key for r in rows if r.key < 0])}
    out = []
    for row in rows:
        variant = variants.get(-row.key) if row.key < 0 else None
        label = variant.name if variant else ''
        expires_in = int((row.expires_at - now).total_seconds()) if row.expires_at and row.status in (
            LiveClaim.HELD, LiveClaim.PAYING) else None
        status = row.status
        if status == LiveClaim.HELD and expires_in is not None and expires_in <= 0:
            status, expires_in = LiveClaim.EXPIRED, None
        entry = {'id': row.id, 'item': row.item_id, 'code': row.item.code, 'name': row.item.product.name,
                 'variant': label, 'key': row.key, 'status': status, 'expires_in': expires_in,
                 'offered': row.offered, 'position': position(row) if status == LiveClaim.WAITING else 0,
                 'price': float(variant.sell_price if variant else row.item.product.price),
                 'photo': _photo(row.item.product)}
        if row.order_id and status in (LiveClaim.ORDERED, LiveClaim.PAYING):
            entry['order'] = row.order_id
            entry['track'] = order_flow.track_link(shop, row.order) if row.order else ''
        out.append(entry)
    return out


def seller_state(session, now=None):
    """সহকারীর স্ক্রিনের জন্য: প্রতিটা পণ্যে স্টক, আটকানো, লাইন, বিক্রি; শেষ কাজগুলো; মোট অর্ডার আর টাকা।"""
    now = now or timezone.now()
    shop = session.shop
    state = public_state(session, now)
    sold = dict(LiveClaim.objects.filter(session=session, status__in=(LiveClaim.ORDERED, LiveClaim.PAYING))
                .values_list('item_id').annotate(n=Count('id')).order_by())
    held_by_item = dict(LiveClaim.objects.filter(session=session, status=LiveClaim.HELD, expires_at__gt=now)
                        .values_list('item_id').annotate(n=Count('id')).order_by())
    stock = stocks(shop, {o['key'] for item in state['items'] for o in item['options']})
    items = []
    for item in state['items']:
        items.append({**item, 'sold': sold.get(item['id'], 0), 'held': held_by_item.get(item['id'], 0),
                      'stock': sum(stock.get(o['key'], 0) for o in item['options'])})
    orders = Order.objects.filter(live=session).exclude(status__in=('Cancelled', 'Returned'))
    totals = orders.aggregate(n=Count('id'), amount=Sum('total_amount'))
    feed = []
    for row in (LiveClaim.objects.filter(session=session).exclude(status=LiveClaim.LEFT)
                .select_related('item__product', 'order__customer').order_by('-updated_at')[:15]):
        who = row.order.customer.name if row.order_id and row.order else row.name
        phone = row.order.customer.phone if row.order_id and row.order else row.phone
        feed.append({'id': row.id, 'code': row.item.code, 'name': row.item.product.name, 'status': row.status,
                     'who': who, 'phone': phone, 'order': row.order_id, 'offered': row.offered,
                     'amount': float(row.order.total_amount) if row.order_id and row.order else None,
                     'at': timezone.localtime(row.updated_at).strftime('%H:%M')})
    return {**state, 'items': items, 'feed': feed, 'orders': totals['n'] or 0, 'amount': float(totals['amount'] or 0),
            'waiting': sum(i['waiting'] for i in items),
            'started': timezone.localtime(session.started_at).strftime('%H:%M') if session.started_at else ''}
