# store/hq_mail.py
"""
Master HQ থেকে সেলারদের ইমেইল — একজনকে বা একটা দলকে, Amazon SES দিয়ে (store/ses_backend.py)।

- কাদের: সেলারদের দল (hq.status_q-এর মতো: ট্রায়াল, পেইড, মেয়াদ শেষ…), একটা দোকান, বা নিজে লেখা ঠিকানা।
  সেলারের ঠিকানা = সাইনআপের ইমেইল (Shop.owner_email); যাদের নেই তাদের বাদ, পাতায় গুনে দেখায়।
- পাঠানোর সময় প্রাপকের তালিকা জমা হয় (EmailCampaignRecipient) — একজন একজন করে, প্রত্যেককে নিজের নাম-দোকানসহ।
  SES-এর সীমা সেকেন্ডে ১৪টা, আমরা ৮টা। পেছনে চলে; সার্ভার মাঝপথে রিস্টার্ট হলে ৫ মিনিটের cron বাকিগুলো পাঠায়।
- দুই রকম: "খবর/অফার" — নিচে "আর পাঠাবেন না" লিংক (আর Gmail-এর এক চাপে বন্ধের header), যারা চেপেছে তাদের যায় না;
  "জরুরি সার্ভিস নোটিশ" — অ্যাকাউন্টের জরুরি বিষয়, সবার কাছে যায়।
- লেখার নিয়ম: ফাঁকা লাইন = নতুন অনুচ্ছেদ, "- " দিয়ে শুরু লাইন = তালিকা, **মোটা লেখা**, লিংক নিজে থেকে চাপা যায়।
  {name} {shop} {shop_url} {dashboard_url} — প্রত্যেকের নিজেরটা বসে।
"""
import datetime
import html
import logging
import re
import threading
import time

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.validators import validate_email
from django.db import connection, transaction
from django.db.models import Count, Exists, F, OuterRef, Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe

from . import emails, hq
from .models import EmailCampaign, EmailCampaignRecipient, EmailOptOut, Product, Shop

logger = logging.getLogger(__name__)
Recipient = EmailCampaignRecipient

PER_SECOND = 8                     # SES-এ ১৪/সেকেন্ড অনুমতি — একটু কম রাখা
STALE = datetime.timedelta(minutes=10)
MAX_CUSTOM = 500
UNSUB_SALT = 'hq-mail-unsubscribe'

AUDIENCES = [
    ('all', 'সব সেলার'),
    ('trial', 'ট্রায়ালে যারা'),
    ('trial_ending', 'ট্রায়াল ৭ দিনের মধ্যে শেষ'),
    ('paid', 'পেইড সেলার'),
    ('expiring', 'পেইড, মেয়াদ ৭ দিনের মধ্যে শেষ'),
    ('locked', 'মেয়াদ শেষ'),
    ('just_locked', 'গত ৭ দিনে মেয়াদ শেষ'),
    ('no_products', 'এখনো প্রোডাক্ট তোলেননি'),
    ('shop', 'একটা দোকান'),
    ('custom', 'নিজে ঠিকানা লিখে'),
]
AUDIENCE_LABELS = dict(AUDIENCES)
GROUPS = [key for key, _ in AUDIENCES if key not in ('shop', 'custom')]
PLACEHOLDERS = [('{name}', 'নাম'), ('{shop}', 'দোকানের নাম'), ('{shop_url}', 'দোকানের ওয়েবসাইট'),
                ('{dashboard_url}', 'ড্যাশবোর্ডের লিংক')]


class MailError(Exception):
    pass


# ------------------------------------------------------------
# কার কাছে
# ------------------------------------------------------------
def from_choices():
    """যে ঠিকানা থেকে যায় (sellpunch.com SES-এ যাচাই করা, তাই এই ডোমেইনের যেকোনোটা চলে)। উত্তর আসে একই ঠিকানায়।"""
    domain = settings.DEFAULT_FROM_EMAIL.rsplit('@', 1)[-1].strip('> ')
    return [(f'SellPunch <info@{domain}>', f'info@{domain}'),
            (f'SellPunch Support <support@{domain}>', f'support@{domain}')]


def shop_email(shop):
    return (shop.verified_email or shop.owner_email or '').strip().lower()


