"""লাইভে বিক্রি — সেলারের পাতা (লাইভ বানানো, সহকারীর স্ক্রিন) আর কাস্টমারের /live/ পাতা। নিয়ম store/live.py-তে।"""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from . import delivery, live, plans, ratelimit, sf_lang
from .links import absolute_storefront_link, storefront_link
from .models import LiveClaim, LiveSession, Order, Product, Shop

LOGIN = '/accounts/login/'
CLAIM_IP_LIMIT, CLAIM_IP_WINDOW = 150, 10 * 60      # মোবাইল নেটে অনেকের একই IP, তাই বেশি
WAIT_IP_LIMIT = 60
COOKIE_AGE = 30 * 86400


# ---------------------------------------------------------------- সেলারের দিক
def _locked(request):
    messages.error(request, 'লাইভে বিক্রি Premium আর Platinum প্যাকেজে আছে। প্যাকেজ বদলালে চালু হবে।')
    return redirect('live_list')


@login_required(login_url=LOGIN)
def live_list(request):
    shop = request.user.shop
    sessions = list(LiveSession.objects.filter(shop=shop).annotate(item_count=Count('items', distinct=True))[:60])
    counts = dict(Order.objects.filter(live__in=sessions).exclude(status__in=('Cancelled', 'Returned'))
                  .values_list('live_id').annotate(n=Count('id')).order_by())
    for session in sessions:
        session.order_count = counts.get(session.id, 0)
    return render(request, 'store/live_list.html', {
        'shop': shop, 'sessions': sessions, 'allowed': plans.has_live(shop),
        'live_link': absolute_storefront_link(shop, 'storefront_live'),
        'running': next((s for s in sessions if s.status == LiveSession.LIVE), None),
    })


@login_required(login_url=LOGIN)
def live_edit(request, session_id=None):
    shop = request.user.shop
    if not plans.has_live(shop):
        return _locked(request)
    session = get_object_or_404(LiveSession, pk=session_id, shop=shop) if session_id else None
    error = None
    form = {'title': session.title if session else '', 'hold': session.hold_minutes if session else live.DEFAULT_HOLD,
            'payment_rule': session.payment_rule if session else ''}
    selected = list(session.items.order_by('code').values_list('product_id', flat=True)) if session else []
    if request.method == 'POST':
        title = ' '.join(str(request.POST.get('title', '')).split())[:120]
        try:
            hold = int(request.POST.get('hold') or live.DEFAULT_HOLD)
        except ValueError:
            hold = live.DEFAULT_HOLD
        hold = hold if hold in live.HOLD_CHOICES else live.DEFAULT_HOLD
        rule = request.POST.get('payment_rule', '')
        rule = rule if rule in dict(Shop.PAYMENT_RULE_CHOICES) else ''
        wanted = [x for x in str(request.POST.get('products', '')).split(',') if x.strip().isdigit()]
        form = {'title': title, 'hold': hold, 'payment_rule': rule}
        selected = [int(x) for x in wanted]
        if len(title) < 3:
            error = 'লাইভের একটা নাম দিন (যেমন: "শুক্রবার রাতের শাড়ি লাইভ")।'
        elif not wanted:
            error = 'অন্তত একটা পণ্য বাছুন।'
        else:
            from django.db import transaction
            try:
                with transaction.atomic():
                    if session is None:
                        session = LiveSession.objects.create(shop=shop, title=title, hold_minutes=hold, payment_rule=rule)
                    else:
                        session.title, session.hold_minutes, session.payment_rule = title, hold, rule
                        session.save(update_fields=['title', 'hold_minutes', 'payment_rule'])
                    if not live.set_items(session, wanted):
                        raise live.LiveError('বাছাই করা পণ্যগুলো লাইভে দেওয়া যায় না (চালু, পিসে বিক্রি হয় এমন পণ্য বাছুন)।')
            except live.LiveError as exc:
                error = str(exc)
                session = LiveSession.objects.filter(pk=session_id, shop=shop).first() if session_id else None
            else:
                messages.success(request, 'লাইভ সেভ হয়েছে। লাইভে যাওয়ার আগে এখান থেকে "লাইভ শুরু" চাপুন।')
                return redirect('live_control', session.id)
    products = list(Product.objects.filter(shop=shop, is_active=True, unit='pcs').order_by('-id')
                    .only('id', 'name', 'price', 'stock_quantity', 'thumbnail', 'image', 'has_variants')[:1500])
    busy = set(LiveClaim.objects.filter(session=session).values_list('item__product_id', flat=True)) if session else set()
    codes = dict(session.items.values_list('product_id', 'code')) if session else {}
    return render(request, 'store/live_edit.html', {
        'shop': shop, 'session': session, 'form': form, 'error': error, 'products': products,
        'selected': json.dumps(selected), 'busy': json.dumps(sorted(busy)), 'codes': json.dumps(codes),
        'hold_choices': live.HOLD_CHOICES, 'rule_choices': Shop.PAYMENT_RULE_CHOICES,
        'shop_rule': shop.get_payment_rule_display(),
    })


