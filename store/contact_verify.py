"""
সাইনআপের পর মোবাইল (বাধ্যতামূলক) আর ইমেইল (ঐচ্ছিক) যাচাই — /verify/। Edumi-র core/contact_verify.py-র মতো।
মুন্না (৩১ ডিসেম্বর ২০২৬): "SMS-এ নম্বর যাচাই করে দাও, সাইনআপে ইমেইল দাও, Edumi-র মতো দেখো।"

  * মোবাইল — বাধ্যতামূলক। SMS-এ ৬ অঙ্কের কোড (non-masking, প্ল্যাটফর্মের খরচে — কোনো দোকানের ব্যালেন্স কাটে না)।
    লগইন আর পাসওয়ার্ড রিসেট এই নম্বরেই, তাই একই কোড ইমেইলে যায় না (তাহলে ভুয়া নম্বর আর আসল ইমেইলেই পার হওয়া যেত)।
    কোড ১০ মিনিট, একবারই, ৫ বার ভুলে বাতিল; একই নম্বরে ১ মিনিট পর আবার; ঘণ্টায় ৩টা, দিনে ৬টা (প্রতি IP-তেও সীমা)।
  * ইমেইল — সাইনআপে বাধ্যতামূলক ঘর, নিশ্চিত করা ঐচ্ছিক: স্বাগত ইমেইলে এক চাপের "ইমেইল নিশ্চিত করুন" বোতাম
    (সই করা লিংক, ৭ দিন, একবারই, লগইন লাগে না)।
  * নম্বর বা ইমেইল ভুল হলে ওই পাতাতেই বদলানো। নতুন নম্বর লগইনে বসে কোড মিললে তবেই (ভুল টাইপে অ্যাকাউন্ট আটকায় না);
    ইমেইল সাথে সাথে বদলায়, নতুন ঠিকানায় নতুন লিংক।
  * যাচাই না হওয়া পর্যন্ত ড্যাশবোর্ডের পাতা খোলে না (ContactVerifyMiddleware) — এড়ানোর পথ নেই, থাকলে ভুয়া নম্বরওয়ালারা
    সেই পথেই যেত। হোমপেজ, গাইড, ডেমো খোলা। SMS কোনোভাবে না এলে Master HQ থেকে "নম্বর যাচাই হয়েছে ধরুন" (ফোনে কথা বলে)।
  * শুধু নতুন নিজে-সাইনআপে (Shop.contact_verify_required)। আগের দোকান, ডেমো, স্টাফ, Master HQ আর HQ-র
    "এই অ্যাকাউন্টে ঢুকুন" — কোনোটা আটকায় না। Facebook দিয়ে আসা সেলারের নম্বর থাকে না — এই পাতাতেই নম্বর দেন।
  * সাইনআপের সাথে সাথে: মোবাইলে কোড, মালিকের ইমেইলে স্বাগত ইমেইল (নিশ্চিত করার বোতামসহ), আর মুন্নার কাছে খবরের ইমেইল
    (settings.ADMIN_ALERT_EMAIL — দোকান, নম্বর, ইমেইল, কোথা থেকে এসেছে)। ইমেইল Amazon SES দিয়ে (store/ses_backend.py)।
"""
import datetime
import hashlib
import hmac
import logging
import secrets
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from . import ratelimit
from .hq import superuser_required

logger = logging.getLogger(__name__)

CODE_TTL = datetime.timedelta(minutes=10)
EMAIL_TTL_SECONDS = 7 * 24 * 3600
RESEND_AFTER = 60            # সেকেন্ড, একই নম্বরে
MAX_ATTEMPTS = 5
PER_HOUR = 3
PER_DAY = 6
SALT = 'contact-verify-email'
TAKEN = 'এই নম্বরে আগে থেকেই একটা SellPunch অ্যাকাউন্ট আছে। অন্য নম্বর দিন, অথবা সেই নম্বর দিয়ে লগইন করুন।'
BAD_NUMBER = 'সঠিক মোবাইল নম্বর দিন (যেমন 01712345678)।'
TOO_MANY = 'অনেকবার চেষ্টা হয়েছে। এক ঘণ্টা পর আবার চেষ্টা করুন, অথবা সাপোর্টে ফোন করুন।'
_BN = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')
_EN = str.maketrans('০১২৩৪৫৬৭৮৯', '0123456789')


def bn(value):
    return str(value).translate(_BN)


def normalize(phone):
    from accounts.forms import normalize_bd_mobile
    return normalize_bd_mobile(phone or '')