def group_shops(key):
    if key == 'no_products':
        base = Shop.objects.filter(hq.status_q('trial') | hq.status_q('paid'))
        return base.filter(~Exists(Product.objects.filter(shop=OuterRef('pk'))))
    if key == 'all':
        return Shop.objects.filter(is_demo=False, is_suspended=False)
    return Shop.objects.filter(hq.status_q(key))


def _has_email():
    return ~Q(owner_email='') | ~Q(verified_email='')


def audience_counts():
    """[(key, label, দোকান, ইমেইল আছে)] — কম্পোজ পাতার জন্য।"""
    rows = []
    for key in GROUPS:
        agg = group_shops(key).aggregate(n=Count('pk'), with_email=Count('pk', filter=_has_email()))
        rows.append((key, AUDIENCE_LABELS[key], agg['n'], agg['with_email']))
    return rows


def _person(shop):
    user = getattr(shop, 'user', None)
    return ((getattr(user, 'name', '') or '').strip() or shop.name or '')[:150]


def parse_emails(text):
    """কমা/নতুন লাইন/ফাঁকা দিয়ে আলাদা — (ঠিক ঠিকানা, ভুলগুলো)।"""
    good, bad, seen = [], [], set()
    for raw in re.split(r'[\s,;]+', text or ''):
        email = raw.strip().strip('<>').lower()
        if not email:
            continue
        try:
            validate_email(email)
        except ValidationError:
            bad.append(raw)
            continue
        if email not in seen:
            seen.add(email)
            good.append(email)
    return good, bad


def resolve(audience, shop=None, custom=''):
    """[(email, name, shop)] — ঠিকানা না থাকা দোকান বাদ, একই ঠিকানা একবার।"""
    out, seen = [], set()

    def add(email, name, owner):
        if email and email not in seen:
            seen.add(email)
            out.append((email, name, owner))

    if audience == 'shop':
        if shop is None:
            raise MailError('দোকানটা খুঁজে পাওয়া যায়নি।')
        if not shop_email(shop):
            raise MailError(f'{shop.name}-এর কোনো ইমেইল ঠিকানা নেই।')
        add(shop_email(shop), _person(shop), shop)
    elif audience == 'custom':
        good, bad = parse_emails(custom)
        if bad:
            raise MailError('এই ঠিকানাগুলো ঠিক নেই: ' + ', '.join(bad[:5]))
        if not good:
            raise MailError('অন্তত একটা ইমেইল ঠিকানা লিখুন।')
        if len(good) > MAX_CUSTOM:
            raise MailError(f'একবারে {MAX_CUSTOM}টার বেশি ঠিকানা নয়।')
        owners = {}
        for owner in Shop.objects.filter(Q(owner_email__in=good) | Q(verified_email__in=good)).select_related('user'):
            owners.setdefault(shop_email(owner), owner)
        for email in good:
            owner = owners.get(email)
            add(email, _person(owner) if owner else '', owner)
    elif audience in GROUPS:
        for owner in group_shops(audience).filter(_has_email()).select_related('user').order_by('pk'):
            add(shop_email(owner), _person(owner), owner)
    else:
        raise MailError('কাদের পাঠাবেন বেছে নিন।')
    return out


# ------------------------------------------------------------
# লেখা সাজানো
# ------------------------------------------------------------
URL_RE = re.compile(r'(https?://[^\s<]+[^\s<.,;:!?)\]\'"।])')
BOLD_RE = re.compile(r'\*\*(.+?)\*\*')
A_STYLE = 'color:#B32A20;font-weight:600;'


def _site(shop):
    url = shop.storefront_url
    return url if url.startswith('http') else emails.main_url() + url


def _values(name, shop):
    base = emails.main_url()
    return {
        '{name}': name or '',
        '{shop}': shop.name if shop else '',
        '{shop_url}': _site(shop) if shop else base,
        '{dashboard_url}': base + reverse('dashboard'),
    }


def fill(text, name='', shop=None):
    """সাধারণ লেখায় {name} ইত্যাদি বসানো (বিষয়, টেক্সট ইমেইল)। নাম না থাকলে বাড়তি ফাঁকা/কমা মুছে।"""
    for key, value in _values(name, shop).items():
        text = text.replace(key, value)
    return re.sub(r'[ \t]+([,।!?])', r'\1', re.sub(r'[ \t]{2,}', ' ', text)).strip()


