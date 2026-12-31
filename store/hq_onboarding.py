"""
Master HQ → নতুন সেলার: কে কোথা থেকে এলো আর কোন ধাপে আটকে আছে — Edumi-র Master HQ "নতুন সাইনআপ: কে কোথায়"-এর মতো।
মুন্না (৩১ ডিসেম্বর ২০২৬): "কোন সেলার কোথা থেকে আসলো আর কতদূর কী করলো, Edumi-র মতো করে দাও।"
আগে এটা জানতে প্রতিটা দোকানের পাতা আলাদা খুলতে হতো। এখন এক তালিকায়:
  * মূল পথ: প্রোডাক্ট তোলা → প্রথম অর্ডার (ওয়েবসাইট, POS বা হাতে) → গত ৭ দিনে কাজ। প্রথম যে ধাপ বাকি, সেটাই "আটকে আছে"।
    টাকা দেওয়া আলাদা করে গোনা (লাইভ পেমেন্ট, বা এখন পেইড প্যাকেজে)।
  * পাশে লোগো, ব্যানার, কুরিয়ার, Facebook, নিজের ডোমেইন, ওয়েবসাইটে ভিজিট, স্টাফ, SMS কেনা — আছে কি না।
  * কোথা থেকে এসেছে: প্রথমবার আসার সাইট আর প্রথম পাতা (store/first_touch.py), অ্যাফিলিয়েটের লিংক, দোকানের ব্যানার।
  * মালিকের নম্বরে এক চাপে কল / WhatsApp, বার্তা ধাপ অনুযায়ী আগে থেকে লেখা।
  * "যোগাযোগ করেছি" + ছোট নোট (Shop.hq_contacted_at; নোট দোকানের HQ নোটের ওপরে তারিখসহ যোগ হয়) — কাকে নক দেওয়া বাকি,
    তা আলাদা করে দেখা যায়।
সব সংখ্যা কয়েকটা কোয়েরিতে (দোকান অনুযায়ী গোনা), প্রতি সারিতে আলাদা কোয়েরি নয়। ডেমো দোকান বাদ।
"""
import datetime
from collections import Counter
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Max
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import couriers, first_touch, hq
from .hq import superuser_required
from .models import (Banner, FacebookPageConnection, OnlinePayment, Order, PageView, Product, Shop,
                     StaffProfile)
from .plans import PAID_PLANS, subscription_end

RANGES = {'7': 7, '30': 30, '90': 90}
RANGE_LABELS = {'7': '৭', '30': '৩০', '90': '৯০'}
STAGES = {
    'product': 'প্রোডাক্ট তোলা বাকি',
    'order': 'প্রথম অর্ডার বাকি',
    'quiet': '৭ দিন কোনো কাজ নেই',
    'active': 'চালু',
}
STAGE_CLASS = {'product': 'bad', 'order': 'warn', 'quiet': 'warn', 'active': 'ok'}
PAGE_SIZE = 50
NOTE_MAX = 300


def _counts(model, ids, **extra):
    rows = model.objects.filter(shop_id__in=ids, **extra).values('shop_id').annotate(n=Count('id'))
    return {row['shop_id']: row['n'] for row in rows}


def _wa_number(phone):
    from accounts.forms import normalize_bd_mobile
    local = normalize_bd_mobile(phone or '')
    return '88' + local if local else ''


def whatsapp_url(phone, text):
    number = _wa_number(phone)
    return f'https://wa.me/{number}?text={quote(text)}' if number else ''


def follow_up_message(shop, stage):
    name = shop.name
    if stage == 'product':
        return (f'হ্যালো, SellPunch থেকে বলছি। {name}-এর দোকান খোলার জন্য ধন্যবাদ। প্রোডাক্ট তুলতে কোনো সাহায্য লাগবে? '
                'অন্য কোথাও (অন্য ওয়েবসাইট বা Excel-এ) প্রোডাক্ট থাকলে একসাথে আনার উপায় দেখিয়ে দেব।')
    if stage == 'order':
        return (f'হ্যালো, SellPunch থেকে বলছি। {name}-এ প্রোডাক্ট উঠেছে দেখলাম। ওয়েবসাইটের লিংক {shop.storefront_url} — '
                'Facebook পেইজ আর গ্রুপে শেয়ার করলে অর্ডার আসা শুরু হবে। দোকানের বিক্রি POS-এ তোলাও একবার দেখিয়ে দেব?')
    if stage == 'quiet':
        return f'হ্যালো, SellPunch থেকে বলছি। {name}-এ কয়েক দিন কোনো কাজ দেখছি না — কোথাও আটকে গেছেন? জানালে সাহায্য করব।'
    return f'হ্যালো, SellPunch থেকে বলছি। {name}-এ সব কেমন চলছে? কোনো সমস্যা বা নতুন কিছু লাগলে জানাবেন।'


