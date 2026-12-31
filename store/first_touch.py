"""
কে কোথা থেকে এসে SellPunch-এ দোকান খুললো — Edumi-র core/first_touch.py-র মতো।
মুন্না (৩১ ডিসেম্বর ২০২৬): "কোন সেলার কোথা থেকে আসলো আর কতদূর কী করলো, Edumi-র মতো করে দাও।"

কীভাবে:
  * মূল সাইটের পাতায় (store/templates/store/partials/first_touch.html, brand_head থেকে) ছোট একটা স্ক্রিপ্ট — প্রথমবার এলে
    ব্রাউজারে কুকি sp_first = "আগের সাইটের নাম|utm_source|প্রথম যে পাতায় নামলো|তারিখ" (৯০ দিন)। শুধু সাইটের নাম
    (google.com), পুরো ঠিকানা বা কারো পরিচয় না। একবার বসলে আর বদলায় না — "প্রথম" যেখান থেকে এসেছিল সেটাই।
    সার্ভার কুকি বসায় না, তাই পাতার ক্যাশে একজনের কুকি আরেকজনের কাছে যায় না। দোকানের ওয়েবসাইটে স্ক্রিপ্টটা নেই।
  * utm_source না থাকলে লিংকের fbclid দেখে "facebook", Google বিজ্ঞাপনের gclid দেখে "google_ads" (স্ক্রিপ্টেই)।
  * সাইনআপে (accounts/views.py signup, store/views.py setup_shop) কুকি পড়ে Shop.signup_ref / signup_utm /
    signup_landing / signup_first_seen-এ রাখা।
  * দেখায়: Master HQ → নতুন সেলার (store/hq_onboarding.py) আর দোকানের পাতা।
  * অ্যাফিলিয়েটের লিংক (Shop.affiliate) আর দোকানের ব্যানার (Shop.referred_by) আগে থেকেই আলাদা ধরা আছে; এটা তার পাশে।
  * ChatGPT থেকে লিংকে চাপলে সাধারণত utm_source=chatgpt.com থাকে; WhatsApp বা অ্যাপের ভেতর থেকে এলে অনেক সময় কিছুই আসে না
    ("সরাসরি / জানা নেই")। প্রাইভেসি পলিসিতে লেখা আছে।
"""
import datetime
import logging
import re
from urllib.parse import unquote

from django.conf import settings

logger = logging.getLogger(__name__)

COOKIE = 'sp_first'
COOKIE_DAYS = 90
UNKNOWN = 'জানা নেই'
_HOST_RE = re.compile(r'^[a-z0-9.-]{1,100}$')
_SAFE_RE = re.compile(r'[^A-Za-z0-9._\-/]')

# (চিহ্ন, নাম) — আগে মিলেছে যেটা সেটাই। utm_source আর আগের সাইট দুটোতেই খোঁজা হয়।
SOURCES = (
    ('google_ads', 'Google বিজ্ঞাপন'),
    ('chatgpt', 'ChatGPT'), ('openai', 'ChatGPT'), ('perplexity', 'Perplexity'), ('gemini.google', 'Gemini'),
    ('copilot', 'Copilot'), ('claude.ai', 'Claude'), ('deepseek', 'DeepSeek'), ('grok', 'Grok'),
    ('google.', 'Google'), ('bing.', 'Bing'), ('duckduckgo', 'DuckDuckGo'), ('yahoo.', 'Yahoo'), ('yandex', 'Yandex'),
    ('facebook', 'Facebook'), ('messenger', 'Facebook'), ('instagram', 'Instagram'),
    ('youtube', 'YouTube'), ('youtu.be', 'YouTube'), ('linkedin', 'LinkedIn'), ('t.co', 'X (Twitter)'),
    ('x.com', 'X (Twitter)'), ('fb.me', 'Facebook'), ('tiktok', 'TikTok'),
    ('whatsapp', 'WhatsApp'), ('telegram', 'Telegram'), ('kajertool', 'কাজের টুল'), ('edumi', 'Edumi'),
)
EXACT_HOSTS = ('t.co', 'x.com', 'youtu.be', 'fb.me')   # ছোট নাম — "about.com"-এর ভেতরের "t.co" যেন না মেলে
# প্রচারের লিংকে চলতি ছোট নাম (utm_source=fb) — পুরোটা মিললে তবেই
UTM_ALIASES = {'fb': 'Facebook', 'ig': 'Instagram', 'yt': 'YouTube', 'wa': 'WhatsApp', 'tg': 'Telegram'}


