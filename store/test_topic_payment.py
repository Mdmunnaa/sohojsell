"""
"ট্রেড লাইসেন্স ছাড়া পেমেন্ট গেটওয়ে" পাতা (store/marketing_topics.py) — যা লেখা তা কোডের সাথে মেলে কিনা, আর পাতাটা
হোমপেজ, llms.txt আর ব্লগ থেকে খুঁজে পাওয়া যায় কিনা।
"""
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings

from . import shop_payments
from .models import Shop

SLUG = 'payment-gateway-without-trade-license'


class PaymentWithoutTradeLicensePageTests(TestCase):

    def test_claims_match_the_code(self):
        # পাতায় লেখা: ২.৫% ফি, ৭ দিন পর তোলা, কমপক্ষে ৳৫,০০০ — এগুলো বদলালে পাতার লেখাও বদলান
        self.assertEqual(shop_payments.fee_percent(), Decimal('2.5'))
        self.assertEqual(shop_payments.SETTLEMENT_HOLD_DAYS, 7)
        self.assertEqual(shop_payments.SETTLEMENT_MIN, Decimal('5000'))
        # "সব প্যাকেজে, ট্রায়ালেও": লাইভ গেটওয়েতে প্যাকেজ দেখে না
        from .payments import online_payment_available
        with mock.patch('store.paystation.is_configured', return_value=True), \
                mock.patch('store.paystation.current_environment', return_value='live'):
            for plan in ('Basic', 'Premium', 'Platinum', 'Trial'):
                self.assertTrue(online_payment_available(Shop(slug='x', subscription_plan=plan)), plan)

    def test_page_says_it_in_both_languages(self):
        bn = self.client.get(f'/{SLUG}/').content.decode()
        for text in ('ট্রেড লাইসেন্স ছাড়াই', '২.৫%', '৭ দিন', '৳৫,০০০', 'PayStation', 'বাংলাদেশ ব্যাংকের লাইসেন্সপ্রাপ্ত',
                     'Personal Retail Account', '"@type": "FAQPage"', 'class="mk-cmp"', 'landing/pay-phone.webp'):
            self.assertIn(text, bn)
        en = self.client.get(f'/en/{SLUG}/').content.decode()
        for text in ('without a trade license', '2.5%', '7 days', 'BDT 5,000', 'PayStation', 'licensed by Bangladesh Bank',
                     'landing/pay-phone-en.webp'):
            self.assertIn(text, en)

    @override_settings(STORE_BASE_DOMAIN='sellpunch.com')
    def test_found_from_home_llms_blog_and_guide(self):
        self.assertIn(f'href="/{SLUG}/"', self.client.get('/').content.decode())
        self.assertIn(f'href="/en/{SLUG}/"', self.client.get('/en/').content.decode())
        self.assertIn(f'/en/{SLUG}/', self.client.get('/llms.txt').content.decode())
        self.assertIn(f'href="/{SLUG}/"', self.client.get('/blog/online-business-shuru/').content.decode())
        self.assertIn(f'href="/en/{SLUG}/"', self.client.get('/en/blog/online-business-shuru/').content.decode())
        self.assertIn(f'href="/{SLUG}/"', self.client.get('/guide/online-payment/').content.decode())
        # পাতার নিচে "পড়ুন": এই খোঁজার সাথে মেলে এমন ব্লগের লেখা
        self.assertIn('/blog/online-business-shuru/', self.client.get(f'/{SLUG}/').content.decode())
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn(f'/{SLUG}/</loc>', sitemap)
        self.assertIn(f'/en/{SLUG}/</loc>', sitemap)
