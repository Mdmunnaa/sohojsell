# store/hq_mail_views.py
"""Master HQ → ইমেইল: পাঠানোর ইতিহাস, নতুন ইমেইল (প্রিভিউ, নিজেকে টেস্ট), একটার বিস্তারিত; আর "আর পাঠাবেন না" পাতা।"""
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import hq, hq_mail
from .hq import superuser_required
from .models import EmailCampaign, EmailCampaignRecipient, EmailOptOut, Shop


def _find_shop(value):
    from .hq_views import _find_shop as find
    return find(value) if value else None


def _form_values(source):
    keys = ('subject', 'preview_text', 'heading', 'body', 'button_text', 'button_url', 'from_email', 'kind',
            'audience', 'shop', 'custom')
    return {key: (source.get(key) or '') for key in keys}


@superuser_required
def email_list(request):
    month = hq.month_start(hq.today())
    campaigns = EmailCampaign.objects.select_related('created_by')
    page = Paginator(campaigns, 20).get_page(request.GET.get('page'))
    real = Shop.objects.filter(is_demo=False)
    with_email = real.filter(~Q(owner_email='') | ~Q(verified_email='')).count()
    return render(request, 'store/hq/email_list.html', {
        'page': page, 'campaigns': page.object_list,
        'month_sent': EmailCampaign.objects.filter(created_at__date__gte=month).aggregate(v=Sum('sent'))['v'] or 0,
        'sending': campaigns.filter(status=EmailCampaign.SENDING).count(),
        'optouts': EmailOptOut.objects.count(),
        'shops': real.count(), 'with_email': with_email,
        'ses_ready': settings.EMAIL_BACKEND.endswith('SESEmailBackend'),
    })


@superuser_required
def email_compose(request):
    """নতুন ইমেইল। ?shop=<id> দিলে সেই দোকান বাছা, ?copy=<id> দিলে আগেরটার লেখা নিয়ে।"""
    if request.method == 'POST':
        values = _form_values(request.POST)
        fields, errors = hq_mail.clean(request.POST)
        shop = _find_shop(values['shop']) if values['audience'] == 'shop' else None
        action = request.POST.get('action')
        if not errors and action == 'test':
            to = settings.ADMIN_ALERT_EMAIL
            try:
                ok = hq_mail.send_test(fields, to, shop)
            except Exception as exc:                            # noqa: BLE001 — কারণটা দেখানো
                ok, errors = False, [f'টেস্ট ইমেইল যায়নি: {str(exc)[:200]}']
            if ok:
                messages.success(request, f'টেস্ট ইমেইল {to}-এ গেছে — Gmail-এ দেখে নিন।')
        elif not errors and action == 'send':
            try:
                campaign = hq_mail.create(request.user, fields, values['audience'], shop, values['custom'])
            except hq_mail.MailError as exc:
                errors = [str(exc)]
            else:
                hq.log_action(request, 'email', shop, f'{campaign.audience_label} — {campaign.total} জন: {campaign.subject}'[:250])
                hq_mail.start(campaign.pk)
                messages.success(request, f'{campaign.total} জনকে ইমেইল পাঠানো শুরু হয়েছে।')
                return redirect('hq_email', campaign_id=campaign.pk)
        for error in errors:
            messages.error(request, error)
    else:
        values = {'kind': EmailCampaign.UPDATE, 'audience': 'all', 'from_email': hq_mail.from_choices()[0][0]}
        source = EmailCampaign.objects.filter(pk=request.GET.get('copy') or 0).first() if request.GET.get('copy', '').isdigit() else None
        if source:
            values.update({key: getattr(source, key) for key in ('subject', 'preview_text', 'heading', 'body', 'button_text',
                                                                  'button_url', 'from_email', 'kind')})
        if request.GET.get('shop', '').isdigit():
            shop = Shop.objects.filter(pk=request.GET['shop']).first()
            if shop:
                values.update(audience='shop', shop=str(shop.pk))
    return render(request, 'store/hq/email_compose.html', {
        'v': values, 'audiences': hq_mail.audience_counts(), 'from_choices': hq_mail.from_choices(),
        'kinds': EmailCampaign.KIND_CHOICES, 'placeholders': hq_mail.PLACEHOLDERS,
        'test_to': settings.ADMIN_ALERT_EMAIL, 'max_custom': hq_mail.MAX_CUSTOM,
    })


