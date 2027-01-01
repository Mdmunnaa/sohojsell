# ============================================================
# SellPunch — দোকানের সাবডোমেইন / নিজের ডোমেইন
# ============================================================
# কীভাবে কাজ করে (STORE_BASE_DOMAIN = sellpunch.com ধরে):
# 1. munnafashion.sellpunch.com/product/5/ → ভেতরে /shop/munnafashion/product/5/ চালানো হয়,
#    কিন্তু ব্রাউজারে ছোট ঠিকানাটাই থাকে।
# 2. www.munnashop.com (Premium-এর নিজের ডোমেইন) → একইভাবে সেই দোকান।
# 3. মূল সাইটে পুরনো /shop/munnafashion/... লিংকে ঢুকলে সাবডোমেইনে পাঠিয়ে দেয়,
#    তাই আগে Facebook-এ শেয়ার করা লিংকও কাজ করে।
# 4. বাকি সব (ড্যাশবোর্ড, ল্যান্ডিং পেইজ) আগের মতো।
# ============================================================
import re

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponsePermanentRedirect, HttpResponseRedirect
from django.shortcuts import redirect, render

from .links import live_domain
from .models import Shop

# দোকানের সাইটেও এগুলো মূল অ্যাপ থেকে আসবে
PASSTHROUGH_PREFIXES = ('/static/', '/media/', '/favicon.ico')     # robots.txt দোকানের নিজের (store/seo.py)
OLD_SHOP_PATH_RE = re.compile(r'^/shop/(?P<slug>[a-z0-9-]+)(?P<rest>/.*)?$')
# এই সাবডোমেইনগুলো দোকান না, মূল সাইট হিসেবেই চলবে
MAIN_SUBDOMAINS = {'www', 'cf'}   # cf.sellpunch.com: Cloudflare-এ সরাসরি ঢোকার ঠিকানা, সবসময় মূল সাইট


def _with_query(request, path):
    query = request.META.get('QUERY_STRING', '')
    return f'{path}?{query}' if query else path


# নিজের ডোমেইনে পাঠানো ৩০১ (Google-এর জন্য স্থায়ী), কিন্তু ব্রাউজার মনে রাখে মাত্র ১ ঘণ্টা। Cache-Control ছাড়া ব্রাউজার ৩০১
# চিরকাল মনে রাখে — সেলার পরে ডোমেইন সরালে বা বদলালে আগের কাস্টমাররা পুরনো ডোমেইনেই যেতে থাকত, দোকান খুলত না।
OWN_DOMAIN_REDIRECT_SECONDS = 3600


def _to_own_domain(url):
    response = HttpResponsePermanentRedirect(url)
    response['Cache-Control'] = f'max-age={OWN_DOMAIN_REDIRECT_SECONDS}'
    return response

class ShopSubdomainMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.storefront_shop_id = None
        host = request.get_host().split(':')[0].lower()
        base = getattr(settings, 'STORE_BASE_DOMAIN', '')

        # www.sellpunch.com → sellpunch.com (৩০১): Google দুটোকে আলাদা পাতা গুনছিল (Search Console-এ দুটোই আসত)
        if base and host == 'www.' + base and host != getattr(settings, 'PRIMARY_HOST', None):
            return HttpResponsePermanentRedirect(f'https://{base}' + _with_query(request, request.path))

        # মূল সাইট (PRIMARY_HOST, যেমন cf.sellpunch.com) কখনো দোকান না
        if base and host.endswith('.' + base) and host != getattr(settings, 'PRIMARY_HOST', None):
            sub = host[:-(len(base) + 1)]
            if sub not in MAIN_SUBDOMAINS and '.' not in sub:
                shop = Shop.objects.filter(slug=sub).only('id', 'slug', 'custom_domain', 'custom_domain_status',
                                                          'subscription_plan').first()
                if shop is None:
                    return render(request, 'store/storefront/not_found.html',
                                  {'subdomain': sub, 'main_url': f'https://{base}/'}, status=404)
                own = live_domain(shop)
                if own and request.method in ('GET', 'HEAD') and not request.path_info.startswith(PASSTHROUGH_PREFIXES):
                    # নিজের ডোমেইন চালু: পাতাগুলো একটাই ঠিকানায় (Google-এ দুই কপি না), পুরনো লিংকও কাজ করে
                    return _to_own_domain(f'https://{own}' + _with_query(request, request.path))
                return self._serve_shop(request, shop)
        elif self._may_be_custom_domain(host, base):
            bare = host[4:] if host.startswith('www.') else host
            shop = Shop.objects.filter(custom_domain__in=[bare, f'www.{bare}']).first()
            if shop is not None:
                own = live_domain(shop)
                if own and own != host and request.method in ('GET', 'HEAD'):
                    # www ছাড়া/সহ অন্য রূপে এলে সেলার যেটা লাগিয়েছেন সেখানে
                    return _to_own_domain(f'https://{own}' + _with_query(request, request.path))
                if own:
                    return self._serve_shop(request, shop)
                # এখনো চালু হয়নি, বা প্যাকেজে নিজের ডোমেইন নেই → সাবডোমেইনে
                return HttpResponseRedirect(shop.storefront_url)
            # অজানা ডোমেইন (ALLOWED_HOSTS='*' বলে এখানে আসে) — মূল সাইট দেখানো যাবে না
            return render(request, 'store/storefront/not_found.html',
                          {'subdomain': host, 'main_url': f'https://{base}/' if base else '/'}, status=404)
        elif base and request.method in ('GET', 'HEAD'):
            redirect_response = self._redirect_old_shop_link(request, base)
            if redirect_response is not None:
                return redirect_response

        return self.get_response(request)

    @staticmethod
    def _may_be_custom_domain(host, base):
        if '.' not in host or host in ('localhost', '127.0.0.1', 'testserver'):
            return False
        if base and host in (base, f'www.{base}'):
            return False
        if host in (getattr(settings, 'RENDER_EXTERNAL_HOSTNAME', None), getattr(settings, 'PRIMARY_HOST', None)):
            return False
        if host.endswith(('.onrender.com', '.workers.dev')):
            return False
        return not any(host == d or host.endswith('.' + d) for d in ('sellpunch.com', 'sohojsell.com'))

    def _serve_shop(self, request, shop):
        request.storefront_shop_id = shop.pk
        path = request.path_info
        if path.startswith(PASSTHROUGH_PREFIXES):
            return self.get_response(request)

        prefix = f'/shop/{shop.slug}'
        if path == prefix or path.startswith(prefix + '/'):
            if request.method in ('GET', 'HEAD'):
                # সাবডোমেইনেও পুরনো ধাঁচের লিংক এলে ছোট ঠিকানায়
                return HttpResponsePermanentRedirect(_with_query(request, path[len(prefix):] or '/'))
        else:
            new_path = prefix + path
            request.path_info = new_path
            request.META['PATH_INFO'] = new_path
        return self.get_response(request)

    @staticmethod
    def _redirect_old_shop_link(request, base):
        match = OLD_SHOP_PATH_RE.match(request.path_info)
        if not match:
            return None
        slug = match.group('slug')
        if not Shop.objects.filter(slug=slug).exists():
            return None
        # ঠিকানা বদলানো যেতে পারে তাই স্থায়ী (301) না, সাধারণ redirect
        return HttpResponseRedirect(_with_query(request, f"https://{slug}.{base}{match.group('rest') or '/'}"))