def progress(shops, today=None):
    """{shop_id: {...সংখ্যা, stage}} — দোকানের তালিকার জন্য একসাথে।"""
    today = today or timezone.localdate()
    ids = [shop.pk for shop in shops]
    week = timezone.make_aware(datetime.datetime.combine(today - datetime.timedelta(days=6), datetime.time.min))
    products = _counts(Product, ids)
    orders, web_orders = {}, {}
    for row in Order.objects.filter(shop_id__in=ids).values('shop_id', 'source').annotate(n=Count('id')):
        orders[row['shop_id']] = orders.get(row['shop_id'], 0) + row['n']
        if row['source'] == 'storefront':
            web_orders[row['shop_id']] = web_orders.get(row['shop_id'], 0) + row['n']
    visits = _counts(PageView, ids)
    staff = _counts(StaffProfile, ids)
    recent = set(_counts(Order, ids, created_at__gte=week)) | set(_counts(Product, ids, created_at__gte=week))
    banners = set(Banner.objects.filter(shop_id__in=ids, is_active=True).values_list('shop_id', flat=True))
    facebook = set(FacebookPageConnection.objects.filter(shop_id__in=ids).values_list('shop_id', flat=True))
    paid_live, sms_bought = set(), set()
    for shop_id, kind in (OnlinePayment.objects.filter(shop_id__in=ids, status=OnlinePayment.STATUS_COMPLETED,
                                                       environment='live')
                          .values_list('shop_id', 'kind').distinct()):
        (paid_live if kind == OnlinePayment.KIND_PLAN else sms_bought).add(shop_id)
    staff_login = {row['shop_id']: row['last'] for row in StaffProfile.objects.filter(shop_id__in=ids)
                   .values('shop_id').annotate(last=Max('user__last_login'))}

    data = {}
    for shop in shops:
        pk = shop.pk
        owner_login = shop.user.last_login if shop.user_id else None
        logins = [value for value in (owner_login, staff_login.get(pk)) if value]
        status = hq.shop_status(shop, today)
        end = subscription_end(shop)
        row = {
            'products': products.get(pk, 0), 'orders': orders.get(pk, 0), 'web_orders': web_orders.get(pk, 0),
            'visits': visits.get(pk, 0), 'staff': staff.get(pk, 0), 'recent': pk in recent,
            'logo': bool(shop.logo), 'banner': pk in banners, 'contact': bool(shop.phone and shop.address),
            'courier': any(couriers.connected(shop).values()), 'facebook': pk in facebook,
            'domain': bool(shop.custom_domain),
            'domain_live': bool(shop.custom_domain) and shop.custom_domain_status == Shop.DOMAIN_LIVE,
            'sms_bought': pk in sms_bought,
            'paid': pk in paid_live or (status == 'paid' and shop.subscription_plan in PAID_PLANS),
            'status': status, 'days_left': (end - today).days if end else None,
            'last_login': max(logins) if logins else None,
            'owner_phone': (shop.user.phone_number if shop.user_id else '') or shop.phone or '',
        }
        if not row['products']:
            row['stage'] = 'product'
        elif not row['orders']:
            row['stage'] = 'order'
        elif not row['recent']:
            row['stage'] = 'quiet'
        else:
            row['stage'] = 'active'
        row['stage_label'] = STAGES[row['stage']]
        row['stage_class'] = STAGE_CLASS[row['stage']]
        row['wa_url'] = whatsapp_url(row['owner_phone'], follow_up_message(shop, row['stage']))
        data[pk] = row
    return data


def source_of(shop):
    """তালিকা আর গোনার জন্য: প্রথমবার আসার সাইট; না জানা থাকলে "জানা নেই"।"""
    return first_touch.shop_label(shop) or first_touch.UNKNOWN


def _base_queryset(days, today):
    start = today - datetime.timedelta(days=days - 1)
    start_at = timezone.make_aware(datetime.datetime.combine(start, datetime.time.min))
    return (Shop.objects.filter(created_at__gte=start_at, is_demo=False)
            .select_related('user', 'affiliate', 'referred_by').order_by('-created_at', '-id'))