def pretty_phone(phone):
    """01719-760606 — পড়তে সহজ (নম্বর ইংরেজি অঙ্কে, যেমন টাইপ করতে হয়)।"""
    phone = phone or ''
    return f'{phone[:5]}-{phone[5:]}' if len(phone) == 11 else phone


def has_real_phone(user):
    return bool(normalize(user.phone_number))


def _hash(user_id, phone, code):
    return hmac.new(settings.SECRET_KEY.encode(), f'contact:{user_id}:{phone}:{code}'.encode(), hashlib.sha256).hexdigest()


def phone_verified(shop, phone):
    return bool(shop.verified_phone) and shop.verified_phone == normalize(phone)


def email_verified(shop):
    return bool(shop.verified_email) and shop.verified_email.lower() == (shop.owner_email or '').strip().lower()


def needs_verify(user):
    """ড্যাশবোর্ড আটকাবে কি না: নিজে-সাইনআপের মালিক, নম্বর এখনো যাচাই হয়নি।"""
    shop = getattr(user, 'shop', None) if hasattr(user, 'shop') else None
    return shop is not None and shop.contact_verify_required and not shop.is_demo


def _codes(user, channel):
    return user.contact_verify_codes.filter(channel=channel)


def _limit_problem(user, channel, now, target=None):
    """পাঠানোর সীমা — (সমস্যার লেখা বা None)। ১ মিনিটের অপেক্ষা শুধু একই ঠিকানায় আবার পাঠাতে: ভুল নম্বর দেখে সাথে সাথে
    বদলালে অপেক্ষা লাগে না (ঘণ্টা/দিনের সীমা তবুও থাকে)।"""
    rows = _codes(user, channel)
    last = rows.first()
    if last and (target is None or last.target == target) and (now - last.created_at).total_seconds() < RESEND_AFTER:
        wait = RESEND_AFTER - int((now - last.created_at).total_seconds())
        return f'একটু আগেই পাঠানো হয়েছে — {bn(wait)} সেকেন্ড পর আবার চাইতে পারবেন।'
    if rows.filter(created_at__gte=now - datetime.timedelta(hours=1)).count() >= PER_HOUR:
        return 'গত এক ঘণ্টায় ৩ বার পাঠানো হয়ে গেছে। কিছুক্ষণ পর আবার চেষ্টা করুন, অথবা সাপোর্টে ফোন করুন।'
    if rows.filter(created_at__gte=now - datetime.timedelta(days=1)).count() >= PER_DAY:
        return f'আজ অনেকবার পাঠানো হয়ে গেছে। কাল আবার চেষ্টা করুন, অথবা সাপোর্টে ফোন করুন: {settings.SUPPORT_PHONE}।'
    return None


def resend_wait(user, channel):
    last = _codes(user, channel).first()
    if not last:
        return 0
    return max(0, RESEND_AFTER - int((timezone.now() - last.created_at).total_seconds()))


def pending_phone_code(user):
    return _codes(user, 'phone').filter(used_at__isnull=True, expires_at__gt=timezone.now()).first()


def code_sms(code):
    return f'{settings.SITE_NAME}: আপনার যাচাই কোড {code}। ১০ মিনিট চলবে। কাউকে বলবেন না।'


def send_phone_code(user, phone, ip=None):
    """নতুন কোড পাঠায় (আগেরটা বাতিল)। ফেরত: সমস্যার লেখা বা None।"""
    now = timezone.now()
    problem = _limit_problem(user, 'phone', now, target=phone)
    if problem:
        return problem
    code = f'{secrets.randbelow(10 ** 6):06d}'
    from .models import ContactVerifyCode
    with transaction.atomic():
        _codes(user, 'phone').filter(used_at__isnull=True, expires_at__gt=now).update(expires_at=now)
        record = ContactVerifyCode.objects.create(user=user, channel='phone', target=phone, request_ip=ip,
                                                  code_hash=_hash(user.pk, phone, code), expires_at=now + CODE_TTL)
    message, record_id = code_sms(code), record.pk

    def run():
        from . import sms
        try:
            ok, _ = sms.gateway_send([phone], message)
        except Exception:
            logger.exception('Verify SMS failed')
            ok = False
        ContactVerifyCode.objects.filter(pk=record_id).update(sent=ok)
    _background(run)
    return None