def base_domain():
    return (getattr(settings, 'STORE_BASE_DOMAIN', '') or 'sellpunch.com').lower()


def parse(raw):
    """কুকির লেখা -> {'ref', 'utm', 'landing', 'first_seen'} (সব যাচাই করা, ছোট করা) বা None।"""
    if not raw:
        return None
    raw = str(raw)
    if '|' not in raw:          # কোনো ব্রাউজার পুরোটা একবারে এনকোড করে পাঠালে
        raw = unquote(raw)
    parts = [unquote(part) for part in (raw + '|||').split('|')[:4]]
    ref = parts[0].strip().lower()
    ref = ref[4:] if ref.startswith('www.') else ref
    if not _HOST_RE.match(ref or 'x'):
        ref = ''
    utm = _SAFE_RE.sub('', parts[1].strip())[:60]
    landing = parts[2].strip()
    landing = landing if landing.startswith('/') and not landing.startswith('//') else ''
    landing = _SAFE_RE.sub('', landing)[:150]
    try:
        first_seen = datetime.date.fromisoformat(parts[3].strip()[:10])
    except ValueError:
        first_seen = None
    if not (ref or utm or landing):
        return None
    return {'ref': ref, 'utm': utm, 'landing': landing, 'first_seen': first_seen}


def _host_matches(mark, host):
    if mark in EXACT_HOSTS:
        return host == mark or host.endswith('.' + mark)
    return mark in host


def label(ref, utm=''):
    """মানুষের পড়ার মতো নাম: "ChatGPT", "Google", "একটা দোকানের ওয়েবসাইট (abc.sellpunch.com)", "সরাসরি / জানা নেই"।"""
    ref, utm = (ref or '').lower(), (utm or '').lower()
    if utm in UTM_ALIASES:
        return UTM_ALIASES[utm]
    for mark, name in SOURCES:
        if mark not in EXACT_HOSTS and mark.strip('.') in utm:
            return name
    base = base_domain()
    if ref == base:
        return 'SellPunch-এর নিজের সাইট'
    if ref.endswith('.' + base):
        return f'একটা দোকানের ওয়েবসাইট ({ref})'
    for mark, name in SOURCES:
        if _host_matches(mark, ref):
            return name
    if ref:
        return ref
    return f'প্রচার: {utm}' if utm else 'সরাসরি / জানা নেই'


def landing_label(path):
    """প্রথম পাতা পড়ার মতো করে: "/" -> "হোমপেজ"।"""
    return {'/': 'হোমপেজ', '/en/': 'ইংরেজি হোমপেজ'}.get(path or '', path or '')


def shop_label(shop):
    """দোকানের প্রথম আসার উৎস; কিছুই ধরা না থাকলে '' (৩১ ডিসেম্বর ২০২৬-এর আগের দোকান)।"""
    if not (shop.signup_ref or shop.signup_utm or shop.signup_landing):
        return ''
    return label(shop.signup_ref, shop.signup_utm)


def save_from_request(shop_id, request):
    """দোকান তৈরির পরেই — কুকি থাকলে দোকানের সাথে রাখা। কিছু না থাকলে কিছুই করে না, ভুল হলেও সাইনআপ থামে না।"""
    try:
        data = parse(request.COOKIES.get(COOKIE))
        if not data:
            return None
        from .models import Shop
        Shop.objects.filter(pk=shop_id).update(signup_ref=data['ref'], signup_utm=data['utm'],
                                               signup_landing=data['landing'], signup_first_seen=data['first_seen'])
        return data
    except Exception:       # উৎস না জানা গেলেও দোকান খোলা চলবে
        logger.exception('first-touch save failed for shop %s', shop_id)
        return None