@superuser_required
def onboarding(request):
    today = hq.today()
    range_key = request.GET.get('range') if request.GET.get('range') in RANGES else '30'
    stage = request.GET.get('stage', '')
    source = request.GET.get('src', '')
    not_contacted = request.GET.get('contacted') == 'no'
    shops = list(_base_queryset(RANGES[range_key], today))
    data = progress(shops, today)

    funnel = [('সাইনআপ', len(shops)),
              ('প্রোডাক্ট তুলেছে', sum(1 for s in shops if data[s.pk]['products'])),
              ('প্রথম অর্ডার', sum(1 for s in shops if data[s.pk]['orders'])),
              ('গত ৭ দিনে কাজ', sum(1 for s in shops if data[s.pk]['recent'])),
              ('টাকা দিয়েছে', sum(1 for s in shops if data[s.pk]['paid']))]
    top = funnel[0][1] or 1
    funnel = [{'label': label, 'n': n, 'pct': round(n * 100 / top)} for label, n in funnel]
    stage_counts = {key: sum(1 for s in shops if data[s.pk]['stage'] == key) for key in STAGES}
    source_counts = Counter(source_of(s) for s in shops).most_common()
    landing_counts = Counter(first_touch.landing_label(s.signup_landing) for s in shops if s.signup_landing).most_common(8)
    via = {'affiliate': sum(1 for s in shops if s.affiliate_id),
           'banner': sum(1 for s in shops if s.referred_by_id and not s.affiliate_id)}
    waiting = sum(1 for s in shops if not s.hq_contacted_at and data[s.pk]['stage'] != 'active')

    if stage in STAGES:
        shops = [s for s in shops if data[s.pk]['stage'] == stage]
    if source:
        shops = [s for s in shops if source_of(s) == source]
    if not_contacted:
        shops = [s for s in shops if not s.hq_contacted_at]
    page_obj = Paginator(shops, PAGE_SIZE).get_page(request.GET.get('page'))
    rows = []
    for shop in page_obj:
        created = timezone.localtime(shop.created_at).date()
        rows.append({'shop': shop, 'p': data[shop.pk], 'source': first_touch.shop_label(shop),
                     'landing': first_touch.landing_label(shop.signup_landing),
                     'days': (today - created).days,
                     'note': shop.hq_note.strip().splitlines()[0] if shop.hq_note.strip() else ''})
    query = {k: v for k, v in (('range', range_key), ('stage', stage), ('src', source),
                               ('contacted', 'no' if not_contacted else '')) if v}

    def link(**change):
        params = {**query, **change}
        return '?' + '&'.join(f'{k}={quote(str(v))}' for k, v in params.items() if v)

    return render(request, 'store/hq/onboarding.html', {
        'active': 'onboarding', 'rows': rows, 'page_obj': page_obj, 'funnel': funnel,
        'source_counts': [{'name': name, 'n': n, 'url': link(src='' if name == source else name, page='')}
                          for name, n in source_counts],
        'landing_counts': landing_counts, 'via': via,
        'stage_links': [{'key': '', 'label': 'সব', 'n': len(data), 'url': link(stage='', page=''), 'on': not stage}]
        + [{'key': key, 'label': label, 'n': stage_counts[key], 'url': link(stage=key, page=''), 'on': stage == key}
           for key, label in STAGES.items()],
        'range_links': [{'label': f'{RANGE_LABELS[key]} দিন', 'url': link(range=key, page=''), 'on': key == range_key}
                        for key in RANGES],
        'range_label': RANGE_LABELS[range_key],
        'contacted_url': link(contacted='' if not_contacted else 'no', page=''),
        'range_key': range_key, 'stage': stage, 'source': source, 'not_contacted': not_contacted, 'waiting': waiting,
        'querystring': '&'.join(f'{k}={quote(v)}' for k, v in query.items()),
        'back': request.get_full_path(), 'unknown': first_touch.UNKNOWN,
    })


def _safe_back(request, value, fallback):
    if value and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure()) and value.startswith('/'):
        return value
    return fallback


@superuser_required
@require_POST
def mark_contacted(request, shop_id):
    shop = get_object_or_404(Shop, pk=shop_id)
    note = ' '.join((request.POST.get('note') or '').split())[:NOTE_MAX]
    shop.hq_contacted_at = timezone.now()
    fields = ['hq_contacted_at']
    if note:
        stamp = timezone.localdate().strftime('%d %b %Y')
        shop.hq_note = f'{stamp}: {note}' + (f'\n{shop.hq_note}' if shop.hq_note else '')
        shop.hq_note = shop.hq_note[:4000]
        fields.append('hq_note')
    shop.save(update_fields=fields)
    hq.log_action(request, 'onboard_contact', shop, note or 'যোগাযোগ করা হয়েছে')
    messages.success(request, f'"{shop.name}" — যোগাযোগ করা হয়েছে লেখা হলো।')
    return redirect(_safe_back(request, request.POST.get('back'), reverse('hq_onboarding')) + f'#shop-{shop.pk}')