def _background(job):
    import threading
    from django.db import connection
    if not getattr(settings, 'SMS_BACKGROUND', True):
        job()
        return

    def wrapped():
        try:
            job()
        finally:
            connection.close()
    threading.Thread(target=wrapped, daemon=True).start()


def email_link(user, shop, ip=None):
    """নতুন "ইমেইল নিশ্চিত করুন" লিংক (সারি তৈরি করে)। পাঠায় না।"""
    from .emails import main_url
    from .models import ContactVerifyCode
    email = (shop.owner_email or '').strip().lower()
    record = ContactVerifyCode.objects.create(user=user, channel='email', target=email, request_ip=ip,
                                              expires_at=timezone.now() + datetime.timedelta(seconds=EMAIL_TTL_SECONDS))
    token = signing.dumps({'r': record.pk, 'e': email}, salt=SALT, compress=True)
    return record, f'{main_url()}/verify/email/{token}/'


def _mark_sent(record_id):
    from .models import ContactVerifyCode

    def done(ok):
        ContactVerifyCode.objects.filter(pk=record_id).update(sent=ok)
    return done


def send_email_link(user, shop, ip=None):
    """ফেরত: সমস্যার লেখা বা None।"""
    problem = _limit_problem(user, 'email', timezone.now(), target=(shop.owner_email or '').strip().lower())
    if problem:
        return problem
    from . import emails
    record, url = email_link(user, shop, ip)
    message = emails.build_email(f'ইমেইল নিশ্চিত করুন — {shop.name}', 'email_verify',
                                 {'shop': shop, 'verify_url': url, 'email': record.target}, [record.target])
    emails.send(message, on_done=_mark_sent(record.pk))
    return None


def _site(shop):
    from .links import storefront_link
    url = storefront_link(shop)
    return url, url.split('://', 1)[-1].rstrip('/')


def send_welcome_email(user, shop, ip=None):
    """স্বাগত ইমেইল — নিশ্চিত করার বোতামসহ।"""
    email = (shop.owner_email or '').strip()
    if not email:
        return
    from . import emails
    from .plans import subscription_end
    record, url = email_link(user, shop, ip)
    site_url, site_host = _site(shop)
    end = subscription_end(shop)
    days = max(0, (end - timezone.localdate()).days) if end else 30
    message = emails.build_email(f'{shop.name} — SellPunch-এ স্বাগতম', 'shop_welcome', {
        'shop': shop, 'verify_url': url, 'site_url': site_url, 'site_host': site_host, 'trial_days_bn': bn(days),
        'dashboard_url': emails.main_url() + reverse('dashboard'),
    }, [email])
    emails.send(message, on_done=_mark_sent(record.pk))


def send_founder_notice(shop, by_code=False):
    """মুন্নার কাছে খবর: নতুন দোকান খুলেছে (শুধু ইমেইল — তার পছন্দ, ৩১ ডিসেম্বর ২০২৬)।"""
    to = (getattr(settings, 'ADMIN_ALERT_EMAIL', '') or '').strip()
    if not to:
        return
    from . import emails, first_touch
    from .hq_onboarding import follow_up_message, whatsapp_url
    from .plans import subscription_end
    site_url, site_host = _site(shop)
    end = subscription_end(shop)
    phone = shop.user.phone_number if has_real_phone(shop.user) else (shop.phone or '')
    message = emails.build_email(f'নতুন দোকান: {shop.name}', 'founder_signup', {
        'shop': shop, 'phone': phone, 'email': shop.owner_email, 'site_url': site_url, 'site_host': site_host,
        'source': first_touch.shop_label(shop) or first_touch.UNKNOWN,
        'landing': first_touch.landing_label(shop.signup_landing),
        'affiliate': shop.affiliate, 'by_code': by_code,
        'trial_days_bn': bn(max(0, (end - timezone.localdate()).days) if end else 30),
        'whatsapp_url': whatsapp_url(phone, follow_up_message(shop, 'product')),
        'hq_url': emails.main_url() + reverse('hq_shop', args=[shop.pk]),
    }, [to], reply_to=[settings.SUPPORT_EMAIL])
    emails.send(message)


def start_after_signup(request, user, shop, by_code=False):
    """সাইনআপের সাথে সাথে: যাচাই চালু, মোবাইলে কোড, স্বাগত ইমেইল, মুন্নাকে খবর। কোনোটা ব্যর্থ হলেও সাইনআপ থামে না।"""
    from .models import Shop
    Shop.objects.filter(pk=shop.pk).update(contact_verify_required=True)
    shop.contact_verify_required = True
    ip = ratelimit.client_ip(request)
    for job in (lambda: send_phone_code(user, user.phone_number, ip) if has_real_phone(user) else None,
                lambda: send_welcome_email(user, shop, ip),
                lambda: send_founder_notice(shop, by_code=by_code)):
        try:
            job()
        except Exception:
            logger.exception('After-signup step failed for shop %s', shop.pk)


