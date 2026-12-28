"""Google যে ঠিকানা GET করে অদ্ভুত 4xx (405, 400, 422…) পায়, সেটা robots.txt-এ বন্ধ থাকতেই হবে।

পাতার JS-এ লেখা POST-এর ঠিকানা (কুপন, লাইভের claim/wait/leave) Google তুলে নিয়ে GET করে 405 পেত, আর Search Console
"Blocked due to other 4xx issue" মেইল পাঠাত। এই টেস্ট প্রতিটা রুট বেনামে GET করে দেখে — নতুন রুট যোগ হলেও ধরা পড়বে।
"""
import re
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver

from .models import Product, Shop

# এগুলোর নিজের আলাদা কারণ আছে Search Console-এ (404 = Not found, 401/403 = নিজস্ব), "other 4xx" না
OWN_REASON = {401, 403, 404}


def _routes(patterns, prefix=''):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _routes(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern), p.name


def _fill(route, product_id):
    path = '/' + route
    path = path.replace('<int:product_id>', str(product_id))
    path = re.sub(r'<int:[a-z_]+>', '1', path)
    path = re.sub(r'<(?:str|slug|path):[a-z_]+>', 'x', path)
    return path


def _blocked(robots, path):
    """Google-র নিয়মে: সবচেয়ে লম্বা মেলা নিয়ম জেতে, সমান হলে Allow; * যেকোনো কিছু, শেষে $ মানে শেষ।"""
    best_len, allowed = -1, True
    for line in robots.splitlines():
        if ':' not in line:
            continue
        key, rule = (part.strip() for part in line.split(':', 1))
        if key.lower() not in ('allow', 'disallow') or not rule:
            continue
        pattern = re.escape(rule).replace(r'\*', '.*')
        if pattern.endswith(r'\$'):
            pattern = pattern[:-2] + '$'
        if re.match(pattern, path):
            is_allow = key.lower() == 'allow'
            if len(rule) > best_len or (len(rule) == best_len and is_allow):
                best_len, allowed = len(rule), is_allow
    return not allowed


class RobotsCoverPostOnlyUrlsTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(phone_number='01711111111', password='Test-pass-123')
        self.shop = Shop.objects.create(user=user, name='Crawl Shop', phone='01711111111', address='Dhaka',
                                        slug='crawlshop')
        self.product = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('500'), cost_price=300,
                                              stock_quantity=10)

    def _status(self, path, host):
        try:
            return self.client.get(path, HTTP_HOST=host, secure=True).status_code
        except Exception:  # কোনো ভিউ বেনামে GET-এ ভাঙলে সেটা অন্য টেস্টের কাজ
            return None

    def test_every_odd_4xx_is_blocked_in_robots(self):
        with self.settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['*']):
            main_robots = self.client.get('/robots.txt', HTTP_HOST='sellpunch.com', secure=True).content.decode()
            shop_robots = self.client.get('/robots.txt', HTTP_HOST='crawlshop.sellpunch.com',
                                          secure=True).content.decode()
            open_paths = []
            for route, name in _routes(get_resolver().url_patterns):
                if '(' in route or '^' in route:
                    continue
                if route.startswith('shop/<slug:shop_slug>/'):
                    rest = _fill(route[len('shop/<slug:shop_slug>/'):], self.product.id)
                    checks = [('crawlshop.sellpunch.com', rest, shop_robots),
                              ('sellpunch.com', '/shop/crawlshop' + rest, main_robots)]
                else:
                    checks = [('sellpunch.com', _fill(route, self.product.id), main_robots)]
                for host, path, robots in checks:
                    code = self._status(path, host)
                    if code and 400 <= code < 500 and code not in OWN_REASON and not _blocked(robots, path):
                        open_paths.append(f'{code} {host}{path} ({name})')
        self.assertEqual(open_paths, [], 'GET-এ 4xx দেয় কিন্তু robots.txt-এ বন্ধ না — SHOP_PRIVATE_PATHS বা '
                                         'MAIN_PRIVATE_PATHS-এ (store/seo.py) যোগ করুন')

    def test_public_pages_stay_open(self):
        with self.settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['*']):
            main_robots = self.client.get('/robots.txt', HTTP_HOST='sellpunch.com', secure=True).content.decode()
            shop_robots = self.client.get('/robots.txt', HTTP_HOST='crawlshop.sellpunch.com',
                                          secure=True).content.decode()
        for path in ('/', '/en/', '/payment-gateway-without-trade-license/', '/blog/', '/guide/', '/features/',
                     '/accounts/signup/', '/shop/crawlshop/', f'/shop/crawlshop/product/{self.product.id}/'):
            self.assertFalse(_blocked(main_robots, path), path)
        for path in ('/', f'/product/{self.product.id}/', '/checkout/', '/track/', '/live/', '/category/1/'):
            self.assertFalse(_blocked(shop_robots, path), path)
        for path in ('/coupon/', '/live/claim/', '/live/wait/', '/live/leave/', '/place-order/'):
            self.assertTrue(_blocked(shop_robots, path), path)
            self.assertTrue(_blocked(main_robots, '/shop/crawlshop' + path), path)
