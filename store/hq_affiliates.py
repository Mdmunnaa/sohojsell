"""
Master HQ → অ্যাফিলিয়েট (নিয়ম store/affiliates.py)।
- তালিকা: টাকা তোলার অনুরোধ (পাঠিয়ে লেনদেন নম্বর লিখুন, বা ফেরত দিন), সব অ্যাফিলিয়েট, মোট হিসাব
- একজনের পাতা: দোকান, কমিশন, টাকা তোলা; কমিশন বাতিল/কাটা, বন্ধ/চালু, লিংক বদল, দোকান যোগ/সরানো
"""
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import affiliates, hq
from .hq import superuser_required
from .hq_views import _page, _query_without_page
from .models import Affiliate, AffiliateCommission, AffiliatePayout, Shop
from .plans import PAID_PLANS

ZERO = Decimal('0')


def _per_affiliate(ids, today):
    """তালিকার পাতায় যাদের দেখানো হচ্ছে, তাদের দোকান আর টাকার হিসাব (একেকটা আলাদা প্রশ্নে — JOIN-এ যোগফল গুণ হয় না)।"""
    shops = {row['affiliate']: row for row in Shop.objects.filter(affiliate__in=ids).values('affiliate').annotate(
        n=Count('pk'), paying=Count('pk', filter=Q(subscription_plan__in=PAID_PLANS, is_paid=True)))}
    money = {row['affiliate']: row for row in AffiliateCommission.objects.filter(affiliate__in=ids).values(
        'affiliate').annotate(
        earned=Sum('amount', filter=~Q(status=AffiliateCommission.CANCELLED), default=ZERO),
        available=Sum('amount', filter=Q(status=AffiliateCommission.EARNED, available_on__lte=today,
                                         payout__isnull=True), default=ZERO),
        paid=Sum('amount', filter=Q(status=AffiliateCommission.PAID), default=ZERO))}
    return shops, money


@superuser_required
def affiliate_list(request):
    today = timezone.localdate()
    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    qs = Affiliate.objects.select_related('user').order_by('-created_at')
    if status in (Affiliate.ACTIVE, Affiliate.BLOCKED):
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q.lower()) | Q(phone__icontains=q)
                       | Q(user__phone_number__icontains=q) | Q(payout_account__icontains=q))
    page = _page(request, qs)
    shops, money = _per_affiliate([a.pk for a in page.object_list], today)
    for person in page.object_list:
        person.shop_n = shops.get(person.pk, {}).get('n', 0)
        person.paying_n = shops.get(person.pk, {}).get('paying', 0)
        row = money.get(person.pk, {})
        person.earned = row.get('earned', ZERO)
        person.available = row.get('available', ZERO)
    due = list(affiliates.pending_withdrawals())
    totals = AffiliateCommission.objects.aggregate(
        earned=Sum('amount', filter=~Q(status=AffiliateCommission.CANCELLED), default=ZERO),
        paid=Sum('amount', filter=Q(status=AffiliateCommission.PAID), default=ZERO),
        unpaid=Sum('amount', filter=Q(status=AffiliateCommission.EARNED), default=ZERO))
    return render(request, 'store/hq/affiliates.html', {
        'active': 'affiliates', 'page_obj': page, 'q': q, 'status': status, 'query': _query_without_page(request),
        'due': due, 'due_total': sum((payout.amount for payout in due), ZERO), 'totals': totals,
        'counts': {
            'all': Affiliate.objects.count(), 'active': Affiliate.objects.filter(status=Affiliate.ACTIVE).count(),
            'shops': Shop.objects.filter(affiliate__isnull=False).count(),
            'paying': Shop.objects.filter(affiliate__isnull=False, subscription_plan__in=PAID_PLANS, is_paid=True).count(),
        },
        'min_payout': affiliates.MIN_PAYOUT,
        'payouts': AffiliatePayout.objects.exclude(status=AffiliatePayout.PENDING).select_related('affiliate')
                                          .order_by('-requested_at')[:10],
    })


@superuser_required
def affiliate_detail(request, affiliate_id):
    person = get_object_or_404(Affiliate.objects.select_related('user'), pk=affiliate_id)
    return render(request, 'store/hq/affiliate_detail.html', {
        'active': 'affiliates', 'person': person, 'money': affiliates.balances(person),
        'stats': affiliates.stats(person), 'shops': affiliates.shop_rows(person),
        'commissions': person.commissions.select_related('payout', 'payment').order_by('-created_at')[:300],
        'today': timezone.localdate(),
        'payouts': person.payouts.select_related('created_by').order_by('-requested_at'),
        'pending': affiliates.pending_withdrawal(person),
        'min_payout': affiliates.MIN_PAYOUT, 'link': affiliates.link(person, 'https://' + _host(request)),
        'own_shop': getattr(person.user, 'shop', None) if hasattr(person.user, 'shop') else None,
    })


def _host(request):
    from . import seo
    return seo.main_site_url(request).split('://', 1)[-1]