def _inline(text):
    text = BOLD_RE.sub(r'<b style="color:#1f1a19;">\1</b>', text)
    return URL_RE.sub(lambda m: f'<a href="{m.group(1)}" style="{A_STYLE}">{m.group(1)}</a>', text)


def body_html(body, name='', shop=None):
    """ফাঁকা লাইন = অনুচ্ছেদ, "- " = তালিকা, **মোটা**, লিংক — সব ইমেইলের inline style-এ।"""
    blocks = []
    for para in re.split(r'\n\s*\n', fill(body.replace('\r\n', '\n'), name, shop)):
        lines = [line.rstrip() for line in para.strip().split('\n') if line.strip()]
        if not lines:
            continue
        if all(re.match(r'^\s*[-•]\s+', line) for line in lines):
            items = ''.join(f'<li style="margin:0 0 6px;">{_inline(html.escape(re.sub(r"^\s*[-•]\s+", "", line)))}</li>'
                            for line in lines)
            blocks.append(f'<ul style="margin:0 0 14px;padding-left:22px;font-size:15px;line-height:1.8;color:#4a3f3d;">{items}</ul>')
        else:
            text = '<br>'.join(_inline(html.escape(line)) for line in lines)
            blocks.append(f'<p style="margin:0 0 14px;font-size:15px;line-height:1.8;color:#4a3f3d;">{text}</p>')
    return mark_safe(''.join(blocks))


def unsubscribe_url(email, campaign_id=None):
    token = signing.dumps({'e': email.lower(), 'c': campaign_id}, salt=UNSUB_SALT, compress=True)
    return emails.main_url() + reverse('email_unsubscribe', args=[token])


def read_unsubscribe(token):
    try:
        data = signing.loads(token, salt=UNSUB_SALT)
        return str(data['e']).lower(), data.get('c')
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None, None


def _button_url(campaign, name, shop):
    url = fill(campaign.button_url or '', name, shop)
    if url.startswith('/'):
        url = emails.main_url() + url
    return url


def build(campaign, email, name='', shop=None):
    """একজনের জন্য পুরো ইমেইল (HTML + লেখা)।"""
    update = campaign.kind == EmailCampaign.UPDATE
    unsub = unsubscribe_url(email, campaign.pk) if update else ''
    ctx = {
        **emails.brand_context(),
        'subject': fill(campaign.subject, name, shop),
        'preview_text': fill(campaign.preview_text, name, shop),
        'heading': fill(campaign.heading, name, shop),
        'body_html': body_html(campaign.body, name, shop),
        'body_text': fill(campaign.body.replace('\r\n', '\n').replace('**', ''), name, shop),
        'button_text': campaign.button_text, 'button_url': _button_url(campaign, name, shop) if campaign.button_text else '',
        'update': update, 'unsubscribe_url': unsub, 'shop': shop,
    }
    text = render_to_string('store/emails/hq_message.txt', ctx)
    page = render_to_string('store/emails/hq_message.html', ctx)
    from_email = campaign.from_email or settings.DEFAULT_FROM_EMAIL
    reply = re.search(r'<([^>]+)>', from_email)
    message = EmailMultiAlternatives(ctx['subject'], text, from_email, [email],
                                     reply_to=[reply.group(1) if reply else from_email])
    message.attach_alternative(page, 'text/html')
    if update:
        # Gmail/Yahoo-র নিয়ম: এক চাপে বন্ধ (RFC 8058)
        message.extra_headers['List-Unsubscribe'] = f'<{unsub}>'
        message.extra_headers['List-Unsubscribe-Post'] = 'List-Unsubscribe=One-Click'
    return message


def preview_html(campaign, shop=None):
    name = _person(shop) if shop else 'মুন্না'
    message = build(campaign, shop_email(shop) if shop and shop_email(shop) else 'seller@example.com', name, shop)
    return message.alternatives[0][0] if message.alternatives else ''


