"""
নিজের ডোমেইন (যেমন www.rahimfashion.com) দোকানের ওয়েবসাইটে লাগানো।

তিনভাবে চলে (mode()):
- Lightsail-এর Caddy ("proxy" — DOMAIN_PROXY_SECRET দেওয়া থাকলে, deploy/edge/README.md):
  সেলারের ডোমেইন → shops.sellpunch.com (DNS only, Lightsail-এর IP) → Caddy নিজে SSL আনে (Let's Encrypt) →
  https://sellpunch.com-এর Worker → কন্টেইনার। SSL আনার আগে Caddy জিজ্ঞেস করে ডোমেইনটা কোনো দোকানের কিনা
  (/internal/domains/ask/ — edge_allows)। "যাচাই করুন" DNS-এর IP মিলিয়ে নিজেই https-এ ঢুকে দেখে; ঢুকতে পারলেই চালু।
  খালি ডোমেইনে (rahim.com) CNAME হয় না, তাই সেখানে সরাসরি IP-র A রেকর্ড (edge_ip)।
- Cloudflare for SaaS (CLOUDFLARE_API_TOKEN + CLOUDFLARE_ZONE_ID দেওয়া থাকলে — আসল সাইট):
  সেলার ডোমেইন সেভ করলেই সেটা Cloudflare-এ "custom hostname" হিসেবে যোগ হয়। সেলার DNS-এ CNAME দিলে Cloudflare
  নিজে মিলিয়ে দেখে আর SSL বসায়; আমরা API থেকে অবস্থা পড়ি — দুটোই active হলে চালু (live)। ডোমেইন সরালে বা
  বদলালে পুরনোটা Cloudflare থেকেও মোছে (১০০টা পর্যন্ত ফ্রি, তারপর প্রতিটা মাসে $0.10)।
- কোনোটাই না থাকলে ("manual" — লোকাল/Render): DNS-এর IP মিলিয়ে দেখা, তারপর মালিক হাতে SSL বসিয়ে HQ থেকে "চালু" করেন।

দুটোই দেওয়া থাকলে proxy চলে (সেলারদের DNS তখন Lightsail-এ); CUSTOM_DOMAIN_MODE=cloudflare দিলে Cloudflare।
বদলানোর সময় শুধু shops.sellpunch.com-এর DNS রেকর্ড বদলাতে হয় — সেলারদের কিছু করতে হয় না।

দোকানের ওয়েবসাইট শুধু চালু (live) ডোমেইনে খোলে। চালু হলে সাবডোমেইনের পাতাগুলো সেখানে ৩০১ (store/middleware.py)
আর সব লিংক নিজের ডোমেইনের (store/links.py)। প্রতিদিন একবার সব ডোমেইন আবার মিলিয়ে দেখা হয় (refresh_all) —
চালু হলে সেলার SMS পান; কেউ DNS সরিয়ে ফেললে বা ডোমেইনের মেয়াদ গেলে দোকান আবার সাবডোমেইনে ফেরে, তাও SMS-এ জানানো হয়।
"""
import hmac
import ipaddress
import logging
import socket
import time

from django.conf import settings
from django.core.cache import cache, caches
from django.db.models import F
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


def dns_records(domain):
    """
    সেলারকে DNS-এ কী কী দিতে বলবো: [{'type', 'name', 'value', 'required'}]। required=False মানে ঐচ্ছিক —
    অন্য রূপটাও (www সহ বা ছাড়া) খুলুক চাইলে। Lightsail-এ খালি ডোমেইনে IP-র A রেকর্ড; Cloudflare/হাতে শুধু CNAME।
    """
    target, name, ip = cname_target(), dns_name(domain), edge_ip()
    if name == '@':
        rows = [{'type': 'A', 'name': '@', 'value': ip, 'required': True} if ip else
                {'type': 'CNAME', 'name': '@', 'value': target, 'required': True}]
        if ip:
            rows.append({'type': 'CNAME', 'name': 'www', 'value': target, 'required': False})
        return rows
    rows = [{'type': 'CNAME', 'name': name, 'value': target, 'required': True}]
    if name == 'www' and ip:
        rows.append({'type': 'A', 'name': '@', 'value': ip, 'required': False})
    return rows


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
    target_ips = _target_ips(target)
    if not target_ips and mode() != 'proxy':     # Lightsail-এ মূল সাইটের (Cloudflare-এর) IP মিললে ভুল "মিলেছে" হতো
        primary = getattr(settings, 'PRIMARY_HOST', None) or getattr(settings, 'RENDER_EXTERNAL_HOSTNAME', None)
        target_ips = _ips(primary) if primary else set()
    domain_ips = _ips(domain)
    return bool(domain_ips) and bool(domain_ips & target_ips)


