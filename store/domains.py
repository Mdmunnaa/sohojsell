"""
নিজের ডোমেইন (যেমন www.rahimfashion.com) দোকানের ওয়েবসাইটে লাগানো।

দুইভাবে চলে:
- Cloudflare for SaaS (CLOUDFLARE_API_TOKEN + CLOUDFLARE_ZONE_ID দেওয়া থাকলে — আসল সাইট):
  সেলার ডোমেইন সেভ করলেই সেটা Cloudflare-এ "custom hostname" হিসেবে যোগ হয়। সেলার DNS-এ CNAME দিলে Cloudflare
  নিজে মিলিয়ে দেখে আর SSL বসায়; আমরা API থেকে অবস্থা পড়ি — দুটোই active হলে চালু (live)। ডোমেইন সরালে বা
  বদলালে পুরনোটা Cloudflare থেকেও মোছে (১০০টা পর্যন্ত ফ্রি, তারপর প্রতিটা মাসে $0.10)।
- টোকেন না থাকলে (লোকাল/Render): DNS-এর IP মিলিয়ে দেখা, তারপর মালিক হাতে SSL বসিয়ে HQ থেকে "চালু" করেন।

দোকানের ওয়েবসাইট শুধু চালু (live) ডোমেইনে খোলে। চালু হলে সাবডোমেইনের পাতাগুলো সেখানে ৩০১ (store/middleware.py)
আর সব লিংক নিজের ডোমেইনের (store/links.py)। প্রতিদিন একবার সব ডোমেইন আবার মিলিয়ে দেখা হয় (refresh_all) —
চালু হলে সেলার SMS পান; কেউ DNS সরিয়ে ফেললে বা ডোমেইনের মেয়াদ গেলে দোকান আবার সাবডোমেইনে ফেরে, তাও SMS-এ জানানো হয়।
"""
import logging
import socket

from django.conf import settings
from django.utils import timezone

from .models import Shop

log = logging.getLogger(__name__)

API = 'https://api.cloudflare.com/client/v4/zones/{zone}/custom_hostnames'


class CloudflareError(Exception):
    """Cloudflare-এর সাথে কাজ হয়নি — বার্তাটা সেলারকে দেখানোর মতো বাংলা।"""


def cname_target():
    """সেলার তার ডোমেইনের CNAME যেখানে পয়েন্ট করবে।"""
    base = getattr(settings, 'STORE_BASE_DOMAIN', '') or 'sellpunch.com'
    return getattr(settings, 'CUSTOM_DOMAIN_TARGET', '') or f'shops.{base}'


def twin(domain):
    """www থাকলে www ছাড়া, না থাকলে www সহ — দুটো একই ডোমেইন, তাই দুই দোকানে দুটো লাগানো যায় না।"""
    return domain[4:] if domain.startswith('www.') else f'www.{domain}'


# দুই ধাপের দেশি/বিদেশি শেষাংশ — rahim.com.bd-এর মূল ডোমেইন পুরোটাই, "com.bd" না
TWO_PART_SUFFIXES = {'com.bd', 'net.bd', 'org.bd', 'edu.bd', 'gov.bd', 'ac.bd', 'info.bd', 'co.bd',
                     'co.uk', 'org.uk', 'com.au', 'co.in', 'com.my', 'com.sg'}


def dns_name(domain):
    """DNS-এর "Name / Host" ঘরে কী লিখবেন: www.rahim.com → www, rahim.com → @, shop.rahim.com.bd → shop।"""
    parts = domain.split('.')
    root = 3 if '.'.join(parts[-2:]) in TWO_PART_SUFFIXES else 2
    return '.'.join(parts[:-root]) or '@'