# ------------------------------------------------------------
# বানানো আর পাঠানো
# ------------------------------------------------------------
def clean(data):
    """ফর্ম থেকে — (ঠিক করা dict, ভুলের তালিকা)।"""
    errors = []
    subject = (data.get('subject') or '').strip()[:150]
    body = (data.get('body') or '').strip()
    if not subject:
        errors.append('বিষয় লিখুন।')
    if not body:
        errors.append('ইমেইলে কী লিখবেন সেটা লিখুন।')
    if len(body) > 20000:
        errors.append('লেখা অনেক বড় — ২০,০০০ অক্ষরের মধ্যে রাখুন।')
    button_text = (data.get('button_text') or '').strip()[:40]
    button_url = (data.get('button_url') or '').strip()[:300]
    if button_text and not button_url:
        errors.append('বোতামের লিংক দিন।')
    if button_url and not (button_url.startswith('https://') or button_url.startswith('/') or button_url.startswith('{')):
        errors.append('বোতামের লিংক "https://" বা "/" দিয়ে শুরু হবে।')
    froms = [value for value, _label in from_choices()]
    from_email = data.get('from_email') if data.get('from_email') in froms else froms[0]
    kind = data.get('kind') if data.get('kind') in dict(EmailCampaign.KIND_CHOICES) else EmailCampaign.UPDATE
    return {
        'subject': subject, 'preview_text': (data.get('preview_text') or '').strip()[:150],
        'heading': (data.get('heading') or '').strip()[:150], 'body': body,
        'button_text': button_text, 'button_url': button_url if button_text else '',
        'from_email': from_email, 'kind': kind,
    }, errors


@transaction.atomic
def create(user, fields, audience, shop=None, custom=''):
    """প্রাপকের তালিকা জমা করে পাঠানোর জন্য তৈরি (EmailCampaign status=sending)। ফেরত: campaign।"""
    people = resolve(audience, shop, custom)
    if not people:
        raise MailError('এই দলে ইমেইল ঠিকানা আছে এমন কেউ নেই।')
    label = AUDIENCE_LABELS.get(audience, audience)
    if audience == 'shop':
        label = f'{shop.name} ({shop_email(shop)})'
    elif audience == 'custom':
        label = f'নিজে লেখা {len(people)}টা ঠিকানা'
    now = timezone.now()
    campaign = EmailCampaign.objects.create(
        **fields, audience=audience, audience_label=label[:200], status=EmailCampaign.SENDING, total=len(people),
        created_by=user if getattr(user, 'is_authenticated', False) else None, started_at=now, touched_at=now)
    Recipient.objects.bulk_create([Recipient(campaign=campaign, email=email, name=name, shop=owner)
                                   for email, name, owner in people], batch_size=500)
    return campaign


def _claim(campaign_id):
    now = timezone.now()
    with transaction.atomic():
        recipient = (Recipient.objects.select_for_update(skip_locked=True, of=('self',))
                     .filter(campaign_id=campaign_id)
                     .filter(Q(status=Recipient.PENDING) | Q(status=Recipient.SENDING, claimed_at__lt=now - STALE))
                     .select_related('shop').order_by('id').first())
        if recipient is None:
            return None
        Recipient.objects.filter(pk=recipient.pk).update(status=Recipient.SENDING, claimed_at=now)
    return recipient


def _finish_if_done(campaign_id):
    left = Recipient.objects.filter(campaign_id=campaign_id, status__in=[Recipient.PENDING, Recipient.SENDING]).exists()
    if not left:
        EmailCampaign.objects.filter(pk=campaign_id, status=EmailCampaign.SENDING).update(
            status=EmailCampaign.DONE, finished_at=timezone.now())
    recount(campaign_id)


def recount(campaign_id):
    counts = dict(Recipient.objects.filter(campaign_id=campaign_id).values_list('status').annotate(n=Count('pk')))
    EmailCampaign.objects.filter(pk=campaign_id).update(
        sent=counts.get(Recipient.SENT, 0), failed=counts.get(Recipient.FAILED, 0),
        skipped=counts.get(Recipient.SKIPPED, 0), total=sum(counts.values()))