# ---------------------------------------------------------------------------------------------
# নম্বর বদলানো
# ---------------------------------------------------------------------------------------------
def number_problem(user, raw):
    """(নম্বর, সমস্যা) — নম্বর ঠিক থাকলে সমস্যা None। নম্বরটা অন্য কারো অ্যাকাউন্টে থাকলে নেওয়া যায় না।"""
    from django.contrib.auth import get_user_model
    phone = normalize(str(raw or '').translate(_EN))
    if not phone:
        return '', BAD_NUMBER
    if get_user_model().objects.filter(phone_number=phone).exclude(pk=user.pk).exists():
        return phone, TAKEN
    return phone, None


def _apply_number(user, shop, phone):
    """লগইনের নম্বর বদলানো, আর দোকানের যোগাযোগের নম্বর আগেরটা (বা খালি) হলে সেটাও।"""
    from django.contrib.auth import get_user_model
    old = user.phone_number
    get_user_model().objects.filter(pk=user.pk).update(phone_number=phone)
    user.phone_number = phone
    if not shop.phone or normalize(shop.phone) == normalize(old) or not normalize(shop.phone):
        type(shop).objects.filter(pk=shop.pk).update(phone=phone)
        shop.phone = phone
    return old


def _verify_code(request, user, shop):
    if ratelimit.too_many('contact-verify-code', ratelimit.client_ip(request), 30, 3600):
        messages.error(request, TOO_MANY)
        return False
    record = pending_phone_code(user)
    code = ''.join(ch for ch in (request.POST.get('code') or '').translate(_EN) if ch.isdigit())
    if record is None:
        messages.error(request, 'কোডের মেয়াদ শেষ। "আবার পাঠান" চেপে নতুন কোড নিন।')
        return False
    if record.attempts >= MAX_ATTEMPTS or len(code) != 6 \
            or not hmac.compare_digest(record.code_hash, _hash(user.pk, record.target, code)):
        type(record).objects.filter(pk=record.pk).update(attempts=F('attempts') + 1)
        if record.attempts + 1 >= MAX_ATTEMPTS:
            type(record).objects.filter(pk=record.pk).update(expires_at=timezone.now())
            messages.error(request, 'অনেকবার ভুল কোড দেওয়া হয়েছে, কোডটা বাতিল। "আবার পাঠান" চেপে নতুন কোড নিন।')
        else:
            messages.error(request, 'কোডটা মেলেনি। SMS-এ আসা ৬ অঙ্কের কোডটা আবার দেখে লিখুন।')
        return False
    phone = record.target
    changed = normalize(user.phone_number) != phone
    if changed:
        phone, problem = number_problem(user, phone)        # কোড আসার ফাঁকে নম্বরটা অন্য কেউ নিয়ে ফেললে
        if problem:
            type(record).objects.filter(pk=record.pk).update(expires_at=timezone.now())
            messages.error(request, problem)
            return False
    now = timezone.now()
    try:
        with transaction.atomic():
            type(record).objects.filter(pk=record.pk).update(used_at=now)
            old = _apply_number(user, shop, phone) if changed else user.phone_number
            type(shop).objects.filter(pk=shop.pk).update(contact_verify_required=False, verified_phone=phone,
                                                         phone_verified_at=now)
    except IntegrityError:
        messages.error(request, TAKEN)
        return False
    shop.contact_verify_required, shop.verified_phone, shop.phone_verified_at = False, phone, now
    if changed:
        from .hq import log_action
        log_action(request, 'contact_verify', shop, f'সাইনআপের যাচাইয়ে নম্বর ঠিক করা: {old} -> {phone}')
    return True


def _change_phone(request, user):
    if ratelimit.too_many('contact-verify-send', ratelimit.client_ip(request), 15, 3600):
        messages.error(request, TOO_MANY)
        return
    phone, problem = number_problem(user, request.POST.get('phone', ''))
    if problem:
        messages.error(request, problem)
        request.session['cv_open'] = 'phone'
        return
    problem = send_phone_code(user, phone, ratelimit.client_ip(request))
    if problem:
        messages.error(request, problem)
        request.session['cv_open'] = 'phone'
    else:
        messages.success(request, f'{pretty_phone(phone)} নম্বরে কোড পাঠানো হয়েছে। কোড মিললে এটাই আপনার লগইনের নম্বর হবে।')


