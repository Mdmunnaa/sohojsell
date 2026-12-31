"""
SellPunch-এর সব ইমেইল এক জায়গা থেকে, এক ব্র্যান্ডে (Edumi-র core/emails.py-র মতো)।

প্রতিটা ইমেইলের দুইটা টেমপ্লেট store/templates/store/emails/-এ: <নাম>.html (base.html থেকে, Gmail/Outlook-এ ঠিক দেখাতে
table আর inline style) আর <নাম>.txt (যেসব অ্যাপ HTML দেখায় না, আর spam ফিল্টারও সাদা লেখা দেখে)।
পাঠানো যায় Amazon SES দিয়ে (store/ses_backend.py), পেছনে — পাতা আটকে থাকে না, না গেলেও কিছু ভাঙে না।
বাংলা লেখায় সংখ্যা বাংলা অঙ্কে; যা হুবহু কপি করতে হয় (নম্বর, লিংক, ইমেইল) সেগুলো যেমন আছে।
"""
import logging
import threading

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import connection
from django.template.loader import render_to_string
from django.templatetags.static import static

logger = logging.getLogger(__name__)


def main_url():
    """ইমেইলের লিংকের জন্য মূল সাইট — https://sellpunch.com (SITE_URL না থাকলে STORE_BASE_DOMAIN থেকে)।"""
    site = (getattr(settings, 'SITE_URL', '') or '').rstrip('/')
    if site:
        return site
    base = getattr(settings, 'STORE_BASE_DOMAIN', '') or 'sellpunch.com'
    return f'https://{base}'


def brand_context():
    from .company import COMPANY
    base = main_url()
    phone = settings.SUPPORT_PHONE
    return {
        'main_url': base,
        'logo_url': base + static('brand/icon-192.png'),
        'site_name': settings.SITE_NAME,
        'company': COMPANY,
        'address_bn': COMPANY['address_bn'].replace(' — ', ' '),
        'support_email': settings.SUPPORT_EMAIL,
        'support_phone': phone,
        'support_tel': ''.join(ch for ch in phone if ch.isdigit() or ch == '+'),
        'guide_url': f'{base}/guide/',
    }


def render_email(template, context):
    full = {**brand_context(), **context}
    return (render_to_string(f'store/emails/{template}.txt', full),
            render_to_string(f'store/emails/{template}.html', full))


def build_email(subject, template, context, to, reply_to=None):
    text, html = render_email(template, context)
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, list(to),
                                     reply_to=reply_to or [settings.SUPPORT_EMAIL])
    message.attach_alternative(html, 'text/html')
    return message


def send(message, on_done=None):
    """পেছনে পাঠায় (টেস্টে সরাসরি)। on_done(ok) — যেমন যাচাইয়ের সারিতে "গেছে কি না" লেখা।"""
    def run():
        ok = False
        try:
            ok = bool(message.send(fail_silently=False))
        except Exception as exc:        # ইমেইল না গেলেও সাইনআপ বা পাতা থামবে না
            logger.warning('Email "%s" to %s failed: %s', message.subject, message.to, exc)
        try:
            if on_done is not None:
                on_done(ok)
        finally:
            if threaded:
                connection.close()
    threaded = getattr(settings, 'EMAIL_BACKGROUND', True)
    if threaded:
        threading.Thread(target=run, daemon=True).start()
    else:
        run()