@superuser_required
@require_POST
def email_preview(request):
    """কম্পোজ পাতার ডান পাশ: কতজন পাবে আর প্রথমজনের চোখে ইমেইলটা কেমন।"""
    values = _form_values(request.POST)
    fields, _errors = hq_mail.clean(request.POST)
    fields['subject'] = fields['subject'] or 'বিষয়'
    fields['body'] = fields['body'] or 'এখানে আপনার লেখা দেখাবে।'
    shop = _find_shop(values['shop']) if values['audience'] == 'shop' else None
    data = {'count': 0, 'error': '', 'sample': []}
    try:
        people = hq_mail.resolve(values['audience'], shop, values['custom'])
        data['count'] = len(people)
        data['sample'] = [email for email, _name, _owner in people[:3]]
        first = people[0][2] if people else None
    except hq_mail.MailError as exc:
        data['error'], first = str(exc), shop
    campaign = EmailCampaign(**fields)
    data['subject'] = hq_mail.fill(campaign.subject, hq_mail._person(first) if first else 'মুন্না', first)
    data['html'] = hq_mail.preview_html(campaign, first)
    if shop is not None:
        data['shop'] = f'{shop.name} — {hq_mail.shop_email(shop) or "ইমেইল নেই"}'
    return JsonResponse(data)


@superuser_required
def email_detail(request, campaign_id):
    campaign = get_object_or_404(EmailCampaign.objects.select_related('created_by'), pk=campaign_id)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'stop' and campaign.status == EmailCampaign.SENDING:
            hq_mail.stop(campaign)
            hq.log_action(request, 'email', None, f'থামানো: {campaign.subject}'[:250])
            messages.success(request, 'থামানো হলো — বাকিদের আর যাবে না।')
        elif action == 'retry':
            count = hq_mail.retry_failed(campaign)
            messages.success(request, f'{count} জনকে আবার পাঠানো হচ্ছে।' if count else 'আবার পাঠানোর মতো কেউ নেই।')
        return redirect('hq_email', campaign_id=campaign.pk)
    status = request.GET.get('status', '')
    recipients = campaign.recipients.select_related('shop')
    if status in dict(EmailCampaignRecipient.STATUS_CHOICES):
        recipients = recipients.filter(status=status)
    page = Paginator(recipients, 100).get_page(request.GET.get('page'))
    sample = campaign.recipients.filter(shop__isnull=False).select_related('shop__user').first()
    preview = hq_mail.preview_html(campaign, sample.shop if sample else None)   # একজনের কাছে যেমন গেছে
    if request.GET.get('json') == '1':
        return JsonResponse({'status': campaign.status, 'sent': campaign.sent, 'failed': campaign.failed,
                             'skipped': campaign.skipped, 'total': campaign.total})
    return render(request, 'store/hq/email_detail.html', {
        'c': campaign, 'page': page, 'recipients': page.object_list, 'status': status,
        'status_choices': EmailCampaignRecipient.STATUS_CHOICES, 'preview': preview,
        'left': max(campaign.total - campaign.sent - campaign.failed - campaign.skipped, 0),
    })


# ------------------------------------------------------------
# "আর পাঠাবেন না" — ইমেইলের নিচের লিংক আর Gmail-এর এক চাপে বন্ধ (POST, CSRF ছাড়া)
# ------------------------------------------------------------
@csrf_exempt
def email_unsubscribe(request, token):
    email, campaign_id = hq_mail.read_unsubscribe(token)
    if not email:
        raise Http404
    state = 'ask'
    if request.method == 'POST':
        if request.POST.get('action') == 'resubscribe':
            hq_mail.opt_in(email)
            state = 'back'
        else:
            hq_mail.opt_out(email, campaign_id)
            state = 'done'
            if request.POST.get('List-Unsubscribe') == 'One-Click':
                return JsonResponse({'ok': True})
    elif EmailOptOut.objects.filter(email__iexact=email).exists():
        state = 'done'
    return render(request, 'store/email_unsubscribe.html', {'email': email, 'state': state, 'token': token,
                                                            'year': timezone.localdate().year})