def _resend_phone(request, user):
    if ratelimit.too_many('contact-verify-send', ratelimit.client_ip(request), 15, 3600):
        messages.error(request, TOO_MANY)
        return
    record = _codes(user, 'phone').first()
    phone = record.target if record and not record.used_at else normalize(user.phone_number)
    if not phone:
        messages.error(request, BAD_NUMBER)
        return
    problem = send_phone_code(user, phone, ratelimit.client_ip(request))
    if problem:
        messages.error(request, problem)
    else:
        messages.success(request, f'{pretty_phone(phone)} নম্বরে নতুন কোড পাঠানো হয়েছে, সাধারণত এক মিনিটের মধ্যে আসে।')


def _change_email(request, user, shop):
    if ratelimit.too_many('contact-verify-send', ratelimit.client_ip(request), 15, 3600):
        messages.error(request, TOO_MANY)
        return
    email = (request.POST.get('email') or '').strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        messages.error(request, 'সঠিক ইমেইল ঠিকানা দিন (যেমন yourname@gmail.com)।')
        request.session['cv_open'] = 'email'
        return
    if email == (shop.owner_email or '').strip().lower():
        _resend_email(request, user, shop)
        return
    problem = _limit_problem(user, 'email', timezone.now(), target=email)
    if problem:
        messages.error(request, problem)
        request.session['cv_open'] = 'email'
        return
    old = shop.owner_email
    type(shop).objects.filter(pk=shop.pk).update(owner_email=email)
    shop.owner_email = email
    from .hq import log_action
    log_action(request, 'contact_verify', shop, f'সাইনআপের যাচাইয়ে ইমেইল: {old or "-"} -> {email}')
    send_email_link(user, shop, ratelimit.client_ip(request))
    messages.success(request, f'ইমেইল রাখা হয়েছে। {email}-এ "ইমেইল নিশ্চিত করুন" বোতাম পাঠানো হয়েছে।')


def _resend_email(request, user, shop):
    if ratelimit.too_many('contact-verify-send', ratelimit.client_ip(request), 15, 3600):
        messages.error(request, TOO_MANY)
        return
    if not shop.owner_email:
        request.session['cv_open'] = 'email'
        return
    problem = send_email_link(user, shop, ratelimit.client_ip(request))
    if problem:
        messages.error(request, problem)
    else:
        messages.success(request, f'{shop.owner_email}-এ আবার পাঠানো হয়েছে। ইনবক্সে না পেলে স্প্যাম ফোল্ডারে দেখুন।')


@login_required
@require_http_methods(['GET', 'POST'])
def verify_page(request):
    user = request.user
    shop = getattr(user, 'shop', None) if hasattr(user, 'shop') else None
    if user.is_superuser or shop is None:
        return redirect('dashboard')
    phone_ok = not shop.contact_verify_required or (has_real_phone(user) and phone_verified(shop, user.phone_number))
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'code' and not phone_ok:
            if _verify_code(request, user, shop):
                messages.success(request, 'মোবাইল নম্বর যাচাই হয়েছে। এবার দোকান সাজানো শুরু করা যাক!')
                return redirect('dashboard')
        elif action == 'resend_phone' and not phone_ok:
            _resend_phone(request, user)
        elif action == 'change_phone' and not phone_ok:
            _change_phone(request, user)
        elif action == 'resend_email' and not email_verified(shop):
            _resend_email(request, user, shop)
        elif action == 'change_email' and not email_verified(shop):
            _change_email(request, user, shop)
        return redirect('contact_verify')
    if phone_ok and email_verified(shop):
        return redirect('dashboard')
    record = pending_phone_code(user)
    last = _codes(user, 'phone').first()
    code_phone = (record.target if record else (last.target if last and not last.used_at else normalize(user.phone_number)))
    return render(request, 'store/contact_verify.html', {
        'shop': shop,
        'phone_ok': phone_ok,
        'phone': pretty_phone(code_phone),
        'phone_raw': code_phone,
        'needs_phone': not code_phone,                 # Facebook দিয়ে আসা — এখনো কোনো নম্বর নেই
        'code_sent': record is not None,
        'phone_wait': resend_wait(user, 'phone'),
        'email': shop.owner_email or '',
        'email_ok': email_verified(shop),
        'email_sent': _codes(user, 'email').exists(),
        'email_wait': resend_wait(user, 'email'),
        'open': request.session.pop('cv_open', ''),
        'support_phone': settings.SUPPORT_PHONE,
        'support_tel': ''.join(ch for ch in settings.SUPPORT_PHONE if ch.isdigit() or ch == '+'),
        'support_whatsapp': settings.SUPPORT_WHATSAPP,
        'wa_help': quote(f'হ্যালো, আমি {shop.name} ({shop.slug}) দোকান খুলেছি। মোবাইল নম্বর যাচাইয়ের কোড আসছে না।'),
    })


