"""
দিনে একবারের কাজ — Cloudflare Worker-এর cron ডাকে (cloudflare/src/index.ts → scheduled, সকাল ১০টা)।
গোপন CRON_SECRET (Worker আর কন্টেইনার দুজনেই একই Secret পায়) না মিললে পাতাটা নেই (404)।
Cloudflare ছাড়া অন্য কোথাও চালাতে: python manage.py due_reminders
"""
import hmac
import logging

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

logger = logging.getLogger(__name__)


def _check_secret(request):
    secret = getattr(settings, 'CRON_SECRET', '')
    if not secret or not hmac.compare_digest(secret.encode(), request.headers.get('X-Cron-Secret', '').encode()):
        raise Http404


@require_GET
def domain_ask(request):
    """
    Lightsail-এর Caddy (deploy/edge/Caddyfile, on_demand_tls → ask) নতুন ডোমেইনের SSL আনার আগে জিজ্ঞেস করে:
    ?key=<DOMAIN_PROXY_SECRET>&domain=www.rahim.com — কোনো দোকানের হলে 200, নইলে 404 (store/domains.py: edge_allows)।
    """
    from . import domains
    allowed = domains.edge_allows(request.GET.get('key', ''), request.GET.get('domain', ''))
    response = HttpResponse('ok' if allowed else 'no', status=200 if allowed else 404,
                            content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@require_POST
def cron_live(request):
    """৫ মিনিটে একবার: লাইভে আটকানোর সময় শেষ, অনলাইনের টাকা না আসা অর্ডার বাতিল, লাইনের পালা (store/live.py)।
    কেউ লাইভের পাতা খোলা না রাখলেও যেন পিস আটকে না থাকে।"""
    _check_secret(request)
    from . import hq_mail, live
    try:
        # HQ-র ইমেইল মাঝপথে আটকে থাকলে (সার্ভার রিস্টার্ট) বাকিগুলো আবার পাঠানো শুরু
        hq_mail.resume_stalled()
    except Exception:    # noqa: BLE001 — ইমেইলের সমস্যায় লাইভের কাজ থামবে না
        logger.exception('cron: HQ mail resume failed')
    try:
        return JsonResponse(live.sweep_all())
    except Exception as exc:    # noqa: BLE001
        logger.exception('live cron failed')
        return JsonResponse({'error': str(exc)[:200]}, status=500)


@csrf_exempt
@require_POST
def cron_daily(request):
    _check_secret(request)
    result = {}
    try:
        from . import dues
        sent = dues.run_auto_reminders()        # বাকির অটো-তাগাদা (যেসব দোকানে চালু)
        result['due_reminders'] = {'shops': len(sent), 'sms': sum(sent.values())}
    except Exception as exc:    # noqa: BLE001 — একটা কাজ আটকালেও উত্তর যাক, লগে কারণ থাকুক
        logger.exception('daily cron: due reminders failed')
        result['due_reminders'] = {'error': str(exc)[:200]}
    try:
        from . import retention
        # মেয়াদ শেষের পরদিন "ড্যাশবোর্ড বন্ধ" SMS, তারপর ৭/৩০/৬০/৮০তম দিনে মোছার সতর্কবার্তা (store/retention.py)
        result['expiry_warnings'] = retention.send_expiry_warnings()
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: expiry warnings failed')
        result['expiry_warnings'] = {'error': str(exc)[:200]}
    try:
        from django.core.management import call_command
        call_command('optimize_images', limit=200)   # পুরনো প্রোডাক্টের ছবি ছোট করা (দোকানের পাতা দ্রুত খোলে)
        result['optimize_images'] = 'ok'
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: optimize_images failed')
        result['optimize_images'] = str(exc)[:200]
    try:
        from . import messenger
        result['facebook_pages'] = messenger.refresh_pages()   # webhook-এর ঘটনা আর Messenger-এর সাজ আবার বসানো
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: facebook refresh failed')
        result['facebook_pages'] = str(exc)[:200]
    try:
        from . import domains
        result['domains'] = domains.refresh_all()   # নিজের ডোমেইন: নতুন চালু হলে, বা DNS সরে গেলে সেলারকে SMS
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: custom domain refresh failed')
        result['domains'] = str(exc)[:200]
    try:
        from . import views_import
        result['imports'] = views_import.daily_cleanup()      # থেমে যাওয়া ছবি আবার, পুরনো কাজ মোছা
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: import cleanup failed')
        result['imports'] = str(exc)[:200]
    try:
        from . import indexnow
        result['indexnow'] = indexnow.submit(request)   # পাতা বদলালে Bing-কে খবর (ChatGPT/Copilot Bing দেখে)
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: indexnow failed')
        result['indexnow'] = str(exc)[:200]
    try:
        from . import shop_payments
        result['unpaid_orders_cancelled'] = shop_payments.cancel_unpaid_orders()   # টাকা না দেওয়া অনলাইন অর্ডার, স্টক ফেরত
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: unpaid orders failed')
        result['unpaid_orders_cancelled'] = str(exc)[:200]
    try:
        result['cleanup'] = cleanup_old_rows()      # মেয়াদ শেষ সেশন আর পুরনো ভিজিটের সারি — ডাটাবেস যেন না ফোলে
    except Exception as exc:    # noqa: BLE001
        logger.exception('daily cron: cleanup failed')
        result['cleanup'] = str(exc)[:200]
    logger.info('daily cron: %s', result)
    return JsonResponse(result)


PAGE_VIEW_KEEP_DAYS = 90


def cleanup_old_rows():
    """মেয়াদ পেরোনো সেশন (ওয়েবসাইটের প্রতিটা ভিজিটর/বটের একটা করে জমে) আর ৯০ দিনের পুরনো ভিজিটের হিসাব মোছা।"""
    from datetime import timedelta
    from django.contrib.sessions.models import Session
    from django.utils import timezone
    from .models import PageView
    now = timezone.now()
    sessions, _ = Session.objects.filter(expire_date__lt=now).delete()
    views, _ = PageView.objects.filter(created_at__lt=now - timedelta(days=PAGE_VIEW_KEEP_DAYS)).delete()
    return {'sessions': sessions, 'page_views': views}
