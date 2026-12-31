"""কে কোথা থেকে এলো (store/first_touch.py) আর Master HQ → নতুন সেলার: কে কোথায় (store/hq_onboarding.py)।"""
import datetime
from decimal import Decimal
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import first_touch, hq, hq_onboarding
from .models import Banner, Customer, HQAuditLog, OnlinePayment, Order, PageView, Product, Shop

User = get_user_model()


def make_shop(phone='01711111111', slug='karimshop', days_ago=0, **fields):
    user = User.objects.create_user(phone_number=phone, password='Test-pass-123')
    shop = Shop.objects.create(user=user, name=f'Shop {slug}', slug=slug, phone=phone, **fields)
    if days_ago:
        Shop.objects.filter(pk=shop.pk).update(created_at=timezone.now() - datetime.timedelta(days=days_ago))
        shop.refresh_from_db()
    return shop


def add_product(shop, name='Panjabi', days_ago=0):
    product = Product.objects.create(shop=shop, name=name, price=Decimal('500'), stock_quantity=5)
    if days_ago:
        Product.objects.filter(pk=product.pk).update(created_at=timezone.now() - datetime.timedelta(days=days_ago))
    return product


def add_order(shop, source='storefront', days_ago=0):
    customer, _ = Customer.objects.get_or_create(shop=shop, phone='01812345678',
                                                 defaults={'name': 'Kashem', 'address': 'Dhaka'})
    order = Order.objects.create(shop=shop, customer=customer, source=source, total_amount=Decimal('600'))
    if days_ago:
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - datetime.timedelta(days=days_ago))
    return order


class FirstTouchParseTests(TestCase):
    def test_parse_cleans_and_limits(self):
        data = first_touch.parse('www.Google.com|chatgpt.com|/blog/online-income-korar-upay/|2026-12-31')
        self.assertEqual(data, {'ref': 'google.com', 'utm': 'chatgpt.com',
                                'landing': '/blog/online-income-korar-upay/',
                                'first_seen': datetime.date(2026, 12, 31)})
        encoded = first_touch.parse(quote('facebook.com||/|2026-12-30', safe=''))      # পুরোটা একবারে এনকোড
        self.assertEqual(encoded['ref'], 'facebook.com')
        bad = first_touch.parse('evil host/<script>||//evil.com/x|not-a-date')
        self.assertIsNone(bad)          # সব বাদ পড়লে কিছুই রাখা হয় না
        odd = first_touch.parse('google.com|x"y|//evil.com|bad')
        self.assertEqual((odd['ref'], odd['utm'], odd['landing'], odd['first_seen']), ('google.com', 'xy', '', None))
        self.assertIsNone(first_touch.parse(''))
        self.assertIsNone(first_touch.parse('|||'))

    @override_settings(STORE_BASE_DOMAIN='sellpunch.com')
    def test_labels(self):
        label = first_touch.label
        self.assertEqual(label('google.com'), 'Google')
        self.assertEqual(label('l.facebook.com'), 'Facebook')
        self.assertEqual(label('m.facebook.com', 'chatgpt.com'), 'ChatGPT')      # utm আগে
        self.assertEqual(label('', 'fb'), 'Facebook')
        self.assertEqual(label('', 'google_ads'), 'Google বিজ্ঞাপন')
        self.assertEqual(label('t.co'), 'X (Twitter)')
        self.assertEqual(label('about.com'), 'about.com')                         # "t.co" ভেতরে থাকলেও না
        self.assertEqual(label('kajertool.com'), 'কাজের টুল')
        self.assertEqual(label('www.edumi.bd'.replace('www.', '')), 'Edumi')
        self.assertEqual(label('sellpunch.com'), 'SellPunch-এর নিজের সাইট')
        self.assertEqual(label('rahimstore.sellpunch.com'), 'একটা দোকানের ওয়েবসাইট (rahimstore.sellpunch.com)')
        self.assertEqual(label('', 'boishakhi'), 'প্রচার: boishakhi')
        self.assertEqual(label('', ''), 'সরাসরি / জানা নেই')
        self.assertEqual(first_touch.landing_label('/'), 'হোমপেজ')
        self.assertEqual(first_touch.landing_label('/blog/x/'), '/blog/x/')