@login_required(login_url=LOGIN)
def live_control(request, session_id):
    shop = request.user.shop
    session = get_object_or_404(LiveSession, pk=session_id, shop=shop)
    link = absolute_storefront_link(shop, 'storefront_live')
    return render(request, 'store/live_control.html', {
        'shop': shop, 'session': session, 'allowed': plans.has_live(shop), 'live_link': link,
        'state': live.seller_state(session),
        'pin_text': f'অর্ডার করতে এই লিংকে যান: {link} — পণ্যের কোড লিখে "নিলাম" চাপুন।',
    })


@login_required(login_url=LOGIN)
def live_state(request, session_id):
    shop = request.user.shop
    session = get_object_or_404(LiveSession.objects.select_related('shop'), pk=session_id, shop=shop)
    live.sweep_if_due(shop, check_payments=True)
    response = JsonResponse(live.seller_state(session))
    response['Cache-Control'] = 'no-store'
    return response


@login_required(login_url=LOGIN)
@require_POST
def live_action(request, session_id):
    shop = request.user.shop
    session = get_object_or_404(LiveSession.objects.select_related('shop'), pk=session_id, shop=shop)
    action = request.POST.get('action', '')
    try:
        if action == 'start':
            live.start(session)
        elif action == 'end':
            live.end(session)
        elif action == 'show':
            live.show(session, request.POST.get('item'))
        elif action == 'hide':
            live.show(session, None)
        elif action == 'delete':
            if session.status == LiveSession.LIVE:
                raise live.LiveError('চলমান লাইভ মোছা যায় না — আগে শেষ করুন।')
            if Order.objects.filter(live=session).exists():
                raise live.LiveError('এই লাইভ থেকে অর্ডার এসেছে, তাই মোছা যাবে না।')
            session.delete()
            cache.delete(f'live-cur:{shop.pk}')
            return JsonResponse({'ok': True, 'redirect': '/live-sale/'})
        else:
            return JsonResponse({'ok': False, 'error': 'কাজটা বোঝা যায়নি।'}, status=400)
    except live.LiveError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)})
    cache.delete(f'live-cur:{shop.pk}')
    session.refresh_from_db()
    return JsonResponse({'ok': True, 'state': live.seller_state(session)})


# ---------------------------------------------------------------- কাস্টমারের দিক
def _live_shop(shop_slug):
    """দোকান, আর লাইভের পাতা খোলা যাবে কিনা।"""
    shop = get_object_or_404(Shop, slug=shop_slug)
    return shop, plans.has_live(shop) and plans.storefront_is_open(shop)


def _session_for(shop):
    """এখনকার লাইভ (কয়েক সেকেন্ড জমিয়ে রাখা — শত শত দর্শক একসাথে জানতে চান)।"""
    key = f'live-cur:{shop.pk}'
    sid = cache.get(key)
    if sid is None:
        session = live.current_session(shop)
        cache.set(key, session.pk if session else 0, 5)
        return session
    if not sid:
        return None
    session = LiveSession.objects.filter(pk=sid, shop=shop).first()
    if session is None or not live.serving(session):
        cache.delete(key)
        return live.current_session(shop)
    return session


def _with_cookie(response, request, token):
    if request.COOKIES.get(live.COOKIE) != token:
        response.set_cookie(live.COOKIE, token, max_age=COOKIE_AGE, samesite='Lax', secure=request.is_secure(),
                            httponly=True)
    response['Cache-Control'] = 'no-store'
    return response


def _token(request):
    token = request.COOKIES.get(live.COOKIE, '')
    return token if 16 <= len(token) <= 32 else live.new_token()