def _find_shop(value):
    from accounts.forms import normalize_bd_mobile
    value = (value or '').strip().lower()
    if not value:
        return None
    value = value.split('://', 1)[-1].split('/', 1)[0]
    from django.conf import settings
    base = getattr(settings, 'STORE_BASE_DOMAIN', '') or 'sellpunch.com'
    if value.endswith('.' + base):
        value = value[:-(len(base) + 1)]
    phone = normalize_bd_mobile(value)
    if phone:
        return Shop.objects.filter(Q(phone=phone) | Q(user__phone_number=phone)).first()
    return Shop.objects.filter(slug=value).first()


@superuser_required
@require_POST
def affiliate_action(request, affiliate_id):
    person = get_object_or_404(Affiliate.objects.select_related('user'), pk=affiliate_id)
    action = request.POST.get('action', '')
    here = reverse('hq_affiliate', args=[person.pk])
    label = f'অ্যাফিলিয়েট {person.name} ({person.code})'
    try:
        if action in ('pay', 'reject'):
            payout = get_object_or_404(AffiliatePayout, pk=request.POST.get('payout'), affiliate=person)
            if action == 'pay':
                affiliates.complete_withdrawal(payout, request.POST.get('reference'), by_user=request.user)
                payout.refresh_from_db()
                hq.log_action(request, 'aff_pay', None, f'{label}: ৳{payout.amount:.0f} → {payout.method} '
                                                        f'{payout.account}, Trx {payout.reference}', shop_label=label)
                messages.success(request, f'{person.name}: ৳{payout.amount:.0f} পাঠানো হয়েছে বলে লেখা হলো।')
            else:
                affiliates.reject_withdrawal(payout, request.POST.get('note'))
                payout.refresh_from_db()
                hq.log_action(request, 'aff_pay', None, f'{label}: ৳{payout.amount:.0f}-এর অনুরোধ ফেরত — {payout.note}',
                              shop_label=label)
                messages.success(request, f'{person.name}-এর অনুরোধ ফেরত দেওয়া হলো; টাকা আবার তোলার যোগ্য।')
            return redirect(reverse('hq_affiliates') if request.POST.get('back') == 'list' else here)
        if action == 'cancel':
            commission = get_object_or_404(AffiliateCommission, pk=request.POST.get('commission'), affiliate=person)
            was_paid = commission.status == AffiliateCommission.PAID
            affiliates.cancel(commission, request.POST.get('reason'))
            hq.log_action(request, 'aff_cancel', commission.shop,
                          f'{label}: ৳{commission.amount:.0f} ({commission.shop_name}) — '
                          + ('আগে পাঠানো, পরের কমিশন থেকে কাটা' if was_paid else 'বাতিল'))
            messages.success(request, f'৳{commission.amount:.0f}' + (' পরের কমিশন থেকে কেটে নেওয়া হবে।' if was_paid
                                                                     else '-এর কমিশন বাতিল হয়েছে।'))
        elif action == 'block':
            n = affiliates.block(person, request.POST.get('reason'))
            hq.log_action(request, 'aff_block', None, f'{label}: বন্ধ — {person.blocked_reason}; {n}টা কমিশন বাতিল',
                          shop_label=label)
            messages.success(request, f'{person.name}-এর অ্যাকাউন্ট বন্ধ। {n}টা না-পাঠানো কমিশন বাতিল হয়েছে।')
        elif action == 'unblock':
            affiliates.unblock(person)
            hq.log_action(request, 'aff_block', None, f'{label}: আবার চালু', shop_label=label)
            messages.success(request, f'{person.name}-এর অ্যাকাউন্ট আবার চালু।')
        elif action == 'code':
            old = person.code
            person.code = affiliates.validate_code(request.POST.get('code'), exclude_pk=person.pk)
            person.save(update_fields=['code'])
            hq.log_action(request, 'aff_code', None, f'{label}: লিংক {old} → {person.code}', shop_label=label)
            messages.success(request, f'লিংক বদলেছে: /a/{person.code}/ (পুরনো /a/{old}/ আর কাজ করবে না)।')
        elif action == 'attach':
            shop = _find_shop(request.POST.get('shop'))
            if shop is None:
                raise ValidationError('দোকান পাওয়া যায়নি — সাবডোমেইন বা মালিকের মোবাইল নম্বর দিন।')
            affiliates.attach_shop(person, shop)
            hq.log_action(request, 'aff_shop', shop, f'{label}: দোকান যোগ — {shop.name}')
            messages.success(request, f'{shop.name} এখন {person.name}-এর নামে। এর পরের পেমেন্ট থেকে কমিশন হবে।')
        elif action == 'detach':
            shop = get_object_or_404(Shop, pk=request.POST.get('shop'), affiliate=person)
            Shop.objects.filter(pk=shop.pk).update(affiliate=None)
            hq.log_action(request, 'aff_shop', shop, f'{label}: দোকান সরানো — {shop.name}')
            messages.success(request, f'{shop.name} আর {person.name}-এর নামে নেই (আগের কমিশন যেমন ছিল তেমনই)।')
        else:
            messages.error(request, 'অজানা কাজ।')
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
        if action in ('pay', 'reject') and request.POST.get('back') == 'list':
            return redirect('hq_affiliates')
    return redirect(here)