def _target_ips(target=None):
    """সেলারের ডোমেইন যে IP-তে আসার কথা। Lightsail-এ CUSTOM_DOMAIN_IP দেওয়া থাকলে শুধু সেটাই।"""
    if target is None and mode() == 'proxy' and getattr(settings, 'CUSTOM_DOMAIN_IP', ''):
        return {settings.CUSTOM_DOMAIN_IP}
    return _ips(target or cname_target())


# ---------------------------------------------------------------- কোন পথে চলছে
def cloudflare_ready():
    return bool(getattr(settings, 'CLOUDFLARE_API_TOKEN', '') and getattr(settings, 'CLOUDFLARE_ZONE_ID', ''))


def proxy_ready():
    """Lightsail-এর Caddy-র চাবি (Worker-এর Secret DOMAIN_PROXY_SECRET — কন্টেইনারেও একই নামে আসে)।"""
    return len(getattr(settings, 'DOMAIN_PROXY_SECRET', '') or '') >= 32


def mode():
    """'proxy' (Lightsail), 'cloudflare' (Cloudflare for SaaS) বা 'manual' (HQ থেকে হাতে চালু)।"""
    forced = (getattr(settings, 'CUSTOM_DOMAIN_MODE', '') or '').strip().lower()
    if forced == 'cloudflare' and cloudflare_ready():
        return 'cloudflare'
    if forced == 'manual':
        return 'manual'
    if proxy_ready():
        return 'proxy'
    return 'cloudflare' if cloudflare_ready() else 'manual'


def automatic():
    """SSL নিজে বসে কিনা — HQ-তে হাতে কিছু করতে হয় না।"""
    return mode() != 'manual'


# ---------------------------------------------------------------- Lightsail-এর Caddy (proxy)
EDGE_MARK_HEADER = 'X-SP-Edge'           # cloudflare/src/edge.ts — Worker চাবি মিলিয়ে উত্তরে বসায়
ASK_CACHE = 'edge-ask:'
EDGE_IP_CACHE = 'edge-ip'
OWN_DOMAINS = ('sellpunch.com', 'sohojsell.com')


def edge_ip():
    """খালি ডোমেইনের (rahim.com) A রেকর্ডে যে IP দিতে হবে — CUSTOM_DOMAIN_IP, নইলে shops.sellpunch.com-এর IPv4।"""
    if mode() != 'proxy':
        return ''
    fixed = getattr(settings, 'CUSTOM_DOMAIN_IP', '')
    if fixed:
        return fixed
    found = cache.get(EDGE_IP_CACHE)
    if found is None:
        v4 = sorted(ip for ip in _ips(cname_target()) if ':' not in ip)
        found = v4[0] if v4 else ''
        cache.set(EDGE_IP_CACHE, found, 600 if found else 60)
    return found


def _plausible(domain):
    """ডাটাবেসে খোঁজার আগেই বাদ: ফাঁকা, বিন্দুহীন, IP, অনেক লম্বা, বা আমাদের নিজের ডোমেইন।"""
    if not domain or '.' not in domain or len(domain) > 253 or domain.startswith('.'):
        return False
    try:
        ipaddress.ip_address(domain)
        return False
    except ValueError:
        pass
    base = getattr(settings, 'STORE_BASE_DOMAIN', '') or ''
    own = {d for d in (*OWN_DOMAINS, base) if d}
    return not any(domain == d or domain.endswith('.' + d) for d in own)


def edge_allows(key, domain):
    """
    Caddy SSL আনার আগে জিজ্ঞেস করে: "এই ডোমেইন কি কোনো দোকানের?" — চাবি মিললে, আর ডোমেইনটা (www সহ বা ছাড়া)
    নিজের ডোমেইন পাওয়া প্যাকেজের কোনো দোকানে লাগানো থাকলে True। নইলে কেউ যেকোনো ডোমেইন আমাদের দিকে পয়েন্ট
    করে অসংখ্য সার্টিফিকেট চাইতে পারত। স্ক্যানাররা অনেক নাম দিয়ে চেষ্টা করে, তাই উত্তর কিছুক্ষণ মনে রাখা হয়।
    """
    secret = getattr(settings, 'DOMAIN_PROXY_SECRET', '') or ''
    if not proxy_ready() or not hmac.compare_digest((key or '').encode(), secret.encode()):
        return False
    domain = (domain or '').strip().lower().rstrip('.')
    if not _plausible(domain):
        return False
    shared = caches['shared']   # ডোমেইন সরালে সব কন্টেইনারে একসাথে ভুলতে হয় (_forget_ask)
    allowed = shared.get(ASK_CACHE + domain)
    if allowed is None:
        from .plans import has_custom_domain
        shop = Shop.objects.filter(custom_domain__in=[domain, twin(domain)]).first()
        allowed = bool(shop and has_custom_domain(shop))
        # "না" কম সময় — সেলার ডোমেইন সেভ করার আগেই DNS দিয়ে ঢুকলে পরে যেন বেশিক্ষণ আটকে না থাকে
        shared.set(ASK_CACHE + domain, allowed, 600 if allowed else 60)
    return allowed