@ensure_csrf_cookie
def storefront_live(request, shop_slug):
    shop, ok = _live_shop(shop_slug)
    if not plans.storefront_is_open(shop):
        return render(request, 'store/storefront/offline.html', {'shop': shop})
    if not ok:
        return redirect(storefront_link(shop, request=request))
    token = _token(request)
    secret = (request.GET.get('o') or '')[:32]
    if secret:
        # SMS-এর লিংক: অন্য ব্রাউজারে খুললেও নিজের আটকানো পিসটা পান — তারপর লিংকটা পরিষ্কার করে দেখানো
        row = LiveClaim.objects.filter(secret=secret, session__shop=shop).first()
        response = redirect(storefront_link(shop, 'storefront_live', request=request))
        return _with_cookie(response, request, row.token if row else token)
    session = _session_for(shop)
    from . import seo
    meta = seo.storefront_meta(request, shop, title=sf_lang.t('লাইভে কিনুন — {shop}', shop, shop=shop.name),
                               description=sf_lang.t('লাইভে দেখানো পণ্যের কোড লিখে "নিলাম" চাপুন।', shop),
                               link_name='storefront_live', noindex=True)
    response = render(request, 'store/storefront/live.html', {
        'shop': shop, 'session': session, 'meta': meta,
        'state': live.public_state(session) if session else None,
        'mine': live.mine(shop, token),
        'zones': delivery.zones_for(shop), 'free_delivery_min': shop.free_delivery_min,
        'payment_choices': live.payment_choices(session) if session else ['cod'],
        'urls': {
            'state': storefront_link(shop, 'storefront_live_state', request=request),
            'claim': storefront_link(shop, 'storefront_live_claim', request=request),
            'wait': storefront_link(shop, 'storefront_live_wait', request=request),
            'leave': storefront_link(shop, 'storefront_live_leave', request=request),
            'order': storefront_link(shop, 'storefront_place_order', request=request),
            'home': storefront_link(shop, request=request),
        },
    })
    return _with_cookie(response, request, token)


def storefront_live_state(request, shop_slug):
    shop, ok = _live_shop(shop_slug)
    if not ok:
        return JsonResponse({'session': None, 'mine': []})
    live.sweep_if_due(shop)
    session = _session_for(shop)
    token = request.COOKIES.get(live.COOKIE, '')
    data = {'session': live.public_state(session) if session else None,
            'mine': live.mine(shop, token) if token and request.GET.get('m') == '1' else None}
    response = JsonResponse(data)
    response['Cache-Control'] = 'no-store'
    return response


def _post_json(request):
    try:
        return json.loads(request.body or b'{}')
    except ValueError:
        return {}


@require_POST
def storefront_live_claim(request, shop_slug):
    shop, ok = _live_shop(shop_slug)
    if not ok:
        return JsonResponse({'ok': False, 'error': sf_lang.t('লাইভ এখন চলছে না।', shop)})
    if ratelimit.too_many('live-claim-ip', ratelimit.client_ip(request), CLAIM_IP_LIMIT, CLAIM_IP_WINDOW):
        return JsonResponse({'ok': False, 'error': sf_lang.t('অল্প সময়ে অনেকবার চাপা হয়েছে। একটু পর আবার চেষ্টা করুন।', shop)},
                            status=429)
    data = _post_json(request)
    token = _token(request)
    session = _session_for(shop)
    if session is None:
        return JsonResponse({'ok': False, 'error': sf_lang.t('লাইভ এখন চলছে না।', shop)})
    try:
        row = live.claim(session, data.get('item'), data.get('key'), token)
    except live.LiveError as exc:
        reply = {'ok': False, 'error': str(exc), 'can_wait': exc.can_wait}
    else:
        reply = {'ok': True, 'claim': row.id}
    reply['mine'] = live.mine(shop, token)
    return _with_cookie(JsonResponse(reply), request, token)


@require_POST
def storefront_live_wait(request, shop_slug):
    from accounts.forms import normalize_bd_mobile
    shop, ok = _live_shop(shop_slug)
    if not ok:
        return JsonResponse({'ok': False, 'error': sf_lang.t('লাইভ এখন চলছে না।', shop)})
    if ratelimit.too_many('live-wait-ip', ratelimit.client_ip(request), WAIT_IP_LIMIT, CLAIM_IP_WINDOW):
        return JsonResponse({'ok': False, 'error': sf_lang.t('অল্প সময়ে অনেকবার চাপা হয়েছে। একটু পর আবার চেষ্টা করুন।', shop)},
                            status=429)
    data = _post_json(request)
    token = _token(request)
    session = _session_for(shop)
    if session is None:
        return JsonResponse({'ok': False, 'error': sf_lang.t('লাইভ এখন চলছে না।', shop)})
    try:
        row = live.join_wait(session, data.get('item'), data.get('key'), token, data.get('name'),
                             normalize_bd_mobile(data.get('phone') or ''))
    except live.LiveError as exc:
        reply = {'ok': False, 'error': str(exc)}
    else:
        reply = {'ok': True, 'claim': row.id, 'status': row.status, 'position': live.position(row)}
    reply['mine'] = live.mine(shop, token)
    return _with_cookie(JsonResponse(reply), request, token)


@require_POST
def storefront_live_leave(request, shop_slug):
    shop, _ok = _live_shop(shop_slug)
    data = _post_json(request)
    token = request.COOKIES.get(live.COOKIE, '')
    try:
        claim_id = int(data.get('claim') or 0)
    except (TypeError, ValueError):
        claim_id = 0
    done = live.leave(shop, claim_id, token) if token and claim_id else False
    return _with_cookie(JsonResponse({'ok': done, 'mine': live.mine(shop, token)}), request, token or _token(request))