# ---------------------------------------------------------------- টোকেন ছাড়া (লোকাল/Render): DNS-এর IP মেলানো
def _ips(host):
    try:
        return {info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
    except (socket.gaierror, OSError, UnicodeError):
        return set()


def dns_points_here(domain, target=None):
    """
    ডোমেইনটা আমাদের দিকে আসছে কিনা: ডোমেইনের IP আর CNAME target-এর IP মিললে True।
    (CNAME সরাসরি পড়তে dnspython লাগে; IP মেলানোই যথেষ্ট — Cloudflare-এর proxy হলে IP এক থাকে।)
    """
    target_ips = _ips(target or cname_target())
    if not target_ips:
        primary = getattr(settings, 'PRIMARY_HOST', None) or getattr(settings, 'RENDER_EXTERNAL_HOSTNAME', None)
        target_ips = _ips(primary) if primary else set()
    domain_ips = _ips(domain)
    return bool(domain_ips) and bool(domain_ips & target_ips)


# ---------------------------------------------------------------- Cloudflare for SaaS
def cloudflare_ready():
    return bool(getattr(settings, 'CLOUDFLARE_API_TOKEN', '') and getattr(settings, 'CLOUDFLARE_ZONE_ID', ''))


def _cf(method, path='', **kwargs):
    import requests
    url = API.format(zone=settings.CLOUDFLARE_ZONE_ID) + path
    try:
        response = requests.request(method, url, timeout=15, **kwargs,
                                    headers={'Authorization': f'Bearer {settings.CLOUDFLARE_API_TOKEN}'})
        data = response.json()
    except Exception as exc:                      # noqa: BLE001 — নেটওয়ার্ক/JSON যাই হোক, সেলারকে একটা বার্তা
        log.warning('cloudflare %s %s failed: %s', method, path, exc)
        raise CloudflareError('Cloudflare-এর সাথে যোগাযোগ করা যায়নি, একটু পরে আবার চেষ্টা করুন।') from exc
    if not isinstance(data, dict):
        raise CloudflareError('Cloudflare থেকে বোঝা যায় না এমন উত্তর এসেছে, একটু পরে আবার চেষ্টা করুন।')
    return data


def _errors(data):
    return [e for e in (data.get('errors') or []) if isinstance(e, dict)]


def cf_find(domain):
    """Cloudflare-এ এই ডোমেইনের custom hostname (না থাকলে None)।"""
    data = _cf('GET', params={'hostname': domain})
    if not data.get('success'):
        text = '; '.join(e.get('message', '') for e in _errors(data)) or 'অজানা সমস্যা'
        log.warning('cloudflare find %s: %s', domain, text)
        raise CloudflareError(f'Cloudflare: {text}')
    for item in data.get('result') or []:
        if isinstance(item, dict) and item.get('hostname') == domain:
            return item
    return None


def cf_create(domain):
    """নতুন custom hostname। SSL নিজে বসে (HTTP যাচাই — CNAME দিলেই হয়)।"""
    data = _cf('POST', json={'hostname': domain, 'ssl': {'method': 'http', 'type': 'dv',
                                                           'settings': {'min_tls_version': '1.2'}}})
    if data.get('success') and isinstance(data.get('result'), dict):
        return data['result']
    errors = _errors(data)
    if any(e.get('code') == 1406 for e in errors):      # আগেই যোগ করা আছে
        found = cf_find(domain)
        if found:
            return found
    text = '; '.join(e.get('message', '') for e in errors) or 'অজানা সমস্যা'
    log.warning('cloudflare create %s: %s', domain, text)
    raise CloudflareError(f'Cloudflare: {text}')


def cf_delete(domain):
    """ডোমেইন সরালে Cloudflare থেকেও মোছা। না পারলে শুধু লগ — সেলারের কাজ আটকায় না।"""
    if not domain or not cloudflare_ready():
        return False
    try:
        item = cf_find(domain)
        if item is None:
            return True
        data = _cf('DELETE', f"/{item['id']}")
    except (CloudflareError, KeyError):
        log.warning('cloudflare delete %s failed', domain)
        return False
    return bool(data.get('success'))


def read_status(item):
    """Cloudflare-এর অবস্থা → (আমাদের অবস্থা, কারণ)। হোস্টনেম active = CNAME মিলেছে; SSL active = https তৈরি।"""
    ssl = item.get('ssl') or {}
    if item.get('status') == 'active' and ssl.get('status') == 'active':
        return Shop.DOMAIN_LIVE, ''
    if item.get('status') == 'active':
        return Shop.DOMAIN_DNS_OK, ''
    reasons = [e if isinstance(e, str) else (e or {}).get('message', '') for e in item.get('verification_errors') or []]
    reasons += [(e or {}).get('message', '') for e in ssl.get('validation_errors') or [] if isinstance(e, dict)]
    return Shop.DOMAIN_PENDING, '; '.join(r for r in reasons if r)[:150]


def _poke(domain):
    """
    ডোমেইনে একবার ঢুকে দেখা। CNAME বসানো থাকলে Cloudflare এই প্রথম অনুরোধেই ডোমেইনটা মিলিয়ে নেয়
    (real-time validation) — নইলে প্রথম কাস্টমার আসা পর্যন্ত অপেক্ষা করত।
    """
    import requests
    try:
        requests.get(f'http://{domain}/', timeout=5, allow_redirects=False)
    except Exception:                             # noqa: BLE001 — না খুললেও কিছু যায় আসে না
        pass


def _cloudflare_check(domain, *, create=True, poke=False):
    item = cf_find(domain)
    if item is None:
        if not create:
            return Shop.DOMAIN_PENDING, ''
        item = cf_create(domain)
    status, why = read_status(item)
    if poke and status != Shop.DOMAIN_LIVE:
        _poke(domain)
        item = cf_find(domain) or item
        status, why = read_status(item)
    return status, why


# ---------------------------------------------------------------- সেলারের "যাচাই করুন"
def _save(shop, status, note):
    now = timezone.now()
    Shop.objects.filter(pk=shop.pk).update(custom_domain_status=status, custom_domain_checked_at=now,
                                           custom_domain_note=note[:200])
    shop.custom_domain_status, shop.custom_domain_checked_at, shop.custom_domain_note = status, now, note[:200]


def verify(shop, *, poke=True):
    """সেলার "যাচাই করুন" চাপলে (আর ডোমেইন সেভ করলে)। অবস্থা বদলে সেভ করে; ফেরত: (ঠিক আছে কিনা, বার্তা)।"""
    domain = (shop.custom_domain or '').strip().lower()
    if not domain:
        return False, 'আগে ডোমেইনটা লিখে সেভ করুন।'
    if cloudflare_ready():
        try:
            status, why = _cloudflare_check(domain, poke=poke)
        except CloudflareError as exc:
            return False, str(exc)                 # অবস্থা যেমন ছিল তেমন থাকে
        _save(shop, status, why)
        if status == Shop.DOMAIN_LIVE:
            return True, f'{domain} চালু হয়ে গেছে। কাস্টমাররা এখন https://{domain}/ ঠিকানায় আপনার দোকান পাবে।'
        if status == Shop.DOMAIN_DNS_OK:
            return True, ('DNS মিলেছে। এখন SSL (https-এর তালা) বসছে, সাধারণত কয়েক মিনিট লাগে। '
                          'একটু পর আবার "যাচাই করুন" চাপুন।')
        return False, (f'{domain} এখনো আমাদের দিকে আসছে না। DNS-এ CNAME ঠিকমতো দিয়েছেন কিনা দেখুন; '
                       'DNS বদলাতে কখনো ১–২ ঘণ্টা লাগে।')

    # টোকেন ছাড়া (লোকাল/Render): IP মিলিয়ে, তারপর মালিক হাতে চালু করেন
    if not dns_points_here(domain):
        _save(shop, Shop.DOMAIN_PENDING, '')
        return False, (f'{domain} এখনো আমাদের দিকে আসছে না। DNS-এ CNAME ঠিকমতো দিয়েছেন কিনা দেখুন; '
                       'DNS বদলাতে কখনো ১–২ ঘণ্টা লাগে।')
    _save(shop, Shop.DOMAIN_DNS_OK, '')
    return True, (f'DNS ঠিক আছে। {domain} চালু করতে আমরা SSL বসিয়ে দিচ্ছি, সাধারণত ২৪ ঘণ্টার মধ্যে হয়ে যায়। '
                  'হয়ে গেলে SMS পাবেন।')


def change(shop, new_domain):
    """সেলার ডোমেইন বদলালে বা সরালে: পুরনোটা Cloudflare থেকে মোছা, নতুনটা বসিয়ে সাথে সাথে একবার যাচাই।"""
    old = shop.custom_domain
    if old and old != new_domain:
        cf_delete(old)
    Shop.objects.filter(pk=shop.pk).update(custom_domain=new_domain or None, custom_domain_note='',
                                           custom_domain_status=Shop.DOMAIN_PENDING, custom_domain_checked_at=None)
    shop.custom_domain, shop.custom_domain_status, shop.custom_domain_note = new_domain or None, Shop.DOMAIN_PENDING, ''
    shop.custom_domain_checked_at = None
    if new_domain and cloudflare_ready():
        return verify(shop, poke=False)
    return None


# ---------------------------------------------------------------- প্রতিদিন (store/views_cron.py)
def refresh_all(limit=300):
    """
    যেসব দোকানে নিজের ডোমেইন আছে, Cloudflare থেকে অবস্থা আবার পড়া। নতুন চালু হলে সেলারকে SMS; আগে চালু ছিল কিন্তু
    এখন CNAME আর আসছে না (DNS সরানো, ডোমেইনের মেয়াদ শেষ) হলে চালু থেকে নামিয়ে SMS — দোকান তখন সাবডোমেইনে চলে।
    SSL নবায়নের সময় কিছুক্ষণ "pending" দেখাতে পারে, তাই চালু ডোমেইন শুধু CNAME না মিললে নামে।
    """
    if not cloudflare_ready():
        return {'skipped': 'no token'}
    from .plans import has_custom_domain
    counts = {'checked': 0, 'live': 0, 'down': 0}
    shops = (Shop.objects.exclude(custom_domain__isnull=True).exclude(custom_domain='')
             .order_by('custom_domain_checked_at')[:limit])
    for shop in shops:
        if not has_custom_domain(shop):
            continue
        old = shop.custom_domain_status
        try:
            status, why = _cloudflare_check(shop.custom_domain, create=True)
        except CloudflareError as exc:
            counts['error'] = str(exc)[:200]
            break                                  # Cloudflare নিজেই সমস্যায় — কাল আবার
        counts['checked'] += 1
        if old == Shop.DOMAIN_LIVE and status == Shop.DOMAIN_DNS_OK:
            status = Shop.DOMAIN_LIVE              # CNAME ঠিক আছে, শুধু SSL নবায়ন চলছে
        _save(shop, status, why)
        if status == Shop.DOMAIN_LIVE and old != Shop.DOMAIN_LIVE:
            counts['live'] += 1
            _tell(shop, f'আপনার ডোমেইন {shop.custom_domain} চালু হয়ে গেছে। এখন কাস্টমাররা এই ঠিকানায় আপনার দোকান '
                        'পাবে। - SellPunch')
        elif old == Shop.DOMAIN_LIVE and status != Shop.DOMAIN_LIVE:
            counts['down'] += 1
            _tell(shop, f'আপনার ডোমেইন {shop.custom_domain} এখন আমাদের দিকে আসছে না (DNS বা ডোমেইনের মেয়াদ দেখুন)। '
                        f'ঠিক না হওয়া পর্যন্ত দোকান {shop.slug}.{getattr(settings, "STORE_BASE_DOMAIN", "") or "sellpunch.com"}'
                        ' ঠিকানায় চলছে। - SellPunch')
    return counts


def _tell(shop, text):
    from .shop_payments import _notify_seller
    try:
        _notify_seller(shop, text)
    except Exception:                             # noqa: BLE001 — SMS না গেলেও অবস্থা ঠিক থাকুক
        log.exception('domain sms failed for shop %s', shop.pk)


# ---------------------------------------------------------------- HQ (টোকেন ছাড়া চালালে)
def pending_for_master():
    """মালিকের প্যানেলে: DNS মিলেছে কিন্তু এখনো হাতে চালু করা হয়নি এমন ডোমেইন। Cloudflare থাকলে কিছুই হাতে লাগে না।"""
    if cloudflare_ready():
        return Shop.objects.none()
    return Shop.objects.filter(custom_domain__isnull=False, custom_domain_status=Shop.DOMAIN_DNS_OK).exclude(custom_domain='')


def mark_live(shop):
    Shop.objects.filter(pk=shop.pk).update(custom_domain_status=Shop.DOMAIN_LIVE, custom_domain_checked_at=timezone.now())
    _tell(shop, f'আপনার ডোমেইন {shop.custom_domain} চালু হয়ে গেছে। এখন কাস্টমাররা এই ঠিকানায় আপনার দোকান পাবে। - SellPunch')


def forget_on_delete(sender, instance, **kwargs):
    """দোকান মুছে ফেললে (HQ-র "বকেয়া ও মুছে ফেলা") তার ডোমেইনও Cloudflare থেকে মোছা — নইলে জায়গা আটকে থাকে।"""
    if instance.custom_domain:
        cf_delete(instance.custom_domain)
