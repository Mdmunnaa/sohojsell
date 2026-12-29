"""
ব্লগ (/blog/, /en/blog/) — মানুষ গুগলে যা লিখে খোঁজে (যেমন "ecommerce website price in bangladesh", "অনলাইন ব্যবসা শুরু
করার নিয়ম", "steadfast booking"), সেই কথা ধরে লম্বা লেখা। ফিচার পাতা (store/marketing.py) বলে SellPunch-এ কী আছে;
ব্লগ উত্তর দেয় মানুষের প্রশ্নের — খরচ কত, কীভাবে শুরু, কোনটা ভালো — আর সেখান থেকে ফিচার পাতা আর সাইনআপে নিয়ে যায়।

লেখা সাদা .md ফাইলে: store/blog_content/<slug>.md (বাংলা, সবসময়) আর store/blog_content/en/<slug>.md (ইংরেজি, থাকলে)।
  - শুরুতে `<!-- meta title: … description: … -->` — Google-এর <title> আর meta description।
  - প্রথম `# ` লাইন পাতার H1।
  - একা এক লাইনে `[[cta]]` — সেখানে "৩০ দিন ফ্রি শুরু করুন" বাক্স বসে; `[[cta-affiliate]]` — "অ্যাফিলিয়েট হিসেবে যোগ দিন"
    বাক্স (সংখ্যা store/affiliates.py থেকে)।
  - `> **খেয়াল রাখুন:**` / `> **টিপস:**` (ইংরেজিতে `> **Note:**` / `> **Tip:**`) — রঙিন বাক্স (গাইডের মতো)।
  - "## প্রশ্ন ও উত্তর" (ইংরেজিতে "## Frequently asked questions")-এর নিচের "### প্রশ্ন" — Google-এর FAQPage।

সতর্কতা: দাম, প্যাকেজ, ফিচার — যা লিখবেন কোডের সাথে মিলিয়ে (store/plans.py, store/payments.py)। বাইরের দাম (কুরিয়ার,
প্রিন্টার, Shopify) কোন মাসের তা লেখায় বলুন, আর বড় করে বদলালে POSTS-এ 'updated' বদলান।
"""
import html
import re
from functools import lru_cache
from pathlib import Path

import markdown
from markdown.extensions.toc import slugify_unicode

CONTENT_DIR = Path(__file__).resolve().parent / 'blog_content'
FAQ_HEADING = {'bn': 'প্রশ্ন ও উত্তর', 'en': 'Frequently asked questions'}

# ক্রমটাই ব্লগের তালিকার ক্রম। features = যে ফিচার, ব্যবসার ধরন বা খোঁজার পাতায় (slug, store/marketing.py) এই লেখার লিংক দেখাবে।
POSTS = [
    # অনলাইনে আয় আর অ্যাফিলিয়েট — ফিচার পাতায় দেখায় না (features খালি), লিংক অ্যাফিলিয়েট পাতা আর একে অপর থেকে
    {'slug': 'online-income-korar-upay', 'icon': 'bi-cash-coin', 'date': '2026-12-29', 'updated': '2026-12-29',
     'features': []},
    {'slug': 'affiliate-marketing-bangladesh', 'icon': 'bi-person-heart', 'date': '2026-12-29', 'updated': '2026-12-29',
     'features': []},
    {'slug': 'bkash-merchant-account', 'icon': 'bi-wallet2', 'date': '2026-12-28', 'updated': '2026-12-28',
     'features': ['payment-gateway-without-trade-license', 'online-shop', 'facebook-page-website', 'new-business',
                  'home-business']},
    {'slug': 'facebook-ad-landing-page', 'icon': 'bi-layout-text-window', 'date': '2026-12-28', 'updated': '2026-12-28',
     'features': ['landing-page', 'facebook-page-website', 'clothing', 'cosmetics', 'gadgets']},
    {'slug': 'dokaner-hisab-rakhar-niyom', 'icon': 'bi-journal-text', 'date': '2026-12-28', 'updated': '2026-12-28',
     'features': ['accounting', 'due-book', 'pos-software', 'inventory', 'grocery', 'gadgets', 'books']},
    {'slug': 'online-business-idea', 'icon': 'bi-stars', 'date': '2026-12-28', 'updated': '2026-12-28',
     'features': ['new-business', 'home-business', 'online-shop', 'clothing', 'cosmetics', 'books']},
    {'slug': 'facebook-live-sell', 'icon': 'bi-broadcast-pin', 'date': '2026-12-24', 'updated': '2026-12-24',
     'features': ['live-selling', 'clothing', 'cosmetics', 'facebook-page-website', 'home-business']},
    {'slug': 'ecommerce-website-price-bangladesh', 'icon': 'bi-cash-stack', 'date': '2026-12-02', 'updated': '2026-12-15',
     'features': ['online-shop', 'facebook-page-website', 'new-business', 'website-500-taka',
                  'payment-gateway-without-trade-license']},
    {'slug': 'free-ecommerce-website', 'icon': 'bi-gift', 'date': '2026-12-02', 'updated': '2026-12-15',
     'features': ['online-shop', 'facebook-page-website', 'new-business', 'home-business', 'clothing', 'cosmetics',
                  'website-500-taka', 'readymade-ecommerce-website']},
    {'slug': 'online-business-shuru', 'icon': 'bi-rocket-takeoff', 'date': '2026-12-02', 'updated': '2026-12-28',
     'features': ['new-business', 'home-business', 'online-shop', 'facebook-page-website', 'courier-integration',
                  'payment-gateway-without-trade-license']},
    {'slug': 'pos-software-price-bangladesh', 'icon': 'bi-upc-scan', 'date': '2026-12-02', 'updated': '2026-12-15',
     'features': ['pos-software', 'inventory', 'due-book', 'grocery', 'gadgets', 'books']},
    {'slug': 'courier-booking-steadfast-pathao-redx', 'icon': 'bi-truck', 'date': '2026-12-02', 'updated': '2026-12-15',
     'features': ['courier-integration', 'online-shop', 'clothing', 'gadgets']},
    {'slug': 'fake-order-komanor-upay', 'icon': 'bi-shield-check', 'date': '2026-12-02', 'updated': '2026-12-02',
     'features': ['courier-integration', 'facebook-page-website', 'landing-page', 'clothing', 'cosmetics',
                  'payment-gateway-without-trade-license']},
    {'slug': 'shopify-alternative-bangladesh', 'icon': 'bi-arrow-left-right', 'date': '2026-12-02', 'updated': '2026-12-15',
     'features': ['online-shop', 'move-to-sellpunch', 'readymade-ecommerce-website']},
]