class FirstTouchSignupTests(TestCase):
    def setUp(self):
        cache.clear()

    def _signup(self, subdomain='newshop', phone='01712345678'):
        return self.client.post(reverse('signup'), {
            'shop_name': 'New Shop', 'subdomain': subdomain, 'phone': phone, 'email': f'{subdomain}@example.com',
            'password': 'secret12', 'password2': 'secret12', 'website': ''})

    def test_cookie_script_is_on_main_site_pages(self):
        for url in (reverse('landing_page'), reverse('signup'), reverse('affiliate_program'), reverse('privacy_policy')):
            self.assertIn("sp_first=", self.client.get(url).content.decode(), url)

    def test_shop_website_has_no_cookie_script(self):
        shop = make_shop()
        add_product(shop)
        page = self.client.get(reverse('storefront_home', args=[shop.slug])).content.decode()
        self.assertNotIn('sp_first', page)

    def test_signup_keeps_where_the_seller_came_from(self):
        self.client.cookies[first_touch.COOKIE] = quote('google.com|chatgpt.com|/blog/x/|2026-12-20', safe='|')
        response = self._signup()
        self.assertRedirects(response, reverse('contact_verify'), fetch_redirect_response=False)
        shop = Shop.objects.get(slug='newshop')
        self.assertEqual((shop.signup_ref, shop.signup_utm, shop.signup_landing), ('google.com', 'chatgpt.com', '/blog/x/'))
        self.assertEqual(shop.signup_first_seen, datetime.date(2026, 12, 20))
        self.assertEqual(first_touch.shop_label(shop), 'ChatGPT')

    def test_signup_without_or_with_broken_cookie_still_works(self):
        self._signup()
        shop = Shop.objects.get(slug='newshop')
        self.assertEqual((shop.signup_ref, shop.signup_utm, shop.signup_landing, shop.signup_first_seen), ('', '', '', None))
        self.assertEqual(first_touch.shop_label(shop), '')
        self.client.logout()
        self.client.cookies[first_touch.COOKIE] = '%%%<>'
        self._signup(subdomain='secondshop', phone='01712345679')
        self.assertEqual(Shop.objects.get(slug='secondshop').signup_ref, '')

    def test_google_or_facebook_login_path_also_keeps_it(self):
        user = User.objects.create_user(phone_number='01733333333', password='x' * 8)
        self.client.force_login(user)
        self.client.cookies[first_touch.COOKIE] = 'm.facebook.com||/|2026-12-31'
        self.client.post(reverse('setup_shop'), {'shop_name': 'FB Shop', 'subdomain': 'fbshop'})
        self.assertEqual(Shop.objects.get(slug='fbshop').signup_ref, 'm.facebook.com')


class OnboardingPageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')
        self.client.force_login(self.admin)
        self.url = reverse('hq_onboarding')
        # চার ধাপের চারটা দোকান, একটা ডেমো আর একটা পুরনো (৩০ দিনের বাইরে)
        self.empty = make_shop('01711111111', 'emptyshop', signup_ref='google.com', signup_landing='/blog/x/')
        self.listed = make_shop('01711111112', 'listedshop', signup_utm='chatgpt.com')
        add_product(self.listed)
        self.quiet = make_shop('01711111113', 'quietshop', days_ago=20)
        add_product(self.quiet, days_ago=20)
        add_order(self.quiet, days_ago=15)
        self.busy = make_shop('01711111114', 'busyshop', days_ago=5, signup_ref='l.facebook.com')
        add_product(self.busy, days_ago=5)
        add_order(self.busy, source='pos')
        add_order(self.busy, source='storefront')
        PageView.objects.create(shop=self.busy)
        Banner.objects.create(shop=self.busy, image='banners/x.jpg')
        OnlinePayment.objects.create(shop=self.busy, kind='plan', plan_name='Premium', days=30, amount=Decimal('999'),
                                     invoice_number='SS-busy-1', environment='live', status='Completed')
        self.demo = make_shop('01711111115', 'demoshop')
        Shop.objects.filter(pk=self.demo.pk).update(is_demo=True)
        self.old = make_shop('01711111116', 'oldshop', days_ago=45)

    def test_only_superuser(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        seller = User.objects.get(phone_number='01711111111')
        self.client.force_login(seller)
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_stages_funnel_and_sources(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        names = [row['shop'].slug for row in response.context['rows']]
        self.assertEqual(set(names), {'emptyshop', 'listedshop', 'quietshop', 'busyshop'})   # ডেমো আর পুরনোটা নেই
        stages = {row['shop'].slug: row['p']['stage'] for row in response.context['rows']}
        self.assertEqual(stages, {'emptyshop': 'product', 'listedshop': 'order', 'quietshop': 'quiet', 'busyshop': 'active'})
        funnel = [step['n'] for step in response.context['funnel']]
        self.assertEqual(funnel, [4, 3, 2, 2, 1])     # listed আজ প্রোডাক্ট তুলেছে — সেটাও গত ৭ দিনের কাজ
        busy = next(row['p'] for row in response.context['rows'] if row['shop'].slug == 'busyshop')
        self.assertEqual((busy['orders'], busy['web_orders'], busy['visits']), (2, 1, 1))
        self.assertTrue(busy['banner'] and busy['paid'])
        sources = {s['name']: s['n'] for s in response.context['source_counts']}
        self.assertEqual(sources, {'Google': 1, 'ChatGPT': 1, 'Facebook': 1, 'জানা নেই': 1})
        self.assertEqual(response.context['landing_counts'], [('/blog/x/', 1)])
        self.assertIn('প্রোডাক্ট তোলা বাকি', page)
        self.assertIn('প্রথম পাতা /blog/x/', page)
        self.assertIn('টাকা দিয়েছে', page)
        # WhatsApp-এ ধাপ অনুযায়ী লেখা বার্তা, বাংলাদেশের নম্বরে
        empty = next(row['p'] for row in response.context['rows'] if row['shop'].slug == 'emptyshop')
        self.assertTrue(empty['wa_url'].startswith('https://wa.me/8801711111111?text='))
        self.assertIn(quote('প্রোডাক্ট তুলতে'), empty['wa_url'])

    def test_wider_range_and_filters(self):
        response = self.client.get(self.url, {'range': '90'})
        self.assertIn('oldshop', [row['shop'].slug for row in response.context['rows']])
        response = self.client.get(self.url, {'stage': 'order'})
        self.assertEqual([row['shop'].slug for row in response.context['rows']], ['listedshop'])
        response = self.client.get(self.url, {'src': 'Google'})
        self.assertEqual([row['shop'].slug for row in response.context['rows']], ['emptyshop'])
        Shop.objects.filter(pk=self.empty.pk).update(hq_contacted_at=timezone.now())
        response = self.client.get(self.url, {'contacted': 'no'})
        self.assertNotIn('emptyshop', [row['shop'].slug for row in response.context['rows']])
        self.assertEqual(response.context['waiting'], 2)        # listed আর quiet (busy চালু, empty যোগাযোগ হয়েছে)

    def test_mark_contacted_keeps_note_on_top_and_logs(self):
        Shop.objects.filter(pk=self.empty.pk).update(hq_note='পুরনো নোট')
        response = self.client.post(reverse('hq_onboarding_contacted', args=[self.empty.pk]),
                                    {'note': '  কাল   প্রোডাক্ট তুলবে ', 'back': self.url + '?range=7'})
        self.assertRedirects(response, self.url + f'?range=7#shop-{self.empty.pk}', fetch_redirect_response=False)
        self.empty.refresh_from_db()
        self.assertIsNotNone(self.empty.hq_contacted_at)
        first, second = self.empty.hq_note.splitlines()
        self.assertTrue(first.endswith(': কাল প্রোডাক্ট তুলবে'))
        self.assertEqual(second, 'পুরনো নোট')
        self.assertTrue(HQAuditLog.objects.filter(action='onboard_contact', shop=self.empty).exists())
        page = self.client.get(self.url).content.decode()
        self.assertIn('কাল প্রোডাক্ট তুলবে', page)
        self.assertIn('শেষ যোগাযোগ', page)

    def test_mark_contacted_without_note_and_unsafe_back(self):
        response = self.client.post(reverse('hq_onboarding_contacted', args=[self.listed.pk]),
                                    {'note': '', 'back': 'https://evil.example/'})
        self.assertRedirects(response, self.url + f'#shop-{self.listed.pk}', fetch_redirect_response=False)
        self.listed.refresh_from_db()
        self.assertEqual(self.listed.hq_note, '')
        self.assertEqual(self.client.get(reverse('hq_onboarding_contacted', args=[self.listed.pk])).status_code, 405)

    def test_menu_count_and_shop_page(self):
        self.assertEqual(hq.new_shops_waiting(), 3)            # গত ৭ দিনে: empty, listed, busy (ডেমো বাদ)
        page = self.client.get(reverse('master_dashboard')).content.decode()
        self.assertIn('নতুন সেলার: কে কোথায়', page)
        detail = self.client.get(reverse('hq_shop', args=[self.empty.pk])).content.decode()
        self.assertIn('প্রথমবার: Google', detail)
        self.assertIn('/blog/x/', detail)

    def test_queries_do_not_grow_with_shops(self):
        self.client.get(self.url)          # প্রথম চাপে সেটিংস ইত্যাদি ক্যাশে ওঠে
        with CaptureQueriesContext(connection) as few:
            self.client.get(self.url)
        for n in range(6):
            shop = make_shop(f'0172000000{n}', f'more{n}')
            add_product(shop)
            add_order(shop)
        with CaptureQueriesContext(connection) as many:
            self.client.get(self.url)
        self.assertEqual(len(few), len(many))


class TailRedirectTests(TestCase):
    """অন্য সাইটের ভুল লিংক (.../-1) আসল পাতায় 301 — Search Console-এর 404 (৩১ ডিসেম্বর ২০২৬)।"""

    def test_extra_tail_goes_to_the_real_page(self):
        cases = {
            '/en/blog/ecommerce-website-price-bangladesh/-1': '/en/blog/ecommerce-website-price-bangladesh/',
            '/blog/ecommerce-website-price-bangladesh/abc/def/': '/blog/ecommerce-website-price-bangladesh/',
            '/guide/getting-started/-1': '/guide/getting-started/',
            '/features/online-shop/x': '/features/online-shop/',
            '/en/features/online-shop/-1': '/en/features/online-shop/',
        }
        for old, new in cases.items():
            response = self.client.get(old)
            self.assertEqual(response.status_code, 301, old)
            self.assertEqual(response['Location'], new, old)
            self.assertEqual(self.client.get(new).status_code, 200, new)

    def test_unknown_page_stays_404(self):
        for url in ('/en/blog/no-such-post/-1', '/guide/no-such-guide/x', '/features/nope/-1', '/for/nope/1'):
            self.assertEqual(self.client.get(url).status_code, 404, url)