# দোকানের ড্যাশবোর্ডের পাতা — দোকান (বা স্টাফ হিসেবে কোনো দোকান) ছাড়া খোলে না
SHOP_ONLY_PREFIXES = (
    '/pos/', '/dues/', '/products/', '/categories/', '/barcodes/', '/purchases/', '/suppliers/', '/orders/', '/order/',
    '/online-orders/', '/invoice/', '/courier/', '/offers/', '/reviews/', '/landing/', '/messenger/', '/customers/',
    '/sms/', '/reports/', '/expenses/', '/settings/', '/staff/', '/banners/', '/billing/', '/website/', '/settlement/',
    '/live-sale/',
)
# এগুলো /billing/-এর নিচে হলেও HQ-র কাজ (পেমেন্ট অনুমোদন)
HQ_PATHS_UNDER_SHOP = ('/billing/approve/', '/billing/reject/')


class StaffAccessMiddleware:
    """
    স্টাফদের ডাইনামিক শপ এক্সেস এবং পারমিশন চেকার (Security Wall)
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if hasattr(request, 'user') and request.user.is_authenticated:
            if not hasattr(request.user, 'shop') and hasattr(request.user, 'staff_profile'):
                # স্টাফের শপকে মেইন শপ হিসেবে সেট করা।
                # `request.user.shop = shop` লেখা যাবে না: Django তখন উল্টো দিকটাও বদলায় (shop.user_id = স্টাফ),
                # আর পরে কোনো ফর্ম shop.save() করলে দোকানের মালিকানা স্টাফের নামে চলে যায়। তাই শুধু ক্যাশে বসানো হয়।
                request.user._state.fields_cache['shop'] = request.user.staff_profile.shop
                request.user.is_shop_staff = True

                # --- PERMISSION SECURITY CHECK ---
                staff = request.user.staff_profile
                path = request.path

                # কোন লিংকে কোন পারমিশন লাগবে তার লিস্ট
                restrictions = [
                    (('/pos/', '/dues/'), staff.can_use_pos, "POS আর বাকির খাতা"),
                    # আসল ঠিকানাগুলো: /barcodes/ (আগে '/barcode/' লেখা ছিল, মিলত না), /online-orders/,
                    # /order/create|edit|delete/, /invoice/ — আগে এগুলো পারমিশন ছাড়াই খোলা যেত
                    (('/products/', '/categories/', '/barcodes/', '/purchases/', '/suppliers/'),
                     staff.can_manage_products, "প্রোডাক্ট আর স্টক"),
                    (('/orders/', '/order/', '/online-orders/', '/invoice/', '/courier/', '/offers/', '/reviews/',
                      '/landing/', '/messenger/', '/live-sale/'),
                     staff.can_manage_orders, "অর্ডার"),
                    (('/customers/',), staff.can_manage_customers, "কাস্টমার"),
                    (('/sms/',), staff.can_send_sms, "SMS"),
                    (('/reports/', '/expenses/'), staff.can_view_reports, "রিপোর্ট আর খরচ"),
                    (('/settings/', '/staff/', '/banners/', '/billing/', '/website/', '/facebook/', '/settlement/'),
                     staff.can_manage_settings, "দোকানের সেটিংস"),
                ]

                # যদি লিংকে ঢোকার পারমিশন না থাকে, তবে ড্যাশবোর্ডে পাঠিয়ে দাও
                for paths, has_permission, feature_name in restrictions:
                    if any(path.startswith(p) for p in paths) and not has_permission:
                        messages.error(request, f'"{feature_name}" খোলার অনুমতি আপনার নেই। দরকার হলে দোকানের মালিককে বলুন।')
                        return redirect('dashboard')
            else:
                request.user.is_shop_staff = False
                # দোকান নেই এমন লগইন (Master HQ-এর অ্যাডমিন, বা সাইনআপের পর দোকান বানায়নি): দোকানের পাতায় আগে
                # 500 error হতো (request.user.shop নেই)। অ্যাডমিনকে HQ-তে, বাকিদের দোকান বানানোর পাতায় পাঠাই।
                path = request.path
                if (path.startswith(SHOP_ONLY_PREFIXES) and not path.startswith(HQ_PATHS_UNDER_SHOP)
                        and not hasattr(request.user, 'shop')):
                    return redirect('master_dashboard' if request.user.is_superuser else 'setup_shop')

        response = self.get_response(request)
        return response


class SecurityHeadersMiddleware:
    """
    Django নিজে যা দেয় না, এমন নিরাপত্তা-হেডার (securityheaders.com / Mozilla Observatory যা দেখে):
    - Permissions-Policy: ক্যামেরা শুধু নিজের সাইটে (বারকোড স্ক্যান), মাইক-লোকেশন-USB বন্ধ।
    - Content-Security-Policy: যা কিছু ভাঙে না শুধু সেটুকু — অন্য সাইট <base> বা plugin বসাতে পারবে না, http লিংক https-এ।
      (স্ক্রিপ্ট সীমিত করা হয়নি — দোকানের ওয়েবসাইটে পেমেন্ট, ভিডিও ইত্যাদির বাইরের স্ক্রিপ্ট আছে।)
    """
    PERMISSIONS = 'camera=(self), microphone=(), geolocation=(), usb=(), payment=(self)'
    CSP = "base-uri 'self'; object-src 'none'"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault('Permissions-Policy', self.PERMISSIONS)
        # https-এ থাকলেই http লিংক https করা — লোকাল http-তে করলে নিজের ফাইলই আটকে যায়
        csp = self.CSP + ('; upgrade-insecure-requests' if request.is_secure() else '')
        response.headers.setdefault('Content-Security-Policy', csp)
        return response


class SessionRefreshMiddleware:
    """
    লগইন ৩০ দিন থাকে, আর ব্যবহার করলে মেয়াদ আবার ৩০ দিন হয়। আগে এর জন্য প্রতিটা ক্লিকে সেশন ডাটাবেসে নতুন করে লেখা
    হতো (SESSION_SAVE_EVERY_REQUEST) — প্রতি পাতায় বাড়তি তিনটা প্রশ্ন। এখন দিনে একবার: সেদিনের প্রথম পাতায়।
    """
    KEY = '_fresh'

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        session = getattr(request, 'session', None)
        if session is not None and not session.is_empty():
            from django.utils import timezone
            today = timezone.localdate().isoformat()
            if session.get(self.KEY) != today:
                session[self.KEY] = today
        return response



class BadInputMiddleware:
    """ঠিকানার প্রশ্ন-অংশে NUL অক্ষর (%00) থাকলে 400 — PostgreSQL এটা নেয় না, খোঁজার পাতাগুলো ক্র্যাশ করত।"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        query = request.META.get('QUERY_STRING', '')
        if '%00' in query or '\x00' in query:
            from django.http import HttpResponseBadRequest
            return HttpResponseBadRequest('Bad request')
        return self.get_response(request)


class ServerTimingMiddleware:
    """
    প্রতিটা উত্তরে Server-Timing হেডার: পুরো পাতা কত মিলিসেকেন্ডে বানানো হলো, তার মধ্যে ডাটাবেসে কত সময় আর কয়টা প্রশ্ন।
    ব্রাউজারের DevTools → Network → Timing-এ দেখা যায়। লাইভে কোন পাতা ধীর আর কেন (ডাটাবেস দূরে, নাকি প্রশ্ন বেশি) —
    এটা না দেখে অনুমান করতে হতো। শুধু সংখ্যা যায়, কোনো প্রশ্ন বা তথ্য না।
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        import time

        from django.db import connection

        spent = {'ms': 0.0, 'count': 0}

        def timed(execute, sql, params, many, context):
            start = time.perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                spent['ms'] += (time.perf_counter() - start) * 1000
                spent['count'] += 1

        start = time.perf_counter()
        with connection.execute_wrapper(timed):
            response = self.get_response(request)
        total = (time.perf_counter() - start) * 1000
        response['Server-Timing'] = (f'app;dur={total:.0f}, '
                                     f'db;dur={spent["ms"]:.0f};desc="{spent["count"]} queries"')
        return response