_META_RE = re.compile(r'\A\s*<!--\s*meta\s*(.*?)-->\s*', re.S)
_NOTE_RE = re.compile(r'<blockquote>\s*<p><strong>([^<]{2,30}):</strong>')
_TIP_WORDS = ('টিপস', 'Tip')
_CTA_RE = re.compile(r'^\[\[cta\]\]\s*$', re.M)
_CTA_AFF_RE = re.compile(r'^\[\[cta-affiliate\]\]\s*$', re.M)
_TITLE_SUFFIX_RE = re.compile(r'\s*\|\s*SellPunch\s*$')

CTA = {
    'bn': {'title': 'আজই নিজের অনলাইন দোকান খুলুন',
           'text': '১ মিনিটে ওয়েবসাইট চালু — ক্যাশ অন ডেলিভারি, কুরিয়ার বুকিং, POS আর হিসাব সহ। ৩০ দিন Premium-এর সব সুবিধা '
                   'ফ্রি, তারপর মাসে ৪৯৯ টাকা থেকে। কার্ড লাগে না।',
           'button': '৩০ দিন ফ্রি শুরু করুন', 'demo': 'আগে ডেমো দেখি'},
    'en': {'title': 'Open your online shop today',
           'text': 'Your website is live in 1 minute — with cash on delivery, courier booking, POS and accounts. Every Premium '
                   'feature free for 30 days, then from BDT 499 a month. No card needed.',
           'button': 'Try it free for 30 days', 'demo': 'See the demo first'},
}


def _path(slug, lang):
    return CONTENT_DIR / (f'en/{slug}.md' if lang == 'en' else f'{slug}.md')


def has_lang(slug, lang):
    return _path(slug, lang).exists()


def _split_meta(text):
    meta = {}
    match = _META_RE.match(text)
    if match:
        for line in match.group(1).splitlines():
            key, sep, value = line.partition(':')
            if sep and key.strip():
                meta[key.strip().lower()] = value.strip()
        text = text[match.end():]
    return meta, text


@lru_cache(maxsize=None)
def _entry(slug, lang):
    base = next((p for p in POSTS if p['slug'] == slug), None)
    if base is None or not has_lang(slug, lang):
        return None
    meta, text = _split_meta(_path(slug, lang).read_text(encoding='utf-8'))
    h1 = re.search(r'^# (.+)$', text, re.M).group(1).strip()
    seo = _TITLE_SUFFIX_RE.sub('', meta.get('title') or h1)
    words = len(text.split())
    entry = dict(base)
    entry.update({
        'lang': lang, 'h1': h1, 'title': h1, 'seo_title': seo, 'summary': meta.get('description', ''),
        'minutes': max(3, round(words / (200 if lang == 'en' else 170))),
        'has_en': has_lang(slug, 'en'),
    })
    return entry


def get(slug, lang='bn'):
    """slug আর ভাষা দিয়ে লেখা (meta-সহ), না থাকলে None (view-তে 404)।"""
    return _entry(slug, lang)


def all_posts(lang='bn'):
    return [e for e in (_entry(p['slug'], lang) for p in POSTS) if e is not None]


def for_feature(slug, lang='bn'):
    """এই ফিচার পাতায় যেসব লেখার লিংক দেখাবে — যে লেখার features-এ পাতাটা যত আগে, সেটা তত আগে (সমান হলে POSTS-এর ক্রম)।
    পাতায় প্রথম ৩টা দেখায়, তাই নতুন লেখা যোগ করলে মূল লেখা যেন সরে না যায়।"""
    posts = [p for p in all_posts(lang) if slug in p.get('features', [])]
    return sorted(posts, key=lambda p: p['features'].index(slug))