def _forget_ask(domain):
    if domain:
        caches['shared'].delete_many([ASK_CACHE + domain, ASK_CACHE + twin(domain)])


def _stray_ipv6(domain):
    """ডোমেইনে পুরনো AAAA (IPv6) রেকর্ড — ব্রাউজার সেটাই আগে নেয়, তাই কাস্টমার অন্য জায়গায় চলে যেত।"""
    ours = _ips(cname_target())
    return sorted(ip for ip in _ips(domain) if ':' in ip and ip not in ours)


def _edge_check(domain):
    """DNS মিলিয়ে নিজেই https-এ ঢুকে দেখা। প্রথমবার ঢোকার সময়ই Caddy সার্টিফিকেট আনে (কয়েক সেকেন্ড)।"""
    if not dns_points_here(domain):
        return Shop.DOMAIN_PENDING, ''
    stray = _stray_ipv6(domain)
    if stray:
        return Shop.DOMAIN_PENDING, f'ডোমেইনে পুরনো AAAA রেকর্ড আছে ({stray[0]}), সেটা মুছে দিন'
    import requests
    try:
        # প্রথম ঢোকায় Caddy Let's Encrypt থেকে সার্টিফিকেট আনে — হাতমেলানো তখন ১০–২০ সেকেন্ড আটকে থাকে, তাই লম্বা সময়
        # (দুটো মিলিয়ে gunicorn-এর ৬০ সেকেন্ডের মধ্যে)
        response = requests.get(f'https://{domain}/healthz/', timeout=(25, 25), allow_redirects=False,
                                headers={'User-Agent': 'SellPunch domain check'})
    except (requests.exceptions.SSLError, requests.exceptions.Timeout):
        return Shop.DOMAIN_DNS_OK, 'SSL এখনো তৈরি হয়নি'
    except requests.RequestException as exc:
        log.warning('edge check %s failed: %s', domain, exc)
        return Shop.DOMAIN_DNS_OK, 'ডোমেইনে ঢোকা যায়নি'
    if response.headers.get(EDGE_MARK_HEADER) != '1':
        # Caddy পর্যন্ত এসেছে কিন্তু Worker চাবি মেলায়নি (দুই জায়গায় DOMAIN_PROXY_SECRET আলাদা?) বা অন্য সার্ভার
        log.warning('edge check %s: no %s header (status %s)', domain, EDGE_MARK_HEADER, response.status_code)
        return Shop.DOMAIN_DNS_OK, 'আমাদের সার্ভারের দিকে সমস্যা, আমরা দেখছি'
    return Shop.DOMAIN_LIVE, ''


def edge_up():
    """Lightsail-এর Caddy চালু কিনা (shops.sellpunch.com/healthz) — বন্ধ থাকলে প্রতিদিনের মিলানো বাদ, কাউকে "নেমে গেছে" SMS না।"""
    import requests
    try:
        response = requests.get(f'https://{cname_target()}/healthz', timeout=(5, 10), allow_redirects=False)
    except requests.RequestException:
        return False
    # deploy/edge/Caddyfile-এর লেখা — DNS অন্য সার্ভারে (যেমন পুরনো Render) থাকলে সেটার /healthz-কে "চালু" ধরা হতো না
    return response.status_code == 200 and 'sellpunch-edge' in (response.text or '')


def _edge_refresh(domain, old):
    """প্রতিদিন: চালু ডোমেইন শুধু DNS সরলে নামে (দুবার দেখে — একবারের DNS গোলমালে SMS না); বাকিগুলো পুরো যাচাই।"""
    if old != Shop.DOMAIN_LIVE:
        return _edge_check(domain)
    if dns_points_here(domain):
        return Shop.DOMAIN_LIVE, ''
    time.sleep(2)
    return (Shop.DOMAIN_LIVE, '') if dns_points_here(domain) else (Shop.DOMAIN_PENDING, '')


