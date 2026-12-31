from django.conf import settings
from django.core.cache import cache


def _main_url(request):
    from .seo import main_site_url
    try:
        return main_site_url(request)
    except Exception:                                  # noqa: BLE001 — অদ্ভুত Host-এ পাতা যেন না ভাঙে
        return ''


def site_info(request):
    """পাবলিক পেইজের footer, যোগাযোগ আর নীতিমালায় ব্যবসার তথ্য (settings / env থেকে)।"""
    from .company import bn_date, company_context
    updated = settings.POLICY_UPDATED_ON
    whatsapp = ''.join(ch for ch in settings.SUPPORT_WHATSAPP if ch.isdigit())
    phone = settings.SUPPORT_PHONE
    return {
        'company': company_context(),
        'site': {
            'name': settings.SITE_NAME,
            'url': _main_url(request),          # https://sellpunch.com — canonical আর og:url-এর জন্য
            'name_bn': getattr(settings, 'SITE_NAME_BN', ''),
            'phone': phone,
            'phone_tel': ('+' if phone.strip().startswith('+') else '') + ''.join(ch for ch in phone if ch.isdigit()),
            'email': settings.SUPPORT_EMAIL,
            'info_email': getattr(settings, 'INFO_EMAIL', ''),
            'refund_email': getattr(settings, 'REFUND_EMAIL', ''),
            'whatsapp_url': f'https://wa.me/{whatsapp}' if whatsapp else '',
            'legal_name': settings.BUSINESS_LEGAL_NAME,
            'address': settings.BUSINESS_ADDRESS,
            'facebook_url': settings.FACEBOOK_PAGE_URL,
            'policy_updated_on': bn_date(updated),
            'policy_updated_on_en': f'{updated.day} {updated:%B %Y}',
            'store_domain': settings.STORE_BASE_DOMAIN or 'sellpunch.com',
            'fb_domain_verification': getattr(settings, 'FACEBOOK_DOMAIN_VERIFICATION', ''),
        }
    }


def facebook_login(request):
    """
    Django Admin-এ Facebook Social App যোগ করা থাকলে তবেই
    লগইন/সাইনআপ পেইজে "Facebook দিয়ে লগইন" বাটন দেখাবে।
    প্রতিটা পেইজে ডেটাবেসে না যেতে ফলাফল ১ মিনিট মনে রাখা হয়।
    """
    def _check():
        from allauth.socialaccount.models import SocialApp
        return SocialApp.objects.filter(provider='facebook').exists()

    try:
        enabled = cache.get_or_set('facebook_login_enabled', _check, 60)
    except Exception:
        enabled = False
    return {'facebook_login_enabled': enabled}


def plan_info(request):
    """ড্যাশবোর্ডের পেইজগুলোতে প্যাকেজের লিমিট দেখানোর জন্য: plan.facebook, plan.products, plan.staff ইত্যাদি।"""
    user = getattr(request, 'user', None)
    shop = getattr(user, 'shop', None) if user is not None and user.is_authenticated else None
    if shop is None:
        return {}
    from django.utils import timezone
    from .plans import TRIAL_PLAN, effective_plan, is_locked, limits_for, plan_label, subscription_end
    from .models import Order, ProductReview
    limits = limits_for(shop)
    plan_key = effective_plan(shop)
    end = subscription_end(shop)
    ends_in = (end - timezone.localdate()).days if end else None
    from .plans import show_facebook_menu
    facebook_menu = show_facebook_menu(shop)
    waiting = 0
    if facebook_menu:
        from .models import MessengerContact
        waiting = MessengerContact.objects.filter(shop=shop, waiting_since__isnull=False).count()
    from .guides import guide_for_page
    from .seo import main_site_url
    from django.urls import reverse
    base = main_site_url(request)
    page_guide = guide_for_page(request.path, request.GET.get('tab', ''))
    # "AI-কে জিজ্ঞেস করুন" (store/partials/ai_help.html): AI যেন SellPunch-এর আসল গাইড পড়ে উত্তর দেয়
    ai_help = {
        'guide_title': page_guide['title'] if page_guide else '',
        'guide_url': f"{base}{reverse('guide_detail', args=[page_guide['slug']])}" if page_guide else '',
        'fix_url': f"{base}{reverse('guide_detail', args=['troubleshooting'])}",
        'all_url': f"{base}{reverse('site_llms_full')}",
        'contact_url': f"{base}{reverse('contact')}",
        'base': base,
    }
    return {'ai_help': ai_help,
            'pending_reviews': ProductReview.objects.filter(shop=shop, is_approved=False).count(),
            'messenger_waiting': waiting,      # Messenger-এ দোকানের মানুষের উত্তরের অপেক্ষায়
            'facebook_menu': facebook_menu,    # "Facebook বট" মেনু — Meta অনুমোদনের পরে (plans.show_facebook_menu)
            # সাইডবারে লাল সংখ্যা: ওয়েবসাইটের যে অর্ডারগুলো এখনো "নতুন" (দেখা/কনফার্ম হয়নি)
            'pending_web_orders': Order.objects.filter(shop=shop, source='storefront', status='Pending').count(),
            'plan': {
        'key': plan_key,
        'label': plan_label(shop),
        'is_trial': plan_key == TRIAL_PLAN,
        'locked': is_locked(shop),
        # মেয়াদ ৩ দিনের মধ্যে শেষ — মালিককে উপরে মনে করানো (শেষ হলে ড্যাশবোর্ড লক হয়, store/plans.py)
        'ends_in': ends_in,
        'ending_soon': ends_in is not None and 0 <= ends_in <= 3 and not shop.is_demo,
        'products': limits['products'],
        'staff': limits['staff'],
        'facebook': limits['facebook'],
        'custom_domain': limits['custom_domain'],
    }}


HQ_ACTIVE = {
    'master_dashboard': 'dashboard', 'manage_shops': 'shops', 'hq_shop': 'shops', 'all_users': 'users',
    'master_billing': 'payments', 'master_settlements': 'settlements', 'hq_sms': 'sms', 'hq_notices': 'notices',
    'hq_activity': 'activity', 'master_settings': 'settings',
    'hq_affiliates': 'affiliates', 'hq_affiliate': 'affiliates', 'hq_onboarding': 'onboarding',
    'hq_emails': 'email', 'hq_email_new': 'email', 'hq_email': 'email',
}


def hq(request):
    """
    Master HQ-র মেনুর সংখ্যা; সেলারের পাতায় "Master HQ-তে ফিরুন" ব্যানার (সুপারইউজার ঢুকে থাকলে)
    আর প্ল্যাটফর্ম নোটিশ (lazy — যে পাতা দেখায় শুধু সেখানেই ডাটাবেসে যায়)।
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    from . import hq as rules
    data = {}
    if user.is_superuser:
        if request.path.startswith('/saas-master/'):
            match = getattr(request, 'resolver_match', None)
            data['hq_nav'] = rules.nav_counts
            data['active'] = HQ_ACTIVE.get(getattr(match, 'url_name', ''), '')
        return data
    impersonator = rules.impersonation(request)
    if impersonator:
        data['hq_impersonator'] = impersonator
    shop = getattr(user, 'shop', None)
    if shop is not None:
        data['platform_notices'] = lambda: rules.notices_for(shop)
        # আগের সাইনআপে ইমেইল নেওয়া হতো না — মালিককে একবার মনে করানো (বন্ধ করা যায়)
        data['ask_email'] = (not shop.owner_email and not shop.is_demo and shop.user_id == user.pk
                             and not request.path.startswith('/verify/'))
    return data