def _body_markdown(slug, lang):
    _, text = _split_meta(_path(slug, lang).read_text(encoding='utf-8'))
    return re.sub(r'\A\s*# [^\n]*\n', '', text, count=1)


def _cta_html(lang):
    from django.urls import reverse
    c = CTA[lang]
    return (f'\n<div class="b-cta"><div><b>{html.escape(c["title"])}</b><p>{html.escape(c["text"])}</p></div>'
            f'<div class="b-cta-btns"><a class="btn btn-brand" href="{reverse("signup")}"><i class="bi bi-rocket-takeoff-fill"></i> '
            f'{html.escape(c["button"])}</a><a class="btn btn-out" rel="nofollow" href="{reverse("demo_start")}">'
            f'{html.escape(c["demo"])}</a></div></div>\n')


def _cta_affiliate_html(lang):
    from django.urls import reverse
    from . import affiliates
    rate, months, least = int(affiliates.RATE), affiliates.COMMISSION_MONTHS, int(affiliates.MIN_PAYOUT)
    if lang == 'en':
        title, text = ('Join the SellPunch affiliate program — free',
                       f'Share your link. When someone opens a store through it and buys a plan, you get {rate}% of every '
                       f'payment for {months} months. Withdraw to bKash, Nagad or Rocket from BDT {least}. No fee, no shop needed.')
        join, more, more_url = 'Join as an affiliate', 'How it works', reverse('affiliate_program_en')
    else:
        digits = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')
        title, text = ('SellPunch অ্যাফিলিয়েট — যোগ দেওয়া ফ্রি',
                       f'আপনার লিংকে এসে কেউ দোকান খুলে প্যাকেজ কিনলে {months} মাস তার প্রতিটা পেমেন্টের {rate}% আপনার। '
                       f'৳{least} জমা হলেই bKash, Nagad বা Rocket-এ তুলুন। কোনো ফি নেই, নিজের দোকান লাগে না।'.translate(digits))
        join, more, more_url = 'অ্যাফিলিয়েট হিসেবে যোগ দিন', 'কীভাবে কাজ করে', reverse('affiliate_program')
    return (f'\n<div class="b-cta"><div><b>{html.escape(title)}</b><p>{html.escape(text)}</p></div>'
            f'<div class="b-cta-btns"><a class="btn btn-brand" href="{reverse("affiliate_join")}"><i class="bi bi-person-heart"></i> '
            f'{html.escape(join)}</a><a class="btn btn-out" href="{more_url}">{html.escape(more)}</a></div></div>\n')


@lru_cache(maxsize=None)
def _rendered(slug, lang):
    text = _CTA_RE.sub(lambda m: _cta_html(lang), _body_markdown(slug, lang))
    text = _CTA_AFF_RE.sub(lambda m: _cta_affiliate_html(lang), text)
    md = markdown.Markdown(extensions=['tables', 'sane_lists', 'toc', 'md_in_html'],
                           extension_configs={'toc': {'slugify': slugify_unicode, 'toc_depth': '2'}})
    body = md.convert(text)
    body = _NOTE_RE.sub(
        lambda m: f'<blockquote class="g-note{" tip" if m.group(1) in _TIP_WORDS else ""}"><p><strong>{m.group(1)}:</strong>',
        body)
    toc = [{'id': t['id'], 'name': t['name']} for t in md.toc_tokens if t['name'] != FAQ_HEADING[lang]]
    return body, toc


def render_html(post):
    """লেখার .md থেকে HTML। সোর্স রিপোর টেক্সট ফাইল (ইউজার-ইনপুট না), তাই টেমপ্লেটে |safe নিরাপদ।"""
    return _rendered(post['slug'], post['lang'])[0]


def toc(post):
    return _rendered(post['slug'], post['lang'])[1]


def faq(post):
    """[(প্রশ্ন, উত্তর)] — FAQPage structured data-র জন্য।"""
    body = _body_markdown(post['slug'], post['lang'])
    heading = re.escape(FAQ_HEADING[post['lang']])
    match = re.search(rf'^## {heading}\s*$(.*?)(?=^## |\Z)', body, re.S | re.M)
    if not match:
        return []
    items = []
    for block in re.split(r'^### ', match.group(1), flags=re.M)[1:]:
        question, _, answer = block.partition('\n')
        answer = _CTA_RE.sub('', answer)
        answer = re.sub(r'\*\*|`|\[([^\]]*)\]\([^)]*\)', lambda m: m.group(1) or '', answer).strip()
        if question.strip() and answer:
            items.append((question.strip(), ' '.join(answer.split())))
    return items


def plain_markdown(post, base_url=''):
    """AI টুলের জন্য (/llms-full.txt): meta আর CTA ছাড়া, সাইটের লিংক পূর্ণ ঠিকানায়।"""
    _, text = _split_meta(_path(post['slug'], post['lang']).read_text(encoding='utf-8'))
    text = _CTA_RE.sub('', text)
    text = re.sub(r'\]\(/(?!/)', f']({base_url}/', text)
    return text.strip()