# ---------------------------------------------------------------- Cloudflare for SaaS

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
    current = mode()
    if current == 'proxy':
        status, why = _edge_check(domain)
        _save(shop, status, why)
        if status == Shop.DOMAIN_LIVE:
            return True, f'{domain} চালু হয়ে গেছে। কাস্টমাররা এখন https://{domain}/ ঠিকানায় আপনার দোকান পাবে।'
        if status == Shop.DOMAIN_DNS_OK:
            return True, ('DNS মিলেছে। এখন SSL (https-এর তালা) বসছে, সাধারণত এক-দুই মিনিট লাগে। '
                          'একটু পর আবার "যাচাই করুন" চাপুন।')
        if why:
            return False, f'{domain}: {why}। তারপর আবার "যাচাই করুন" চাপুন।'
        return False, (f'{domain} এখনো আমাদের দিকে আসছে না। DNS-এ রেকর্ড ঠিকমতো দিয়েছেন কিনা দেখুন; '
                       'DNS বদলাতে কখনো ১–২ ঘণ্টা লাগে।')
    if current == 'cloudflare':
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
    _forget_ask(old)
    _forget_ask(new_domain)
    Shop.objects.filter(pk=shop.pk).update(custom_domain=new_domain or None, custom_domain_note='',
                                           custom_domain_status=Shop.DOMAIN_PENDING, custom_domain_checked_at=None)
    shop.custom_domain, shop.custom_domain_status, shop.custom_domain_note = new_domain or None, Shop.DOMAIN_PENDING, ''
    shop.custom_domain_checked_at = None
    if new_domain and automatic():
        return verify(shop, poke=False)    # DNS আগেই দেওয়া থাকলে সাথে সাথে চালু
    return None


# ---------------------------------------------------------------- প্রতিদিন (store/views_cron.py)
def refresh_all(limit=300, budget=20):
    """
    যেসব দোকানে নিজের ডোমেইন আছে, অবস্থা আবার দেখা (Cloudflare থেকে পড়া, বা Lightsail-এ নিজে DNS/https মেলানো)। নতুন চালু হলে সেলারকে SMS; আগে চালু ছিল কিন্তু
    এখন CNAME আর আসছে না (DNS সরানো, ডোমেইনের মেয়াদ শেষ) হলে চালু থেকে নামিয়ে SMS — দোকান তখন সাবডোমেইনে চলে।
    SSL নবায়নের সময় কিছুক্ষণ "pending" দেখাতে পারে, তাই চালু ডোমেইন শুধু CNAME না মিললে নামে।
    """
    current = mode()
    if current == 'manual':
        return {'skipped': 'no token'}
    if current == 'proxy' and not edge_up():
        log.warning('custom domains: %s is not answering, daily check skipped', cname_target())
        return {'error': f'{cname_target()} সাড়া দিচ্ছে না'}
    from .plans import has_custom_domain
    counts = {'checked': 0, 'live': 0, 'down': 0}
    shops = (Shop.objects.exclude(custom_domain__isnull=True).exclude(custom_domain='')
             .order_by(F('custom_domain_checked_at').asc(nulls_first=True))[:limit])
    started = time.monotonic()
    for shop in shops:
        if not has_custom_domain(shop):
            continue
        if current == 'proxy' and time.monotonic() - started > budget:
            counts['more'] = True               # প্রতিটা https যাচাইয়ে কয়েক সেকেন্ড — বাকিগুলো কাল (পুরনো আগে)
            break
        old = shop.custom_domain_status
        try:
            if current == 'proxy':
                status, why = _edge_refresh(shop.custom_domain, old)
            else:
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
    """মালিকের প্যানেলে: DNS মিলেছে কিন্তু এখনো হাতে চালু করা হয়নি এমন ডোমেইন। Cloudflare বা Lightsail থাকলে কিছুই হাতে লাগে না।"""
    if automatic():
        return Shop.objects.none()
    return Shop.objects.filter(custom_domain__isnull=False, custom_domain_status=Shop.DOMAIN_DNS_OK).exclude(custom_domain='')


def mark_live(shop):
    Shop.objects.filter(pk=shop.pk).update(custom_domain_status=Shop.DOMAIN_LIVE, custom_domain_checked_at=timezone.now())
    _tell(shop, f'আপনার ডোমেইন {shop.custom_domain} চালু হয়ে গেছে। এখন কাস্টমাররা এই ঠিকানায় আপনার দোকান পাবে। - SellPunch')


def forget_on_delete(sender, instance, **kwargs):
    """দোকান মুছে ফেললে (HQ-র "বকেয়া ও মুছে ফেলা") তার ডোমেইনও Cloudflare থেকে মোছা — নইলে জায়গা আটকে থাকে।"""
    if instance.custom_domain:
        cf_delete(instance.custom_domain)