def process(campaign_id, deadline=None):
    """বাকিগুলো একজন একজন করে পাঠায় (থামাতে বললে থামে)। ফেরত: এই দফায় কয়টা গেল।"""
    campaign = EmailCampaign.objects.filter(pk=campaign_id).first()
    if campaign is None or campaign.status != EmailCampaign.SENDING:
        return 0
    backend = get_connection(fail_silently=False)
    done = 0
    while deadline is None or time.monotonic() < deadline:
        if not EmailCampaign.objects.filter(pk=campaign_id, status=EmailCampaign.SENDING).exists():
            return done                                        # কেউ "থামান" চেপেছেন
        recipient = _claim(campaign_id)
        if recipient is None:
            break
        status, error = Recipient.SENT, ''
        if campaign.kind == EmailCampaign.UPDATE and EmailOptOut.objects.filter(email__iexact=recipient.email).exists():
            status = Recipient.SKIPPED
        else:
            try:
                if not backend.send_messages([build(campaign, recipient.email, recipient.name, recipient.shop)]):
                    status, error = Recipient.FAILED, 'পাঠানো যায়নি'
            except Exception as exc:                            # noqa: BLE001 — একজনের ভুলে বাকিরা আটকাবে না
                status, error = Recipient.FAILED, str(exc)[:300]
                logger.warning('HQ mail %s to %s failed: %s', campaign_id, recipient.email, exc)
        now = timezone.now()
        Recipient.objects.filter(pk=recipient.pk).update(status=status, error=error,
                                                         sent_at=now if status == Recipient.SENT else None)
        counter = {Recipient.SENT: 'sent', Recipient.FAILED: 'failed', Recipient.SKIPPED: 'skipped'}[status]
        EmailCampaign.objects.filter(pk=campaign_id).update(**{counter: F(counter) + 1}, touched_at=now)
        done += 1
        if status != Recipient.SKIPPED:
            time.sleep(1 / PER_SECOND)
    _finish_if_done(campaign_id)
    return done


def start(campaign_id):
    """পেছনে পাঠানো শুরু (টেস্টে সরাসরি)।"""
    def run():
        try:
            process(campaign_id)
        except Exception:                                       # noqa: BLE001
            logger.exception('HQ mail %s stopped', campaign_id)
        finally:
            if threaded:
                connection.close()
    threaded = getattr(settings, 'EMAIL_BACKGROUND', True)
    if threaded:
        threading.Thread(target=run, daemon=True, name=f'hq-mail-{campaign_id}').start()
    else:
        run()


def resume_stalled():
    """৫ মিনিটের cron থেকে: যেটা "যাচ্ছে" অথচ ২ মিনিট ধরে কিছু যায়নি (সার্ভার রিস্টার্ট) সেটা আবার চালু।"""
    cutoff = timezone.now() - datetime.timedelta(minutes=2)
    ids = list(EmailCampaign.objects.filter(status=EmailCampaign.SENDING)
               .filter(Q(touched_at__lt=cutoff) | Q(touched_at__isnull=True)).values_list('pk', flat=True))
    for campaign_id in ids:
        EmailCampaign.objects.filter(pk=campaign_id).update(touched_at=timezone.now())
        start(campaign_id)
    return ids


def stop(campaign):
    """বাকিদের আর যাবে না।"""
    EmailCampaign.objects.filter(pk=campaign.pk, status=EmailCampaign.SENDING).update(
        status=EmailCampaign.STOPPED, finished_at=timezone.now())
    recount(campaign.pk)


def retry_failed(campaign):
    """যাদের যায়নি তাদের আবার (যেমন SES-এর সাময়িক সমস্যা)। ফেরত: কয়জন।"""
    count = Recipient.objects.filter(campaign=campaign, status=Recipient.FAILED).update(
        status=Recipient.PENDING, error='', claimed_at=None)
    if count:
        EmailCampaign.objects.filter(pk=campaign.pk).update(status=EmailCampaign.SENDING, finished_at=None,
                                                            touched_at=timezone.now())
        recount(campaign.pk)
        start(campaign.pk)
    return count


def send_test(campaign_fields, to, shop=None):
    """নিজেকে একটা নমুনা (বিষয়ের আগে [টেস্ট])। ফেরত: True/False।"""
    campaign = EmailCampaign(**campaign_fields)
    campaign.subject = f'[টেস্ট] {campaign.subject}'
    message = build(campaign, to, _person(shop) if shop else 'মুন্না', shop)
    return bool(message.send(fail_silently=False))


def opt_out(email, campaign_id=None):
    email = (email or '').strip().lower()
    if not email:
        return None
    obj, _ = EmailOptOut.objects.get_or_create(
        email=email, defaults={'campaign_id': campaign_id if EmailCampaign.objects.filter(pk=campaign_id).exists() else None})
    return obj


def opt_in(email):
    EmailOptOut.objects.filter(email__iexact=(email or '').strip()).delete()