@require_http_methods(['GET'])
def email_confirm(request, token):
    """ইমেইলের "ইমেইল নিশ্চিত করুন" বোতাম — লগইন লাগে না (অন্য ফোনে ইমেইল খুললেও চলে)।"""
    from .models import ContactVerifyCode, Shop
    ok, shop, data = False, None, {}
    try:
        data = signing.loads(token, salt=SALT, max_age=EMAIL_TTL_SECONDS)
        record = ContactVerifyCode.objects.select_related('user').get(pk=data['r'], channel='email')
    except (signing.BadSignature, KeyError, TypeError, ContactVerifyCode.DoesNotExist):
        record = None
    if record is not None:
        shop = Shop.objects.filter(user=record.user).first()
        current = (shop.owner_email or '').strip().lower() if shop else ''
        if shop is not None and current == data.get('e') == record.target:
            if record.used_at is None:
                now = timezone.now()
                ContactVerifyCode.objects.filter(pk=record.pk).update(used_at=now)
                Shop.objects.filter(pk=shop.pk).update(verified_email=current, email_verified_at=now)
            ok = True
        elif shop is not None and email_verified(shop):
            ok = True
    return render(request, 'store/contact_verify_email_done.html',
                  {'ok': ok, 'shop': shop, 'logged_in': request.user.is_authenticated}, status=200 if ok else 400)


# ---------------------------------------------------------------------------------------------
# Master HQ: SMS কোনোভাবে না এলে — মালিকের সাথে ফোনে কথা বলে নম্বর ঠিক জেনে হাতে যাচাই
# ---------------------------------------------------------------------------------------------
@superuser_required
@require_POST
def hq_mark_verified(request, shop_id):
    from .hq import log_action
    from .models import Shop
    shop = get_object_or_404(Shop.objects.select_related('user'), pk=shop_id)
    phone = normalize(shop.user.phone_number)
    if not phone:
        messages.error(request, 'এই অ্যাকাউন্টে কোনো মোবাইল নম্বর নেই (Facebook দিয়ে খোলা) — সেলারকে যাচাইয়ের পাতায় নম্বর দিতে বলুন।')
    else:
        Shop.objects.filter(pk=shop.pk).update(contact_verify_required=False, verified_phone=phone,
                                               phone_verified_at=timezone.now())
        log_action(request, 'contact_verify', shop, f'নম্বর হাতে যাচাই করা হলো: {phone}')
        messages.success(request, f'{phone} — যাচাই হয়েছে ধরা হলো, এখন ড্যাশবোর্ড খুলবে।')
    return redirect('hq_shop', shop_id=shop.pk)


class ContactVerifyMiddleware:
    """
    নিজে সাইনআপ করা মালিক নম্বর যাচাই না করা পর্যন্ত ড্যাশবোর্ডের পাতা খুললে /verify/-এ যান। হোমপেজ, গাইড, ডেমো,
    দোকানের ওয়েবসাইট, স্টাফ, সুপারইউজার আর HQ-র "এই অ্যাকাউন্টে ঢুকুন" এতে পড়ে না।
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (user is not None and user.is_authenticated and not user.is_superuser
                and not getattr(request, 'storefront_shop_id', None)):
            from .subscription_middleware import LOCKED_PREFIXES
            if request.path.startswith(LOCKED_PREFIXES) and needs_verify(user):
                from .hq import impersonation
                if impersonation(request) is None:
                    if request.headers.get('x-requested-with') == 'XMLHttpRequest' \
                            or 'application/json' in request.headers.get('accept', ''):
                        return JsonResponse({'ok': False, 'message': 'আগে মোবাইল নম্বর যাচাই করুন।',
                                             'redirect': reverse('contact_verify')}, status=403)
                    return redirect('contact_verify')
        return self.get_response(request)
