"""
SellPunch টেস্ট: পাবলিক পেইজ, নীতিমালা, PayStation পেমেন্ট আর Facebook ডিসকানেক্ট।

চালানো: python manage.py test
PayStation-এর নেটওয়ার্ক কল নকল (mock) করা হয়েছে, তাই ইন্টারনেট লাগে না।
"""
import json
import re
import os
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import FacebookPageConnection, OnlinePayment, Order, OrderItem, PaymentRequest, Shop
from .payments import recheck_pending

User = get_user_model()


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)
        self.history = []

    def json(self):
        return self._payload


class FakePayStation:
    """requests.post-এর বদলে বসে: URL দেখে initiate / v1 / v2-এর উত্তর দেয়।"""

    def __init__(self):
        self.v1 = None   # dict(status, amount) অথবা None (= পাওয়া যায়নি)
        self.v2 = None   # dict(status, amount, invoice) অথবা None
        self.calls = []

    def __call__(self, url, *args, **kwargs):
        self.calls.append(url)
        if url.endswith('/initiate-payment'):
            return FakeResponse({'status_code': '200', 'payment_url': 'https://sandbox.paystation.com.bd/checkout/test'})
        if url.endswith('/v2/transaction-status'):
            if not self.v2:
                return FakeResponse({'status_code': '2001', 'message': 'not found'})
            return FakeResponse({'status_code': '200', 'data': {
                'trx_status': self.v2['status'], 'payment_amount': self.v2['amount'],
                'invoice_number': self.v2['invoice'], 'trx_id': 'TRXV2TEST'}})
        if url.endswith('/transaction-status'):
            if not self.v1:
                return FakeResponse({'status_code': '2001', 'message': 'not found'})
            return FakeResponse({'status_code': '200', 'data': {
                'trx_status': self.v1['status'], 'payment_amount': self.v1['amount'],
                'trx_id': 'TRXV1TEST', 'payment_method': 'bKash'}})
        raise AssertionError(f'unexpected URL {url}')


class PublicPagesTests(TestCase):
    PAGES = ['privacy_policy', 'terms', 'refund_policy', 'data_deletion', 'contact']

    def test_policy_pages_open_for_everyone_with_header_and_footer(self):
        for name in self.PAGES:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)
            html = response.content.decode()
            self.assertIn('ফ্রি শুরু করুন', html, name)                      # উপরের বার
            self.assertIn(reverse('privacy_policy'), html, name)               # footer-এর Legal লিংক
            self.assertIn(reverse('data_deletion'), html, name)

    def test_policies_have_a_full_english_version_on_the_same_page(self):
        """Meta-র রিভিউয়ার (আর বিদেশি পেমেন্ট/প্ল্যাটফর্ম) যেন একই লিংকে ইংরেজিতে পড়তে পারেন।"""
        expected = {
            'privacy_policy': ('Privacy Policy', 'We do not sell your information', 'deleted when you disconnect the Page'),
            'terms': ('Terms of Service', 'The 90-day rule', 'governed by the laws of Bangladesh'),
            'data_deletion': ('Data Deletion Instructions', 'Business integrations', 'within 30 days'),
        }
        for name, needles in expected.items():
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('href="#english"', html, name)
            self.assertIn('id="english" lang="en"', html, name)
            english = html.split('id="english" lang="en"', 1)[1].split('</section>', 1)[0]
            for needle in needles:
                self.assertIn(needle, english, (name, needle))
            # ইংরেজি অংশে বাংলা লেখা নেই (শুধু বোতামের নাম বোঝাতে একটা উদ্ধৃতি ছাড়া)
            leftover = re.sub(r'"সংযোগ সরান"', '', english)
            self.assertIsNone(re.search(r'[ঀ-৿]', leftover), name)
            self.assertIn('Last updated: 31 December 2026', english, name)
            self.assertIn('trade licence ID 16-0223-01249-00000048', english, name)
            self.assertIn('Pangsha, Rajbari 7721', english, name)
        self.assertIn('সর্বশেষ হালনাগাদ: ৩১ ডিসেম্বর ২০২৬', self.client.get(reverse('privacy_policy')).content.decode())

    def test_login_and_signup_use_public_base(self):
        for name in ['login', 'signup']:
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('ss-nav', html, name)
            self.assertIn(reverse('refund_policy'), html, name)
        signup = self.client.get(reverse('signup')).content.decode()
        self.assertIn('৩০ দিন সব ফিচার ফ্রি', signup)
        self.assertIn(reverse('terms'), signup)

    @override_settings(SUPPORT_PHONE='01811111111', SUPPORT_EMAIL='help@example.com')
    def test_contact_details_come_from_settings(self):
        html = self.client.get(reverse('contact')).content.decode()
        self.assertIn('01811111111', html)
        self.assertIn('help@example.com', html)

    def test_landing_footer_links_to_policies(self):
        html = self.client.get(reverse('landing_page')).content.decode()
        self.assertIn(reverse('privacy_policy'), html)
        self.assertIn(reverse('refund_policy'), html)


class ShopTestMixin:
    def make_shop(self, phone='01711111111', **shop_fields):
        user = User.objects.create_user(phone_number=phone, password='Test-pass-123')
        shop = Shop.objects.create(user=user, name=f'Shop {phone}', phone=phone, address='Dhaka', **shop_fields)
        self.client.force_login(user)
        return user, shop


class ExpiredShopTests(ShopTestMixin, TestCase):
    def test_expired_shop_is_locked_to_billing(self):
        # মেয়াদ শেষে ড্যাশবোর্ড লক — বিল আর নীতিমালা খোলা (store/subscription_middleware.py)
        _user, shop = self.make_shop(subscription_plan='Basic', valid_until=timezone.localdate() - timedelta(days=40))
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('billing') + '?locked=1',
                             fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('product_list')).status_code, 302)
        self.assertEqual(self.client.get(reverse('billing')).status_code, 200)
        self.assertEqual(self.client.get(reverse('refund_policy')).status_code, 200)


@mock.patch('store.payments.VERIFY_RETRY_WAIT', 0)
class PayStationFlowTests(ShopTestMixin, TestCase):
    def setUp(self):
        self.user, self.shop = self.make_shop()
        self.fake = FakePayStation()
        patcher = mock.patch('store.paystation.requests.post', side_effect=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, item, **extra):
        return self.client.post(reverse('paystation_start'), {'item': item, **extra})

    def callback(self, payment, **params):
        return self.client.get(reverse('paystation_callback'), {'inv': payment.invoice_number, **params})

    # ---- কে অনলাইন পেমেন্ট করতে পারবে ----
    def test_sandbox_hidden_for_real_sellers(self):
        response = self.client.get(reverse('billing'))
        self.assertFalse(response.context['online_payment_available'])
        self.start('Premium')
        self.assertFalse(OnlinePayment.objects.exists())

    def test_start_uses_server_price_not_browser_amount(self):
        with override_settings(PAYSTATION_TEST_SHOPS=[self.shop.slug]):
            response = self.start('Premium', amount='1')
        self.assertRedirects(response, 'https://sandbox.paystation.com.bd/checkout/test', fetch_redirect_response=False)
        payment = OnlinePayment.objects.get()
        self.assertEqual(payment.amount, Decimal('999'))
        self.assertEqual(payment.days, 30)
        self.assertEqual(payment.environment, 'sandbox')

    def test_unknown_item_rejected(self):
        with override_settings(PAYSTATION_TEST_SHOPS=[self.shop.slug]):
            self.start('Diamond')
        self.assertFalse(OnlinePayment.objects.exists())

    # ---- সফল পেমেন্ট, আর একই পেমেন্ট দুইবার যোগ না হওয়া ----
    def make_payment(self, item='Premium'):
        with override_settings(PAYSTATION_TEST_SHOPS=[self.shop.slug]):
            self.start(item)
        return OnlinePayment.objects.latest('created_at')

    def test_success_upgrades_once_even_with_callback_and_ipn(self):
        payment = self.make_payment()
        self.fake.v1 = {'status': 'Success', 'amount': '999.00'}
        self.callback(payment, status='Successful', trx_id='ABC123XYZ')
        self.shop.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Completed')
        self.assertEqual(self.shop.subscription_plan, 'Premium')
        expected_until = timezone.localdate() + timedelta(days=30)
        self.assertEqual(self.shop.valid_until, expected_until)

        # একই callback আবার, তারপর IPN — মেয়াদ আর বাড়বে না
        self.callback(payment, status='Successful')
        ipn = self.client.post(reverse('paystation_ipn'), data=f'{{"invoice_number": "{payment.invoice_number}"}}',
                               content_type='application/json')
        self.assertEqual(ipn.status_code, 200)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.valid_until, expected_until)

    def test_renewal_adds_to_remaining_days(self):
        self.shop.valid_until = timezone.localdate() + timedelta(days=10)
        self.shop.subscription_plan = 'Basic'
        self.shop.save()
        payment = self.make_payment('Basic')
        self.fake.v1 = {'status': 'Success', 'amount': '499'}
        self.callback(payment)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.valid_until, timezone.localdate() + timedelta(days=40))

    def test_yearly_plan_adds_365_days(self):
        payment = self.make_payment('Basic-YEAR')
        self.assertEqual((payment.amount, payment.days), (Decimal('5000'), 365))
        self.fake.v1 = {'status': 'Success', 'amount': '5000'}
        self.callback(payment)
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.subscription_plan, self.shop.valid_until),
                         ('Basic', timezone.localdate() + timedelta(days=365)))

    def test_sms_pack_adds_sms(self):
        payment = self.make_payment('SMS-500')
        self.assertEqual(payment.amount, Decimal('200'))
        self.fake.v1 = {'status': 'Success', 'amount': '200'}
        self.callback(payment)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.sms_balance, 500)
        self.assertEqual(self.shop.subscription_plan, 'Trial')

    # ---- নকল / ভুল পেমেন্ট ----
    def test_callback_status_alone_never_upgrades(self):
        payment = self.make_payment()
        self.fake.v1 = None   # PayStation বলছে এমন লেনদেন নেই
        self.callback(payment, status='Successful', trx_id='FAKE12345')
        self.shop.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(self.shop.subscription_plan, 'Trial')
        self.assertEqual(payment.status, 'Pending')

    def test_amount_mismatch_does_not_upgrade(self):
        payment = self.make_payment('Platinum')
        self.fake.v1 = {'status': 'Success', 'amount': '10'}
        self.callback(payment)
        self.shop.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(self.shop.subscription_plan, 'Trial')
        self.assertEqual(payment.status, 'Pending')

    def test_someone_elses_trx_id_is_rejected(self):
        payment = self.make_payment('Platinum')
        self.fake.v1 = None
        self.fake.v2 = {'status': 'Success', 'amount': '1999', 'invoice': 'SS-999-AAAAAAAAAAAA'}
        self.callback(payment, trx_id='OTHERTRX99')
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.subscription_plan, 'Trial')

    def test_trx_id_fallback_works_for_own_invoice(self):
        payment = self.make_payment('Basic')
        self.fake.v1 = None
        self.fake.v2 = {'status': 'Success', 'amount': '499', 'invoice': payment.invoice_number}
        self.callback(payment, trx_id='OWNTRX123')
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.subscription_plan, 'Basic')

    def test_failed_payment_marked_failed(self):
        payment = self.make_payment()
        self.fake.v1 = {'status': 'Failed', 'amount': '999'}
        self.callback(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Failed')

    def test_ipn_rejects_unknown_and_junk_invoices(self):
        missing = self.client.post(reverse('paystation_ipn'), data='{"invoice_number": "SS-1-ABCDEFABCDEF"}',
                                   content_type='application/json')
        self.assertEqual(missing.status_code, 404)
        junk = self.client.post(reverse('paystation_ipn'), {'invoice_number': "x' OR 1=1"})
        self.assertEqual(junk.status_code, 400)
        self.assertEqual(self.fake.calls, [])     # PayStation-এ কোনো কল যায়নি

    def test_billing_page_rechecks_lost_callbacks(self):
        payment = self.make_payment()
        OnlinePayment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=5))
        self.fake.v1 = {'status': 'Success', 'amount': '999'}
        self.client.get(reverse('billing'))
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Completed')

    def test_sandbox_payment_not_verified_in_live_mode(self):
        payment = self.make_payment()
        OnlinePayment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=5))
        self.fake.v1 = {'status': 'Success', 'amount': '999'}
        with override_settings(PAYSTATION_ENVIRONMENT='live'):
            self.assertEqual(recheck_pending(self.shop), [])
            self.callback(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Pending')


class FacebookDisconnectTests(ShopTestMixin, TestCase):
    def test_disconnect_needs_post_and_removes_tokens(self):
        from allauth.socialaccount.models import SocialAccount, SocialApp, SocialToken
        user, shop = self.make_shop()
        FacebookPageConnection.objects.create(shop=shop, page_id='1', page_name='Page', page_access_token='t')
        app = SocialApp.objects.create(provider='facebook', name='fb', client_id='1', secret='s')
        account = SocialAccount.objects.create(user=user, provider='facebook', uid='123')
        SocialToken.objects.create(app=app, account=account, token='usertoken')

        self.client.get(reverse('fb_disconnect'))
        self.assertTrue(FacebookPageConnection.objects.filter(shop=shop).exists())

        self.client.post(reverse('fb_disconnect'))
        self.assertFalse(FacebookPageConnection.objects.filter(shop=shop).exists())
        self.assertFalse(SocialToken.objects.filter(account=account).exists())
        self.assertTrue(SocialAccount.objects.filter(pk=account.pk).exists())   # লগইন সংযোগ থাকে

    def test_disconnect_deletes_comment_and_messenger_records_but_keeps_orders(self):
        """Meta-র নিয়ম: সেলার সংযোগ সরালে কমেন্ট/মেসেজকারীর নাম, আইডি আর লেখা মুছবে (Data Deletion পেইজে লেখা)।"""
        from .models import Customer, FacebookCommentReply, MessengerContact
        user, shop = self.make_shop()
        other_user, other = self.make_shop(phone='01722222222')
        self.client.force_login(user)
        FacebookPageConnection.objects.create(shop=shop, page_id='1', page_name='Page', page_access_token='t')
        FacebookCommentReply.objects.create(shop=shop, page_id='1', post_id='1_2', comment_id='c1',
                                            commenter_id='u1', commenter_name='Rahim', message='price?')
        contact = MessengerContact.objects.create(shop=shop, page_id='1', psid='p1', name='Karim', last_text='hi')
        customer = Customer.objects.create(shop=shop, name='Karim', phone='01733333333', address='Dhaka')
        order = Order.objects.create(shop=shop, customer=customer, total_amount=500,
                                     messenger_contact=contact, fb_source='messenger')
        FacebookCommentReply.objects.create(shop=other, page_id='9', post_id='9_2', comment_id='c9', message='x')
        MessengerContact.objects.create(shop=other, page_id='9', psid='p9')

        response = self.client.post(reverse('fb_disconnect'), follow=True)
        self.assertContains(response, 'কমেন্ট ও Messenger-এর রেকর্ড মুছে ফেলা হয়েছে')
        self.assertFalse(FacebookCommentReply.objects.filter(shop=shop).exists())
        self.assertFalse(MessengerContact.objects.filter(shop=shop).exists())
        order.refresh_from_db()
        self.assertIsNone(order.messenger_contact)
        self.assertEqual(order.fb_source, 'messenger')
        # অন্য দোকানের কিছু মোছে না
        self.assertEqual(FacebookCommentReply.objects.filter(shop=other).count(), 1)
        self.assertEqual(MessengerContact.objects.filter(shop=other).count(), 1)
        deletion = self.client.get(reverse('data_deletion')).content.decode()
        self.assertIn('কমেন্ট বা মেসেজের লেখা', deletion)
        self.assertIn('the comment or message text', deletion)


class SubdomainAndStorefrontTests(ShopTestMixin, TestCase):
    @override_settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['.sellpunch.com', 'sellpunch.com', 'testserver'])
    def test_www_redirects_to_bare_domain(self):
        response = self.client.get('/features/?x=1', HTTP_HOST='www.sellpunch.com')
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], 'https://sellpunch.com/features/?x=1')

    def test_hidden_facebook_feature_page_redirects_to_related_page(self):
        self.assertRedirects(self.client.get('/features/facebook-auto-reply/'), '/features/facebook-page-website/',
                             fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/en/features/facebook-auto-reply/'), '/en/features/facebook-page-website/',
                             fetch_redirect_response=False)
        self.assertEqual(self.client.get('/features/no-such-page/').status_code, 404)

    def test_public_info_pages_have_canonical_and_social_tags(self):
        for name in ('about', 'contact', 'terms', 'privacy_policy', 'refund_policy', 'security'):
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn(f'<link rel="canonical" href="http://testserver{reverse(name)}">', html, name)
            self.assertIn('property="og:title"', html, name)
            self.assertIn('property="og:image"', html, name)

    def test_shop_without_slug_gets_valid_subdomain_even_with_bengali_name(self):
        user = User.objects.create_user(phone_number='01600000000', password='x123456')
        shop = Shop.objects.create(user=user, name='রহিম ফ্যাশন')
        self.assertRegex(shop.slug, r'^shop\d{6}$')
        other = Shop.objects.create(user=User.objects.create_user(phone_number='01600000001', password='x'),
                                    name='Rahim Fashion')
        self.assertEqual(other.slug, 'rahimfashion')

    def test_setup_shop_for_user_without_shop(self):
        user = User.objects.create_user(phone_number='01600000002', password='x123456')
        self.client.force_login(user)
        response = self.client.post(reverse('setup_shop'), {'shop_name': 'FB Shop', 'subdomain': 'fbshop'})
        self.assertRedirects(response, reverse('contact_verify'), fetch_redirect_response=False)
        self.assertEqual(Shop.objects.get(user=user).slug, 'fbshop')

    def test_settings_can_change_subdomain_with_validation(self):
        _user, shop = self.make_shop()
        Shop.objects.create(user=User.objects.create_user(phone_number='01600000003', password='x'),
                            name='Other', slug='takenname')
        base = {'section': 'store', 'name': shop.name, 'phone': shop.phone, 'address': 'Dhaka'}
        response = self.client.post(reverse('website_settings'), {**base, 'subdomain': 'takenname'})
        self.assertEqual(response.status_code, 200)
        shop.refresh_from_db()
        self.assertNotEqual(shop.slug, 'takenname')
        self.client.post(reverse('website_settings'), {**base, 'subdomain': 'New-Name'})
        shop.refresh_from_db()
        self.assertEqual(shop.slug, 'new-name')

    def test_storefront_open_on_every_plan(self):
        for i, plan in enumerate(['Trial', 'Free', 'Basic', 'Premium', 'Platinum']):
            _user, shop = self.make_shop(phone=f'0171{i:07d}', subscription_plan=plan,
                                         valid_until=timezone.localdate() + timedelta(days=5))
            response = self.client.get(reverse('storefront_home', args=[shop.slug]))
            self.assertTemplateUsed(response, 'store/storefront/home.html', plan)

    def test_storefront_open_7_days_after_expiry_then_closed(self):
        # মেয়াদ শেষের পর ওয়েবসাইট আরও ৭ দিন চালু, তারপর "সাময়িক বন্ধ" (store/plans.py); Master HQ থেকে বন্ধ করলে সাথে সাথে
        _user, shop = self.make_shop(subscription_plan='Basic', valid_until=timezone.localdate() - timedelta(days=5))
        self.assertTemplateUsed(self.client.get(reverse('storefront_home', args=[shop.slug])),
                                'store/storefront/home.html')
        trial_user, trial_shop = self.make_shop(phone='01766666666')
        trial_shop.trial_ends_at = timezone.now() - timedelta(days=100)
        trial_shop.save()
        self.assertTemplateUsed(self.client.get(reverse('storefront_home', args=[trial_shop.slug])),
                                'store/storefront/offline.html')
        Shop.objects.filter(pk=shop.pk).update(is_suspended=True)
        self.assertTemplateUsed(self.client.get(reverse('storefront_home', args=[shop.slug])),
                                'store/storefront/offline.html')

    def test_trial_can_use_pos(self):
        _user, shop = self.make_shop()
        self.assertEqual(self.client.get(reverse('pos')).status_code, 200)


class PlanLimitsTests(ShopTestMixin, TestCase):
    def _paid(self, plan):
        return {'subscription_plan': plan, 'valid_until': timezone.localdate() + timedelta(days=20)}

    def test_basic_plan_product_limit(self):
        from .models import Product
        _user, shop = self.make_shop(**self._paid('Basic'))
        Product.objects.bulk_create([Product(shop=shop, name=f'P{i}', price=10, cost_price=5, stock_quantity=1)
                                     for i in range(200)])
        response = self.client.post(reverse('add_product'), {'name': 'One more', 'price': 10, 'cost_price': 5,
                                                             'stock_quantity': 1, 'is_active': 'on'})
        self.assertRedirects(response, reverse('product_list'), fetch_redirect_response=False)
        self.assertEqual(Product.objects.filter(shop=shop).count(), 200)
        html = self.client.get(reverse('product_list')).content.decode()
        self.assertIn('প্যাকেজে সর্বোচ্চ 200টা', html)

    def test_platinum_has_no_product_limit(self):
        from .plans import products_remaining
        _user, shop = self.make_shop(**self._paid('Platinum'))
        self.assertIsNone(products_remaining(shop))
        _user, premium = self.make_shop(phone='01788888888', **self._paid('Premium'))
        self.assertEqual(products_remaining(premium), 1000)

    def test_basic_plan_allows_only_one_staff(self):
        from .models import StaffProfile
        _user, shop = self.make_shop(**self._paid('Basic'))
        data = {'name': 'Karim', 'phone': '01922222222', 'password': 'Staff-pass-1', 'can_use_pos': 'on'}
        self.client.post(reverse('add_staff'), data)
        self.assertEqual(StaffProfile.objects.filter(shop=shop).count(), 1)
        response = self.client.post(reverse('add_staff'), {**data, 'phone': '01933333333'})
        self.assertRedirects(response, reverse('staff_list'), fetch_redirect_response=False)
        self.assertEqual(StaffProfile.objects.filter(shop=shop).count(), 1)
        # এডিট করা যাবে
        staff = StaffProfile.objects.get(shop=shop)
        self.assertEqual(self.client.get(reverse('edit_staff', args=[staff.id])).status_code, 200)
        self.assertIn('আরও স্টাফের জন্য আপগ্রেড', self.client.get(reverse('staff_list')).content.decode())

    def test_basic_plan_cannot_connect_facebook(self):
        _user, shop = self.make_shop(**self._paid('Basic'))
        for name in ['fb_connect', 'fb_page_select']:
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse('billing'), fetch_redirect_response=False)
        html = self.client.get(reverse('settings')).content.decode()
        self.assertNotIn(reverse('fb_connect'), html)
        dashboard = self.client.get(reverse('dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotIn(reverse('fb_connect'), dashboard.content.decode())
        self.assertEqual(self.client.get(reverse('billing')).status_code, 200)

    def test_trial_and_premium_can_open_facebook_connect(self):
        for phone, fields in [('01744444444', {}), ('01755555555', self._paid('Premium'))]:
            self.make_shop(phone=phone, **fields)
            response = self.client.get(reverse('fb_connect'))
            # Facebook App বসানো না থাকায় ড্যাশবোর্ডে ফেরত যায়, কিন্তু billing-এ না
            self.assertNotEqual(response.get('Location'), reverse('billing'))

    def test_custom_domain_only_on_premium(self):
        base = {'section': 'domain', 'custom_domain': 'https://www.Example.com/shop'}
        _user, shop = self.make_shop(**self._paid('Basic'))
        self.client.post(reverse('website_settings'), base)
        shop.refresh_from_db()
        self.assertFalse(shop.custom_domain)
        page = self.client.get(reverse('website_settings') + '?tab=domain').content.decode()
        self.assertIn('Premium প্যাকেজে পাবেন', page)

        shop.subscription_plan = 'Premium'
        shop.save()
        self.client.post(reverse('website_settings'), base)
        shop.refresh_from_db()
        self.assertEqual((shop.custom_domain, shop.custom_domain_status), ('www.example.com', 'pending'))
        page = self.client.get(reverse('website_settings') + '?tab=domain').content.decode()
        for text in ['CNAME', 'shops.sellpunch.com', 'যাচাই করুন', 'DNS এখনো মেলেনি']:
            self.assertIn(text, page)
        # "দোকানের তথ্য" ফর্ম সেভ করলে ডোমেইন মুছে যায় না
        self.client.post(reverse('website_settings'), {'section': 'store', 'name': 'Shop', 'phone': '01711111111',
                                                       'address': 'Dhaka', 'subdomain': shop.slug})
        shop.refresh_from_db()
        self.assertEqual(shop.custom_domain, 'www.example.com')
        bad = self.client.post(reverse('website_settings'), {'section': 'domain', 'custom_domain': 'myshop.sellpunch.com'},
                               follow=True).content.decode()
        self.assertIn('এটা নিজের ডোমেইন না', bad)
        # যাচাই: DNS না মিললে pending; মিললে dns_ok আর মালিকের তালিকায়; মালিক চালু করলে live + SMS
        from . import domains
        with mock.patch('store.domains.dns_points_here', return_value=False):
            self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'verify'})
        shop.refresh_from_db()
        self.assertEqual(shop.custom_domain_status, 'pending')
        with mock.patch('store.domains.dns_points_here', return_value=True):
            response = self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'verify'}, follow=True)
        shop.refresh_from_db()
        self.assertEqual(shop.custom_domain_status, 'dns_ok')
        self.assertIn('DNS ঠিক আছে', response.content.decode())
        self.assertEqual(list(domains.pending_for_master()), [shop])
        admin = User.objects.create_superuser(phone_number='01700000001', password='Admin-pass-1', name='Boss')
        self.client.force_login(admin)
        self.assertIn('www.example.com', self.client.get(reverse('master_dashboard')).content.decode())
        with mock.patch('store.sms.notify') as notify:
            self.client.post(reverse('master_domain_live', args=[shop.id]))
        shop.refresh_from_db()
        self.assertEqual(shop.custom_domain_status, 'live')
        self.assertIn('www.example.com চালু', notify.call_args[0][1])
        # Cloudflare টোকেন থাকলে যাচাইতেই live (বিস্তারিত: CustomDomainCloudflareTests)
        self.client.force_login(_user)
        Shop.objects.filter(pk=shop.pk).update(custom_domain_status='pending')
        active = {'id': 'h1', 'hostname': 'www.example.com', 'status': 'active', 'ssl': {'status': 'active'}}
        with self.settings(CLOUDFLARE_API_TOKEN='t', CLOUDFLARE_ZONE_ID='z'), \
                mock.patch('store.domains.cf_find', return_value=active):
            self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'verify'})
        shop.refresh_from_db()
        self.assertEqual(shop.custom_domain_status, 'live')
        self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'remove'})
        shop.refresh_from_db()
        self.assertIsNone(shop.custom_domain)

    def test_unknown_custom_domain_is_404(self):
        _user, shop = self.make_shop(**self._paid('Premium'))
        Shop.objects.filter(pk=shop.pk).update(custom_domain='www.rahim.com', slug='rahim')
        with self.settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['*']):
            # চালু হওয়ার আগে নিজের ডোমেইনে এলে সাবডোমেইনে
            self.assertEqual(self.client.get('/', HTTP_HOST='www.rahim.com')['Location'], 'https://rahim.sellpunch.com/')
            Shop.objects.filter(pk=shop.pk).update(custom_domain_status='live')
            self.assertEqual(self.client.get('/', HTTP_HOST='www.rahim.com').status_code, 200)
            # www ছাড়া রূপে এলে সেলার যেটা লাগিয়েছেন সেখানে
            twin = self.client.get('/p/?x=1', HTTP_HOST='rahim.com')
            self.assertEqual((twin.status_code, twin['Location']), (301, 'https://www.rahim.com/p/?x=1'))
            self.assertEqual(twin['Cache-Control'], 'max-age=3600')     # ব্রাউজার চিরকাল মনে রাখবে না
            missing = self.client.get('/', HTTP_HOST='www.nobody.com')
            self.assertEqual(missing.status_code, 404)
            self.assertIn('এই ঠিকানায় কোনো দোকান নেই', missing.content.decode())


@override_settings(STORE_BASE_DOMAIN='sellpunch.com')
class StorefrontDomainTests(ShopTestMixin, TestCase):
    HOST = 'munna.sellpunch.com'

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(slug='munna')
        self.product = Product.objects.create(shop=self.shop, name='T-Shirt', price=500, cost_price=300,
                                              stock_quantity=5)

    def test_subdomain_shows_store_with_short_links(self):
        response = self.client.get('/', HTTP_HOST=self.HOST)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn(self.shop.name, html)
        self.assertIn(f'/product/{self.product.id}/', html)
        self.assertNotIn('/shop/munna/', html)
        detail = self.client.get(f'/product/{self.product.id}/', HTTP_HOST=self.HOST)
        self.assertEqual(detail.status_code, 200)
        self.assertIn('T-Shirt', detail.content.decode())

    def test_old_links_redirect_to_subdomain(self):
        response = self.client.get(f'/shop/munna/product/{self.product.id}/?ref=fb', HTTP_HOST='sellpunch.com')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], f'https://munna.sellpunch.com/product/{self.product.id}/?ref=fb')
        on_sub = self.client.get('/shop/munna/', HTTP_HOST=self.HOST)
        self.assertEqual(on_sub.status_code, 301)
        self.assertEqual(on_sub['Location'], '/')

    def test_unknown_subdomain_shows_not_found(self):
        response = self.client.get('/', HTTP_HOST='nobody.sellpunch.com')
        self.assertEqual(response.status_code, 404)
        self.assertIn('এই ঠিকানায় কোনো দোকান নেই', response.content.decode())

    def test_main_site_and_dashboard_unchanged(self):
        dashboard = self.client.get(reverse('dashboard'), HTTP_HOST='sellpunch.com')
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn('https://munna.sellpunch.com/', dashboard.content.decode())
        self.assertIn('munna.sellpunch.com', dashboard.content.decode())
        self.assertEqual(self.shop.storefront_url, 'https://munna.sellpunch.com/')
        self.client.logout()
        self.assertEqual(self.client.get('/', HTTP_HOST='sellpunch.com').status_code, 200)
        www = self.client.get('/', HTTP_HOST='www.sellpunch.com')        # www → মূল ঠিকানা (একটাই পাতা গোনা হয়)
        self.assertEqual((www.status_code, www['Location']), (301, 'https://sellpunch.com/'))

    def test_order_on_subdomain_and_success_page_is_private(self):
        import json
        from .delivery import zones_for
        response = self.client.post('/place-order/', data=json.dumps({
            'cart': [{'id': self.product.id, 'qty': 2}], 'name': 'Rahim', 'phone': '01812345678',
            'address': 'Savar', 'zone': zones_for(self.shop)[0].id}), content_type='application/json',
            HTTP_HOST=self.HOST)
        data = response.json()
        self.assertTrue(data['success'], data)
        success = self.client.get(f"/order/{data['order_id']}/success/", HTTP_HOST=self.HOST)
        self.assertEqual(success.status_code, 200)
        self.assertIn('Rahim', success.content.decode())
        # PDF-এর বারকোড নিজেদের JsBarcode দিয়ে — অর্ডার নম্বর বাইরের সাইটে যায় না
        self.assertNotIn('tec-it', success.content.decode())
        self.assertIn('vendor/jsbarcode/JsBarcode.all.min.js', success.content.decode())
        # অন্য ব্রাউজার নম্বর বসিয়ে দেখতে পারবে না
        from django.test import Client
        other = Client().get(f"/order/{data['order_id']}/success/", HTTP_HOST=self.HOST)
        self.assertEqual(other.status_code, 302)

    def test_negative_quantity_rejected(self):
        import json
        response = self.client.post('/place-order/', data=json.dumps({
            'cart': [{'id': self.product.id, 'qty': -3}], 'name': 'X', 'phone': '01812345678',
            'address': 'Savar'}), content_type='application/json', HTTP_HOST=self.HOST)
        self.assertFalse(response.json()['success'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)

    @override_settings(ALLOWED_HOSTS=['.sellpunch.com', 'www.munnashop.com', 'munnashop.com'])
    def test_custom_domain_only_for_premium(self):
        self.shop.custom_domain = 'www.munnashop.com'
        self.shop.custom_domain_status = 'live'
        self.shop.subscription_plan = 'Basic'
        self.shop.valid_until = timezone.localdate() + timedelta(days=10)
        self.shop.save()
        response = self.client.get('/', HTTP_HOST='munnashop.com')
        self.assertEqual(response.status_code, 302)          # Basic-এ নিজের ডোমেইন নেই → সাবডোমেইনে
        self.assertEqual(response['Location'], 'https://munna.sellpunch.com/')
        self.shop.subscription_plan = 'Premium'
        self.shop.save()
        self.assertEqual(self.client.get('/', HTTP_HOST='www.munnashop.com').status_code, 200)
        # Premium-এর মেয়াদ শেষ: ৭ দিন নিজের ডোমেইনেই ওয়েবসাইট চালু, তারপর "সাময়িক বন্ধ"
        self.shop.valid_until = timezone.localdate() - timedelta(days=1)
        self.shop.save()
        self.assertTemplateUsed(self.client.get('/', HTTP_HOST='www.munnashop.com'), 'store/storefront/home.html')
        self.shop.valid_until = timezone.localdate() - timedelta(days=8)
        self.shop.save()
        self.assertTemplateUsed(self.client.get('/', HTTP_HOST='www.munnashop.com'), 'store/storefront/offline.html')


class StorefrontWithoutDomainTests(ShopTestMixin, TestCase):
    def test_old_path_still_works_before_domain_is_set(self):
        _user, shop = self.make_shop(slug='munna')
        response = self.client.get('/shop/munna/', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(shop.storefront_url, '/shop/munna/')


class FakeCourierAPI:
    """couriers.requests.request-এর বদলে বসে; URL দেখে আগে থেকে ঠিক করা উত্তর দেয়।"""

    def __init__(self, routes):
        self.routes = routes      # {(method, url-শেষাংশ): (status, json)}
        self.calls = []

    def __call__(self, method, url, timeout=None, **kwargs):
        if kwargs.get('json') is not None:
            import json as jsonlib
            jsonlib.dumps(kwargs['json'], allow_nan=False)   # requests-এর মতোই — Decimal থাকলে আসলেও ভাঙত
        self.calls.append({'method': method, 'url': url, **kwargs})
        for (m, suffix), (status, payload) in self.routes.items():
            if m == method and url.split('?')[0].endswith(suffix):
                return FakeResponse(payload, status)
        raise AssertionError(f'unexpected {method} {url}')


class CourierTests(ShopTestMixin, TestCase):
    def setUp(self):
        from django.core.cache import cache
        from .models import Customer, Product
        cache.clear()
        self.user, self.shop = self.make_shop()
        customer = Customer.objects.create(shop=self.shop, name='Rahim', phone='+8801712-345678',
                                           address='House 5, Road 2, Mirpur 10, Dhaka')
        product = Product.objects.create(shop=self.shop, name='Panjabi', price=1200, cost_price=800, stock_quantity=5)
        self.order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('1300.50'),
                                          delivery_charge=100, payment_method='COD', status='Confirmed')
        OrderItem.objects.create(order=self.order, product=product, quantity=2, price=600)

    def _send(self, courier, fake, **extra):
        with mock.patch('store.couriers.requests.request', fake):
            return self.client.post(reverse('send_to_courier'),
                                    {'order_id': self.order.id, 'courier_partner': courier, **extra})

    def test_cod_is_zero_for_prepaid_orders(self):
        from .couriers import cod_amount
        self.assertEqual(cod_amount(self.order), 1301)
        for method in ['Paid', 'bKash', 'Card']:
            self.order.payment_method = method
            self.assertEqual(cod_amount(self.order), 0)
        page = self.client.get(reverse('order_list'))
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn('redxAreaBox', html)
        self.assertIn("'1301'", html)                     # COD দেখানো
        self.assertIn('সেটআপ করা নেই', html)

    def test_steadfast_uses_packzy_and_no_cod_on_paid_order(self):
        self.shop.steadfast_api_key, self.shop.steadfast_secret_key = 'KEY', 'SECRET'
        self.shop.save()
        self.order.payment_method = 'bKash'
        self.order.save()
        fake = FakeCourierAPI({('POST', '/create_order'): (200, {
            'status': 200, 'consignment': {'consignment_id': 77, 'tracking_code': 'SF77TRACK'}})})
        self._send('Steadfast', fake)
        call = fake.calls[0]
        self.assertTrue(call['url'].startswith('https://portal.packzy.com/api/v1/'))
        self.assertEqual(call['headers']['Api-Key'], 'KEY')
        self.assertEqual(call['json']['cod_amount'], 0)
        self.assertEqual(call['json']['recipient_phone'], '01712345678')
        self.assertEqual(call['json']['invoice'], f'ORD-{self.order.id}')
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.steadfast_tracking_code, self.order.courier_partner),
                         ('Shipped', 'SF77TRACK', 'Steadfast'))

    def test_steadfast_sends_whole_numbers_for_decimal_quantities(self):
        """পরিমাণ ডাটাবেসে Decimal — আগে Steadfast-এ পাঠাতে গেলে 'Decimal is not JSON serializable' ভাঙত।"""
        from .models import Product
        self.shop.steadfast_api_key, self.shop.steadfast_secret_key = 'KEY', 'SECRET'
        self.shop.save()
        rice = Product.objects.create(shop=self.shop, name='Rice', price=80, stock_quantity=50)
        OrderItem.objects.create(order=self.order, product=rice, quantity=Decimal('1.5'), price=80)
        fake = FakeCourierAPI({('POST', '/create_order'): (200, {
            'status': 200, 'consignment': {'consignment_id': 78, 'tracking_code': 'SF78TRACK'}})})
        self._send('Steadfast', fake)
        payload = fake.calls[0]['json']
        self.assertEqual(payload['total_lot'], 3)                 # ২ পিস পাঞ্জাবি + ১ প্যাকেট চাল
        self.assertIs(type(payload['total_lot']), int)
        self.order.refresh_from_db()
        self.assertEqual(self.order.steadfast_tracking_code, 'SF78TRACK')

    def test_steadfast_wrong_key_leaves_order_unchanged(self):
        self.shop.steadfast_api_key, self.shop.steadfast_secret_key = 'KEY', 'BAD'
        self.shop.save()
        fake = FakeCourierAPI({('POST', '/create_order'): (401, {'message': 'Unauthorized'})})
        response = self._send('Steadfast', fake)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'Confirmed')
        self.assertFalse(self.order.steadfast_tracking_code)
        msgs = [str(m) for m in response.wsgi_request._messages]
        self.assertTrue(any('ভুল' in m for m in msgs), msgs)

    def test_pathao_connect_does_not_store_password_and_sends_without_city(self):
        fake = FakeCourierAPI({
            ('POST', '/aladdin/api/v1/issue-token'): (200, {'access_token': 'ACC', 'refresh_token': 'REF',
                                                           'expires_in': 432000}),
            ('GET', '/aladdin/api/v1/stores'): (200, {'data': {'data': [
                {'store_id': 11, 'store_name': 'Savar', 'is_active': 1, 'is_default_store': 0},
                {'store_id': 12, 'store_name': 'Dhaka', 'is_active': 1, 'is_default_store': 1}]}}),
            ('POST', '/aladdin/api/v1/orders'): (200, {'data': {'consignment_id': 'PT123'}}),
        })
        with mock.patch('store.couriers.requests.request', fake):
            self.client.post(reverse('settings'), {
                'name': self.shop.name, 'phone': self.shop.phone, 'address': 'Dhaka', 'subdomain': self.shop.slug,
                'pathao_client_id': 'CID', 'pathao_client_secret': 'CSECRET', 'pathao_email': 'me@example.com',
                'pathao_password': 'MyPathaoPass', 'courier_action': 'pathao_connect'})
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.pathao_access_token, self.shop.pathao_refresh_token), ('ACC', 'REF'))
        self.assertEqual(self.shop.pathao_store_id, '12')            # default store
        token_call = fake.calls[0]['json']
        self.assertEqual(token_call['grant_type'], 'password')
        from django.forms.models import model_to_dict
        self.assertNotIn('MyPathaoPass', str(model_to_dict(self.shop)))

        self._send('Pathao', fake)
        order_call = fake.calls[-1]['json']
        self.assertEqual(order_call['store_id'], 12)
        self.assertEqual(order_call['amount_to_collect'], 1301)
        self.assertEqual(order_call['item_quantity'], 2)
        self.assertNotIn('recipient_city', order_call)
        self.order.refresh_from_db()
        self.assertEqual(self.order.steadfast_tracking_code, 'PT123')

    def test_pathao_refreshes_expired_token(self):
        self.shop.pathao_access_token, self.shop.pathao_refresh_token = 'OLD', 'REF'
        self.shop.pathao_client_id, self.shop.pathao_client_secret = 'CID', 'CS'
        self.shop.pathao_store_id = '12'
        self.shop.pathao_token_expires_at = timezone.now() - timedelta(hours=1)
        self.shop.save()
        fake = FakeCourierAPI({
            ('POST', '/aladdin/api/v1/issue-token'): (200, {'access_token': 'NEW', 'refresh_token': 'REF2',
                                                           'expires_in': 432000}),
            ('POST', '/aladdin/api/v1/orders'): (200, {'data': {'consignment_id': 'PT9'}}),
        })
        self._send('Pathao', fake)
        self.assertEqual(fake.calls[0]['json']['grant_type'], 'refresh_token')
        self.assertEqual(fake.calls[1]['headers']['Authorization'], 'Bearer NEW')

    def test_redx_needs_area_and_uses_its_header(self):
        self.shop.redx_access_token = 'RXTOKEN'
        self.shop.save()
        fake = FakeCourierAPI({
            ('GET', '/areas'): (200, {'areas': [{'id': 5, 'name': 'Mirpur 10', 'post_code': 1216}]}),
            ('POST', '/parcel'): (200, {'tracking_id': 'RX55'}),
        })
        self._send('RedX', fake)                       # এলাকা ছাড়া
        self.order.refresh_from_db()
        self.assertFalse(self.order.steadfast_tracking_code)

        with mock.patch('store.couriers.requests.request', fake):
            areas = self.client.get(reverse('redx_areas')).json()
        self.assertEqual(areas['areas'][0]['id'], 5)
        self._send('RedX', fake, redx_area_id='5')
        parcel = [c for c in fake.calls if c['url'].endswith('/parcel')][0]
        self.assertEqual(parcel['headers']['API-ACCESS-TOKEN'], 'Bearer RXTOKEN')
        self.assertEqual((parcel['json']['delivery_area'], parcel['json']['delivery_area_id']), ('Mirpur 10', 5))
        self.assertEqual(parcel['json']['parcel_weight'], 500)
        self.order.refresh_from_db()
        self.assertEqual(self.order.steadfast_tracking_code, 'RX55')

    def test_steadfast_webhook_needs_shop_token(self):
        import json
        token = self.shop.ensure_webhook_token()
        body = json.dumps({'notification_type': 'delivery_status', 'invoice': f'ORD-{self.order.id}',
                           'status': 'delivered'})
        url = reverse('steadfast_webhook')
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 401)
        self.assertEqual(self.client.post(url, body, content_type='application/json',
                                          HTTP_AUTHORIZATION='Bearer wrong').status_code, 401)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'Confirmed')
        ok = self.client.post(url, body, content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(ok.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'Delivered')
        unknown = self.client.post(url, json.dumps({'invoice': 'ORD-999999', 'status': 'delivered'}),
                                   content_type='application/json')
        self.assertEqual(unknown.status_code, 200)

    def test_settings_save_keeps_secret_and_tests_connection(self):
        self.shop.steadfast_api_key, self.shop.steadfast_secret_key = 'KEY', 'SECRET'
        self.shop.save()
        page = self.client.get(reverse('settings')).content.decode()
        self.assertNotIn('SECRET', page)
        fake = FakeCourierAPI({('GET', '/get_balance'): (200, {'status': 200, 'current_balance': 500})})
        with mock.patch('store.couriers.requests.request', fake):
            response = self.client.post(reverse('settings'), {
                'name': self.shop.name, 'phone': self.shop.phone, 'address': 'Dhaka', 'subdomain': self.shop.slug,
                'steadfast_api_key': 'KEY', 'steadfast_secret_key': '', 'courier_action': 'test_Steadfast'})
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.steadfast_secret_key, 'SECRET')
        msgs = [str(m) for m in response.wsgi_request._messages]
        self.assertTrue(any('Steadfast কানেক্ট আছে' in m for m in msgs), msgs)


class SettingsPageTests(ShopTestMixin, TestCase):
    """সেটিংস পেইজ: ট্যাব, আলাদা ফর্ম, আর ভুল চাবি দিলে কিছু সেভ না হওয়া।"""

    def setUp(self):
        self.user, self.shop = self.make_shop()

    def test_every_tab_renders_in_bangla(self):
        for tab, text in [('courier', 'Steadfast যুক্ত করুন'), ('facebook', 'Facebook দিয়ে যুক্ত করুন')]:
            response = self.client.get(reverse('settings') + f'?tab={tab}')
            self.assertEqual(response.status_code, 200)
            html = response.content.decode()
            self.assertIn(text, html)
            self.assertIn('<div class="topbar-title">সেটিংস</div>', html)
        self.assertIn('Steadfast যুক্ত করুন', self.client.get(reverse('settings') + '?tab=nope').content.decode())

    def test_wrong_keys_are_not_saved_and_working_keys_stay(self):
        self.shop.steadfast_api_key, self.shop.steadfast_secret_key = 'GOODKEY', 'GOODSECRET'
        self.shop.save()
        fake = FakeCourierAPI({('GET', '/get_balance'): (401, {'message': 'Unauthorized'})})
        with mock.patch('store.couriers.requests.request', fake):
            response = self.client.post(reverse('settings'), {
                'section': 'steadfast', 'steadfast_api_key': 'BADKEY', 'steadfast_secret_key': 'BADSECRET',
                'courier_action': 'test_Steadfast'})
        self.assertEqual(response.status_code, 200)               # ভুল দেখিয়ে একই পেইজ
        self.assertIn('Steadfast API Key বা Secret Key ভুল।', response.content.decode())
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.steadfast_api_key, self.shop.steadfast_secret_key), ('GOODKEY', 'GOODSECRET'))

    def test_new_courier_needs_both_keys(self):
        response = self.client.post(reverse('settings'), {
            'section': 'steadfast', 'steadfast_api_key': 'ONLYKEY', 'courier_action': 'test_Steadfast'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('Steadfast-এর Secret Key দিন।', response.content.decode())
        self.shop.refresh_from_db()
        self.assertFalse(self.shop.steadfast_api_key)

    def test_sms_toggle_does_not_touch_couriers(self):
        self.shop.redx_access_token = 'REDX'
        self.shop.save()
        # SMS এখন আলাদা SMS প্যানেলে; পুরনো সেটিংস লিংক সেখানে নিয়ে যায়
        self.assertRedirects(self.client.get(reverse('settings') + '?tab=sms'), reverse('sms_panel'),
                             fetch_redirect_response=False)
        response = self.client.post(reverse('sms_auto'), {})     # সুইচ বন্ধ
        self.assertRedirects(response, reverse('sms_panel'), fetch_redirect_response=False)
        self.shop.refresh_from_db()
        self.assertFalse(self.shop.is_sms_active)
        self.assertEqual(self.shop.redx_access_token, 'REDX')

    def test_disconnect_and_failed_pathao_connect(self):
        self.shop.redx_access_token = 'REDX'
        self.shop.save()
        self.client.post(reverse('settings'), {'section': 'redx', 'courier_action': 'redx_disconnect'})
        self.shop.refresh_from_db()
        self.assertIsNone(self.shop.redx_access_token)

        fake = FakeCourierAPI({('POST', '/aladdin/api/v1/issue-token'): (401, {'message': 'Invalid credentials'})})
        with mock.patch('store.couriers.requests.request', fake):
            response = self.client.post(reverse('settings'), {
                'section': 'pathao', 'pathao_client_id': 'CID', 'pathao_client_secret': 'CSECRET',
                'pathao_email': 'me@example.com', 'pathao_password': 'x', 'courier_action': 'pathao_connect'})
        self.assertEqual(response.status_code, 200)
        self.shop.refresh_from_db()
        self.assertFalse(self.shop.pathao_client_id)
        self.assertFalse(self.shop.pathao_access_token)


class SoldCountTests(ShopTestMixin, TestCase):
    def setUp(self):
        from .models import Customer, Product
        self.user, self.shop = self.make_shop(slug='soldshop')
        self.product = Product.objects.create(shop=self.shop, name='Saree', price=900, cost_price=600, stock_quantity=9)
        self.other = Product.objects.create(shop=self.shop, name='Lungi', price=300, cost_price=200, stock_quantity=9)
        customer = Customer.objects.create(shop=self.shop, name='Karim', phone='01811111111', address='Savar')
        for status, qty in [('Delivered', 2), ('Shipped', 1), ('Cancelled', 5), ('Pending', 4)]:
            order = Order.objects.create(shop=self.shop, customer=customer, status=status, total_amount=900)
            OrderItem.objects.create(order=order, product=self.product, quantity=qty, price=900)

    def test_shows_only_real_sold_count(self):
        html = self.client.get('/shop/soldshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('৩টা বিক্রি হয়েছে', html)          # শুধু Delivered + Shipped
        self.assertNotRegex(html, r'\d(\.\d)?/5(?!\d)')          # বানানো রেটিং নেই (প্রোডাক্ট id-তে /5.. থাকতে পারে)
        self.assertNotIn('-15%', html)
        self.assertEqual(html.count('বিক্রি হয়েছে'), 1)    # Lungi বিক্রি হয়নি, তাই কিছু দেখায় না
        detail = self.client.get(f'/shop/soldshop/product/{self.product.id}/', HTTP_HOST='localhost').content.decode()
        self.assertIn('৩টা বিক্রি হয়েছে', detail)
        self.assertNotIn('4.9/5', detail)

    def test_seller_can_turn_it_off(self):
        self.shop.show_sold_count = False
        self.shop.save()
        html = self.client.get('/shop/soldshop/', HTTP_HOST='localhost').content.decode()
        self.assertNotIn('বিক্রি হয়েছে', html)
        self.assertNotIn('বেশি বিক্রি', html)


class ComparePriceTests(ShopTestMixin, TestCase):
    def test_discount_shows_only_from_seller_old_price(self):
        from .models import Product
        _user, shop = self.make_shop(slug='saleshop')
        base = {'name': 'Kurti', 'price': 800, 'cost_price': 500, 'stock_quantity': 3, 'is_active': 'on'}
        bad = self.client.post(reverse('add_product'), {**base, 'compare_price': 700})
        self.assertEqual(bad.status_code, 200)                       # আগের দাম কম হলে নেয় না
        self.assertFalse(Product.objects.filter(shop=shop).exists())
        self.client.post(reverse('add_product'), {**base, 'compare_price': 1000})
        product = Product.objects.get(shop=shop)
        self.assertEqual(product.discount_percent, 20)
        Product.objects.create(shop=shop, name='Plain', price=500, cost_price=300, stock_quantity=2)
        html = self.client.get('/shop/saleshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('ছাড় চলছে', html)
        self.assertIn('-20%', html)
        self.assertIn('৳1000', html)
        self.assertEqual(html.count('-20%'), 2)                        # ছাড়ের সারি + প্রোডাক্ট কার্ড
        detail = self.client.get(f'/shop/saleshop/product/{product.id}/', HTTP_HOST='localhost').content.decode()
        self.assertIn('-20%', detail)

    def test_no_sale_row_without_real_discount(self):
        from .models import Product
        _user, shop = self.make_shop(slug='plainshop')
        Product.objects.create(shop=shop, name='Plain', price=500, cost_price=300, stock_quantity=2)
        html = self.client.get('/shop/plainshop/', HTTP_HOST='localhost').content.decode()
        self.assertNotIn('ছাড় চলছে', html)
        self.assertNotIn('%</', html)


def _png_upload(name='photo.png', size=(2400, 1600), alpha=True):
    import io
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    image = Image.new('RGBA' if alpha else 'RGB', size, (200, 30, 60, 128) if alpha else (200, 30, 60))
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


class ProductGalleryTests(ShopTestMixin, TestCase):
    """প্রোডাক্টে ৩টা পর্যন্ত ছবি আর YouTube ভিডিও (store/product_media.py), দোকানের পাতায় গ্যালারি আর জুম।"""

    def setUp(self):
        import shutil
        import tempfile
        self.media = tempfile.mkdtemp()
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.media, True)
        self.user, self.shop = self.make_shop(slug='gallery')

    def _form(self, **extra):
        data = {'name': 'জামদানি', 'price': '2400', 'cost_price': '1500', 'stock_quantity': '5', 'unit': 'pcs',
                'low_stock_at': '2', 'is_active': 'on'}
        data.update(extra)
        return data

    def test_youtube_links(self):
        from .product_media import clean_video_url, youtube_id
        for url in ('https://www.youtube.com/watch?v=dQw4w9WgXcQ', 'youtube.com/watch?v=dQw4w9WgXcQ&t=30s',
                    'https://youtu.be/dQw4w9WgXcQ?si=abc', 'https://m.youtube.com/watch?v=dQw4w9WgXcQ',
                    'https://www.youtube.com/shorts/dQw4w9WgXcQ', 'https://www.youtube.com/embed/dQw4w9WgXcQ',
                    'https://www.youtube.com/live/dQw4w9WgXcQ?feature=share'):
            self.assertEqual(youtube_id(url), 'dQw4w9WgXcQ', url)
        for url in ('', 'https://vimeo.com/123', 'https://www.youtube.com/channel/UCxyz',
                    'https://youtu.be/short', 'https://evil.com/watch?v=dQw4w9WgXcQ', 'javascript:alert(1)'):
            self.assertIsNone(youtube_id(url), url)
        self.assertEqual(clean_video_url('https://youtu.be/dQw4w9WgXcQ?si=x'), 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        self.assertEqual(clean_video_url('https://youtube.com/shorts/dQw4w9WgXcQ'), 'https://www.youtube.com/shorts/dQw4w9WgXcQ')
        with self.assertRaises(ValueError):
            clean_video_url('https://vimeo.com/123')

    def test_add_edit_three_photos_and_video(self):
        from .models import Product, ProductImage
        page = self.client.get(reverse('add_product')).content.decode()
        for name in ('name="image"', 'name="image_2"', 'name="image_3"', 'name="video_url"'):
            self.assertIn(name, page)
        response = self.client.post(reverse('add_product'), self._form(
            image=_png_upload('a.png'), image_2=_png_upload('b.png', (900, 900)), image_3=_png_upload('c.png', (600, 1200)),
            video_url='https://youtu.be/dQw4w9WgXcQ'))
        self.assertRedirects(response, reverse('product_list'), fetch_redirect_response=False)
        product = Product.objects.get(shop=self.shop)
        extras = list(product.extra_images.all())
        self.assertEqual([row.position for row in extras], [1, 2])
        self.assertEqual([(row.width, row.height) for row in extras], [(900, 900), (600, 1200)])
        self.assertTrue(all(row.thumbnail for row in extras))
        self.assertEqual(product.video_url, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        edit = reverse('edit_product', args=[product.pk])
        self.assertEqual(self.client.get(edit).content.decode().count('-clear" data-slot-clear>'), 3)
        # তৃতীয়টা বদলানো, দ্বিতীয়টা সরানো, ভিডিও ভুল লিংক → ফর্ম ফেরত, কিছু বদলায় না
        bad = self.client.post(edit, self._form(video_url='https://vimeo.com/1', **{'image_2-clear': 'on'}))
        self.assertEqual(bad.status_code, 200)
        self.assertIn('শুধু YouTube ভিডিওর লিংক দিন', bad.content.decode())
        junk = self.client.post(edit, self._form(video_url='not a link'))
        self.assertIn('শুধু YouTube ভিডিওর লিংক দিন', junk.content.decode())
        self.assertEqual(product.extra_images.count(), 2)
        old_third = extras[1].image.name
        self.client.post(edit, self._form(image_3=_png_upload('d.png', (800, 400)), video_url='',
                                          **{'image_2-clear': 'on'}))
        product.refresh_from_db()
        self.assertEqual(product.video_url, '')
        rows = list(product.extra_images.all())
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].position, rows[0].width), (2, 800))
        self.assertNotEqual(rows[0].image.name, old_third)
        # মূল ছবি সরালে বাড়তি ছবিটা মূল ছবি হয়
        self.client.post(edit, self._form(**{'image-clear': 'on'}))
        product.refresh_from_db()
        self.assertEqual(product.image.name, rows[0].image.name)
        self.assertEqual((product.image_width, product.image_height), (800, 400))
        self.assertFalse(ProductImage.objects.filter(product=product).exists())

    def test_storefront_gallery_zoom_and_video(self):
        from .models import Product, ProductImage
        product = Product.objects.create(shop=self.shop, name='Saree', price=900, stock_quantity=9, image=_png_upload(),
                                         video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        ProductImage.objects.create(product=product, image=_png_upload('2.png', (700, 700)), position=1)
        ProductImage.objects.create(product=product, image=_png_upload('3.png', (700, 700)), position=2)
        html = self.client.get(f'/shop/gallery/product/{product.id}/', HTTP_HOST='localhost').content.decode()
        self.assertEqual(html.count('data-zoom="'), 3)
        self.assertEqual(html.count('<button type="button" class="pg-thumb'), 4)        # ৩টা ছবি + ভিডিও
        self.assertIn('data-video="dQw4w9WgXcQ"', html)
        self.assertIn('youtube-nocookie.com/embed/', html)
        self.assertNotIn('<iframe', html)                                   # চাপার আগে YouTube লোড হয় না
        self.assertIn('vendor/photoswipe/photoswipe.esm.min.js', html)
        self.assertIn('চাপ দিয়ে বড় করে দেখুন', html)
        # নিচের ছোট ছবিগুলো গ্যালারির স্ক্রিপ্টের পরে আসে — চাপ ধরা হয় document থেকে, নইলে ছবি বদলায় না
        self.assertLess(html.index("e.target.closest('.pg-thumb')"), html.index('<button type="button" class="pg-thumb'))
        self.assertNotIn("querySelectorAll('.pg-thumb').forEach((t, k) => t.addEventListener", html)
        import re
        blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
        ld = next(b for b in blocks if b.get('@type') == 'Product')
        self.assertEqual(len(ld['image']), 3)
        self.assertEqual(ld['subjectOf']['@type'], 'VideoObject')
        self.assertEqual(ld['subjectOf']['embedUrl'], 'https://www.youtube.com/embed/dQw4w9WgXcQ')
        # ছবি একটা, ভিডিও নেই → তীর/ডট/থাম্ব নেই
        single = Product.objects.create(shop=self.shop, name='Panjabi', price=500, stock_quantity=2, image=_png_upload())
        html = self.client.get(f'/shop/gallery/product/{single.id}/', HTTP_HOST='localhost').content.decode()
        self.assertEqual(html.count('data-zoom="'), 1)
        self.assertNotIn('<button type="button" class="pg-thumb', html)
        self.assertNotIn('<button type="button" class="pg-nav', html)
        # শুধু ভিডিও, ছবি নেই
        video_only = Product.objects.create(shop=self.shop, name='Lamp', price=500, stock_quantity=2,
                                            video_url='https://youtu.be/dQw4w9WgXcQ')
        html = self.client.get(f'/shop/gallery/product/{video_only.id}/', HTTP_HOST='localhost').content.decode()
        self.assertIn('data-video="dQw4w9WgXcQ"', html)
        self.assertNotIn('prod-placeholder"><i', html)

    def test_english_shop_and_landing_page(self):
        from .models import LandingPage, Product, ProductImage
        Shop.objects.filter(pk=self.shop.pk).update(storefront_language='en')
        product = Product.objects.create(shop=self.shop, name='Saree', price=900, stock_quantity=9, image=_png_upload(),
                                         video_url='https://youtu.be/dQw4w9WgXcQ')
        ProductImage.objects.create(product=product, image=_png_upload('2.png', (700, 700)), position=1)
        html = self.client.get(f'/shop/gallery/product/{product.id}/', HTTP_HOST='localhost').content.decode()
        for text in ('Tap to zoom', 'Watch video', 'Next photo', 'Apply'):
            self.assertIn(text, html)
        self.assertNotIn('লাগান', html)
        LandingPage.objects.create(shop=self.shop, product=product, headline='Best saree', slug='saree')
        html = self.client.get('/shop/gallery/l/saree/', HTTP_HOST='localhost').content.decode()
        self.assertEqual(html.count('data-zoom="'), 2)
        self.assertIn('data-video="dQw4w9WgXcQ"', html)

    def test_coupon_button_says_add(self):
        from .models import Product
        product = Product.objects.create(shop=self.shop, name='Saree', price=900, stock_quantity=9)
        html = self.client.get(f'/shop/gallery/product/{product.id}/', HTTP_HOST='localhost').content.decode()
        self.assertIn('onclick="applyCoupon()">যোগ করুন</button>', html)

    def test_exports_carry_every_photo_and_the_video(self):
        import csv
        import io
        from . import platform_export
        from .models import Product, ProductImage
        product = Product.objects.create(shop=self.shop, name='Saree', price=900, stock_quantity=9, image=_png_upload(),
                                         video_url='https://youtu.be/dQw4w9WgXcQ')
        ProductImage.objects.create(product=product, image=_png_upload('2.png', (700, 700)), position=1)
        ProductImage.objects.create(product=product, image=_png_upload('3.png', (700, 700)), position=2)
        absolute = lambda url: 'https://x.test' + url                     # noqa: E731
        woo = list(csv.DictReader(io.StringIO(platform_export.woocommerce_csv(self.shop, absolute))))
        self.assertEqual(len(woo[0]['Images'].split(', ')), 3)
        shopify = list(csv.DictReader(io.StringIO(platform_export.shopify_csv(self.shop, absolute))))
        self.assertEqual([row['Image Position'] for row in shopify], ['1', '2', '3'])
        self.assertEqual(shopify[2]['Title'], '')                           # বাড়তি ছবির সারিতে শুধু Handle আর ছবি
        from openpyxl import load_workbook
        data = self.client.get(reverse('export_all_data'))
        sheet = load_workbook(io.BytesIO(data.content), read_only=True)['প্রোডাক্ট']
        rows = list(sheet.iter_rows(values_only=True))
        self.assertEqual(rows[0][12:14], ('আরও ছবি', 'YouTube ভিডিও'))
        self.assertEqual(len(rows[1][12].split('\n')), 2)
        self.assertEqual(rows[1][13], 'https://youtu.be/dQw4w9WgXcQ')


class StorefrontPolishTests(ShopTestMixin, TestCase):
    """দোকানের ওয়েবসাইট: শেয়ার প্রিভিউ, ছোট ছবি, পেজিং, সাজানো, ক্যাটাগরির লিংক, বাংলা লেখা।"""

    def setUp(self):
        import tempfile
        self.media = tempfile.mkdtemp()
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        import shutil
        self.addCleanup(shutil.rmtree, self.media, True)
        self.user, self.shop = self.make_shop(slug='polish')

    def _product(self, **fields):
        from .models import Product
        data = {'shop': self.shop, 'name': 'Saree', 'price': 900, 'cost_price': 500, 'stock_quantity': 9}
        data.update(fields)
        return Product.objects.create(**data)

    def test_uploaded_photo_is_shrunk_with_thumbnail(self):
        from PIL import Image
        product = self._product(image=_png_upload())
        product.refresh_from_db()
        self.assertTrue(product.image.name.endswith('.jpg'))
        self.assertEqual((product.image_width, product.image_height), (1200, 800))
        with Image.open(product.image.path) as main, Image.open(product.thumbnail.path) as thumb:
            self.assertEqual(main.size, (1200, 800))
            self.assertEqual(main.mode, 'RGB')                     # স্বচ্ছ অংশ সাদা, কালো না
            self.assertEqual(max(thumb.size), 480)
        self.assertIn('-thumb', product.thumb_url)

    def test_old_photos_are_fixed_by_command(self):
        from django.core.management import call_command
        from .models import Product
        product = self._product(image=_png_upload())
        Product.objects.filter(pk=product.pk).update(thumbnail=None, image_width=None)
        call_command('optimize_images', stdout=open(os.devnull, 'w'))
        product.refresh_from_db()
        self.assertTrue(product.thumbnail)
        self.assertEqual(product.image_width, 1200)

    def test_product_page_has_facebook_preview_and_bangla(self):
        product = self._product(name='জামদানি শাড়ি', price=2400, compare_price=3000, stock_quantity=3,
                                description='হাতে বোনা খাঁটি জামদানি।', image=_png_upload())
        html = self.client.get(f'/shop/polish/product/{product.id}/', HTTP_HOST='localhost').content.decode()
        self.assertIn('<meta property="og:title" content="জামদানি শাড়ি — Shop 01711111111">', html)
        self.assertIn('<meta property="og:type" content="product">', html)
        self.assertIn('<meta property="og:image" content="http://localhost/media/products/', html)
        self.assertIn('<meta property="og:image:width" content="1200">', html)
        self.assertIn('<meta property="product:price:amount" content="2400.00">', html)
        self.assertIn('৳2400 (20% ছাড়) · হাতে বোনা খাঁটি জামদানি।', html)
        self.assertNotIn('user-scalable=no', html)
        for english in ('In Stock', 'Only ', 'Privacy Policy', 'My Cart', 'Premium E-commerce'):
            self.assertNotIn(english, html)
        self.assertIn('আর মাত্র ৩টা আছে', html)

    def test_home_pages_in_24s_with_load_more(self):
        for i in range(30):
            self._product(name=f'Item {i}', price=100 + i)
        html = self.client.get('/shop/polish/', HTTP_HOST='localhost').content.decode()
        self.assertEqual(html.count('class="prod-card"'), 24)
        self.assertIn('id="loadMore"', html)
        self.assertIn('(৩০টা)', html)
        more = self.client.get('/shop/polish/?page=2&partial=1', HTTP_HOST='localhost')
        self.assertEqual(more.content.decode().count('class="prod-card"'), 6)
        self.assertEqual(more['X-Next-Page'], '')
        cheap = self.client.get('/shop/polish/?sort=price_asc', HTTP_HOST='localhost').content.decode()
        self.assertLess(cheap.index('Item 0<'), cheap.index('Item 1<'))
        dear = self.client.get('/shop/polish/?sort=price_desc', HTTP_HOST='localhost').content.decode()
        self.assertLess(dear.index('Item 29<'), dear.index('Item 28<'))

    def test_category_has_its_own_link(self):
        from .models import Category
        sarees = Category.objects.create(shop=self.shop, name='শাড়ি')
        self._product(name='Katan', category=sarees)
        self._product(name='Lungi')
        page = self.client.get(f'/shop/polish/category/{sarees.id}/', HTTP_HOST='localhost')
        html = page.content.decode()
        self.assertIn('Katan', html)
        self.assertNotIn('Lungi', html)
        self.assertIn('<title>শাড়ি — Shop 01711111111</title>', html)
        self.assertRedirects(self.client.get(f'/shop/polish/?cat={sarees.id}', HTTP_HOST='localhost'),
                             f'/shop/polish/category/{sarees.id}/', fetch_redirect_response=False)
        other = Category.objects.create(shop=Shop.objects.create(user=User.objects.create_user(
            phone_number='01722222222', password='x-Pass-123'), name='Other'), name='X')
        self.assertEqual(self.client.get(f'/shop/polish/category/{other.id}/', HTTP_HOST='localhost').status_code, 404)


class CloudflareHostingTests(TestCase):
    """Cloudflare Containers-এ চালানো: health check আর মূল ঠিকানা (PRIMARY_HOST) যেন দোকান না ভাবে।"""

    def test_health_check(self):
        response = self.client.get('/healthz/', HTTP_HOST='localhost')
        self.assertEqual((response.status_code, response.content), (200, b'ok'))

    @override_settings(STORE_BASE_DOMAIN='sellpunch.com', PRIMARY_HOST='cf.sellpunch.com')
    def test_primary_host_is_the_main_site_not_a_shop(self):
        response = self.client.get('/accounts/login/', HTTP_HOST='cf.sellpunch.com')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateNotUsed(response, 'store/storefront/not_found.html')
        from .subdomains import is_valid_format
        self.assertFalse(is_valid_format('cf'))     # কোনো দোকান 'cf' নাম নিতে পারবে না


class POSTests(ShopTestMixin, TestCase):
    """POS: দাম, স্টক, ছাড়, VAT, ভাগ করে পেমেন্ট, ফেরত টাকা, বাকি, দুবার জমা, বিক্রি ফেরত, দিনশেষ।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=10, barcode='111222333')
        self.cap = Product.objects.create(shop=self.shop, name='Cap', price=Decimal('199.50'), cost_price=100,
                                          stock_quantity=2)

    def sell(self, **payload):
        payload.setdefault('payments', [{'method': 'cash', 'amount': 0, 'full': True}])
        return self.client.post(reverse('pos_checkout'), data=json.dumps(payload), content_type='application/json')

    def test_totals_math(self):
        from .pos import compute_totals
        D = Decimal
        self.assertEqual(compute_totals([D('1000')], 'percent', 10, 0, 'exclusive'), (D('1000'), D('100.00'), 0, D('900')))
        self.assertEqual(compute_totals([D('1000')], 'amount', 5000, 0, 'exclusive')[1], D('1000'))   # ছাড় দামের বেশি না
        sub, disc, vat, total = compute_totals([D('1000')], 'amount', 0, D('7.5'), 'exclusive')
        self.assertEqual((vat, total), (D('75.00'), D('1075.00')))
        sub, disc, vat, total = compute_totals([D('1075')], 'amount', 0, D('7.5'), 'inclusive')
        self.assertEqual((vat, total), (D('75.00'), D('1075')))

    def test_sale_uses_server_price_and_gives_change(self):
        response = self.sell(items=[{'id': self.shirt.id, 'qty': 1}, {'id': self.shirt.id, 'qty': 1}],
                             discount={'type': 'amount', 'value': 50},
                             payments=[{'method': 'cash', 'amount': 1000, 'full': True}])
        data = response.json()
        self.assertTrue(data['success'], data)
        self.assertEqual((data['sale']['total'], data['sale']['change'], data['sale']['due']), (850, 150, 0))
        order = Order.objects.get(pk=data['sale']['id'])
        self.assertEqual((order.source, order.status, order.payment_method), ('pos', 'Delivered', 'Paid'))
        self.assertEqual(order.items.get().price, Decimal('450'))
        self.assertEqual(order.payments.get().amount, Decimal('850'))
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 8)

    def test_out_of_stock_rolls_back_everything(self):
        response = self.sell(items=[{'id': self.shirt.id, 'qty': 1}, {'id': self.cap.id, 'qty': 3}])
        self.assertEqual(response.status_code, 400)
        self.assertIn('স্টকে আছে মাত্র ২টা', response.json()['error'])
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 10)           # আগের প্রোডাক্টের স্টকও আগের মতো
        self.assertFalse(Order.objects.filter(source='pos').exists())

    def test_split_payment_vat_and_duplicate_submit(self):
        self.shop.pos_vat_percent = Decimal('5')
        self.shop.save()
        payload = dict(ref='abc-123', items=[{'id': self.cap.id, 'qty': 2}],
                       payments=[{'method': 'bkash', 'amount': 200, 'reference': 'TRX1'},
                                 {'method': 'cash', 'amount': 300}])
        first = self.sell(**payload).json()
        self.assertTrue(first['success'], first)
        order = Order.objects.get(pk=first['sale']['id'])
        self.assertEqual((order.vat_amount, order.total_amount), (Decimal('19.95'), Decimal('418.95')))
        self.assertEqual((order.payment_method, order.change_given), ('Mixed', Decimal('81.05')))
        again = self.sell(**payload).json()                        # নেট কেটে আবার পাঠালে
        self.assertEqual(again['sale']['id'], order.id)
        self.assertFalse(again['created'])
        self.cap.refresh_from_db()
        self.assertEqual(self.cap.stock_quantity, 0)

    def test_due_needs_customer_and_can_be_collected(self):
        partial = dict(items=[{'id': self.shirt.id, 'qty': 2}], payments=[{'method': 'cash', 'amount': 500}])
        self.assertIn('বাকি', self.sell(**partial).json()['error'])
        self.assertIn('নাম আর মোবাইল', self.sell(allow_due=True, **partial).json()['error'])
        sale = self.sell(allow_due=True, customer={'name': 'রহিম', 'phone': '০১৭১২৩৪৫৬৭৮'}, **partial).json()
        self.assertEqual((sale['sale']['due'], sale['sale']['customer']), (400, 'রহিম'))
        info = self.client.get(reverse('pos_customer'), {'phone': '01712345678'}).json()['customer']
        self.assertEqual((info['name'], info['due'], info['orders']), ('রহিম', 400, 1))
        too_much = self.client.post(reverse('pos_collect_due'), data=json.dumps(
            {'phone': '01712345678', 'amount': 500, 'method': 'cash'}), content_type='application/json')
        self.assertIn('মাত্র ৳400', too_much.json()['error'])
        paid = self.client.post(reverse('pos_collect_due'), data=json.dumps(
            {'phone': '01712345678', 'amount': 400, 'method': 'bkash'}), content_type='application/json').json()
        self.assertEqual((paid['collected'], paid['due_left']), (400, 0))

    def test_whole_bill_on_due_without_typing_amount(self):
        # টাকার ঘর খালি রেখে "বাকি রাখুন" টিক দিলে স্ক্রিন এটাই পাঠায়: অঙ্ক 0, full নয়
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 1}], payments=[{'method': 'cash', 'amount': 0, 'full': False}],
                         allow_due=True, customer={'name': 'রহিম', 'phone': '01712345678'}).json()
        self.assertTrue(sale['success'])
        self.assertEqual((sale['sale']['due'], sale['sale']['change']), (450, 0))

    def test_due_option_always_on_screen_and_csrf_cookie_set(self):
        response = self.client.get(reverse('pos'))
        html = response.content.decode()
        # আগে টাকার অঙ্ক না লিখলে বাকির টিক লুকিয়ে থাকত; এখন সবসময় আছে, সাথে "পুরোটা বাকি"
        self.assertIn('id="allow-due"', html)
        self.assertIn('data-due-all', html)
        self.assertIn('id="due-hint"', html)
        self.assertNotIn("$('due-check-row').style.display", html)
        # বিক্রি JS থেকে যায় — csrftoken কুকি না থাকলে "সার্ভার থেকে ঠিক উত্তর আসেনি" হতো
        self.assertIn('csrftoken', response.cookies)

    def test_owner_can_change_price_but_staff_cannot(self):
        owner = self.sell(items=[{'id': self.shirt.id, 'qty': 1, 'price': 400}]).json()
        self.assertEqual(owner['sale']['total'], 400)
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01733333333', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        cashier = self.sell(items=[{'id': self.shirt.id, 'qty': 1, 'price': 1}]).json()
        self.assertEqual(cashier['sale']['total'], 450)
        self.assertEqual(Order.objects.get(pk=cashier['sale']['id']).served_by, staff)
        blocked = self.client.post(reverse('pos_return', args=[cashier['sale']['id']]), data='{}',
                                   content_type='application/json')
        self.assertEqual(blocked.status_code, 403)                # ফেরতের অনুমতি নেই

    def test_return_restocks_refunds_and_day_close_adds_up(self):
        from django.utils import timezone
        from .pos import day_summary
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 3}],
                         payments=[{'method': 'cash', 'amount': 2000, 'full': True}]).json()['sale']
        self.sell(items=[{'id': self.cap.id, 'qty': 1}], payments=[{'method': 'card', 'amount': 0, 'full': True}])
        back = self.client.post(reverse('pos_return', args=[sale['id']]), data=json.dumps({'reason': 'সাইজ'}),
                                content_type='application/json').json()
        self.assertEqual(back['refunded'], 1350)
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 10)
        again = self.client.post(reverse('pos_return', args=[sale['id']]), data='{}', content_type='application/json')
        self.assertEqual(again.status_code, 400)
        summary = day_summary(self.shop, timezone.localdate())
        self.assertEqual((summary['count'], summary['net'], summary['returned_count']), (1, Decimal('199.50'), 1))
        self.assertEqual(summary['cash_in_drawer'], Decimal('0'))        # ১৩৫০ নিয়ে ১৩৫০ ফেরত
        self.assertEqual(summary['total_received'], Decimal('199.50'))   # শুধু কার্ডের বিক্রি রইল
        page = self.client.get(reverse('pos_day_close'))
        self.assertContains(page, 'দিনশেষের হিসাব')

    def give_back(self, sale_id, items=None, method=None):
        body = {'reason': 'সাইজ'}
        if items is not None:
            body['items'] = items
        if method:
            body['method'] = method
        return self.client.post(reverse('pos_return', args=[sale_id]), data=json.dumps(body),
                                content_type='application/json')

    def test_partial_return_keeps_discount_fair(self):
        from django.utils import timezone
        from .pos import day_summary
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 2}, {'id': self.cap.id, 'qty': 1}],
                         discount={'type': 'percent', 'value': 10}).json()['sale']
        self.assertEqual(sale['total'], 989.55)
        detail = self.client.get(reverse('pos_sale_detail', args=[sale['id']])).json()
        shirt_line = next(i for i in detail['items'] if i['product_id'] == self.shirt.id)
        self.assertEqual((shirt_line['qty'], shirt_line['unit_value']), (2, 405))     # ১০% ছাড় বাদে
        back = self.give_back(sale['id'], [{'item_id': shirt_line['item_id'], 'qty': 1}]).json()
        self.assertEqual((back['value'], back['refunded'], back['full']), (405, 405, False))
        order = Order.objects.get(pk=sale['id'])
        self.assertEqual((order.total_amount, order.discount, order.status), (Decimal('584.55'), Decimal('64.95'), 'Delivered'))
        self.assertEqual(order.items.get(product=self.shirt).quantity, 1)
        self.assertEqual(order.subtotal - order.discount, order.total_amount)
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 9)
        too_many = self.give_back(sale['id'], [{'item_id': shirt_line['item_id'], 'qty': 2}])
        self.assertIn('সর্বোচ্চ ১টা', too_many.json()['error'])
        summary = day_summary(self.shop, timezone.localdate())
        self.assertEqual((summary['net'], summary['refunded'], summary['returned_count']),
                         (Decimal('584.55'), Decimal('405'), 1))
        receipt = self.client.get(reverse('pos_receipt', args=[sale['id']]))
        self.assertContains(receipt, 'শার্ট × 1')
        rest = self.give_back(sale['id']).json()                       # বাকি সব
        self.assertTrue(rest['full'])
        self.assertEqual(rest['refunded'], 584.55)
        self.assertEqual(Order.objects.get(pk=sale['id']).status, 'Returned')

    def test_return_on_due_sale_reduces_due_first(self):
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 2}], payments=[{'method': 'cash', 'amount': 500}],
                         allow_due=True, customer={'name': 'করিম', 'phone': '01811111111'}).json()['sale']
        item_id = self.client.get(reverse('pos_sale_detail', args=[sale['id']])).json()['items'][0]['item_id']
        back = self.give_back(sale['id'], [{'item_id': item_id, 'qty': 1}], method='bkash').json()
        self.assertEqual((back['value'], back['refunded']), (450, 50))     # ৪০০ বাকি কাটল, ৫০ ফেরত
        order = Order.objects.get(pk=sale['id'])
        self.assertEqual((order.total_amount, order.advance_paid, order.due_amount),
                         (Decimal('450'), Decimal('450'), Decimal('0')))
        self.assertEqual(order.payments.get(kind='refund').method, 'bkash')

    def test_pages_render(self):
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 1}],
                         payments=[{'method': 'cash', 'amount': 500, 'full': True}]).json()['sale']
        screen = self.client.get(reverse('pos'))
        self.assertContains(screen, 'id="pos-config"')
        self.assertNotContains(screen, 'cost_price')
        receipt = self.client.get(reverse('pos_receipt', args=[sale['id']]))
        self.assertContains(receipt, 'নগদ দিয়েছেন')
        self.assertContains(receipt, '৳450')
        found = self.client.get(reverse('pos_sales'), {'q': f"ORD-{sale['id']}"}).json()['sales']
        self.assertEqual([s['id'] for s in found], [sale['id']])
        scan = self.client.post(reverse('barcode_lookup'), data=json.dumps({'barcode': '111222333'}),
                                content_type='application/json').json()
        self.assertEqual(scan['product']['id'], self.shirt.id)


class StorefrontThemeTests(ShopTestMixin, TestCase):
    def test_seller_picks_theme_and_storefront_uses_it(self):
        _user, shop = self.make_shop(slug='themeshop')
        html = self.client.get('/shop/themeshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('--orange: #F57224', html)                     # ডিফল্ট কমলা
        page = self.client.get(reverse('website_settings') + '?tab=design').content.decode()
        self.assertIn('data-theme="pink"', page)
        self.client.post(reverse('website_settings'), {'section': 'design', 'storefront_theme': 'pink',
                                                       'color_mode': 'theme', 'show_sold_count': 'on'})
        shop.refresh_from_db()
        self.assertEqual(shop.storefront_theme, 'pink')
        html = self.client.get('/shop/themeshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('--orange: #DB2777', html)
        self.assertNotIn('#FF8C42', html)

    def test_designs_and_custom_color(self):
        from .themes import palette_from_hex
        _user, shop = self.make_shop(slug='dshop')
        page = self.client.get(reverse('website_settings') + '?tab=design').content.decode()
        for design in ('classic', 'minimal', 'bold', 'soft'):
            self.assertIn(f'value="{design}"', page)
        self.client.post(reverse('website_settings'), {'section': 'design', 'storefront_design': 'bold',
                                                       'storefront_theme': 'blue', 'color_mode': 'custom',
                                                       'storefront_color': '1e88e5', 'show_sold_count': 'on'})
        shop.refresh_from_db()
        self.assertEqual((shop.storefront_design, shop.storefront_color), ('bold', '#1E88E5'))
        html = self.client.get('/shop/dshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('--orange: #1E88E5', html)
        self.assertIn('বোল্ড', page)
        self.assertIn('.app-top-bar { background: var(--orange)', html)          # বোল্ড ডিজাইনের CSS
        # থিমের রঙে ফিরলে নিজের রঙ মুছে যায়; ভুল কোড নেওয়া হয় না; অজানা ডিজাইন বাদ
        self.client.post(reverse('website_settings'), {'section': 'design', 'storefront_design': 'minimal',
                                                       'storefront_theme': 'green', 'color_mode': 'theme'})
        shop.refresh_from_db()
        self.assertEqual((shop.storefront_design, shop.storefront_color, shop.storefront_theme), ('minimal', '', 'green'))
        response = self.client.post(reverse('website_settings'), {'section': 'design', 'storefront_design': 'fancy',
                                                                  'color_mode': 'custom', 'storefront_color': 'red'})
        shop.refresh_from_db()
        self.assertEqual((shop.storefront_design, shop.storefront_color), ('minimal', ''))
        # খুব হালকা রঙ দিলে বাটনের সাদা লেখা পড়ার মতো গাঢ় হয়
        pale = palette_from_hex('#FFF59D')
        self.assertNotEqual(pale['primary'], '#FFF59D')
        self.assertEqual(len(pale['rgb'].split(',')), 3)
        html = self.client.get('/shop/dshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('--orange: #16A34A', html)
        self.assertIn('.shop-name-sf { letter-spacing: 0; text-transform: uppercase', html)   # মিনিমাল ডিজাইনের CSS

    def test_unknown_theme_rejected(self):
        _user, shop = self.make_shop(slug='themeshop2')
        self.client.post(reverse('website_settings'), {'section': 'design', 'storefront_theme': 'neon'})
        shop.refresh_from_db()
        self.assertEqual(shop.storefront_theme, 'orange')


@override_settings(FACEBOOK_WEBHOOK_VERIFY_TOKEN='verify-me', FACEBOOK_APP_SECRET='app-secret',
                   SITE_URL='https://sohojsell.onrender.com')
class FacebookCommentBotTests(ShopTestMixin, TestCase):
    PAGE = '111222333'

    def setUp(self):
        from django.core.cache import cache
        from .models import Product
        cache.clear()
        self.user, self.shop = self.make_shop(slug='fbshop')     # ট্রায়াল: Facebook চালু
        self.product = Product.objects.create(shop=self.shop, name='Three Piece', price=1450, compare_price=1800,
                                              cost_price=900, stock_quantity=4)
        self.conn = FacebookPageConnection.objects.create(shop=self.shop, page_id=self.PAGE, page_name='Munna Page',
                                                          page_access_token='PAGE-TOKEN')

    def _event(self, message='price?', comment='C1', sender='999', parent=None):
        post = f'{self.PAGE}_55'
        return {'object': 'page', 'entry': [{'id': self.PAGE, 'changes': [{'field': 'feed', 'value': {
            'item': 'comment', 'verb': 'add', 'comment_id': f'55_{comment}', 'post_id': post,
            'parent_id': parent or post, 'from': {'id': sender, 'name': 'Rahim Uddin'}, 'message': message}}]}]}

    def _post(self, payload, secret='app-secret'):
        import hashlib, hmac, json
        body = json.dumps(payload).encode()
        sig = 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.client.post(reverse('facebook_webhook'), body, content_type='application/json',
                                HTTP_X_HUB_SIGNATURE_256=sig)

    def _fake_graph(self, post_text=''):
        calls = []

        def fake_post(url, params=None, timeout=None, **kwargs):
            calls.append((url, kwargs))
            return FakeResponse({'recipient_id': '1', 'message_id': 'm1'} if url.endswith('/messages') else {'id': 'r1'})

        def fake_get(url, params=None, timeout=None):
            return FakeResponse({'message': post_text})
        return calls, fake_post, fake_get

    def test_webhook_verification(self):
        ok = self.client.get(reverse('facebook_webhook'), {'hub.mode': 'subscribe', 'hub.verify_token': 'verify-me',
                                                           'hub.challenge': '12345'})
        self.assertEqual((ok.status_code, ok.content), (200, b'12345'))
        bad = self.client.get(reverse('facebook_webhook'), {'hub.mode': 'subscribe', 'hub.verify_token': 'nope',
                                                            'hub.challenge': '12345'})
        self.assertEqual(bad.status_code, 403)

    def test_bad_signature_rejected(self):
        self.assertEqual(self._post(self._event(), secret='wrong').status_code, 403)

    def test_comment_gets_private_reply_with_product_from_post_code(self):
        from .models import FacebookCommentReply
        calls, fake_post, fake_get = self._fake_graph(post_text=f'নতুন থ্রি পিস 🔥 কোড #P{self.product.id}')
        with mock.patch('store.facebook_bot.requests.post', fake_post), \
                mock.patch('store.facebook_bot.requests.get', fake_get):
            self.assertEqual(self._post(self._event()).status_code, 200)
            self._post(self._event())                                   # Meta আবার পাঠালেও একবারই
            self._post(self._event(comment='C2'))                       # একই মানুষ, একই পোস্ট, আরেক কমেন্ট
        private = [c for c in calls if c[0].endswith(f'{self.PAGE}/messages')]
        self.assertEqual(len(private), 1)
        payload = private[0][1]['json']
        self.assertEqual(payload['recipient'], {'comment_id': '55_C1'})
        text = payload['message']['text']
        self.assertIn('Three Piece', text)
        self.assertIn('৳1,450', text)
        self.assertIn(f'https://sohojsell.onrender.com/shop/fbshop/product/{self.product.id}/', text)
        self.assertIn('Rahim', text)
        self.assertEqual(len([c for c in calls if c[0].endswith('55_C1/comments')]), 1)    # "ইনবক্স চেক করুন"
        record = FacebookCommentReply.objects.get(comment_id='55_C1')
        self.assertEqual((record.status, record.product), ('sent', self.product))

    def test_without_code_sends_shop_link_and_respects_toggles(self):
        calls, fake_post, fake_get = self._fake_graph(post_text='অফার চলছে!')
        self.conn.public_reply_enabled = False
        self.conn.save()
        with mock.patch('store.facebook_bot.requests.post', fake_post), \
                mock.patch('store.facebook_bot.requests.get', fake_get):
            self._post(self._event(message='dam koto'))
        self.assertIn('https://sohojsell.onrender.com/shop/fbshop/', calls[0][1]['json']['message']['text'])
        self.assertFalse([c for c in calls if c[0].endswith('/comments')])

        self.conn.comment_bot_enabled = False
        self.conn.save()
        calls.clear()
        with mock.patch('store.facebook_bot.requests.post', fake_post), \
                mock.patch('store.facebook_bot.requests.get', fake_get):
            self._post(self._event(comment='C9', sender='777'))
        self.assertEqual(calls, [])

    def test_ignores_page_own_comments_replies_and_basic_plan(self):
        calls, fake_post, fake_get = self._fake_graph()
        with mock.patch('store.facebook_bot.requests.post', fake_post), \
                mock.patch('store.facebook_bot.requests.get', fake_get):
            self._post(self._event(sender=self.PAGE))                          # পেইজের নিজের
            self._post(self._event(comment='C3', parent='55_C1'))              # কারো কমেন্টের রিপ্লাই
            self.shop.subscription_plan = 'Basic'
            self.shop.valid_until = timezone.localdate() + timedelta(days=10)
            self.shop.save()
            self._post(self._event(comment='C4', sender='888'))                # Basic-এ Facebook নেই
        self.assertEqual(calls, [])

    def test_product_code_matching(self):
        from .facebook_bot import find_product
        pid = self.product.id
        self.assertEqual(find_product(self.shop, f'P{pid} er dam?'), self.product)
        self.assertEqual(find_product(self.shop, f'code: #p-{pid}'), self.product)
        self.assertIsNone(find_product(self.shop, 'pp', 'app 12', f'SP{pid}'))


def _png_bytes():
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new('RGB', (40, 20), (200, 80, 40)).save(buf, format='PNG')
    return buf.getvalue()


class StorefrontCheckoutTests(ShopTestMixin, TestCase):
    """আসল ব্রাউজারের মতো CSRF চালু রেখে অর্ডার, ডেলিভারি এলাকা আর চার্জ।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(slug='coshop')
        self.product = Product.objects.create(shop=self.shop, name='Kurti', price=850, cost_price=500, stock_quantity=4)
        self.client.logout()

    def _order(self, client, **extra):
        import json
        body = {'cart': [{'id': self.product.id, 'qty': 2}], 'name': 'Rahim', 'phone': '০১৮১২-৩৪৫৬৭৮',
                'address': 'Road 2, Savar', **extra}
        token = client.cookies['csrftoken'].value if 'csrftoken' in client.cookies else ''
        return client.post('/shop/coshop/place-order/', json.dumps(body), content_type='application/json',
                           HTTP_HOST='localhost', HTTP_X_CSRFTOKEN=token)

    def test_real_browser_order_passes_csrf(self):
        from django.test import Client
        from .delivery import zones_for
        browser = Client(enforce_csrf_checks=True)
        home = browser.get('/shop/coshop/', HTTP_HOST='localhost')
        self.assertIn('csrftoken', browser.cookies)               # আগে এটাই ছিল না, তাই সব অর্ডার 403
        html = home.content.decode()
        self.assertIn('ঢাকার বাইরে', html)
        self.assertNotIn('const DELIVERY = 80', html)
        outside = zones_for(self.shop)[1]
        data = self._order(browser, zone=outside.id).json()
        self.assertTrue(data['success'], data)
        from .models import StorefrontOrder
        sf = StorefrontOrder.objects.get(pk=data['order_id'])
        self.assertEqual((sf.delivery_charge, sf.delivery_zone, sf.total_amount), (Decimal('120'), 'ঢাকার বাইরে', Decimal('1820')))
        self.assertEqual(sf.customer_phone, '01812345678')          # বাংলা সংখ্যাও ঠিক হয়ে যায়
        self.assertEqual((sf.order.source, sf.order.total_amount, sf.order.delivery_charge), ('storefront', Decimal('1820'), Decimal('120')))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 2)
        page = browser.get(data['redirect'], HTTP_HOST='localhost').content.decode()
        self.assertIn(f'ORD-{sf.order.id}', page)
        self.assertIn('ক্যাশ অন ডেলিভারি', page)

    def test_zone_from_another_shop_or_missing_is_rejected(self):
        from .delivery import zones_for
        _u, other = self.make_shop(phone='01799990000', slug='othershop')
        self.client.logout()
        data = self._order(self.client, zone=zones_for(other)[0].id).json()
        self.assertFalse(data['success'])
        self.assertFalse(self._order(self.client).json()['success'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 4)

    def test_free_delivery_threshold_and_bad_phone(self):
        from .delivery import zones_for
        self.shop.free_delivery_min = Decimal('1500')
        self.shop.save()
        data = self._order(self.client, zone=zones_for(self.shop)[1].id).json()
        from .models import StorefrontOrder
        self.assertEqual(StorefrontOrder.objects.get(pk=data['order_id']).delivery_charge, Decimal('0'))
        bad = self._order(self.client, zone=zones_for(self.shop)[0].id, phone='12345').json()
        self.assertFalse(bad['success'])

    def test_cannot_pick_online_when_shop_is_cod_only(self):
        from .delivery import zones_for
        data = self._order(self.client, zone=zones_for(self.shop)[0].id, payment='full').json()
        self.assertFalse(data['success'])

    def test_more_than_stock_is_rejected(self):
        import json
        from .delivery import zones_for
        response = self.client.post('/shop/coshop/place-order/', json.dumps({
            'cart': [{'id': self.product.id, 'qty': 9}], 'name': 'X', 'phone': '01812345678', 'address': 'Savar',
            'zone': zones_for(self.shop)[0].id}), content_type='application/json', HTTP_HOST='localhost')
        self.assertFalse(response.json()['success'])


@override_settings(PAYSTATION_TEST_SHOPS=['payshop'], STOREFRONT_PAYMENT_FEE_PERCENT='2')
class StorefrontOnlinePaymentTests(ShopTestMixin, TestCase):
    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(slug='payshop', payment_rule='advance_delivery',
                                              payout_method='bKash', payout_account='01711111111')
        self.product = Product.objects.create(shop=self.shop, name='Saree', price=1000, cost_price=700, stock_quantity=5)
        self.client.logout()

    def _place(self, payment):
        import json
        from .delivery import zones_for
        with mock.patch('store.paystation.initiate_payment',
                        return_value={'ok': True, 'payment_url': 'https://sandbox.paystation.com.bd/pay/abc'}) as init:
            response = self.client.post('/shop/payshop/place-order/', json.dumps({
                'cart': [{'id': self.product.id, 'qty': 1}], 'name': 'Karim', 'phone': '01811111111',
                'address': 'Savar', 'zone': zones_for(self.shop)[0].id, 'payment': payment}),
                content_type='application/json', HTTP_HOST='localhost')
        return response.json(), init

    def _verify(self, amount, status='success'):
        return mock.patch('store.paystation.verify_transaction', return_value={
            'status': status, 'amount': Decimal(amount), 'trx_id': 'TRX123', 'payment_method': 'bKash'})

    def test_delivery_advance_then_courier_collects_rest(self):
        from .couriers import cod_amount
        from .models import StorefrontPayment
        data, init = self._place('advance')
        self.assertEqual(data['redirect'], 'https://sandbox.paystation.com.bd/pay/abc')
        payment = StorefrontPayment.objects.get()
        self.assertEqual((payment.amount, payment.kind, payment.fee_amount, payment.net_amount),
                         (Decimal('60.00'), 'advance', Decimal('1.20'), Decimal('58.80')))
        self.assertIn('/shop/payshop/payment/return/?inv=SF-', init.call_args.kwargs['callback_url'])
        order = payment.order
        self.assertEqual(order.online_payment_status, 'pending')

        with self._verify('60'):
            back = self.client.get(f'/shop/payshop/payment/return/?inv={payment.invoice_number}&status=Successful',
                                   HTTP_HOST='localhost')
        page = self.client.get(back['Location'], HTTP_HOST='localhost').content.decode()
        self.assertIn('বাকি ৳1000 পণ্য হাতে পেয়ে', page)
        order.refresh_from_db()
        self.assertEqual((order.advance_paid, order.online_payment_status, order.status, order.payment_method),
                         (Decimal('60.00'), 'paid', 'Confirmed', 'COD'))
        self.assertEqual(cod_amount(order), 1000)

    def test_full_payment_via_ipn_makes_order_prepaid(self):
        from .couriers import cod_amount
        from .models import StorefrontPayment
        self._place('full')
        payment = StorefrontPayment.objects.get()
        self.assertEqual(payment.amount, Decimal('1060.00'))
        with self._verify('1060'):
            response = self.client.post(reverse('paystation_ipn'), {'invoice_number': payment.invoice_number})
        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        order = payment.order
        self.assertEqual((payment.status, order.payment_method, cod_amount(order)), ('Completed', 'Paid', 0))
        from .shop_payments import balance_summary
        self.assertEqual(balance_summary(self.shop)['due'], Decimal('1038.80'))

    def test_amount_mismatch_and_failed_payment_can_retry(self):
        from .models import StorefrontPayment
        data, _ = self._place('advance')
        payment = StorefrontPayment.objects.get()
        with self._verify('10'):
            self.client.get(f'/shop/payshop/payment/return/?inv={payment.invoice_number}', HTTP_HOST='localhost')
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Pending')
        self.client.get(f'/shop/payshop/payment/return/?inv={payment.invoice_number}&status=Cancelled',
                        HTTP_HOST='localhost')
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Failed')
        with self._verify('0', status='failed'):
            page = self.client.get(f'/shop/payshop/order/{payment.sf_order_id}/success/', HTTP_HOST='localhost')
        self.assertIn('৳60 পেমেন্ট করুন', page.content.decode())
        with mock.patch('store.paystation.initiate_payment',
                        return_value={'ok': True, 'payment_url': 'https://sandbox.paystation.com.bd/pay/again'}):
            retry = self.client.post(f'/shop/payshop/order/{payment.sf_order_id}/pay/', HTTP_HOST='localhost')
        self.assertEqual(retry['Location'], 'https://sandbox.paystation.com.bd/pay/again')
        self.assertEqual(StorefrontPayment.objects.count(), 2)

    def test_customer_who_left_the_payment_page_can_pay_later(self):
        """অনলাইনে দেবেন বলে অর্ডার দিয়ে অন্য পাতায় চলে গেলে: ওয়েবসাইটের উপরের বার, অন্য ফোন থেকে ট্র্যাক পাতা, সেলারের লিংক।"""
        from . import order_flow
        from .models import StorefrontPayment
        self._place('full')
        first = StorefrontPayment.objects.get()
        order = first.order
        # একই ব্রাউজারে দোকানের যেকোনো পাতায় উপরে "পেমেন্ট বাকি"
        for url in ('/shop/payshop/', f'/shop/payshop/product/{self.product.id}/'):
            html = self.client.get(url, HTTP_HOST='localhost').content.decode()
            self.assertIn(f'অর্ডার #{order.id}-এর ৳1,060 অনলাইন পেমেন্ট এখনো হয়নি।', html)
            self.assertIn(f'/shop/payshop/order/{first.sf_order_id}/pay/', html)
        # অন্য ফোন: অর্ডার নম্বর আর মোবাইল দিয়ে ট্র্যাক পাতা → পেমেন্ট করুন
        other = Client()
        found = other.get('/shop/payshop/track/', {'order': order.id, 'phone': '01811111111'}, HTTP_HOST='localhost')
        track_url = found['Location']
        with self._verify('0', status='failed'):
            page = other.get(track_url, HTTP_HOST='localhost').content.decode()
        for needle in ('অনলাইন পেমেন্ট বাকি', '৳১,০৬০ পেমেন্ট করুন', 'অর্ডার দেওয়ার ২৪ ঘণ্টার মধ্যে পেমেন্ট না হলে',
                       f'/t/{order_flow.track_code(order)}/pay/'):
            self.assertIn(needle, page)
        self.assertNotIn(f'/order/{first.sf_order_id}/', page)      # অর্ডার পাতা (নাম-ঠিকানা) এই ব্রাউজারে না
        with mock.patch('store.paystation.initiate_payment',
                        return_value={'ok': True, 'payment_url': 'https://sandbox.paystation.com.bd/pay/later'}) as init:
            go = other.post(track_url + 'pay/', HTTP_HOST='localhost')
        self.assertEqual(go['Location'], 'https://sandbox.paystation.com.bd/pay/later')
        second = StorefrontPayment.objects.latest('created_at')
        self.assertEqual((second.amount, second.kind, init.call_args.kwargs['amount']),
                         (Decimal('1060.00'), 'full', Decimal('1060.00')))
        # টাকা দিয়ে ফেরা: অন্য ফোনে অর্ডার পাতা না, ট্র্যাক পাতায়
        with self._verify('1060'):
            back = other.get(f'/shop/payshop/payment/return/?inv={second.invoice_number}&status=Successful',
                             HTTP_HOST='localhost')
        self.assertTrue(back['Location'].endswith(f'/t/{order_flow.track_code(order)}/'))
        done = other.get(back['Location'], HTTP_HOST='localhost').content.decode()
        self.assertIn('পেমেন্ট সফল হয়েছে, ধন্যবাদ!', done)
        self.assertNotIn('অনলাইন পেমেন্ট বাকি', done)
        order.refresh_from_db()
        self.assertEqual((order.online_payment_status, order.status, order.advance_paid), ('paid', 'Confirmed', Decimal('1060.00')))
        self.assertNotIn('অনলাইন পেমেন্ট এখনো হয়নি', self.client.get('/shop/payshop/', HTTP_HOST='localhost').content.decode())
        # ভুল কোডে পেমেন্ট শুরু হয় না
        self.assertTrue(other.post(f'/shop/payshop/t/{order.id}-bad/pay/', HTTP_HOST='localhost')['Location']
                        .endswith('/track/'))

    def test_seller_sends_payment_link_and_amount_follows_edits(self):
        from . import order_flow, shop_payments
        from .models import StorefrontPayment
        self._place('advance')
        order = StorefrontPayment.objects.get().order
        self.client.force_login(self.user)
        page = self.client.get(reverse('order_edit', args=[order.id])).content.decode()
        self.assertIn('অনলাইন পেমেন্ট বাকি — ৳৬০', page)
        self.assertIn(order_flow.track_link(self.shop, order), page)
        self.assertIn('https://wa.me/8801811111111?text=', page)
        self.assertIn(f"{reverse('order_edit', args=[order.id])}#pay-link", self.client.get(reverse('order_list')).content.decode())
        # সেলার ডেলিভারি চার্জ বদলালে অগ্রিমও নতুন হিসাবে
        order.delivery_charge, order.total_amount = Decimal('120'), Decimal('1120')
        order.save(update_fields=['delivery_charge', 'total_amount'])
        pending = shop_payments.pending_payment(order)
        self.assertEqual((pending['amount'], pending['choice']), (Decimal('120.00'), 'advance'))
        self.assertIsNotNone(pending['cancel_at'])
        # কনফার্ম করলে আর নিজে থেকে বাতিল হয় না, তবু টাকা দেওয়া যায়
        order.status = 'Confirmed'
        order.save(update_fields=['status'])
        self.assertIsNone(shop_payments.pending_payment(order)['cancel_at'])
        order.status = 'Cancelled'
        order.save(update_fields=['status'])
        self.assertIsNone(shop_payments.pending_payment(order))
        self.assertNotIn('id="pay-link"', self.client.get(reverse('order_edit', args=[order.id])).content.decode())

    def test_gateway_off_means_cash_on_delivery_only(self):
        with override_settings(PAYSTATION_TEST_SHOPS=[]):
            html = self.client.get('/shop/payshop/', HTTP_HOST='localhost').content.decode()
            self.assertNotIn('value="advance"', html)
            data, init = self._place('cod')
            self.assertTrue(data['success'])
            init.assert_not_called()

    def test_master_records_payout_and_seller_sees_balance(self):
        from .models import ShopPayout, StorefrontPayment
        self._place('full')
        payment = StorefrontPayment.objects.get()
        with self._verify('1060'):
            self.client.post(reverse('paystation_ipn'), {'invoice_number': payment.invoice_number})
        admin = User.objects.create_superuser(phone_number='01900000009', password='admin-pass-1')
        self.client.force_login(admin)
        page = self.client.get(reverse('master_settlements')).content.decode()
        self.assertIn('1039', page)
        self.client.post(reverse('master_settlements'), {'shop_id': self.shop.pk, 'amount': '5000'})
        self.assertFalse(ShopPayout.objects.exists())                 # পাওনার বেশি না
        self.client.post(reverse('master_settlements'), {'shop_id': self.shop.pk, 'amount': '1000', 'reference': 'BK1'})
        self.assertEqual(ShopPayout.objects.get().amount, Decimal('1000'))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('master_settlements')).status_code, 302)
        seller_page = self.client.get(reverse('website_settings') + '?tab=payment').content.decode()
        self.assertIn('৳৩৯', seller_page)                              # বাকি ৩৯ টাকা ৭ দিনের অপেক্ষায়


class WebsiteSettingsTests(ShopTestMixin, TestCase):
    def setUp(self):
        self.user, self.shop = self.make_shop(slug='webshop')

    def _post(self, data, files=None):
        return self.client.post(reverse('website_settings'), {**data, **(files or {})})

    def test_every_tab_opens(self):
        for tab in ['store', 'design', 'banners', 'categories', 'delivery', 'payment', 'contact']:
            response = self.client.get(reverse('website_settings') + f'?tab={tab}')
            self.assertEqual(response.status_code, 200, tab)
        self.assertRedirects(self.client.get('/banners/'), '/website/?tab=banners', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/categories/'), '/website/?tab=categories', fetch_redirect_response=False)

    def test_store_design_and_contact_save_separately(self):
        self._post({'section': 'store', 'name': 'Munna Fashion', 'phone': '01711111111', 'address': 'Savar',
                    'subdomain': 'webshop'})
        self._post({'section': 'design', 'storefront_theme': 'green', 'announcement_text': 'ঈদ অফার চলছে',
                    'storefront_tagline': 'খাঁটি সুতি'})
        self._post({'section': 'contact', 'whatsapp_number': '০১৭১২-৩৪৫৬৭৮', 'return_policy': '৩ দিনে বদল'})
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.name, self.shop.storefront_theme, self.shop.whatsapp_number),
                         ('Munna Fashion', 'green', '8801712345678'))
        html = self.client.get('/shop/webshop/', HTTP_HOST='localhost').content.decode()
        for text in ['ঈদ অফার চলছে', 'wa.me/8801712345678', 'রিটার্ন<br>পলিসি']:
            self.assertIn(text, html)
        self.assertNotIn('14 Days', html)
        self.assertNotIn('coming soon', html)
        bad = self._post({'section': 'contact', 'whatsapp_number': '12345'})
        self.assertEqual(bad.status_code, 200)

    def test_banners_upload_toggle_delete(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Banner
        self._post({'section': 'banner_add', 'title': 'Eid'},
                   {'image': SimpleUploadedFile('b.png', _png_bytes(), content_type='image/png')})
        banner = Banner.objects.get(shop=self.shop)
        self.assertEqual(self.client.get(reverse('website_banner_delete', args=[banner.pk])).status_code, 405)
        self.client.post(reverse('website_banner_toggle', args=[banner.pk]))
        banner.refresh_from_db()
        self.assertFalse(banner.is_active)
        self.client.post(reverse('website_banner_delete', args=[banner.pk]))
        self.assertFalse(Banner.objects.exists())

    def test_categories_add_rename_delete_keeps_products(self):
        from .models import Category, Product
        self._post({'section': 'category_add', 'name': '  শাড়ি  '})
        self._post({'section': 'category_add', 'name': 'শাড়ি'})          # একই নাম দুবার না
        category = Category.objects.get(shop=self.shop)
        product = Product.objects.create(shop=self.shop, category=category, name='P', price=10, cost_price=5)
        self.client.post(reverse('website_category_rename', args=[category.pk]), {'name': 'জামদানি'})
        category.refresh_from_db()
        self.assertEqual(category.name, 'জামদানি')
        self.client.post(reverse('website_category_delete', args=[category.pk]))
        product.refresh_from_db()
        self.assertIsNone(product.category)

    def test_delivery_zones_and_last_zone_cannot_be_deleted(self):
        from .delivery import zones_for
        from .models import DeliveryZone
        zones = zones_for(self.shop)
        self._post({'section': 'zone_add', 'name': 'সাভার', 'charge': '80', 'is_active': 'on'})
        self.client.post(reverse('website_zone_update', args=[zones[0].pk]), {'name': 'ঢাকা সিটি', 'charge': '70', 'is_active': 'on'})
        zones[0].refresh_from_db()
        self.assertEqual((zones[0].name, zones[0].charge), ('ঢাকা সিটি', Decimal('70')))
        for zone in DeliveryZone.objects.filter(shop=self.shop):
            self.client.post(reverse('website_zone_delete', args=[zone.pk]))
        self.assertEqual(DeliveryZone.objects.filter(shop=self.shop).count(), 1)
        self._post({'section': 'delivery', 'free_delivery_min': '2000'})
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.free_delivery_min, Decimal('2000'))

    def test_online_payment_rule_needs_payout_account(self):
        self._post({'section': 'payment', 'online_enabled': 'on', 'payment_rule': 'online_only'})
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.payment_rule, 'cod')
        self._post({'section': 'payment', 'online_enabled': 'on', 'payment_rule': 'online_only', 'payout_method': 'bKash',
                    'payout_account': '01712345678', 'payout_account_name': 'Munna'})
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.payment_rule, 'online_only')

    def test_online_switch_off_means_cash_on_delivery_only(self):
        from . import shop_payments
        Shop.objects.filter(pk=self.shop.pk).update(payment_rule='advance_delivery', payout_method='bKash',
                                                    payout_account='01712345678')
        self.assertIn('অনলাইনে পেমেন্ট নিন', self.client.get(reverse('website_settings') + '?tab=payment').content.decode())
        self._post({'section': 'payment', 'payment_rule': 'advance_delivery', 'payout_method': 'bKash',
                    'payout_account': '01712345678'})                     # সুইচ বন্ধ
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.payment_rule, 'cod')
        with override_settings(PAYSTATION_TEST_SHOPS=[self.shop.slug]):
            self.assertEqual(shop_payments.checkout_choices(self.shop), ['cod'])
            self._post({'section': 'payment', 'online_enabled': 'on', 'payout_method': 'bKash',
                        'payout_account': '01712345678'})                 # চালু, নিয়ম না বাছলে কাস্টমার বেছে নেবে
            self.shop.refresh_from_db()
            self.assertEqual(shop_payments.checkout_choices(self.shop), ['cod', 'full'])

    def test_staff_without_settings_permission_blocked(self):
        from .models import StaffProfile
        staff_user = User.objects.create_user(phone_number='01811112222', password='staff-pass-1')
        StaffProfile.objects.create(user=staff_user, shop=self.shop, can_manage_settings=False)
        self.client.force_login(staff_user)
        self.assertRedirects(self.client.get(reverse('website_settings')), reverse('dashboard'),
                             fetch_redirect_response=False)


@override_settings(PAYSTATION_TEST_SHOPS=['postshop'])
class PaymentReturnByPostTests(ShopTestMixin, TestCase):
    def test_gateway_post_back_is_not_blocked_by_csrf(self):
        import json
        from django.test import Client
        from .delivery import zones_for
        from .models import Product, StorefrontPayment
        _u, shop = self.make_shop(slug='postshop', payment_rule='online_only', payout_method='bKash',
                                  payout_account='01711111111')
        product = Product.objects.create(shop=shop, name='Bag', price=500, cost_price=300, stock_quantity=3)
        browser = Client(enforce_csrf_checks=True)
        browser.get('/shop/postshop/', HTTP_HOST='localhost')
        with mock.patch('store.paystation.initiate_payment', return_value={'ok': True, 'payment_url': 'https://x/pay'}):
            browser.post('/shop/postshop/place-order/', json.dumps({
                'cart': [{'id': product.id, 'qty': 1}], 'name': 'A', 'phone': '01811111111', 'address': 'Savar',
                'zone': zones_for(shop)[0].id, 'payment': 'full'}), content_type='application/json',
                HTTP_HOST='localhost', HTTP_X_CSRFTOKEN=browser.cookies['csrftoken'].value)
        payment = StorefrontPayment.objects.get()
        with mock.patch('store.paystation.verify_transaction', return_value={
                'status': 'success', 'amount': payment.amount, 'trx_id': 'T1', 'payment_method': 'Nagad'}):
            response = browser.post(f'/shop/postshop/payment/return/?inv={payment.invoice_number}',
                                    {'status': 'Successful', 'trx_id': 'T1'}, HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Completed')


class DashboardTests(ShopTestMixin, TestCase):
    """ড্যাশবোর্ড: আজকের বিক্রি-লাভ (ডেলিভারি চার্জ বাদে), ঢাকার দিন ধরে চার্ট, স্টাফের অনুমতি, সেটআপের ধাপ।"""

    def setUp(self):
        from .models import Customer, Product
        self.user, self.shop = self.make_shop()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=10)
        self.customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01812345678', address='Savar')

    def order(self, *, source='storefront', status='Pending', qty=1, delivery=0, discount=0, when=None, cost=300):
        order = Order.objects.create(shop=self.shop, customer=self.customer, source=source, status=status,
                                     delivery_charge=delivery, discount=discount,
                                     total_amount=Decimal('450') * qty + delivery - discount)
        OrderItem.objects.create(order=order, product=self.shirt, price=Decimal('450'), quantity=qty, cost_price=cost)
        if when is not None:
            Order.objects.filter(pk=order.pk).update(created_at=when)
        return order

    def test_sidebar_is_light_and_readable(self):
        # কালো সাইডবারে ধূসর লেখা পড়া যেত না — এখন সাদা পটভূমি, গাঢ় লেখা, গাঢ় লোগো
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('--sb-bg: #ffffff;', html)
        self.assertIn('brand/sellpunch-wordmark.svg', html)
        self.assertNotIn('sellpunch-wordmark-white.svg', html)
        self.assertNotIn('color: rgba(255,255,255,.75)', html)

    def test_mobile_sidebar_fits_screen_so_logout_shows(self):
        # ফোনে 100vh ব্রাউজারের বার ধরে না — সাইডবার লম্বা হয়ে লগআউট বারের নিচে চাপা পড়ত
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('position: fixed; top: 0; bottom: 0; left: 0; z-index: 999;', html)
        self.assertIn('height: auto; min-height: 0; max-height: 100dvh;', html)
        self.assertIn('class="sb-logout"', html)
        self.assertIn(reverse('logout'), html)

    def test_today_sales_profit_and_change(self):
        from . import dashboard
        now = timezone.now()
        self.order(source='pos', status='Delivered', qty=2, discount=50)          # ৮৫০, লাভ ২৫০
        self.order(delivery=60)                                                   # ৪৫০ (+৬০ ডেলিভারি), লাভ ১৫০
        self.order(status='Cancelled', qty=5)                                     # ধরা হবে না
        self.order(source='pos', status='Delivered', when=now - timedelta(days=1), qty=2, discount=250)  # গতকাল ৬৫০
        numbers = dashboard.today_numbers(self.shop, timezone.localdate())
        self.assertEqual((numbers['sales'], numbers['sales_pos'], numbers['sales_online']),
                         (Decimal('1300'), Decimal('850'), Decimal('450')))
        self.assertEqual(numbers['profit'], Decimal('400'))
        self.assertEqual(numbers['sales_change'], {'dir': 'up', 'text': '১০০%'})
        self.assertFalse(numbers['profit_missing_cost'])
        self.order(source='pos', status='Delivered', cost=0)
        self.assertTrue(dashboard.today_numbers(self.shop, timezone.localdate())['profit_missing_cost'])

    def test_chart_uses_dhaka_day(self):
        from datetime import date, datetime, timezone as dt_timezone
        from . import dashboard
        # ঢাকায় ১০ নভেম্বর রাত ১:৩০ = UTC-তে ৯ নভেম্বর সন্ধ্যা ৭:৩০
        self.order(source='pos', status='Delivered', when=datetime(2026, 11, 9, 19, 30, tzinfo=dt_timezone.utc))
        self.order(when=datetime(2026, 11, 4, 8, 0, tzinfo=dt_timezone.utc))
        chart = dashboard.sales_chart(self.shop, date(2026, 11, 10), 7)
        self.assertEqual(len(chart['bars']), 7)
        self.assertEqual(chart['bars'][-1]['pos'], Decimal('450'))
        self.assertTrue(chart['bars'][-1]['is_today'])
        self.assertEqual(chart['bars'][0]['online'], Decimal('450'))
        self.assertEqual(chart['total'], Decimal('900'))
        self.assertEqual(chart['bars'][-1]['top_pct'], 90.0)        # সবচেয়ে উঁচু দাগ ৫০০
        self.assertEqual(len(dashboard.sales_chart(self.shop, date(2026, 11, 10), 30)['bars']), 30)

    def test_page_is_bangla_and_lists_work_to_do(self):
        self.order(delivery=60)
        self.order(source='pos', status='Delivered', qty=2)
        self.shirt.stock_quantity = 0
        self.shirt.save()
        html = self.client.get(reverse('dashboard')).content.decode()
        for text in ['আজকের বিক্রি', 'আজকের লাভ', 'এখন যা করতে হবে', '১টা নতুন অর্ডার কনফার্ম করুন',
                     '১টা প্রোডাক্ট স্টকে নেই', 'বিক্রির হিসাব', 'সাম্প্রতিক অর্ডার ও বিক্রি', '৳1,350', 'রহিম']:
            self.assertIn(text, html)
        for english in ['Welcome back', 'Recent Orders', 'No orders yet', "Today's Sales"]:
            self.assertNotIn(english, html)
        self.assertEqual(self.client.get(reverse('dashboard') + '?days=30').status_code, 200)
        self.assertEqual(self.client.get(reverse('dashboard') + '?days=abc').status_code, 200)

    def test_staff_without_report_permission_sees_no_money(self):
        from .models import StaffProfile
        self.order(source='pos', status='Delivered')
        staff = User.objects.create_user(phone_number='01922222222', password='Test-pass-123', name='Karim')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('দোকানে বিক্রি', html)
        for hidden in ['আজকের লাভ', 'আজকের বিক্রি', 'বিক্রির হিসাব', 'দোকান পুরোপুরি চালু করুন', reverse('billing')]:
            self.assertNotIn(hidden, html)

    def test_setup_steps_disappear_when_done(self):
        from .models import Banner
        from . import dashboard
        Order.objects.all().delete()
        self.assertIn('দোকান পুরোপুরি চালু করুন', self.client.get(reverse('dashboard')).content.decode())
        Shop.objects.filter(pk=self.shop.pk).update(logo='shop_logos/logo.png', steadfast_api_key='k',
                                                    steadfast_secret_key='s')
        Banner.objects.create(shop=self.shop, image='banners/b.jpg')
        self.order(source='pos', status='Delivered')
        self.shop.refresh_from_db()
        steps = dashboard.setup_steps(self.shop, plan_has_facebook=False)
        self.assertTrue(steps['complete'], steps)
        # Facebook-এর ধাপ শুধু Meta অনুমোদন দিয়ে HQ-তে চালু হলে
        self.assertTrue(dashboard.setup_steps(self.shop, plan_has_facebook=True)['complete'])
        from django.core.cache import cache
        from .marketing import FACEBOOK_LIVE_CACHE
        cache.set(FACEBOOK_LIVE_CACHE, True)
        self.addCleanup(cache.delete, FACEBOOK_LIVE_CACHE)
        self.assertEqual(dashboard.setup_steps(self.shop, plan_has_facebook=True)['next']['key'], 'facebook')

    def test_small_helpers(self):
        from . import dashboard
        now = timezone.now()
        self.assertEqual(dashboard.bn_ago(now - timedelta(seconds=20), now), 'এইমাত্র')
        self.assertEqual(dashboard.bn_ago(now - timedelta(minutes=12), now), '১২ মিনিট আগে')
        self.assertEqual(dashboard.short_taka(1500), '1.5 হাজার')
        self.assertEqual(dashboard.short_taka(250000), '2.5 লাখ')
        self.assertEqual(dashboard.nice_ceiling(3740), 4000)
        self.assertEqual(dashboard.nice_ceiling(12300), 15000)


class SmsPanelTests(ShopTestMixin, TestCase):
    """SMS প্যানেল: ঠিক খরচ (বাংলা ৭০/৬৭), ব্যালেন্স আগে কাটা আর যা যায়নি তা ফেরত, কাদের পাঠানো হবে, কেনা, অনুমতি।"""

    def setUp(self):
        from .models import Customer
        self.user, self.shop = self.make_shop()
        Shop.objects.filter(pk=self.shop.pk).update(sms_balance=100)
        self.rahim = Customer.objects.create(shop=self.shop, name='রহিম', phone='01812345678', address='Savar')

    def balance(self):
        return Shop.objects.values_list('sms_balance', flat=True).get(pk=self.shop.pk)

    def order(self, customer, days_ago=0, **extra):
        order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('500'), **extra)
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        return order

    def test_cost_and_numbers(self):
        from . import sms
        self.assertEqual([sms.segments('a' * n) for n in (1, 160, 161, 306, 307)], [1, 1, 2, 2, 3])
        self.assertEqual([sms.segments('অ' * n) for n in (70, 71, 134, 135)], [1, 2, 2, 3])
        self.assertEqual(sms.segments('Hi €'), 1)                     # ইউনিকোড ধরা হয় (সাবধানী হিসাব)
        self.assertEqual(sms.segments('a' * 159 + '€'), 3)
        good, bad = sms.split_phone_text('01712345678, +880 1812-345678\n০১৯১২৩৪৫৬৭৮ 01712345678; 12345')
        self.assertEqual(good, ['01712345678', '01812345678', '01912345678'])
        self.assertEqual(bad, ['12345'])
        self.assertEqual(sms.count_for_amount(200), 500)
        self.assertEqual(sms.parse_buy_amount('১,০০০'), (1000, ''))
        self.assertIsNone(sms.parse_buy_amount('20')[0])

    def test_charges_first_and_refunds_what_failed(self):
        from . import sms
        from .models import SmsLog
        calls = []

        def gateway(batch, message):
            calls.append(list(batch))
            return (False, 'বন্ধ নম্বর') if len(calls) == 2 else (True, 'ok')

        with mock.patch.object(sms, 'GATEWAY_BATCH', 2):
            result = sms.send(self.shop, ['01711111111', '01722222222', '01733333333', '01711111111'],
                              'অ' * 80, 'test', sender=gateway, background=False)
        self.assertTrue(result.ok)
        self.assertEqual((result.recipients, result.delivered, result.failed, result.charged), (3, 2, 1, 4))
        self.assertEqual(self.balance(), 96)
        log = SmsLog.objects.get()
        self.assertEqual((log.status, log.sms_used, log.delivered, log.failed), (SmsLog.PARTIAL, 4, 2, 1))
        self.assertEqual(calls, [['01711111111', '01722222222'], ['01733333333']])

    def test_not_enough_balance_sends_nothing(self):
        from . import sms
        from .models import SmsLog
        Shop.objects.filter(pk=self.shop.pk).update(sms_balance=1)
        gateway = mock.Mock(return_value=(True, 'ok'))
        result = sms.send(self.shop, ['01711111111', '01722222222'], 'hello', 'test', sender=gateway)
        self.assertFalse(result.ok)
        self.assertEqual(result.needed, 2)
        self.assertEqual(self.balance(), 1)
        gateway.assert_not_called()
        self.assertFalse(SmsLog.objects.exists())

    def test_gateway_down_refunds_everything(self):
        from . import sms
        result = sms.send(self.shop, ['01711111111'], 'hello', 'test', sender=lambda b, m: (False, 'down'))
        self.assertFalse(result.ok)
        self.assertEqual(self.balance(), 100)

    def test_audiences(self):
        from . import sms
        from .models import Customer
        from .pos import WALK_IN_PHONE
        old = Customer.objects.create(shop=self.shop, name='Old', phone='01911111111', address='-')
        due = Customer.objects.create(shop=self.shop, name='Due', phone='01611111111', address='-')
        walk_in = Customer.objects.create(shop=self.shop, name='Walk-in', phone=WALK_IN_PHONE, address='-')
        Customer.objects.create(shop=self.shop, name='রহিম আবার', phone='+8801812345678', address='-')   # একই নম্বর
        self.order(self.rahim, days_ago=3)
        self.order(old, days_ago=120)
        self.order(due, days_ago=40, source='pos', status='Delivered', advance_paid=Decimal('300'))
        self.order(walk_in, days_ago=1, source='pos', status='Delivered', advance_paid=Decimal('500'))
        self.assertEqual(sorted(sms.audience_phones(self.shop, 'all')), ['01611111111', '01812345678', '01911111111'])
        self.assertEqual(sms.audience_phones(self.shop, 'recent'), ['01812345678'])
        self.assertEqual(sms.audience_phones(self.shop, 'inactive'), ['01911111111'])
        self.assertEqual(sms.audience_phones(self.shop, 'due'), ['01611111111'])
        self.assertEqual(sms.search_customers(self.shop, 'রহি'), [{'name': 'রহিম আবার', 'phone': '01812345678'}])

    def test_panel_send_and_double_submit(self):
        page = self.client.get(reverse('sms_panel'))
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        for text in ['SMS প্যানেল', 'কাকে পাঠাবেন?', 'সব কাস্টমার', 'SMS কিনুন', 'কাস্টমারকে অটো SMS']:
            self.assertIn(text, html)
        data = {'audience': 'all', 'message': 'নতুন কালেকশন এসেছে!', 'sign': 'on', 'send_id': 'abc123'}
        with mock.patch('store.sms.gateway_send', return_value=(True, 'ok')) as gateway:
            response = self.client.post(reverse('sms_send'), data)
            self.client.post(reverse('sms_send'), data)                        # দুইবার চাপ
        self.assertRedirects(response, reverse('sms_panel') + '#history', fetch_redirect_response=False)
        self.assertEqual(gateway.call_count, 1)
        self.assertEqual(gateway.call_args[0], (['01812345678'], f'নতুন কালেকশন এসেছে!\n- {self.shop.name}'))
        self.assertEqual(self.balance(), 99)
        self.assertIn('১ জনকে SMS পাঠানো হয়েছে', self.client.get(reverse('sms_panel')).content.decode())

    def test_wrong_number_sends_nothing_and_keeps_draft(self):
        with mock.patch('store.sms.gateway_send') as gateway:
            response = self.client.post(reverse('sms_send'), {
                'audience': 'manual', 'numbers': '01712345678, 0171234', 'message': 'আসসালামু আলাইকুম'})
        gateway.assert_not_called()
        self.assertEqual(self.balance(), 100)
        html = self.client.get(response.url).content.decode()
        self.assertIn('এই নম্বরগুলো ঠিক নেই: 0171234', html)
        self.assertIn('আসসালামু আলাইকুম</textarea>', html)

    def test_customer_link_prefills_number(self):
        html = self.client.get(reverse('sms_panel') + '?to=01812345678').content.decode()
        self.assertIn('>01812345678</textarea>', html)

    def test_staff_needs_sms_permission(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01922222222', password='Test-pass-123', name='Karim')
        profile = StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        self.assertRedirects(self.client.get(reverse('sms_panel')), reverse('dashboard'), fetch_redirect_response=False)
        profile.can_send_sms = True
        profile.save()
        html = self.client.get(reverse('sms_panel')).content.decode()
        self.assertIn('SMS কিনতে দোকানের মালিককে বলুন', html)
        self.client.post(reverse('sms_buy'), {'amount': '200'})
        self.assertFalse(OnlinePayment.objects.exists())

    def test_buy_online_like_edumi(self):
        from . import sms
        from .models import MasterSetting
        fake = FakePayStation()
        with mock.patch('store.paystation.requests.post', side_effect=fake), \
                override_settings(PAYSTATION_TEST_SHOPS=[self.shop.slug]):
            response = self.client.post(reverse('sms_buy'), {'amount': '20'})
            self.assertRedirects(response, reverse('sms_panel') + '#buy', fetch_redirect_response=False)
            self.assertFalse(OnlinePayment.objects.exists())
            response = self.client.post(reverse('sms_buy'), {'amount': '300'})
            self.assertRedirects(response, 'https://sandbox.paystation.com.bd/checkout/test', fetch_redirect_response=False)
            payment = OnlinePayment.objects.get()
            self.assertEqual((payment.kind, payment.amount, payment.sms_count), ('sms', Decimal('300'), 750))
            fake.v1 = {'status': 'Success', 'amount': '300'}
            back = self.client.get(reverse('paystation_callback'), {'inv': payment.invoice_number})
        self.assertRedirects(back, reverse('sms_panel'), fetch_redirect_response=False)
        self.assertEqual(self.balance(), 850)
        # আগে bKash-এ জমা দেওয়া পুরনো অনুরোধ মানলে এখনকার রেটে যোগ হয়
        MasterSetting.objects.create(sms_rate=Decimal('0.35'))
        old = PaymentRequest.objects.create(shop=self.shop, plan_name=sms.MANUAL_REQUEST_NAME, payment_method='bKash',
                                            sender_number='01799999999', transaction_id='OLD123', amount=Decimal('300'))
        self.assertEqual(sms.approve_manual_request(old), 857)

    def test_gateway_uses_env_keys_and_non_masking(self):
        from . import sms
        from .models import MasterSetting
        MasterSetting.objects.create(sms_client_id='old', sms_api_key='old', sms_sender_id='BRAND')
        response = mock.Mock()
        response.json.return_value = {'response_code': 200, 'message': 'ok'}
        with override_settings(SMS_GATEWAY_CLIENT_ID='env-client', SMS_GATEWAY_API_KEY='env-key'), \
                mock.patch('requests.post', return_value=response) as post:
            self.assertEqual(sms.gateway_send(['01711111111', '01722222222'], 'hi'), (True, 'ok'))
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload, {'client_id': 'env-client', 'key': 'env-key',
                                   'recipient': '01711111111,01722222222', 'message': 'hi'})   # sender_id নেই
        with override_settings(SMS_GATEWAY_CLIENT_ID='', SMS_GATEWAY_API_KEY=''):
            self.assertEqual(sms.gateway_keys(), ('old', 'old'))

    def test_online_sms_codes(self):
        from .payments import resolve_item
        self.assertEqual(resolve_item('SMS-TK-350')['sms_count'], 875)
        self.assertEqual(resolve_item('SMS-500')['sms_count'], 500)
        self.assertIsNone(resolve_item('SMS-TK-20'))

    def test_auto_order_sms_costs_real_parts(self):
        from . import sms
        from .models import SmsLog
        order = self.order(self.rahim)
        text = sms.order_received_text(self.shop, order)
        self.assertEqual(sms.segments(text), 1)
        self.assertIn(sms.bn_num(order.id), text)
        with mock.patch('store.sms.gateway_send', return_value=(True, 'ok')):
            sms.send_auto(self.shop, self.rahim.phone, 'অ' * 100, 'অর্ডার')
        self.assertEqual(self.balance(), 98)
        self.assertEqual(SmsLog.objects.get().kind, SmsLog.KIND_AUTO)
        self.shop.is_sms_active = False
        self.assertIsNone(sms.send_auto(self.shop, self.rahim.phone, 'hello', 'অর্ডার'))


class SettlementAndBillingTests(ShopTestMixin, TestCase):
    """সেলারের টাকা তোলা: পেমেন্টের ৭ দিন পর, কমপক্ষে ৳৫,০০০; বিলিং শুধু PayStation (মাসিক/বছর)।"""

    def setUp(self):
        self.user, self.shop = self.make_shop(payout_method='bKash', payout_account='01712345678',
                                              payout_account_name='Munna')
        self.count = 0

    def paid(self, net, days_ago):
        from .models import StorefrontPayment
        self.count += 1
        when = timezone.now() - timedelta(days=days_ago)
        return StorefrontPayment.objects.create(
            shop=self.shop, kind='full', amount=net, fee_percent=0, fee_amount=0, net_amount=net,
            invoice_number=f'SF-{self.shop.id}-{self.count:012d}', status='Completed', completed_at=when)

    def test_hold_minimum_request_cancel_and_pay(self):
        from . import shop_payments as sp
        from .models import SettlementRequest, ShopPayout
        self.paid(Decimal('4000'), days_ago=8)
        self.paid(Decimal('3000'), days_ago=2)
        summary = sp.balance_summary(self.shop)
        self.assertEqual((summary['available'], summary['holding'], summary['short']),
                         (Decimal('4000'), Decimal('3000'), Decimal('1000')))
        self.assertFalse(summary['can_request'])
        self.assertEqual(summary['next_release'], timezone.localdate() + timedelta(days=5))
        with self.assertRaises(sp.SettlementError):
            sp.request_settlement(self.shop, 4000)                       # ৳৫,০০০-এর কম
        self.paid(Decimal('1500'), days_ago=10)
        self.assertTrue(sp.balance_summary(self.shop)['can_request'])
        with self.assertRaises(sp.SettlementError):
            sp.request_settlement(self.shop, 6000)                       # তোলা যাবে ৫,৫০০
        req = sp.request_settlement(self.shop, 5200, user=self.user)
        self.assertEqual((req.method, req.account), ('bKash', '01712345678'))
        summary = sp.balance_summary(self.shop)
        self.assertEqual((summary['available'], summary['requested']), (Decimal('300'), Decimal('5200')))
        with self.assertRaises(sp.SettlementError):
            sp.request_settlement(self.shop, 5000)                       # একটাই খোলা অনুরোধ
        self.assertEqual(sp.cancel_settlement(self.shop, req.pk), 1)
        req = sp.request_settlement(self.shop, 5500)
        sp.pay_settlement(req.pk, 'TRX777', user=self.user)
        req.refresh_from_db()
        self.assertEqual((req.status, req.payout.amount, req.payout.reference), (SettlementRequest.PAID, Decimal('5500'), 'TRX777'))
        summary = sp.balance_summary(self.shop)
        self.assertEqual((summary['available'], summary['due'], summary['holding']), (0, Decimal('3000'), Decimal('3000')))
        with self.assertRaises(sp.SettlementError):
            sp.pay_settlement(req.pk, 'TRX777')                          # দুইবার না
        self.assertEqual(ShopPayout.objects.count(), 1)

    def test_seller_page_and_master_flow(self):
        from .models import SettlementRequest
        self.paid(Decimal('6000'), days_ago=9)
        page = self.client.get(reverse('online_money')).content.decode()
        self.assertIn('টাকা তুলুন', page)
        self.assertIn('৳৬,০০০', page)
        self.client.post(reverse('settlement_request'), {'amount': '6000'})
        req = SettlementRequest.objects.get()
        self.assertIn('তোলার অনুরোধ যাচাই হচ্ছে', self.client.get(reverse('online_money')).content.decode())
        admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')
        self.client.force_login(admin)
        self.assertIn('টাকা তোলার অনুরোধ (1)', self.client.get(reverse('master_settlements')).content.decode())
        self.client.post(reverse('master_settlements'), {'action': 'request_paid', 'request_id': req.pk, 'reference': 'BK123'})
        req.refresh_from_db()
        self.assertEqual(req.status, SettlementRequest.PAID)

    def test_billing_is_paystation_only_with_yearly_plans(self):
        from .payments import resolve_item
        item = resolve_item('Premium-YEAR')
        self.assertEqual((item['plan_name'], item['amount'], item['days']), ('Premium', Decimal('10000'), 365))
        self.assertEqual(resolve_item('Platinum')['amount'], Decimal('1999'))
        for code in ('Gold-YEAR', 'Standard', 'Free', 'Trial', 'Free-YEAR'):
            self.assertIsNone(resolve_item(code), code)
        with override_settings(PAYSTATION_TEST_SHOPS=[self.shop.slug]):
            html = self.client.get(reverse('billing')).content.decode()
        self.assertIn('value="Basic-YEAR"', html)
        self.assertIn('value="Platinum"', html)
        self.assertNotIn('value="Free"', html)
        self.assertNotIn('transaction_id', html)
        self.client.post(reverse('submit_payment_request'), {'plan_name': 'Basic', 'payment_method': 'bKash',
                                                             'sender_number': '017', 'transaction_id': 'X1', 'amount': '499'})
        self.assertFalse(PaymentRequest.objects.exists())


class BanglaDigitFontTests(ShopTestMixin, TestCase):
    """Hind Siliguri-র ভাঙা "১" — প্রতিটা পেইজে Google Fonts-এর পরে Noto-র "১" বসানো আছে কিনা।"""

    FIX = 'fonts/bn-digit-one-400.woff2'

    def assertFixed(self, html):
        self.assertIn(self.FIX, html)
        self.assertIn('unicode-range:U+09E7', html)
        # Google Fonts-এর লিংকের পরে থাকতে হবে, নাহলে ব্রাউজার Hind-এর ভাঙা "১"-ই নেয়
        self.assertLess(html.index('family=Hind+Siliguri') if 'family=Hind+Siliguri' in html else -1, html.index(self.FIX))

    def test_every_page_type_has_the_fix(self):
        from django.test import Client
        _user, shop = self.make_shop(slug='digitshop')
        self.assertFixed(self.client.get(reverse('dashboard')).content.decode())        # প্যানেল
        self.assertFixed(self.client.get(reverse('pos_day_close')).content.decode())    # দিনশেষের হিসাব
        guest = Client()
        self.assertFixed(guest.get(reverse('login')).content.decode())                  # লগইন/সাইনআপ
        self.assertFixed(guest.get('/shop/digitshop/', HTTP_HOST='localhost').content.decode())   # ওয়েবসাইট
        with override_settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['.sellpunch.com', 'localhost', 'testserver']):
            self.assertFixed(guest.get('/', HTTP_HOST='nosuchshop.sellpunch.com').content.decode())   # ভুল সাবডোমেইন
        self.assertFixed(guest.get(reverse('landing_page')).content.decode())          # হোমপেইজ

    def test_fix_font_files_exist(self):
        from pathlib import Path
        folder = Path(__file__).resolve().parent / 'static' / 'fonts'
        for weight in (400, 500, 600):
            self.assertGreater((folder / f'bn-digit-one-{weight}.woff2').stat().st_size, 300)


class ReportTests(ShopTestMixin, TestCase):
    """রিপোর্ট পেজ: সময় বাছাই আর তুলনা, বিক্রি-লাভের হিসাব, পেমেন্টের ফেরত, বাংলা পেজ, Excel, স্টাফের অনুমতি।"""

    def setUp(self):
        from .models import Customer, Product
        self.user, self.shop = self.make_shop()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=10)
        self.customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01812345678', address='Savar')

    def order(self, *, source='storefront', status='Pending', qty=1, delivery=0, discount=0, when=None):
        order = Order.objects.create(shop=self.shop, customer=self.customer, source=source, status=status,
                                     delivery_charge=delivery, discount=discount,
                                     total_amount=Decimal('450') * qty + delivery - discount)
        OrderItem.objects.create(order=order, product=self.shirt, price=Decimal('450'), quantity=qty, cost_price=300)
        if when is not None:
            Order.objects.filter(pk=order.pk).update(created_at=when)
        return order

    def test_periods_and_what_they_compare_with(self):
        from datetime import date
        from . import reports
        today = date(2026, 11, 10)
        cases = {
            'today': (date(2026, 11, 10), date(2026, 11, 10), date(2026, 11, 9), date(2026, 11, 9)),
            'yesterday': (date(2026, 11, 9), date(2026, 11, 9), date(2026, 11, 8), date(2026, 11, 8)),
            '7d': (date(2026, 11, 4), date(2026, 11, 10), date(2026, 10, 28), date(2026, 11, 3)),
            'month': (date(2026, 11, 1), date(2026, 11, 10), date(2026, 10, 1), date(2026, 10, 10)),
            'last_month': (date(2026, 10, 1), date(2026, 10, 31), date(2026, 9, 1), date(2026, 9, 30)),
            'year': (date(2026, 1, 1), date(2026, 11, 10), date(2025, 1, 1), date(2025, 11, 10)),
        }
        for key, expected in cases.items():
            period = reports.resolve_period({'period': key}, today)
            self.assertEqual((period.start, period.end, period.prev_start, period.prev_end), expected, key)
        self.assertEqual(reports.resolve_period({}, today).key, 'month')
        self.assertEqual(reports.resolve_period({'period': 'junk'}, today).key, 'month')
        custom = reports.resolve_period({'start': '2026-11-20', 'end': '2026-12-31'}, today)   # ভবিষ্যৎ কেটে আজ পর্যন্ত
        self.assertEqual((custom.key, custom.start, custom.end), ('custom', today, today))
        custom = reports.resolve_period({'start': '2026-11-01', 'end': 'abc'}, today)
        self.assertEqual((custom.start, custom.end, custom.days), (date(2026, 11, 1), today, 10))
        self.assertEqual(reports.resolve_period({'period': 'month'}, date(2026, 3, 31)).prev_end, date(2026, 2, 28))
        self.assertEqual(reports.range_label(date(2026, 11, 1), date(2026, 11, 10)), '১ নভেম্বর – ১০ নভেম্বর ২০২৬')

    def test_summary_counts_sales_profit_and_channels(self):
        from . import reports
        self.order(source='pos', status='Delivered', qty=2, discount=50)          # ৮৫০, লাভ ২৫০
        self.order(delivery=60)                                                   # ৪৫০ (+৬০), লাভ ১৫০
        self.order(source='dashboard', status='Returned', qty=3)                  # ধরা হবে না, হারানো ১৩৫০
        self.order(source='pos', status='Delivered', when=timezone.now() - timedelta(days=40))  # সময়ের বাইরে
        today = timezone.localdate()
        s = reports.summary(self.shop, today, today)
        self.assertEqual((s['sales'], s['profit'], s['orders'], s['units']), (Decimal('1300'), Decimal('400'), 2, 3))
        self.assertEqual((s['delivery'], s['discount'], s['returned'], s['lost_value']),
                         (Decimal('60'), Decimal('50'), 1, Decimal('1350')))
        self.assertEqual(s['margin'], 30.8)
        channels = {c['key']: (c['sales'], c['orders']) for c in s['channels']}
        self.assertEqual(channels, {'pos': (Decimal('850'), 1), 'storefront': (Decimal('450'), 1),
                                    'dashboard': (Decimal('0'), 0)})
        yesterday = today - timedelta(days=1)
        self.assertIsNone(reports.compare(s, reports.summary(self.shop, yesterday, yesterday))['sales'])  # আগে ০
        self.order(source='pos', status='Delivered', when=timezone.now() - timedelta(days=1))           # গতকাল ৪৫০
        change = reports.compare(s, reports.summary(self.shop, yesterday, yesterday))
        self.assertEqual(change['sales'], {'dir': 'up', 'text': '১৮৯%'})
        rows = reports.product_rows(self.shop, today, today, limit=5)
        self.assertEqual((rows[0]['qty'], rows[0]['sales']), (3, Decimal('1350')))

    def test_payments_add_due_and_subtract_refund(self):
        from .models import SalePayment
        from . import reports
        order = self.order(source='pos', status='Delivered', qty=2)
        SalePayment.objects.create(shop=self.shop, order=order, method='cash', amount=Decimal('500'))
        SalePayment.objects.create(shop=self.shop, order=order, method='cash', amount=Decimal('400'),
                                   kind=SalePayment.DUE_COLLECTION)
        SalePayment.objects.create(shop=self.shop, order=order, method='cash', amount=Decimal('-450'),
                                   kind=SalePayment.REFUND)
        SalePayment.objects.create(shop=self.shop, order=order, method='bkash', amount=Decimal('100'))
        today = timezone.localdate()
        payments = reports.payment_methods(self.shop, today, today)
        cash, bkash = payments['rows']
        self.assertEqual((cash['label'], cash['amount'], cash['refund']), ('নগদ', Decimal('450'), Decimal('450')))
        self.assertEqual(cash['note'], 'বাকি আদায় ৳৪০০ · ফেরত দেওয়া ৳৪৫০')
        self.assertEqual((bkash['amount'], payments['total']), (Decimal('100'), Decimal('550')))

    def test_page_is_bangla_and_every_period_opens(self):
        self.order(source='pos', status='Delivered', qty=2)
        self.order(delivery=60)
        response = self.client.get(reverse('reports'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for text in ['মোট বিক্রি', 'লাভ', 'বিক্রির ধারা', 'কোথা থেকে বিক্রি', 'সবচেয়ে বেশি বিক্রি হওয়া প্রোডাক্ট',
                     'সেরা কাস্টমার', 'দিনের কোন সময়ে বেশি বিক্রি', 'Excel ডাউনলোড', '৳১,৩৫০', 'রহিম', 'শার্ট']:
            self.assertIn(text, html)
        for english in ['TOTAL REVENUE', 'REAL NET PROFIT', 'Filter Data', 'Export Excel']:
            self.assertNotIn(english, html)
        for query in ['?period=today', '?period=year', '?period=last_month', '?start=2020-01-01&end=2026-12-31',
                      '?start=bad&end=worse']:
            self.assertEqual(self.client.get(reverse('reports') + query).status_code, 200, query)

    def test_excel_export_has_four_sheets(self):
        from io import BytesIO
        from openpyxl import load_workbook
        self.order(source='pos', status='Delivered', qty=2)
        response = self.client.get(reverse('reports') + '?period=today&export=xlsx')
        self.assertEqual(response.status_code, 200)
        self.assertIn('spreadsheetml', response['Content-Type'])
        self.assertIn('.xlsx', response['Content-Disposition'])
        book = load_workbook(BytesIO(response.content))
        self.assertEqual(book.sheetnames, ['সারাংশ', 'অর্ডার', 'প্রোডাক্ট', 'কাস্টমার', 'খরচ', 'মাল কেনা'])
        self.assertEqual(book['অর্ডার'].max_row, 2)

    def test_staff_without_report_permission_is_sent_back(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01922222222', password='Test-pass-123', name='Karim')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        self.assertRedirects(self.client.get(reverse('reports')), reverse('dashboard'), fetch_redirect_response=False)
        StaffProfile.objects.filter(user=staff).update(can_view_reports=True)
        self.assertEqual(self.client.get(reverse('reports')).status_code, 200)


class VariantTests(ShopTestMixin, TestCase):
    """সাইজ/রং: ফর্ম থেকে সেভ, মোট স্টক মেলানো, POS-ওয়েবসাইটে বিক্রি, ফেরত, বারকোড, বিলে নাম।"""

    def setUp(self):
        from .models import Product
        from . import variants
        self.user, self.shop = self.make_shop()
        Shop.objects.filter(pk=self.shop.pk).update(slug='vshop')
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=99)
        variants.save_rows(self.shirt, [{'id': None, 'name': 'লাল / M', 'price': None, 'stock': 3},
                                        {'id': None, 'name': 'লাল / XL', 'price': Decimal('500'), 'stock': 2}])
        self.m, self.xl = self.shirt.variants.all()

    def sell(self, **payload):
        payload.setdefault('payments', [{'method': 'cash', 'amount': 0, 'full': True}])
        return self.client.post(reverse('pos_checkout'), data=json.dumps(payload), content_type='application/json')

    def test_total_stock_follows_variants(self):
        self.shirt.refresh_from_db()
        self.assertTrue(self.shirt.has_variants)
        self.assertEqual(self.shirt.stock_quantity, 5)                # ফর্মের ৯৯ না, ভ্যারিয়েন্টের যোগফল
        self.assertEqual((self.m.sell_price, self.xl.sell_price), (Decimal('450'), Decimal('500')))
        self.assertTrue(self.m.barcode and self.m.barcode != self.xl.barcode)

    def test_product_form_saves_renames_and_removes(self):
        from .models import ProductVariant
        form = {'name': 'শার্ট', 'price': '450', 'cost_price': '300', 'stock_quantity': '0', 'is_active': 'on',
                'variant_id[]': [str(self.m.id), ''], 'variant_name[]': ['লাল / L', 'নীল / M'],
                'variant_price[]': ['', '৪৮০'], 'variant_stock[]': ['৭', '1']}
        self.assertRedirects(self.client.post(reverse('edit_product', args=[self.shirt.id]), form),
                             reverse('product_list'))
        names = {v.name: (v.stock_quantity, v.price) for v in ProductVariant.objects.filter(product=self.shirt)}
        self.assertEqual(names, {'লাল / L': (7, None), 'নীল / M': (1, Decimal('480'))})      # XL মুছে গেছে
        self.assertEqual(ProductVariant.objects.get(name='লাল / L').id, self.m.id)        # একই ভ্যারিয়েন্ট, নতুন নাম
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 8)
        form.update({'variant_name[]': ['এক', 'এক']})
        response = self.client.post(reverse('edit_product', args=[self.shirt.id]), form)
        self.assertEqual(response.status_code, 200)
        self.assertIn('দুবার লেখা হয়েছে', response.content.decode())
        form.update({'variant_id[]': [], 'variant_name[]': [], 'variant_price[]': [], 'variant_stock[]': [],
                     'stock_quantity': '12'})
        self.client.post(reverse('edit_product', args=[self.shirt.id]), form)
        self.shirt.refresh_from_db()
        self.assertEqual((self.shirt.has_variants, self.shirt.stock_quantity), (False, 12))
        page = self.client.get(reverse('add_product')).content.decode()
        self.assertIn('সাইজ / রং', page)

    def test_pos_sells_and_returns_a_variant(self):
        data = self.sell(items=[{'id': -self.xl.id, 'qty': 2}]).json()
        self.assertTrue(data['success'], data)
        self.assertEqual(data['sale']['total'], 1000)
        item = OrderItem.objects.get(order_id=data['sale']['id'])
        self.assertEqual((item.variant_id, item.variant_name, item.display_name), (self.xl.id, 'লাল / XL', 'শার্ট (লাল / XL)'))
        self.xl.refresh_from_db(); self.shirt.refresh_from_db()
        self.assertEqual((self.xl.stock_quantity, self.shirt.stock_quantity), (0, 3))
        self.assertIn('শার্ট (লাল / XL)', self.client.get(reverse('pos_receipt', args=[data['sale']['id']])).content.decode())
        self.assertIn('স্টকে আছে মাত্র ০টা', self.sell(items=[{'id': -self.xl.id, 'qty': 1}]).json()['error'])
        self.assertIn('সাইজ/রং', self.sell(items=[{'id': self.shirt.id, 'qty': 1}]).json()['error'])   # কোনটা বলা হয়নি
        back = self.client.post(reverse('pos_return', args=[data['sale']['id']]), data='{}',
                                content_type='application/json').json()
        self.assertTrue(back['success'], back)
        self.assertEqual(back['restocked'], [{'id': -self.xl.id, 'qty': 2}])
        self.xl.refresh_from_db(); self.shirt.refresh_from_db()
        self.assertEqual((self.xl.stock_quantity, self.shirt.stock_quantity), (2, 5))

    def test_pos_screen_and_barcode_know_variants(self):
        response = self.client.get(reverse('pos'))
        product = next(p for p in response.context['pos_config']['products'] if p['id'] == self.shirt.id)
        self.assertEqual([(v['id'], v['name'], v['price'], v['stock']) for v in product['variants']],
                         [(-self.m.id, 'লাল / M', 450, 3), (-self.xl.id, 'লাল / XL', 500, 2)])
        hit = self.client.post(reverse('barcode_lookup'), data=json.dumps({'barcode': self.xl.barcode}),
                               content_type='application/json').json()
        self.assertEqual((hit['hit'], hit['product']['id']), (-self.xl.id, self.shirt.id))
        self.assertIn('শার্ট (লাল / XL)', self.client.get(reverse('barcode_print')).content.decode())

    def test_storefront_order_takes_variant_stock(self):
        self.client.logout()
        page = self.client.get(f'/shop/vshop/product/{self.shirt.id}/').content.decode()
        self.assertIn('সাইজ / রং:', page)
        self.assertIn('লাল / XL', page)

        from .delivery import zones_for

        def place(cart):
            return self.client.post('/shop/vshop/place-order/', json.dumps({
                'cart': cart, 'name': 'রহিম', 'phone': '01812345678', 'address': 'Savar', 'payment': 'cod',
                'zone': zones_for(self.shop)[0].id}),
                content_type='application/json').json()
        self.assertIn('সাইজ/রং', place([{'id': self.shirt.id, 'qty': 1}])['error'])
        self.assertIn('স্টকে আছে মাত্র ২টা', place([{'id': -self.xl.id, 'qty': 3}])['error'])
        done = place([{'id': -self.xl.id, 'qty': 1}, {'id': -self.m.id, 'qty': 2}])
        self.assertTrue(done['success'], done)
        order = Order.objects.get(source='storefront')
        self.assertEqual(order.total_amount - order.delivery_charge, Decimal('1400'))
        self.assertEqual(sorted(i.display_name for i in order.items.all()), ['শার্ট (লাল / M)', 'শার্ট (লাল / XL)'])
        self.xl.refresh_from_db(); self.m.refresh_from_db(); self.shirt.refresh_from_db()
        self.assertEqual((self.xl.stock_quantity, self.m.stock_quantity, self.shirt.stock_quantity), (1, 1, 2))
        self.client.force_login(self.user)
        self.client.post(reverse('order_delete', args=[order.id]))
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 5)

    def test_other_shops_variant_cannot_be_sold(self):
        from .models import Product
        from . import variants
        _other_user, other = self.make_shop(phone='01722222222')
        theirs = Product.objects.create(shop=other, name='Their', price=10, stock_quantity=0)
        variants.save_rows(theirs, [{'id': None, 'name': 'A', 'price': None, 'stock': 5}])
        self.client.force_login(self.user)
        self.assertFalse(self.sell(items=[{'id': -theirs.variants.get().id, 'qty': 1}]).json()['success'])


class LedgerTests(ShopTestMixin, TestCase):
    """কেনা, সাপ্লায়ার, খরচ: স্টক আর গড় কেনা দাম, সাপ্লায়ারের বাকি, মোছা, নিট লাভ, অনুমতি।"""

    def setUp(self):
        from .models import Product, Supplier
        from . import variants
        self.user, self.shop = self.make_shop()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=10)
        self.cap = Product.objects.create(shop=self.shop, name='Cap', price=Decimal('200'), cost_price=0,
                                          stock_quantity=4)
        self.kurti = Product.objects.create(shop=self.shop, name='কুর্তি', price=Decimal('900'), cost_price=500)
        variants.save_rows(self.kurti, [{'id': None, 'name': 'M', 'price': None, 'stock': 2},
                                        {'id': None, 'name': 'L', 'price': None, 'stock': 0}])
        self.m, self.l = self.kurti.variants.all()
        self.karim = Supplier.objects.create(shop=self.shop, name='করিম ট্রেডার্স', opening_due=Decimal('1000'))

    def buy(self, items, **extra):
        data = {'item_key[]': [str(k) for k, _q, _c in items], 'item_qty[]': [str(q) for _k, q, _c in items],
                'item_cost[]': [str(c) for _k, _q, c in items], 'supplier': '', 'purchased_on': '', **extra}
        return self.client.post(reverse('purchase_new'), data)

    def test_purchase_adds_stock_and_averages_cost(self):
        from .models import Purchase
        response = self.buy([(self.shirt.id, 10, 400), (self.cap.id, 6, 120), (-self.l.id, 3, 600)],
                            supplier=str(self.karim.id), paid='৩০০০', invoice_no='INV-7')
        purchase = Purchase.objects.get()
        self.assertRedirects(response, reverse('purchase_detail', args=[purchase.id]))
        self.assertEqual((purchase.total_amount, purchase.paid_amount, purchase.due_amount),
                         (Decimal('6520'), Decimal('3000'), Decimal('3520')))
        for product in (self.shirt, self.cap, self.kurti):
            product.refresh_from_db()
        self.l.refresh_from_db()
        self.assertEqual((self.shirt.stock_quantity, self.shirt.cost_price), (20, Decimal('350')))   # (১০×৩০০+১০×৪০০)÷২০
        self.assertEqual((self.cap.stock_quantity, self.cap.cost_price), (10, Decimal('120')))      # আগের দাম জানা ছিল না
        self.assertEqual((self.l.stock_quantity, self.kurti.stock_quantity, self.kurti.cost_price),
                         (3, 5, Decimal('560')))                                                    # (২×৫০০+৩×৬০০)÷৫
        from . import ledger
        self.assertEqual(ledger.supplier_due(self.karim), Decimal('4520'))                          # ১০০০ আগের + ৩৫২০
        detail = self.client.get(reverse('purchase_detail', args=[purchase.id])).content.decode()
        for text in ['কুর্তি (L)', 'করিম ট্রেডার্স', '৳৬,৫২০', 'INV-7']:
            self.assertIn(text, detail)
        self.assertIn('করিম ট্রেডার্স', self.client.get(reverse('purchase_list')).content.decode())

    def test_purchase_rules(self):
        from .models import Purchase, Supplier
        page = self.buy([(self.shirt.id, 5, 400)], paid='500').content.decode()        # বাকি অথচ সাপ্লায়ার নেই
        self.assertIn('সাপ্লায়ার বেছে নিন', page)
        self.assertIn('কোন সাইজ/রং', self.buy([(self.kurti.id, 1, 500)]).content.decode())
        self.assertIn('এর বেশি দেওয়া টাকা', self.buy([(self.shirt.id, 1, 400)], paid='900').content.decode())
        self.assertIn('অন্তত একটা প্রোডাক্ট', self.buy([]).content.decode())
        self.assertFalse(Purchase.objects.exists())
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 10)
        # নগদে কেনা (সাপ্লায়ার ছাড়া) আর ফর্ম থেকেই নতুন সাপ্লায়ার
        self.buy([(self.shirt.id, 2, 300)])
        self.buy([(self.shirt.id, 1, 300)], supplier='new', new_supplier='রহিম স্টোর', new_phone='01700000000', paid='0')
        cash, credit = Purchase.objects.order_by('id')
        self.assertEqual((cash.supplier, cash.paid_amount), (None, Decimal('600')))
        self.assertEqual((credit.supplier.name, credit.due_amount), ('রহিম স্টোর', Decimal('300')))
        self.assertEqual(Supplier.objects.filter(shop=self.shop).count(), 2)

    def test_delete_purchase_restores_stock_and_cost(self):
        from .models import Purchase, SupplierPayment
        self.buy([(self.shirt.id, 10, 400), (-self.l.id, 3, 600)], supplier=str(self.karim.id), paid='1000')
        purchase = Purchase.objects.get()
        self.client.post(reverse('purchase_delete', args=[purchase.id]))
        self.shirt.refresh_from_db(); self.l.refresh_from_db(); self.kurti.refresh_from_db()
        self.assertEqual((self.shirt.stock_quantity, self.shirt.cost_price), (10, Decimal('300')))
        self.assertEqual((self.l.stock_quantity, self.kurti.stock_quantity, self.kurti.cost_price), (0, 2, Decimal('500')))
        self.assertFalse(SupplierPayment.objects.exists())
        # কিছু বিক্রি হয়ে গেলে মোছা যায় না
        self.buy([(self.cap.id, 2, 100)])
        self.cap.refresh_from_db()
        self.cap.stock_quantity = 1
        self.cap.save()
        purchase = Purchase.objects.get()
        response = self.client.post(reverse('purchase_delete', args=[purchase.id]), follow=True)
        self.assertIn('বিক্রি হয়ে গেছে', response.content.decode())
        self.assertTrue(Purchase.objects.filter(pk=purchase.pk).exists())

    def test_supplier_ledger_and_payment(self):
        from . import ledger
        self.buy([(self.shirt.id, 10, 400)], supplier=str(self.karim.id), paid='1500')
        url = reverse('supplier_detail', args=[self.karim.id])
        self.assertEqual(ledger.supplier_due(self.karim), Decimal('3500'))
        too_much = self.client.post(url, {'action': 'pay', 'amount': '4000'}, follow=True)
        self.assertIn('এর বেশি দেওয়া যাবে না', too_much.content.decode())
        self.client.post(url, {'action': 'pay', 'amount': '২,০০০', 'method': 'bkash', 'note': 'TX1'})
        self.assertEqual(ledger.supplier_due(self.karim), Decimal('1500'))
        page = self.client.get(url).content.decode()
        for text in ['৳১,৫০০', 'বাকি পরিশোধ · bKash · TX1', 'কেনার সময় দেওয়া', 'আগের বাকি']:
            self.assertIn(text, page)
        listing = self.client.get(reverse('supplier_list'))
        self.assertEqual(listing.context['total_due'], Decimal('1500'))
        self.assertIn('মোছা যাবে না', self.client.post(url, {'action': 'delete'}, follow=True).content.decode())
        again = self.client.post(reverse('supplier_list'), {'name': 'করিম ট্রেডার্স'}, follow=True)
        self.assertIn('আগে থেকেই আছে', again.content.decode())

    def test_expenses_and_net_profit_in_report(self):
        from .models import Customer, Expense
        from . import reports
        self.client.post(reverse('expense_list'), {'category': 'rent', 'amount': '৫০০', 'title': 'ভাড়া'})
        self.client.post(reverse('expense_list'), {'category': 'ads', 'amount': '120.50'})
        self.client.post(reverse('expense_list'), {'category': 'rent', 'amount': '0'})            # বাদ পড়বে
        self.assertEqual(Expense.objects.count(), 2)
        customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01812345678', address='Savar')
        order = Order.objects.create(shop=self.shop, customer=customer, source='pos', status='Delivered',
                                     delivery_charge=0, total_amount=Decimal('900'))
        OrderItem.objects.create(order=order, product=self.shirt, price=Decimal('450'), quantity=2, cost_price=300)
        today = timezone.localdate()
        pl = reports.profit_and_loss(self.shop, today, today, reports.summary(self.shop, today, today))
        self.assertEqual((pl['gross'], pl['expenses']['total'], pl['net']),
                         (Decimal('300'), Decimal('620.50'), Decimal('-320.50')))
        self.assertTrue(pl['net_negative'])
        self.assertEqual([r['key'] for r in pl['expenses']['rows']], ['rent', 'ads'])
        report = self.client.get(reverse('reports') + '?period=today').content.decode()
        for text in ['লাভ-ক্ষতির হিসাব', 'নিট লোকসান', 'দোকান ভাড়া']:
            self.assertIn(text, report)
        page = self.client.get(reverse('expense_list')).content.decode()
        for text in ['৳৬২০.৫০', 'দোকান ভাড়া', 'বিজ্ঞাপন / বুস্ট']:
            self.assertIn(text, page)
        self.client.post(reverse('expense_delete', args=[Expense.objects.filter(category='ads').get().id]))
        self.assertEqual(Expense.objects.count(), 1)
        self.assertEqual(self.client.get(reverse('expense_list') + '?m=2020-01').status_code, 200)
        self.assertEqual(self.client.get(reverse('expense_list') + '?m=junk').status_code, 200)
        from io import BytesIO
        from openpyxl import load_workbook
        book = load_workbook(BytesIO(self.client.get(reverse('reports') + '?period=today&export=xlsx').content))
        self.assertEqual(book.sheetnames, ['সারাংশ', 'অর্ডার', 'প্রোডাক্ট', 'কাস্টমার', 'খরচ', 'মাল কেনা'])

    def test_staff_permissions_and_other_shops(self):
        from .models import Expense, Purchase, StaffProfile, Supplier
        staff = User.objects.create_user(phone_number='01922222222', password='Test-pass-123', name='Karim')
        profile = StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        for name in ['purchase_list', 'purchase_new', 'supplier_list', 'expense_list']:
            self.assertRedirects(self.client.get(reverse(name)), reverse('dashboard'), fetch_redirect_response=False)
        profile.can_manage_products = True
        profile.save()
        self.assertEqual(self.client.get(reverse('purchase_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('expense_list')).status_code, 302)       # রিপোর্টের অনুমতি লাগে
        # অন্য দোকানের জিনিস দেখা বা মোছা যায় না
        _other_user, other = self.make_shop(phone='01722222222')
        theirs = Supplier.objects.create(shop=other, name='Their')
        their_buy = Purchase.objects.create(shop=other, purchased_on=timezone.localdate())
        their_cost = Expense.objects.create(shop=other, amount=5, spent_on=timezone.localdate())
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('supplier_detail', args=[theirs.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse('purchase_detail', args=[their_buy.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('expense_delete', args=[their_cost.id])).status_code, 404)
        self.assertIn('সাপ্লায়ার পাওয়া যায়নি', self.buy([(self.shirt.id, 1, 300)], supplier=str(theirs.id)).content.decode())


class OrderFlowTests(ShopTestMixin, TestCase):
    """অর্ডারের অবস্থা বদল: স্টক ফেরত/কাটা, ওয়েবসাইট অর্ডার মিলিয়ে, অটো SMS-এর সুইচ, ট্র্যাকিং পেজ, ভুয়া অর্ডারের হিসাব, ব্লক।"""

    def setUp(self):
        from .models import Customer, Product
        self.user, self.shop = self.make_shop()
        Shop.objects.filter(pk=self.shop.pk).update(slug='flowshop', sms_balance=50)
        self.shop.refresh_from_db()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=10)
        self.customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01812345678', address='Savar')

    def order(self, status='Pending', source='storefront', qty=2, shop=None, customer=None):
        shop = shop or self.shop
        order = Order.objects.create(shop=shop, customer=customer or self.customer, source=source, status=status,
                                     delivery_charge=60, total_amount=Decimal('450') * qty + 60)
        OrderItem.objects.create(order=order, product=self.shirt, price=Decimal('450'), quantity=qty, cost_price=300)
        return order

    def test_cancel_returns_stock_once_and_reopen_takes_it_again(self):
        from . import order_flow
        from .models import StorefrontOrder
        order = self.order()
        sf = StorefrontOrder.objects.create(shop=self.shop, customer_name='রহিম', customer_phone='01812345678',
                                            customer_address='Savar', total_amount=960, order=order)
        self.shirt.stock_quantity = 8
        self.shirt.save()
        self.assertTrue(order_flow.set_status(order, 'Cancelled'))
        self.shirt.refresh_from_db(); sf.refresh_from_db()
        self.assertEqual((self.shirt.stock_quantity, order.stock_returned, sf.status), (10, True, 'Cancelled'))
        self.assertFalse(order_flow.set_status(order, 'Cancelled'))                 # দুবার ফেরত না
        order_flow.set_status(order, 'Returned')
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 10)
        order_flow.set_status(order, 'Confirmed')
        self.shirt.refresh_from_db(); sf.refresh_from_db()
        self.assertEqual((self.shirt.stock_quantity, order.stock_returned, sf.status), (8, False, 'Confirmed'))
        # স্টক না থাকলে আবার চালু করা যায় না
        order_flow.set_status(order, 'Cancelled')
        self.shirt.stock_quantity = 1
        self.shirt.save()
        with self.assertRaises(order_flow.FlowError):
            order_flow.set_status(order, 'Pending')
        order.refresh_from_db()
        self.assertEqual(order.status, 'Cancelled')
        # অর্ডার মুছলে স্টক আর বাড়ে না (আগেই ফেরত গেছে)
        self.client.post(reverse('order_delete', args=[order.id]))
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 1)

    def test_status_endpoint_and_pos_untouched(self):
        from . import order_flow
        order = self.order()
        response = self.client.post(reverse('update_order_status'), json.dumps({'order_id': order.id, 'status': 'Confirmed'}),
                                    content_type='application/json').json()
        self.assertTrue(response['success'])
        self.assertIn('কনফার্ম', response['message'])
        bad = self.client.post(reverse('update_order_status'), json.dumps({'order_id': order.id, 'status': 'Lost'}),
                               content_type='application/json').json()
        self.assertFalse(bad['success'])
        pos_sale = self.order(status='Delivered', source='pos')
        self.shirt.stock_quantity = 5
        self.shirt.save()
        order_flow.set_status(pos_sale, 'Cancelled')
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 5)                                # POS-এর স্টক এখান থেকে বদলায় না

    # আসল সাইটের মতো সাবডোমেইন লিংক (flowshop.sellpunch.com/t/…)। ডোমেইন ছাড়া লিংক হয় sellpunch.com/shop/flowshop/t/… —
    # সেটা লম্বা, আর অন্য টেস্টে অর্ডার বেশি বানালে অর্ডার নম্বর ৫ অঙ্কে গিয়ে লিংকসহ লেখা ১ SMS-এ ধরত না
    @override_settings(STORE_BASE_DOMAIN='sellpunch.com')
    @mock.patch('store.sms.gateway_send', return_value=(True, 'ok'))
    def test_auto_sms_follows_switches(self, gateway):
        from . import order_flow
        from .models import SmsLog
        order = self.order()
        order_flow.set_status(order, 'Confirmed')                                     # সুইচ বন্ধ → কিছু যায় না
        self.assertEqual(SmsLog.objects.count(), 0)
        self.client.post(reverse('sms_auto'), {'is_sms_active': 'on', 'sms_on_confirmed': 'on', 'sms_on_shipped': 'on'})
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.sms_on_received, self.shop.sms_on_confirmed, self.shop.sms_on_shipped,
                          self.shop.sms_on_delivered), (False, True, True, False))
        order = self.order()
        order_flow.set_status(order, 'Confirmed')
        order_flow.set_status(order, 'Shipped')
        order_flow.set_status(order, 'Delivered')
        texts = [log.message for log in SmsLog.objects.order_by('id')]
        self.assertEqual(len(texts), 2)
        self.assertIn('কনফার্ম হয়েছে', texts[0])
        self.assertIn(f'/t/{order_flow.track_code(order)}', texts[1])              # কুরিয়ারের SMS-এ ট্র্যাকিং লিংক
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.sms_balance, 48)
        self.client.post(reverse('sms_auto'), {'sms_on_confirmed': 'on'})           # মূল সুইচ বন্ধ
        self.shop.refresh_from_db()
        order_flow.set_status(self.order(), 'Confirmed')
        self.assertEqual(SmsLog.objects.count(), 2)
        panel = self.client.get(reverse('sms_panel')).content.decode()
        for text in ['অর্ডার পেলে', 'কনফার্ম করলে', 'কুরিয়ারে দিলে', 'ডেলিভারি হলে']:
            self.assertIn(text, panel)

    def test_tracking_page(self):
        from . import order_flow
        order = self.order(status='Shipped')
        Order.objects.filter(pk=order.pk).update(courier_partner='Steadfast', steadfast_tracking_code='SF123')
        self.client.logout()
        code = order_flow.track_code(order)
        page = self.client.get(f'/shop/flowshop/t/{code}/', HTTP_HOST='localhost')
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        for text in ['কুরিয়ারে দেওয়া হয়েছে', 'শার্ট × ২', 'SF123', 'steadfast.com.bd/t/SF123', '018*****678', '৳৯৬০']:
            self.assertIn(text, html)
        self.assertNotIn('Savar', html)                                               # ঠিকানা দেখানো হয় না
        wrong = self.client.get(f'/shop/flowshop/t/{order.id}-000000/', HTTP_HOST='localhost')
        self.assertEqual(wrong.status_code, 302)                                      # ভুল কোড → খোঁজার পেজ
        found = self.client.get(f'/shop/flowshop/track/?order=ORD-{order.id}&phone=০১৮১২-৩৪৫৬৭৮', HTTP_HOST='localhost')
        self.assertRedirects(found, f'/shop/flowshop/t/{code}/', fetch_redirect_response=False)
        missed = self.client.get(f'/shop/flowshop/track/?order={order.id}&phone=01700000000', HTTP_HOST='localhost')
        self.assertIn('পাওয়া যায়নি', missed.content.decode())
        pos_sale = self.order(source='pos')
        self.assertEqual(self.client.get(f'/shop/flowshop/t/{order_flow.track_code(pos_sale)}/',
                                         HTTP_HOST='localhost').status_code, 302)
        home = self.client.get('/shop/flowshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('অর্ডার ট্র্যাক করুন', home)

    def test_risk_counts_own_and_other_shops_and_block(self):
        from . import risk
        from .models import Customer
        _u2, other = self.make_shop(phone='01722222222')
        theirs = Customer.objects.create(shop=other, name='X', phone='01812345678', address='Dhaka')
        for status in ('Delivered', 'Returned', 'Cancelled'):
            self.order(status=status)
        self.order(status='Returned', shop=other, customer=theirs)
        self.order(status='Delivered', source='pos')                                  # POS ধরা হয় না
        self.client.force_login(self.user)
        r = risk.for_phone(self.shop, '01812345678')
        self.assertEqual((r.own_delivered, r.own_failed, r.other_delivered, r.other_failed), (1, 2, 0, 1))
        self.assertEqual((r.level, r.success_rate), ('risk', 25))
        self.assertIn('ঝুঁকি বেশি', r.label)
        self.assertIn('অন্য দোকানে', r.detail)
        self.assertEqual(risk.for_phone(self.shop, '01999999999').level, 'new')
        data = self.client.get(reverse('order_risk') + '?phone=01812345678').json()
        self.assertEqual((data['level'], data['name']), ('risk', 'রহিম'))
        for name in ('order_list', 'customer_list'):
            self.assertIn('ঝুঁকি বেশি', self.client.get(reverse(name)).content.decode())
        # ব্লক করলে ওয়েবসাইট থেকে অর্ডার নেওয়া হয় না
        self.client.post(reverse('customer_block', args=[self.customer.id]), {'block': '1'})
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_blocked)
        self.assertEqual(risk.for_phone(self.shop, '01812345678').level, 'blocked')
        self.client.logout()
        from .delivery import zones_for
        response = self.client.post('/shop/flowshop/place-order/', json.dumps({
            'cart': [{'id': self.shirt.id, 'qty': 1}], 'name': 'রহিম', 'phone': '01812345678', 'address': 'Savar',
            'payment': 'cod', 'zone': zones_for(self.shop)[0].id}), content_type='application/json').json()
        self.assertFalse(response['success'])
        self.assertIn('অর্ডার নেওয়া যাচ্ছে না', response['error'])
        self.client.force_login(self.user)
        self.client.post(reverse('customer_block', args=[self.customer.id]), {'block': '0'})
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)


class OffersReviewsSeoTests(ShopTestMixin, TestCase):
    """কুপন (হিসাব, শর্ত, ব্যবহার), অসম্পূর্ণ অর্ডার, রিভিউ (জমা, অনুমোদন, যাচাই), sitemap/robots/JSON-LD।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(slug='ofshop', whatsapp_number='8801711111111')
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('500'), cost_price=300,
                                            stock_quantity=10)
        self.cap = Product.objects.create(shop=self.shop, name='Cap', price=Decimal('200'), cost_price=100,
                                          stock_quantity=5)

    def make_coupon(self, **extra):
        data = {'code': 'EID20', 'kind': 'percent', 'value': '20', 'min_order': '', 'max_discount': '',
                'usage_limit': '', 'starts_on': '', 'ends_on': '', **extra}
        return self.client.post(reverse('coupon_list'), data)

    def place(self, cart, **extra):
        from .delivery import zones_for
        body = {'cart': cart, 'name': 'রহিম', 'phone': '01812345678', 'address': 'Savar', 'payment': 'cod',
                'zone': zones_for(self.shop)[0].id, **extra}
        return self.client.post('/shop/ofshop/place-order/', json.dumps(body), content_type='application/json').json()

    def test_coupon_math_and_rules(self):
        from . import offers
        from .models import Coupon
        self.assertRedirects(self.make_coupon(max_discount='150', min_order='৫০০'), reverse('coupon_list'))
        self.make_coupon(code='flat100', kind='amount', value='100')
        self.make_coupon(code='FREESHIP', kind='free_delivery', usage_limit='1')
        self.assertIn('আগে থেকেই আছে', self.make_coupon().content.decode())
        self.assertIn('বেশি হতে পারে না', self.make_coupon(code='BIG', value='150').content.decode())
        self.assertIn('২–৩০ অক্ষরের', self.make_coupon(code='ঈদ').content.decode())
        self.assertEqual(Coupon.objects.filter(shop=self.shop).count(), 3)
        eid = Coupon.objects.get(code='EID20')
        self.assertEqual((eid.kind, eid.value, eid.max_discount, eid.min_order),
                         ('percent', Decimal('20'), Decimal('150'), Decimal('500')))
        # % ছাড়, সর্বোচ্চে আটকানো; কমপক্ষে অর্ডারের শর্ত; ফ্রি ডেলিভারি; টাকা ছাড়
        coupon, discount, delivery_off = offers.find(self.shop, 'eid20', Decimal('1000'), Decimal('60'))
        self.assertEqual((coupon.code, discount, delivery_off), ('EID20', Decimal('150'), Decimal('0')))
        self.assertEqual(offers.find(self.shop, 'EID20', Decimal('500'), 60)[1], Decimal('100'))
        with self.assertRaisesRegex(offers.CouponError, 'কমপক্ষে'):
            offers.find(self.shop, 'EID20', Decimal('400'), 60)
        self.assertEqual(offers.find(self.shop, 'FREESHIP', Decimal('100'), Decimal('60'))[1:], (Decimal('0'), Decimal('60')))
        self.assertEqual(offers.find(self.shop, 'FLAT100', Decimal('80'), 60)[1], Decimal('80'))      # দামের বেশি না
        with self.assertRaisesRegex(offers.CouponError, 'ঠিক নেই'):
            offers.find(self.shop, 'NOPE', Decimal('1000'), 60)
        self.assertEqual(offers.find(self.shop, '', Decimal('1000'), 60), (None, Decimal('0'), Decimal('0')))
        self.assertEqual(offers.describe(eid), '২০% ছাড় (সর্বোচ্চ ৳১৫০) · কমপক্ষে ৳৫০০ অর্ডারে')

    def test_coupon_in_checkout_and_usage_limit(self):
        from .models import Coupon
        from .delivery import zones_for
        self.make_coupon(code='FREESHIP', kind='free_delivery', usage_limit='1')
        self.make_coupon()
        self.client.logout()
        zone = zones_for(self.shop)[0]
        check = self.client.post('/shop/ofshop/coupon/', json.dumps({'code': 'eid20', 'zone': zone.id,
                                 'cart': [{'id': self.shirt.id, 'qty': 2}]}), content_type='application/json').json()
        self.assertEqual((check['ok'], check['code'], check['discount']), (True, 'EID20', 200.0))
        bad = self.client.post('/shop/ofshop/coupon/', json.dumps({'code': 'XX', 'cart': []}),
                               content_type='application/json').json()
        self.assertFalse(bad['ok'])
        done = self.place([{'id': self.shirt.id, 'qty': 2}], coupon='FREESHIP')
        self.assertTrue(done['success'], done)
        order = Order.objects.get(source='storefront')
        self.assertEqual((order.delivery_charge, order.discount, order.total_amount, order.coupon_code),
                         (Decimal('0'), Decimal('0'), Decimal('1000'), 'FREESHIP'))
        self.assertIn('কুপন FREESHIP', order.note)
        self.assertEqual(Coupon.objects.get(code='FREESHIP').used_count, 1)
        again = self.place([{'id': self.cap.id, 'qty': 1}], coupon='FREESHIP')         # সীমা শেষ
        self.assertEqual((again['success'], again.get('coupon_error')), (False, True))
        pct = self.place([{'id': self.shirt.id, 'qty': 2}], coupon='EID20')
        self.assertTrue(pct['success'], pct)
        order = Order.objects.filter(source='storefront').latest('id')
        self.assertEqual((order.discount, order.total_amount), (Decimal('200'), Decimal('800') + zone.charge))
        self.client.force_login(self.user)
        page = self.client.get(reverse('coupon_list')).content.decode()
        self.assertIn('সীমা শেষ', page)
        self.assertIn('EID20', page)
        self.client.post(reverse('coupon_action', args=[Coupon.objects.get(code='EID20').id]), {'action': 'toggle'})
        self.assertFalse(Coupon.objects.get(code='EID20').is_active)

    def test_abandoned_checkout_saved_then_recovered(self):
        from .models import AbandonedCheckout
        self.client.logout()
        draft = {'phone': '০১৮১২৩৪৫৬৭৮', 'name': 'রহিম', 'address': 'Savar', 'cart': [{'id': self.shirt.id, 'qty': 2}]}
        self.assertTrue(self.client.post('/shop/ofshop/checkout-draft/', json.dumps(draft),
                                         content_type='application/json').json()['ok'])
        draft['cart'] = [{'id': self.shirt.id, 'qty': 1}, {'id': self.cap.id, 'qty': 1}]
        self.client.post('/shop/ofshop/checkout-draft/', json.dumps(draft), content_type='application/json')
        row = AbandonedCheckout.objects.get()                                         # একই নম্বর → একটাই
        self.assertEqual((row.phone, row.total, [i['name'] for i in row.cart]), ('01812345678', Decimal('700'), ['শার্ট', 'Cap']))
        self.assertFalse(self.client.post('/shop/ofshop/checkout-draft/', json.dumps({'phone': '123', 'cart': []}),
                                          content_type='application/json').json()['ok'])
        self.client.force_login(self.user)
        page = self.client.get(reverse('abandoned_list')).content.decode()
        for text in ['শার্ট × ১', '01812345678', '৳৭০০', 'অর্ডার করে দিন']:
            self.assertIn(text, page)
        self.client.logout()
        self.assertTrue(self.place([{'id': self.cap.id, 'qty': 1}])['success'])
        row.refresh_from_db()
        self.assertIsNotNone(row.recovered_order)
        self.client.force_login(self.user)
        self.assertNotIn('01812345678', self.client.get(reverse('abandoned_list')).content.decode())

    def test_reviews_flow(self):
        from .models import Customer, ProductReview
        customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01812345678', address='Savar')
        order = Order.objects.create(shop=self.shop, customer=customer, source='storefront', status='Delivered',
                                     total_amount=500)
        OrderItem.objects.create(order=order, product=self.shirt, price=500, quantity=1, cost_price=300)
        self.client.logout()
        url = f'/shop/ofshop/product/{self.shirt.id}/review/'
        self.client.post(url, {'name': 'রহিম', 'phone': '01812345678', 'rating': '৪', 'text': 'ভালো কাপড়'})
        self.client.post(url, {'name': 'করিম', 'phone': '01999999999', 'rating': '5', 'text': ''})
        self.client.post(url, {'name': 'রহিম', 'phone': '01812345678', 'rating': '1', 'text': 'দুবার'})   # একই নম্বর
        self.client.post(url, {'name': 'X', 'phone': '123', 'rating': '5'})                             # ভুল নম্বর
        rows = {r.phone: r for r in ProductReview.objects.filter(product=self.shirt)}
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows['01812345678'].rating, rows['01812345678'].verified, rows['01812345678'].is_approved),
                         (4, True, False))
        self.assertFalse(rows['01999999999'].verified)
        page = self.client.get(f'/shop/ofshop/product/{self.shirt.id}/', HTTP_HOST='localhost').content.decode()
        self.assertNotIn('ভালো কাপড়', page)                                             # অনুমোদনের আগে দেখায় না
        self.assertIn('আপনার রিভিউ দিন', page)
        self.assertIn('href="https://wa.me/8801711111111?text=', page)                  # WhatsApp-এ অর্ডার
        self.assertIn('01711-111111', page)
        self.assertIn('"@type": "Product"', page)
        self.client.force_login(self.user)
        self.assertIn('অপেক্ষায় ২', self.client.get(reverse('review_list')).content.decode())
        self.client.post(reverse('review_action', args=[rows['01812345678'].id]), {'action': 'approve'})
        self.client.post(reverse('review_action', args=[rows['01999999999'].id]), {'action': 'approve'})
        self.client.logout()
        page = self.client.get(f'/shop/ofshop/product/{self.shirt.id}/', HTTP_HOST='localhost').content.decode()
        for text in ['ভালো কাপড়', 'যাচাই করা ক্রেতা', '৪.৫', '"ratingValue": "4.5"', '"reviewCount": 2']:
            self.assertIn(text, page)
        home = self.client.get('/shop/ofshop/', HTTP_HOST='localhost').content.decode()
        self.assertIn('৪.৫ (২)', home)
        self.assertIn('"@type": "OnlineStore"', home)
        # রিভিউ বন্ধ করলে ফর্ম থাকে না; অটো অনুমোদন চালু করলে সাথে সাথে দেখায়
        self.client.force_login(self.user)
        self.client.post(reverse('review_list'), {'section': 'settings', 'reviews_enabled': 'on', 'reviews_auto_approve': 'on'})
        self.client.logout()
        self.client.post(url, {'name': 'সালমা', 'phone': '01777777777', 'rating': '5', 'text': 'অটো'})
        self.assertTrue(ProductReview.objects.get(phone='01777777777').is_approved)
        self.client.force_login(self.user)
        self.client.post(reverse('review_list'), {'section': 'settings'})
        self.client.logout()
        page = self.client.get(f'/shop/ofshop/product/{self.shirt.id}/', HTTP_HOST='localhost').content.decode()
        self.assertNotIn('আপনার রিভিউ দিন', page)
        self.assertIn('অটো', page)

    def test_sitemap_and_robots(self):
        from .models import Category
        cat = Category.objects.create(shop=self.shop, name='জামা')
        self.shirt.category = cat
        self.shirt.save()
        self.client.logout()
        xml = self.client.get('/shop/ofshop/sitemap.xml', HTTP_HOST='localhost')
        self.assertEqual(xml['Content-Type'], 'application/xml')
        body = xml.content.decode()
        for path in ['/shop/ofshop/</loc>', f'/shop/ofshop/product/{self.shirt.id}/', f'/shop/ofshop/category/{cat.id}/', '/shop/ofshop/track/']:
            self.assertIn(path, body)
        robots = self.client.get('/shop/ofshop/robots.txt', HTTP_HOST='localhost')
        self.assertEqual(robots['Content-Type'], 'text/plain')
        self.assertIn('Sitemap: http://localhost/shop/ofshop/sitemap.xml', robots.content.decode())
        self.assertIn('Disallow: /place-order/', robots.content.decode())
        # সাবডোমেইনে /robots.txt দোকানেরটাই
        with self.settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['*']):
            response = self.client.get('/robots.txt', HTTP_HOST='ofshop.sellpunch.com')
            self.assertIn('://ofshop.sellpunch.com/sitemap.xml', response.content.decode())


class LandingPageTests(ShopTestMixin, TestCase):
    """ল্যান্ডিং পেজ: বানানো, লিংক, পাবলিক পেজ, সেখান থেকে অর্ডার, ভিজিট আর অর্ডার গোনা, বন্ধ করা।"""

    def setUp(self):
        from .models import Product
        from . import variants
        self.user, self.shop = self.make_shop(slug='lpshop')
        self.saree = Product.objects.create(shop=self.shop, name='টাঙ্গাইল শাড়ি', price=Decimal('1800'),
                                            compare_price=Decimal('2400'), cost_price=1200, stock_quantity=7,
                                            description='আসল তাঁতের শাড়ি')
        self.kurti = Product.objects.create(shop=self.shop, name='কুর্তি', price=Decimal('900'), cost_price=500)
        variants.save_rows(self.kurti, [{'id': None, 'name': 'M', 'price': None, 'stock': 2}])

    def create(self, **extra):
        data = {'product': self.saree.id, 'headline': 'ঘরে বসে পান আসল টাঙ্গাইল শাড়ি', 'subheadline': 'ক্যাশ অন ডেলিভারি',
                'bullets': '১০০% সুতি\nরং যায় না\n\n', 'offer_text': 'আজ ফ্রি ডেলিভারি', 'cta_text': '', 'slug': 'Tangail Saree',
                'show_reviews': 'on', 'show_stock': 'on', 'is_active': 'on', **extra}
        return self.client.post(reverse('landing_new'), data)

    def test_create_and_public_page(self):
        from .models import LandingPage
        self.assertRedirects(self.create(), reverse('landing_list'))
        page = LandingPage.objects.get()
        self.assertEqual((page.slug, page.cta_text, page.bullet_list), ('tangail-saree', 'এখনই অর্ডার করুন', ['১০০% সুতি', 'রং যায় না']))
        self.assertIn('নিন', self.create(slug='tangail-saree').content.decode())      # একই লিংক দুবার না
        self.assertIn('প্রোডাক্ট বেছে নিন', self.create(product=999).content.decode())
        listing = self.client.get(reverse('landing_list')).content.decode()
        self.assertIn('/shop/lpshop/l/tangail-saree/', listing)
        self.client.logout()
        response = self.client.get('/shop/lpshop/l/tangail-saree/', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for text in ['ঘরে বসে পান আসল টাঙ্গাইল শাড়ি', 'আজ ফ্রি ডেলিভারি', '১০০% সুতি', '৳১,৮০০', '৳২,৪০০', '২৫% ছাড়',
                     'মাত্র ৭টা বাকি', 'অর্ডার করতে ফর্মটা পূরণ করুন', '"@type": "Product"', 'আসল তাঁতের শাড়ি']:
            self.assertIn(text, html)
        self.assertNotIn('সাইজ / রং', html)
        page.refresh_from_db()
        self.assertEqual(page.views, 1)
        self.assertEqual(self.client.get('/shop/lpshop/l/nope/', HTTP_HOST='localhost').status_code, 404)

    def test_order_from_landing_page_is_counted(self):
        from .delivery import zones_for
        from .models import LandingPage
        self.create()
        page = LandingPage.objects.get()
        self.client.logout()
        done = self.client.post('/shop/lpshop/place-order/', json.dumps({
            'cart': [{'id': self.saree.id, 'qty': 2}], 'name': 'রহিম', 'phone': '01812345678', 'address': 'Savar, Dhaka',
            'payment': 'cod', 'zone': zones_for(self.shop)[0].id, 'landing': 'tangail-saree'}),
            content_type='application/json').json()
        self.assertTrue(done['success'], done)
        order = Order.objects.get(source='storefront')
        self.assertEqual(order.landing_id, page.id)
        self.assertIn('ল্যান্ডিং পেজ: ঘরে বসে', order.note)
        self.client.force_login(self.user)
        listing = self.client.get(reverse('landing_list'))
        self.assertEqual(listing.context['total_orders'], 1)
        # বাতিল হলে গোনা হয় না
        from . import order_flow
        order_flow.set_status(order, 'Cancelled')
        self.assertEqual(self.client.get(reverse('landing_list')).context['total_orders'], 0)

    def test_variants_toggle_and_other_shop(self):
        from .models import LandingPage
        self.create(product=self.kurti.id, slug='kurti')
        self.client.logout()
        html = self.client.get('/shop/lpshop/l/kurti/', HTTP_HOST='localhost').content.decode()
        self.assertIn('সাইজ / রং', html)
        self.assertIn('data-id="-', html)
        page = LandingPage.objects.get()
        self.client.force_login(self.user)
        self.client.post(reverse('landing_action', args=[page.id]), {'action': 'toggle'})
        self.client.logout()
        off = self.client.get('/shop/lpshop/l/kurti/', HTTP_HOST='localhost')
        self.assertEqual(off.status_code, 302)                                       # বন্ধ → দোকানের হোম
        _u2, _other = self.make_shop(phone='01722222222')
        self.client.force_login(_u2)
        self.assertEqual(self.client.get(reverse('landing_edit', args=[page.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('landing_action', args=[page.id]), {'action': 'delete'}).status_code, 404)
        self.assertTrue(LandingPage.objects.filter(pk=page.pk).exists())


class DueBookTests(ShopTestMixin, TestCase):
    """বাকির খাতা: কার কত বাকি, বয়স, খাতা, আদায়, প্রতিশ্রুতি, তাগাদা SMS (হাতে, বাছাই করে, নিজে থেকে)।"""

    def setUp(self):
        from .models import Customer, Product
        self.user, self.shop = self.make_shop()
        Shop.objects.filter(pk=self.shop.pk).update(sms_balance=20)
        self.shop.refresh_from_db()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=450, cost_price=300, stock_quantity=50)
        self.rahim = Customer.objects.create(shop=self.shop, name='রহিম উদ্দিন', phone='01812345678', address='Savar')
        self.karim = Customer.objects.create(shop=self.shop, name='করিম', phone='01911111111', address='Dhaka')
        self.walkin = Customer.objects.create(shop=self.shop, name='Walk-in', phone='00000000000', address='')

    def sale(self, customer, total, paid, days_ago=0):
        order = Order.objects.create(shop=self.shop, customer=customer, source='pos', status='Delivered',
                                     delivery_charge=0, total_amount=Decimal(total), advance_paid=Decimal(paid))
        OrderItem.objects.create(order=order, product=self.shirt, price=450, quantity=1, cost_price=300)
        if days_ago:
            Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        return order

    def test_rows_and_summary(self):
        from . import dues
        self.sale(self.rahim, 1000, 400, days_ago=40)        # ৬০০ বাকি, পুরনো
        self.sale(self.rahim, 500, 500)                       # শোধ
        self.sale(self.rahim, 300, 0)                         # ৩০০ বাকি
        self.sale(self.karim, 200, 50, days_ago=3)            # ১৫০ বাকি
        self.sale(self.walkin, 100, 0)                        # walk-in ধরা হয় না
        cancelled = self.sale(self.karim, 900, 0)
        Order.objects.filter(pk=cancelled.pk).update(status='Returned')
        rows = dues.rows(self.shop)
        self.assertEqual([(r['phone'], r['due'], r['bills'], r['age']) for r in rows],
                         [('01812345678', Decimal('900'), 2, 'old'), ('01911111111', Decimal('150'), 1, 'new')])
        self.assertEqual(rows[0]['days'], 40)
        summary = dues.summary(self.shop, rows)
        self.assertEqual((summary['total'], summary['people'], summary['old'], summary['old_people']),
                         (Decimal('1050'), 2, Decimal('900'), 1))
        page = self.client.get(reverse('due_list')).content.decode()
        for text in ['রহিম উদ্দিন', '৳৯০০', '৪০ দিন', 'সবাইকে তাগাদা SMS', 'নিজে থেকে তাগাদা']:
            self.assertIn(text, page)
        self.assertNotIn('Walk-in', page)
        self.assertEqual(len(self.client.get(reverse('due_list') + '?show=old').context['rows']), 1)
        self.assertEqual(len(self.client.get(reverse('due_list') + '?q=করিম').context['rows']), 1)

    def test_ledger_collect_and_promise(self):
        from .models import Customer, SalePayment
        self.sale(self.rahim, 1000, 400, days_ago=10)
        self.sale(self.rahim, 300, 0)
        url = reverse('due_detail', args=['01812345678'])
        page = self.client.get(url).content.decode()
        self.assertIn('৳৯০০', page)
        self.assertIn('বাকি আদায়', page)
        too_much = self.client.post(url, {'action': 'collect', 'amount': '2000'}, follow=True).content.decode()
        self.assertIn('বাকি আছে মাত্র', too_much)
        self.client.post(url, {'action': 'collect', 'amount': '৭০০', 'method': 'bkash', 'reference': 'TX9'})
        orders = list(Order.objects.filter(customer=self.rahim).order_by('created_at'))
        self.assertEqual((orders[0].advance_paid, orders[1].advance_paid), (Decimal('1000'), Decimal('100')))   # পুরনোটা আগে
        self.assertEqual(SalePayment.objects.filter(kind=SalePayment.DUE_COLLECTION).count(), 2)
        page = self.client.get(url).content.decode()
        self.assertIn('৳২০০', page)
        self.assertIn('TX9', page)
        self.client.post(url, {'action': 'promise', 'promise': '2026-12-01', 'note': 'বেতন পেলে দেবে'})
        self.rahim.refresh_from_db()
        self.assertEqual((str(self.rahim.due_promise), self.rahim.due_note), ('2026-12-01', 'বেতন পেলে দেবে'))
        self.assertEqual(self.client.get(reverse('due_detail', args=['01700000000'])).status_code, 302)

    @mock.patch('store.sms.gateway_send', return_value=(True, 'ok'))
    def test_reminders_manual_selected_and_auto(self, gateway):
        from types import SimpleNamespace
        from . import dues, sms
        from .models import Customer, SmsLog
        self.sale(self.rahim, 1000, 0)
        self.sale(self.karim, 500, 250)
        # সবাইকে
        response = self.client.post(reverse('due_remind_all'), follow=True)
        self.assertIn('২ জনকে SMS পাঠানো হয়েছে', response.content.decode())
        log = SmsLog.objects.get()
        self.assertEqual((log.recipients, log.sms_used, log.audience), (2, 2, 'বাকির তাগাদা'))
        texts = [call.args[1] for call in gateway.call_args_list]
        self.assertTrue(any('১,০০০' in t for t in texts), texts)
        self.assertTrue(any('২৫০' in t for t in texts), texts)
        self.assertIn('রহিম', sms.due_reminder_text(SimpleNamespace(name='মুন্না ফ্যাশন'), 'রহিম উদ্দিন', Decimal('1000')))
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.sms_balance, 18)
        # একই দিনে আবার না
        again = self.client.post(reverse('due_remind_all'), follow=True)
        self.assertIn('তাগাদা পাঠানোর মতো কেউ নেই', again.content.decode())
        self.assertEqual(SmsLog.objects.count(), 1)
        # একজনকে বাছাই করে (খাতা থেকে, একই দিনে হলেও যায়)
        self.client.post(reverse('due_detail', args=['01911111111']), {'action': 'remind'})
        self.assertEqual(SmsLog.objects.count(), 2)
        # নিজে থেকে: ৭ দিন পর পর
        self.client.post(reverse('due_auto_setting'), {'days': '7'})
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.due_reminder_days, 7)
        self.assertEqual(dues.run_auto_reminders(), {})                                   # আজই তাগাদা গেছে
        Customer.objects.filter(shop=self.shop).update(due_reminded_at=timezone.now() - timedelta(days=8))
        self.assertEqual(dues.run_auto_reminders(), {self.shop.id: 2})
        self.assertEqual(SmsLog.objects.filter(kind='auto').count(), 1)
        # SMS বন্ধ থাকলে তাগাদা যায় না
        Shop.objects.filter(pk=self.shop.pk).update(is_sms_active=False)
        Customer.objects.filter(shop=self.shop).update(due_reminded_at=None)
        self.assertIn('বন্ধ আছে', self.client.post(reverse('due_remind_all'), follow=True).content.decode())
        self.assertEqual(dues.run_auto_reminders(), {})

    def test_staff_needs_pos_permission(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01922222222', password='Test-pass-123', name='Karim')
        profile = StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_orders=True, can_use_pos=False)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('due_list')).status_code, 302)
        profile.can_use_pos = True
        profile.save()
        self.assertEqual(self.client.get(reverse('due_list')).status_code, 200)
        self.assertIn('এটা মালিক বদলাতে পারবেন', self.client.post(reverse('due_auto_setting'), {'days': '7'}, follow=True).content.decode())


class BrandTests(TestCase):
    def test_new_name_logo_and_icons(self):
        import json
        html = self.client.get('/').content.decode()
        self.assertIn('SellPunch', html)
        self.assertNotIn('SohojSell', html)
        self.assertIn('brand/sellpunch-logo.svg', html)
        self.assertIn('rel="apple-touch-icon"', html)
        login = self.client.get(reverse('login')).content.decode()
        self.assertIn('brand/sellpunch-logo.svg', login)
        manifest = self.client.get('/site.webmanifest')
        self.assertEqual(manifest['Content-Type'], 'application/manifest+json')
        self.assertEqual(json.loads(manifest.content)['name'], 'SellPunch')
        self.assertEqual(self.client.get('/favicon.ico').status_code, 302)


class DemoShopTests(TestCase):
    """লাইভ ডেমো: সাজানো দোকান, পাসওয়ার্ড ছাড়া ঢোকা, রোজ রিসেট, ক্ষতিকর কাজ বন্ধ।"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import tempfile
        cls.media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls.media)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        import shutil
        shutil.rmtree(cls.media, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        from store import demo
        self.shop = demo.build()

    def test_seed_builds_a_full_shop(self):
        from store import demo, dues
        from .models import Coupon, Customer, Expense, LandingPage, ProductReview, Purchase, SmsLog, StaffProfile
        shop = self.shop
        self.assertTrue(shop.is_demo)
        self.assertEqual(shop.slug, demo.DEMO_SLUG)
        self.assertEqual(shop.products.count(), len(demo.PRODUCTS))
        self.assertTrue(all(p.image and p.thumbnail for p in shop.products.all()))
        self.assertEqual(shop.banners.count(), 2)
        self.assertGreater(shop.orders.filter(source='pos').count(), 150)
        self.assertGreater(shop.orders.filter(source='storefront', status='Delivered').count(), 80)
        self.assertGreater(shop.orders.filter(status='Pending').count(), 0)
        self.assertGreater(Customer.objects.filter(shop=shop).count(), 50)
        self.assertGreater(len(dues.rows(shop)), 3)
        self.assertEqual(Purchase.objects.filter(shop=shop).count(), 7)
        self.assertGreater(Expense.objects.filter(shop=shop).count(), 20)
        self.assertGreater(ProductReview.objects.filter(shop=shop, is_approved=True).count(), 10)
        self.assertEqual(Coupon.objects.filter(shop=shop).count(), 4)
        self.assertEqual(LandingPage.objects.filter(shop=shop).count(), 1)
        self.assertGreater(SmsLog.objects.filter(shop=shop).count(), 5)
        self.assertEqual(StaffProfile.objects.filter(shop=shop).count(), 1)
        self.assertFalse(shop.user.has_usable_password())
        # হিসাব মেলে: অর্ডারের তারিখ ৯০ দিনে ছড়ানো
        oldest = shop.orders.order_by('created_at').first().created_at
        self.assertLess(oldest, timezone.now() - timedelta(days=80))
        # Facebook অটোমেশনের নমুনা — Facebook-এ কিছু যায় না
        from . import messenger
        from .models import FacebookPageConnection, MessengerContact
        shop = self.shop
        self.assertTrue(FacebookPageConnection.objects.filter(shop=shop).exists())
        self.assertEqual(MessengerContact.objects.filter(shop=shop, waiting_since__isnull=False).count(), 2)
        self.assertTrue(Order.objects.filter(shop=shop, fb_source='comment').exclude(fb_post_id='').exists())
        self.assertTrue(Order.objects.filter(shop=shop, fb_source='chat', messenger_contact__isnull=False).exists())
        with mock.patch('store.facebook_bot.subscribe_page') as subscribe:
            self.assertEqual(messenger.refresh_pages(), 0)
        subscribe.assert_not_called()
        self.client.force_login(shop.user)
        self.assertContains(self.client.get(reverse('fb_automation'), {'tab': 'sales'}), 'যে পোস্ট সবচেয়ে বেশি বিক্রি আনল')
        self.assertContains(self.client.get(reverse('messenger_inbox')), 'উত্তর দিয়েছি')
        # "অনলাইনের টাকা" পাতা ডেমোতে ভরা: সফল, ব্যর্থ, আগে পাঠানো টাকা
        money = self.client.get(reverse('online_money')).content.decode()
        for text in ('সফল', 'ব্যর্থ', 'TrxID DEMO7K2Q9X', 'এখন তোলা যাবে'):
            self.assertIn(text, money)

    def test_rebuild_keeps_images_and_resets_activity(self):
        from store import demo
        from .models import Order, Product
        shop = self.shop
        names = sorted(shop.products.values_list('image', flat=True))
        product = shop.products.first()
        product.name = 'দর্শকের বদলানো নাম'
        product.save()
        extra = Product.objects.create(shop=shop, name='দর্শকের প্রোডাক্ট', price=10, barcode='VISITOR-1')
        Order.objects.filter(shop=shop).delete()
        demo.build()
        self.assertEqual(sorted(shop.products.values_list('image', flat=True)), names)   # ছবি আবার আপলোড হয় না
        self.assertFalse(Product.objects.filter(pk=extra.pk).exists())
        self.assertNotEqual(Product.objects.get(pk=product.pk).name, 'দর্শকের বদলানো নাম')
        self.assertGreater(shop.orders.count(), 300)

    def test_demo_login_without_password(self):
        response = self.client.get(reverse('demo_start'))
        self.assertRedirects(response, '/dashboard/', fetch_redirect_response=False)
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('লাইভ ডেমো', html)
        self.assertIn('নিজের দোকান খুলুন', html)
        self.assertEqual(self.client.get(reverse('demo_start') + '?to=pos').url, '/pos/')
        self.assertEqual(self.client.get(reverse('pos')).status_code, 200)
        self.assertEqual(self.client.get(reverse('reports')).status_code, 200)
        self.assertEqual(self.client.get(reverse('due_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('demo_store')).url, self.shop.storefront_url)
        self.assertEqual(self.client.get(self.shop.storefront_url).status_code, 200)

    def _expire_demo_session(self):
        from store import demo
        session = self.client.session
        session[demo.SESSION_KEY] = int(timezone.now().timestamp()) - 5
        session.save()

    def test_demo_logs_out_by_itself_after_one_hour(self):
        from store import demo
        self.client.get(reverse('demo_start'))
        session = self.client.session
        left = session[demo.SESSION_KEY] - int(timezone.now().timestamp())
        self.assertTrue(3590 <= left <= 3600)
        self.assertTrue(3500 <= session.get_expiry_age() <= 3600)     # ব্রাউজারের কুকিও ১ ঘণ্টায় মোছে
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('১ ঘণ্টা পর নিজে থেকে লগআউট হবে', html)
        self.assertIn('location.reload()', html)
        # আবার "লাইভ ডেমো" চাপলে সময় বাড়ে না
        self.client.get(reverse('demo_start'))
        self.assertEqual(self.client.session[demo.SESSION_KEY], session[demo.SESSION_KEY])
        # ১ ঘণ্টা পার — পরের পাতাতেই লগআউট, হোমপেজে বার্তা
        self._expire_demo_session()
        response = self.client.get('/orders/')
        self.assertRedirects(response, reverse('landing_page'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertIn('ডেমোর ১ ঘণ্টা শেষ হয়েছে', self.client.get(reverse('landing_page')).content.decode())
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('login') + '?next=/dashboard/',
                             fetch_redirect_response=False)

    def test_expired_demo_json_and_fresh_restart(self):
        from store import demo
        self.client.get(reverse('demo_start'))
        self._expire_demo_session()
        response = self.client.get(reverse('dashboard'), HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.json()['logged_out'])
        # শেষ হওয়ার পর সরাসরি "লাইভ ডেমো" চাপলে নতুন করে ১ ঘণ্টা
        self.client.get(reverse('demo_start'))
        self._expire_demo_session()
        response = self.client.get(reverse('demo_start') + '?to=pos')
        self.assertEqual(response.url, '/pos/')
        left = self.client.session[demo.SESSION_KEY] - int(timezone.now().timestamp())
        self.assertGreater(left, 3500)
        self.assertEqual(self.client.get('/pos/').status_code, 200)

    def test_old_demo_sessions_get_one_hour_and_real_sellers_are_untouched(self):
        from store import demo
        self.client.force_login(self.shop.user)              # এই নিয়মের আগে ঢোকা সেশন — সময় বসানো নেই
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        left = self.client.session[demo.SESSION_KEY] - int(timezone.now().timestamp())
        self.assertTrue(3590 <= left <= 3600)
        self.client.logout()
        seller = User.objects.create_user(phone_number='01811112222', password='pass12345', name='আসল')
        Shop.objects.create(user=seller, name='আসল দোকান', slug='asol')
        self.client.force_login(seller)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        self.assertNotIn(demo.SESSION_KEY, self.client.session)
        self.assertGreater(self.client.session.get_expiry_age(), 86400)

    def test_logged_in_seller_is_asked_before_switching(self):
        user = User.objects.create_user(phone_number='01755555555', password='Test-pass-123')
        Shop.objects.create(user=user, name='Real', phone='01755555555', address='Dhaka')
        self.client.force_login(user)
        response = self.client.get(reverse('demo_start') + '?to=pos')
        self.assertEqual(response.status_code, 200)
        self.assertIn('লগআউট করে ডেমোতে ঢুকুন', response.content.decode())
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)      # এখনো নিজের অ্যাকাউন্টে
        response = self.client.post(reverse('demo_start') + '?to=pos')
        self.assertRedirects(response, '/pos/', fetch_redirect_response=False)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.shop.user.pk)

    def test_demo_never_takes_over_a_real_account(self):
        from store import demo
        # কেউ 01700000001 নম্বরে আসল দোকান খুলে রেখেছে — ডেমো অন্য নম্বর নেয়, ওই দোকানে হাত দেয় না
        Shop.objects.filter(is_demo=True).delete()
        User.objects.filter(phone_number__in=[demo.DEMO_PHONE, demo.DEMO_STAFF_PHONE]).delete()
        real = User.objects.create_user(phone_number=demo.DEMO_PHONE, password='Test-pass-123', name='আসল মানুষ')
        real_shop = Shop.objects.create(user=real, name='আসল দোকান', phone=demo.DEMO_PHONE, address='Dhaka')
        shop = demo.build()
        self.assertNotEqual(shop.pk, real_shop.pk)
        self.assertNotEqual(shop.user.phone_number, demo.DEMO_PHONE)
        real.refresh_from_db()
        real_shop.refresh_from_db()
        self.assertEqual((real.name, real_shop.name, real_shop.is_demo), ('আসল মানুষ', 'আসল দোকান', False))
        self.assertTrue(real.check_password('Test-pass-123'))

    def test_homepage_shows_demo_error_message(self):
        from store import demo
        with mock.patch('store.demo.build', side_effect=RuntimeError('boom')):
            Shop.objects.filter(is_demo=True).delete()
            response = self.client.get(reverse('demo_start'), follow=True)
        self.assertIn('ডেমো এখন চালু নেই', response.content.decode())

    def test_demo_blocks_settings_billing_and_deletes(self):
        from store import demo
        self.client.get(reverse('demo_start'))
        product = self.shop.products.first()
        response = self.client.post(reverse('settings'), {'name': 'হ্যাক'}, HTTP_REFERER='http://testserver/settings/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Shop.objects.get(pk=self.shop.pk).name, demo.SHOP_NAME)
        self.assertEqual(self.client.post(reverse('billing'), {'plan': 'Premium'}).status_code, 302)
        self.assertEqual(self.client.post(reverse('website_settings'), {'section': 'domain', 'custom_domain': 'x.com'}).status_code, 302)
        self.client.post(reverse('delete_product', args=[product.pk]))
        self.assertTrue(self.shop.products.filter(pk=product.pk).exists())
        # JSON চাওয়া হলে JSON-এ "না"
        response = self.client.post(reverse('billing'), {'plan': 'Premium'}, HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 403)
        self.assertIn('ডেমো', response.json()['error'])
        # সাধারণ কাজ চলে: প্রোডাক্ট বদলানো, ডিজাইন বদলানো
        response = self.client.post(reverse('website_settings'), {'section': 'design', 'storefront_theme': 'blue',
                                                                  'storefront_design': 'minimal', 'color_mode': 'theme'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Shop.objects.get(pk=self.shop.pk).storefront_theme, 'blue')

    def test_demo_sms_never_reaches_gateway(self):
        from store import sms
        with mock.patch('store.sms.gateway_send') as gateway:
            result = sms.send(self.shop, ['01811111111'], 'ডেমো থেকে টেস্ট', 'test')
            self.assertTrue(result.ok)
            gateway.assert_not_called()
        self.assertEqual(Shop.objects.get(pk=self.shop.pk).sms_balance, 436)

    def test_stale_demo_is_rebuilt_once(self):
        from store import demo
        from .models import Order
        Shop.objects.filter(pk=self.shop.pk).update(demo_reset_at=timezone.now() - timedelta(hours=30))
        Order.objects.filter(shop=self.shop).delete()
        with mock.patch('store.demo.build', wraps=demo.build) as build:
            demo.reset_if_stale()
            demo.reset_if_stale()
            self.assertEqual(build.call_count, 1)
        self.assertGreater(Order.objects.filter(shop=self.shop).count(), 300)

    def test_demo_excluded_from_master_numbers_and_risk(self):
        from store import risk
        admin = User.objects.create_superuser(phone_number='01799999990', password='Test-pass-123')
        self.client.force_login(admin)
        context = self.client.get(reverse('master_dashboard')).context
        self.assertEqual(context['total_shops'], 0)
        self.assertEqual(context['total_platform_orders'], 0)
        # ডেমোর ফেরত-আসা কাস্টমারের নম্বর আসল দোকানে "ঝুঁকি" হিসেবে দেখায় না
        returned = Order.objects.filter(shop=self.shop, status='Returned').first()
        real_user = User.objects.create_user(phone_number='01755555556', password='Test-pass-123')
        real_shop = Shop.objects.create(user=real_user, name='Real', phone='01755555556', address='Dhaka')
        self.assertEqual(risk.for_phones(real_shop, [returned.customer.phone])[returned.customer.phone].level, 'new')

    def test_demo_check_page_for_master(self):
        self.assertEqual(self.client.get(reverse('demo_check')).status_code, 302)        # মাস্টার ছাড়া না
        admin = User.objects.create_superuser(phone_number='01799999991', password='Test-pass-123')
        self.client.force_login(admin)
        response = self.client.get(reverse('demo_check'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('ডেমো ঠিক আছে', response.content.decode())
        with mock.patch('store.demo.build', side_effect=RuntimeError('boom')):
            response = self.client.get(reverse('demo_check'))
        self.assertEqual(response.status_code, 500)
        self.assertIn('RuntimeError: boom', response.content.decode())


class HealthWarningTests(TestCase):
    def test_bad_bucket_name_is_reported(self):
        from store import health
        account = '0c5dc12c8f2cb73f93d85be7d218f5c7'
        with override_settings(USE_R2=True, R2_BUCKET_NAME='Sohojsell api', R2_PUBLIC_DOMAIN='pub.r2.dev', R2_ACCOUNT_ID=account):
            texts = health.warnings()
        self.assertEqual(len(texts), 1)
        self.assertIn('R2_BUCKET_NAME', texts[0])
        with override_settings(USE_R2=True, R2_BUCKET_NAME='sohojsell-media', R2_PUBLIC_DOMAIN='pub.r2.dev', R2_ACCOUNT_ID=account):
            self.assertEqual(health.warnings(), [])

    def test_pasted_urls_are_normalized(self):
        from sohojsell.settings import _r2_account_id, _r2_bucket
        self.assertEqual(_r2_account_id('https://0c5dc12c8f2cb73f93d85be7d218f5c7.r2.cloudflarestorage.com/sohojsell-media'),
                         '0c5dc12c8f2cb73f93d85be7d218f5c7')
        self.assertEqual(_r2_account_id(' 0c5dc12c8f2cb73f93d85be7d218f5c7 '), '0c5dc12c8f2cb73f93d85be7d218f5c7')
        self.assertEqual(_r2_bucket('https://0c5dc12c8f2cb73f93d85be7d218f5c7.r2.cloudflarestorage.com/sohojsell-media'),
                         'sohojsell-media')
        self.assertEqual(_r2_bucket('sohojsell-media'), 'sohojsell-media')
        from store import health
        with override_settings(USE_R2=True, R2_BUCKET_NAME='sohojsell-media', R2_PUBLIC_DOMAIN='pub.r2.dev',
                               R2_ACCOUNT_ID='https://x.r2.cloudflarestorage.com'):
            self.assertIn('R2_ACCOUNT_ID', health.warnings()[0])

    def test_master_dashboard_shows_warning(self):
        admin = User.objects.create_superuser(phone_number='01799999992', password='Test-pass-123')
        self.client.force_login(admin)
        with override_settings(USE_R2=True, R2_BUCKET_NAME='Sohojsell api', R2_PUBLIC_DOMAIN='pub.r2.dev',
                               R2_ACCOUNT_ID='0c5dc12c8f2cb73f93d85be7d218f5c7'):
            html = self.client.get(reverse('master_dashboard')).content.decode()
        self.assertIn('সার্ভারের সেটিংসে সমস্যা', html)
        self.assertIn('Sohojsell api', html)


class HealthzTests(TestCase):
    def test_healthz_is_instant_and_public(self):
        response = self.client.get('/healthz/')
        self.assertEqual((response.status_code, response.content), (200, b'ok'))


class WebOrderNumberTests(ShopTestMixin, TestCase):
    """ওয়েবসাইটের অর্ডার আর সব অর্ডার — এক অর্ডার, এক নম্বর; সাইডবারে নতুন অর্ডারের সংখ্যা।"""

    def setUp(self):
        from store.models import Customer, StorefrontOrder
        self.user, self.shop = self.make_shop()
        self.customer = Customer.objects.create(shop=self.shop, name='কাস্টমার', phone='01811111111', address='ঢাকা')
        self.order = Order.objects.create(shop=self.shop, customer=self.customer, source='storefront', status='Pending',
                                          total_amount=470, delivery_charge=0)
        self.sf = StorefrontOrder.objects.create(shop=self.shop, customer_name='কাস্টমার', customer_phone='01811111111',
                                                 customer_address='ঢাকা', total_amount=470, order=self.order)
        self.client.force_login(self.user)

    def test_web_orders_page_shows_main_order_number(self):
        html = self.client.get(reverse('storefront_orders')).content.decode()
        self.assertIn(f'#{self.order.id}', html)
        self.assertNotIn(f'#SF-{self.sf.id}', html)
        self.assertIn('নতুন', html)
        for q in (f'#{self.order.id}', f'ORD-{self.order.id}', str(self.order.id)):
            self.assertIn(f'#{self.order.id}', self.client.get(reverse('storefront_orders') + f'?q={q}').content.decode())
        self.assertNotIn('<td>', self.client.get(reverse('storefront_orders') + '?q=999999').content.decode().split('<tbody>')[1].split('</tr>')[0].replace('<td colspan', ''))

    def test_all_orders_search_accepts_hash_and_bangla_digits(self):
        bn = str(self.order.id).translate(str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯'))
        for q in (f'#{self.order.id}', f'ord-{self.order.id}', bn):
            html = self.client.get(reverse('order_list') + f'?q={q}').content.decode()
            self.assertIn(f'#{self.order.id}', html)

    def test_sidebar_counts_pending_web_orders(self):
        badge = 'class="badge ms-auto sb-new-badge"'
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertEqual(html.count(badge), 2)          # "সব অর্ডার" আর "ওয়েবসাইটের অর্ডার" দুটোতেই
        self.assertIn('sb-new-badge" title="ওয়েবসাইটের নতুন অর্ডার">1</span>', html)
        Order.objects.filter(pk=self.order.pk).update(status='Confirmed')
        self.assertNotIn(badge, self.client.get(reverse('dashboard')).content.decode())


class StorefrontOrderUiTests(TestCase):
    """ওয়েবসাইট: পরিমাণ বাছাই, চেকআউটে অর্ডারের তালিকা, লোগো চাপলে হোম, ব্যানার না কাটা।"""

    def setUp(self):
        from .models import Product
        user = User.objects.create_user(phone_number='01788888881', password='Test-pass-123')
        self.shop = Shop.objects.create(user=user, name='টেস্ট দোকান', phone='01788888881', address='ঢাকা', slug='testsf')
        self.product = Product.objects.create(shop=self.shop, name='টি-শার্ট', price=450, stock_quantity=10)

    def test_product_page_has_quantity_and_checkout_items(self):
        html = self.client.get(reverse('storefront_product_detail', args=[self.shop.slug, self.product.id])).content.decode()
        self.assertIn('id="qty-val"', html)
        self.assertIn('id="co-items"', html)
        self.assertIn('buyNow(i.id, i.name, i.price, i.stock, i.image, chosenQty)', html)

    def test_home_logo_links_home_and_bar_is_not_fixed(self):
        html = self.client.get(reverse('storefront_home', args=[self.shop.slug])).content.decode()
        self.assertIn('class="shop-home-link"', html)
        self.assertIn('.app-top-bar { position: sticky;', html)
        self.assertNotIn('padding-top: 135px', html)

    def test_two_orders_with_quantity(self):
        from store import delivery
        url = reverse('storefront_place_order', args=[self.shop.slug])
        zone = delivery.zones_for(self.shop)[0].id
        for qty in (3, 2):
            response = self.client.post(url, json.dumps({'cart': [{'id': self.product.id, 'qty': qty}], 'name': 'ক',
                                                         'phone': '01812345678', 'address': 'ঢাকা', 'payment': 'cod',
                                                         'zone': zone}),
                                        content_type='application/json')
            self.assertTrue(response.json()['success'], response.json())
        self.assertEqual(sorted(OrderItem.objects.filter(order__shop=self.shop).values_list('quantity', flat=True)), [2, 3])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)


class StorefrontEnglishTests(TestCase):
    """
    ইংরেজি দোকান: কাস্টমার যা যা দেখে তার কোথাও বাংলা অক্ষর থাকা চলবে না (সেলারের নিজের লেখা এখানে ইংরেজি)।
    নতুন বাংলা লেখা যোগ করে store/sf_en.py-তে ইংরেজি দিতে ভুলে গেলে এই টেস্ট কোন পাতায় কী বাকি দেখিয়ে দেয়।
    """
    BN_RUN = re.compile(r'[\u0980-\u09F2\u09F4-\u09FF][\u0980-\u09FF\s,।?!\-–—:;"\'()/]*')   # ৳ (টাকার চিহ্ন) বাদে

    def setUp(self):
        from .models import Category, Coupon, LandingPage, Product, ProductReview, ProductVariant
        user = User.objects.create_user(phone_number='01788800001', password='Test-pass-123')
        self.shop = Shop.objects.create(
            user=user, name='Urban Threads', phone='01788800001', address='Gulshan 1, Dhaka', slug='urban',
            storefront_language='en', announcement_text='Free delivery over 2000 Tk', storefront_tagline='Everyday cotton',
            return_policy='Exchange within 3 days.', privacy_policy='We only use your phone for delivery.',
            free_delivery_min=2000, reviews_enabled=True, reviews_auto_approve=True, show_sold_count=True,
            whatsapp_number='01788800001', facebook_page_url='https://facebook.com/urban')
        cat = Category.objects.create(shop=self.shop, name='T-Shirts')
        self.tee = Product.objects.create(shop=self.shop, category=cat, name='Cotton Tee', price=450, compare_price=550,
                                          cost_price=250, stock_quantity=4, description='Soft cotton.', has_variants=True)
        ProductVariant.objects.create(product=self.tee, name='M', stock_quantity=1)
        ProductVariant.objects.create(product=self.tee, name='L', stock_quantity=3)
        self.cap = Product.objects.create(shop=self.shop, category=cat, name='Black Cap', price=350, stock_quantity=20)
        self.gone = Product.objects.create(shop=self.shop, category=cat, name='Old Jacket', price=900, stock_quantity=0)
        ProductReview.objects.create(shop=self.shop, product=self.cap, name='Rafi', phone='01811112222', rating=5,
                                     text='Great cap', verified=True, is_approved=True)
        Coupon.objects.create(shop=self.shop, code='SAVE10', kind=Coupon.PERCENT, value=10, min_order=1000)
        self.landing = LandingPage.objects.create(shop=self.shop, product=self.cap, slug='cap', headline='The cap',
                                                  bullets='Cash on delivery\nFast shipping', cta_text='Order now')

    # ---------------------------------------------------------------- সাহায্যকারী
    def _bangla(self, text):
        text = re.sub(r'<!--.*?-->', ' ', text, flags=re.S)                      # HTML মন্তব্য কাস্টমার দেখে না
        text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
        text = re.sub(r'(?m)^\s*//.*$|\s//\s.*$', ' ', text)                     # JS মন্তব্য
        return sorted({m.group(0).strip() for m in self.BN_RUN.finditer(text)} - {''})

    def _check(self, label, text, found):
        runs = self._bangla(text)
        if runs:
            found.append(f'{label}: ' + ' | '.join(runs[:40]))

    def _post_json(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def _order(self, **extra):
        from store import delivery
        zone = delivery.zones_for(self.shop)[0].id
        data = {'cart': [{'id': self.cap.id, 'qty': 1}], 'name': 'Nadia', 'phone': '01812345678',
                'address': 'Banani, Dhaka', 'payment': 'cod', 'zone': zone} | extra
        return self._post_json(reverse('storefront_place_order', args=[self.shop.slug]), data)

    # ---------------------------------------------------------------- টেস্ট
    def test_every_customer_page_is_english(self):
        from store.models import StorefrontOrder
        slug, found = self.shop.slug, []
        pages = [
            ('home', reverse('storefront_home', args=[slug])),
            ('category', reverse('storefront_category', args=[slug, self.tee.category_id])),
            ('search', reverse('storefront_home', args=[slug]) + '?q=zzz'),
            ('product variants', reverse('storefront_product_detail', args=[slug, self.tee.id])),
            ('product', reverse('storefront_product_detail', args=[slug, self.cap.id])),
            ('product out of stock', reverse('storefront_product_detail', args=[slug, self.gone.id])),
            ('landing', reverse('storefront_landing', args=[slug, 'cap'])),
            ('track', reverse('storefront_track', args=[slug])),
            ('track not found', reverse('storefront_track', args=[slug]) + '?order=999&phone=01812345678'),
        ]
        for label, url in pages:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, label)
            self._check(label, response.content.decode(), found)
            self.assertIn('lang="en"', response.content.decode(), label)

        response = self._order()
        self.assertTrue(response.json()['success'], response.json())
        sf = StorefrontOrder.objects.get(shop=self.shop)
        self._check('order success', self.client.get(reverse('storefront_order_success', args=[slug, sf.id])).content.decode(), found)
        from store import order_flow
        for status in ('Pending', 'Confirmed', 'Shipped', 'Delivered', 'Cancelled'):
            order_flow.set_status(sf.order, status) if status != 'Pending' else None
            code = order_flow.track_code(sf.order)
            self._check(f'tracking {status}', self.client.get(reverse('storefront_track_order', args=[slug, code])).content.decode(), found)

        # মেয়াদ শেষের ৭ দিন পর ওয়েবসাইট বন্ধ — সেই পাতাও ইংরেজিতে
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Basic',
                                                    valid_until=timezone.localdate() - timedelta(days=9))
        self._check('closed after expiry', self.client.get(reverse('storefront_home', args=[slug])).content.decode(), found)
        # দোকান বন্ধ থাকলে (Master HQ থেকে)
        Shop.objects.filter(pk=self.shop.pk).update(is_suspended=True)
        self._check('offline', self.client.get(reverse('storefront_home', args=[slug])).content.decode(), found)
        self.assertFalse(found, '\n' + '\n'.join(found))

    def test_messages_are_english(self):
        slug, found = self.shop.slug, []
        coupon = reverse('storefront_coupon_check', args=[slug])
        small, big = [{'id': self.cap.id, 'qty': 1}], [{'id': self.cap.id, 'qty': 3}]
        for label, data in (('coupon empty', {'code': '', 'cart': small}), ('coupon wrong', {'code': 'NOPE', 'cart': small}),
                            ('coupon min', {'code': 'SAVE10', 'cart': small}), ('coupon ok', {'code': 'SAVE10', 'cart': big})):
            body = self._post_json(coupon, data).json()
            self.assertEqual(body['ok'], label == 'coupon ok', (label, body))
            self._check(label, json.dumps(body, ensure_ascii=False), found)
        for label, extra in (('no name', {'name': ''}), ('bad phone', {'phone': '123'}), ('no zone', {'zone': None}),
                             ('empty cart', {'cart': []}), ('too many', {'cart': [{'id': self.cap.id, 'qty': 99}]}),
                             ('no variant', {'cart': [{'id': self.tee.id, 'qty': 1}]}), ('bad payment', {'payment': 'x'})):
            body = self._order(**extra).json()
            self.assertFalse(body['success'], label)
            self._check(f'order {label}', body['error'], found)
        review = reverse('storefront_review', args=[slug, self.cap.id])
        for label, data in (('review no name', {'name': '', 'phone': '01812345678', 'rating': 5}),
                            ('review bad phone', {'name': 'A', 'phone': '1', 'rating': 5}),
                            ('review no stars', {'name': 'A', 'phone': '01812345678', 'rating': 0}),
                            ('review ok', {'name': 'A', 'phone': '01812345679', 'rating': 5, 'text': 'Nice'})):
            response = self.client.post(review, data, follow=True)       # বার্তাটা ফিরে প্রোডাক্ট পেইজে দেখায়
            self._check(label, response.content.decode(), found)
        self.assertFalse(found, '\n' + '\n'.join(found))

    def test_every_template_text_has_english(self):
        """টেমপ্লেটে {% t "..." %} দিয়ে নতুন বাংলা লেখা যোগ হলে store/sf_en.py-তে ইংরেজিও থাকতে হবে।"""
        import unicodedata
        from pathlib import Path
        from store.sf_lang import EN_TEXT
        tag = re.compile(r"""\{%\s*(?:t|tjs)\s+(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')""")
        missing = []
        for path in sorted((Path(__file__).parent / 'templates' / 'store' / 'storefront').glob('*.html')):
            for match in tag.finditer(path.read_text(encoding='utf-8')):
                text = unicodedata.normalize('NFC', match.group(1) if match.group(1) is not None else match.group(2))
                if re.search('[\u0980-\u09FF]', text) and text not in EN_TEXT:
                    missing.append(f'{path.name}: {text}')
        self.assertFalse(missing, '\nstore/sf_en.py-তে ইংরেজি নেই:\n' + '\n'.join(missing))

    def test_customer_sms_are_english(self):
        from store import sms
        from store.models import Customer
        customer = Customer.objects.create(shop=self.shop, name='Nadia Islam', phone='01812345678', address='Dhaka')
        order = Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=450,
                                     delivery_charge=60, advance_paid=450)
        texts = [sms.order_received_text(self.shop, order), sms.due_reminder_text(self.shop, 'Nadia Islam', 1200)]
        texts += [sms.status_text(self.shop, order, status) for status in ('Confirmed', 'Shipped', 'Delivered')]
        if hasattr(sms, 'payment_received_text'):
            texts.append(sms.payment_received_text(self.shop, order, 450))
        for text in texts:
            self.assertFalse(self._bangla(text), text)
            self.assertEqual(sms.segments(text), 1, text)          # ইংরেজি SMS এক ভাগে (১৬০ অক্ষর)

    def test_language_switch_in_website_settings(self):
        """ওয়েবসাইট → ডিজাইনে ভাষা বদলালে: দোকানের ভাষা বদলায়, সাধারণ ডেলিভারি এলাকার নামও।"""
        from store import delivery
        from store.models import DeliveryZone
        Shop.objects.filter(pk=self.shop.pk).update(storefront_language='bn')
        self.shop.refresh_from_db()
        delivery.zones_for(self.shop)
        DeliveryZone.objects.create(shop=self.shop, name='সাভার', charge=80)
        self.client.force_login(self.shop.user)
        design = {'section': 'design', 'storefront_design': 'classic', 'storefront_theme': 'orange', 'color_mode': 'theme'}
        response = self.client.post(reverse('website_settings'), design | {'storefront_language': 'en'}, follow=True)
        self.assertContains(response, 'ওয়েবসাইট এখন ইংরেজিতে')                    # সেলারের দিক বাংলাই
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.storefront_language, 'en')
        names = set(DeliveryZone.objects.filter(shop=self.shop).values_list('name', flat=True))
        self.assertEqual(names, {'Inside Dhaka', 'Outside Dhaka', 'সাভার'})      # সেলারের নিজের নাম যেমন ছিল
        self.client.post(reverse('website_settings'), design | {'storefront_language': 'bn'})
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.storefront_language, 'bn')
        self.assertIn('ঢাকা সিটির ভিতরে', set(DeliveryZone.objects.filter(shop=self.shop).values_list('name', flat=True)))
        self.client.post(reverse('website_settings'), design)                    # ভাষা না পাঠালে আগেরটাই থাকে
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.storefront_language, 'bn')

    def test_bangla_shop_unchanged(self):
        Shop.objects.filter(pk=self.shop.pk).update(storefront_language='bn')
        html = self.client.get(reverse('storefront_home', args=[self.shop.slug])).content.decode()
        self.assertIn('lang="bn"', html)
        self.assertIn('সব প্রোডাক্ট', html)


class HomepageSeoTests(TestCase):
    def test_meta_description_is_cut_at_a_sentence_end(self):
        from .templatetags.speed import meta_desc
        self.assertEqual(meta_desc('ছোট লেখা।'), 'ছোট লেখা।')
        long = 'প্রথম বাক্যটা বেশ লম্বা, এখানে অনেক কথা আছে যা পড়তে ভালো লাগে আর কাজেরও। ' * 4
        out = meta_desc(long)
        self.assertLessEqual(len(out), 160)
        self.assertTrue(out.endswith('।'))
        words = 'word ' * 60
        self.assertTrue(meta_desc(words).endswith('…'))
        html = self.client.get('/guide/move-to-sellpunch/').content.decode()
        import re
        desc = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
        self.assertLessEqual(len(desc), 161)

    """SellPunch-এর নিজের হোমপেজ: বাংলা (/) আর ইংরেজি (/en/), hreflang, canonical, robots.txt, sitemap.xml।"""
    BN = re.compile(r'[ঀ-৲৴-৿][ঀ-৿\s]*')

    def test_english_homepage(self):
        response = self.client.get(reverse('landing_page_en'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('<html lang="en">', html)
        self.assertIn('Ecommerce Website in 1 Minute, POS &amp; Courier', html)
        self.assertIn('<link rel="canonical" href="http://testserver/en/">', html)
        self.assertIn('hreflang="bn" href="http://testserver/"', html)
        self.assertIn('hreflang="x-default" href="http://testserver/"', html)
        self.assertIn('<meta property="og:locale" content="en_US">', html)
        # বাংলা শুধু "বাংলা" লিংকে (বাংলা হোমপেজে ফেরার জন্য)
        visible = re.sub(r'<!--.*?-->', ' ', html, flags=re.S)
        self.assertEqual({m.group(0).strip() for m in self.BN.finditer(visible)}, {'বাংলা'})
        # যে ছবিগুলো দেখায় সব আছে (না থাকলে প্রোডাকশনে collectstatic-এর পর পাতা ভাঙবে)
        from django.contrib.staticfiles import finders
        for path in set(re.findall(r'/static/(landing/[\w.-]+)', html)):
            self.assertTrue(finders.find(path), path)

    def test_bangla_homepage_links_to_english(self):
        html = self.client.get(reverse('landing_page')).content.decode()
        self.assertIn('<link rel="canonical" href="http://testserver/">', html)
        self.assertIn('hreflang="en" href="http://testserver/en/"', html)
        self.assertIn(f'href="{reverse("landing_page_en")}"', html)
        for page in ('/', '/en/'):
            data = re.search(r'<script type="application/ld\+json">(.*?)</script>', self.client.get(page).content.decode(), re.S)
            graph = json.loads(data.group(1))['@graph']
            self.assertEqual([item['@type'] for item in graph], ['Organization', 'WebSite', 'SoftwareApplication'])

    @override_settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['sohojsell.onrender.com', 'sellpunch.com'])
    def test_canonical_is_main_domain_even_on_render_host(self):
        html = self.client.get('/en/', HTTP_HOST='sohojsell.onrender.com').content.decode()
        self.assertIn('<link rel="canonical" href="https://sellpunch.com/en/">', html)
        self.assertIn('Sitemap: https://sellpunch.com/sitemap.xml', self.client.get('/robots.txt', HTTP_HOST='sellpunch.com').content.decode())

    @override_settings(STORE_BASE_DOMAIN='sellpunch.com', PRIMARY_HOST='sellpunch.com')
    def test_cf_subdomain_is_always_main_site(self):
        """cf.sellpunch.com = Cloudflare-এ সরাসরি ঢোকার ঠিকানা; কখনো "দোকান পাওয়া যায়নি" না।"""
        response = self.client.get('/', HTTP_HOST='cf.sellpunch.com')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'hreflang="en"')
        self.assertEqual(self.client.get('/', HTTP_HOST='nosuchshop.sellpunch.com').status_code, 404)

    def test_robots_and_sitemap(self):
        robots = self.client.get('/robots.txt')
        self.assertEqual(robots['Content-Type'], 'text/plain')
        text = robots.content.decode()
        for line in ('Allow: /', 'Allow: /accounts/signup/', 'Disallow: /demo/', 'Disallow: /dashboard/',
                     'Sitemap: http://testserver/sitemap.xml'):
            self.assertIn(line, text)
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response['Content-Type'], 'application/xml')
        from xml.etree import ElementTree
        root = ElementTree.fromstring(response.content)
        ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9', 'x': 'http://www.w3.org/1999/xhtml'}
        locs = [el.text for el in root.findall('s:url/s:loc', ns)]
        self.assertEqual(locs[:2], ['http://testserver/', 'http://testserver/en/'])
        self.assertIn('http://testserver/privacy-policy/', locs)
        first = root.find('s:url', ns)
        self.assertEqual({link.get('hreflang') for link in first.findall('x:link', ns)}, {'bn', 'en', 'x-default'})
        for path in locs:                                      # sitemap-এর সব পাতা খোলে
            self.assertEqual(self.client.get(path.replace('http://testserver', '')).status_code, 200, path)

    def test_logged_in_seller_goes_to_dashboard(self):
        user = User.objects.create_user(phone_number='01799900001', password='Test-pass-123')
        Shop.objects.create(user=user, name='S', phone='01799900001', address='Dhaka')
        self.client.force_login(user)
        self.assertRedirects(self.client.get('/en/'), reverse('dashboard'), fetch_redirect_response=False)


class DailyCronTests(TestCase):
    """Cloudflare-এর দৈনিক cron → /internal/cron/daily/ (বাকির অটো-তাগাদা)। গোপন চাবি ছাড়া কেউ চালাতে পারে না।"""
    url = '/internal/cron/daily/'

    def test_hidden_without_secret(self):
        with override_settings(CRON_SECRET=''):
            self.assertEqual(self.client.post(self.url, HTTP_X_CRON_SECRET='').status_code, 404)
        with override_settings(CRON_SECRET='s3cret-value'):
            self.assertEqual(self.client.post(self.url).status_code, 404)
            self.assertEqual(self.client.post(self.url, HTTP_X_CRON_SECRET='wrong').status_code, 404)
            self.assertEqual(self.client.get(self.url, HTTP_X_CRON_SECRET='s3cret-value').status_code, 405)

    @override_settings(CRON_SECRET='s3cret-value')
    def test_runs_due_reminders(self):
        from unittest import mock
        with mock.patch('store.dues.run_auto_reminders', return_value={7: 3, 9: 2}) as run:
            response = self.client.post(self.url, HTTP_X_CRON_SECRET='s3cret-value')
        run.assert_called_once()
        self.assertEqual(response.json()['due_reminders'], {'shops': 2, 'sms': 5})
        self.assertEqual(response.json()['optimize_images'], 'ok')
        with mock.patch('store.dues.run_auto_reminders', side_effect=RuntimeError('gateway down')):
            response = self.client.post(self.url, HTTP_X_CRON_SECRET='s3cret-value')
        self.assertEqual(response.status_code, 200)
        self.assertIn('gateway down', response.json()['due_reminders']['error'])

    def test_robots_hides_internal(self):
        self.assertIn('Disallow: /internal/', self.client.get('/robots.txt').content.decode())


class SpeedTests(ShopTestMixin, TestCase):
    """PageSpeed ১০০-এর পাহারা: বাইরের CDN নেই, দোকানের পাতায় CSS ভেতরেই, আইকন আছে, HTML gzip, অর্ডার লিস্টে N+1 নেই।"""
    CDN = re.compile(r'(fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.jsdelivr\.net|cdnjs\.cloudflare\.com|unpkg\.com)')

    def test_no_third_party_cdn_in_templates(self):
        from pathlib import Path
        found = []
        for path in (Path(__file__).parent / 'templates').rglob('*.html'):
            for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), start=1):
                if self.CDN.search(line):
                    found.append(f'{path.name}:{n}: {line.strip()[:100]}')
        self.assertFalse(found, '\nবাইরের CDN — store/static/vendor থেকে দিন (tools/build_vendor.py):\n' + '\n'.join(found))

    def test_public_icons_are_in_the_small_icon_font(self):
        """দোকান/হোমপেজে নতুন আইকন যোগ হলে tools/build_vendor.py আবার চালাতে হবে, নাহলে ফাঁকা ঘর দেখাবে।"""
        import importlib.util
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location('build_vendor', root / 'tools' / 'build_vendor.py')
        build_vendor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build_vendor)
        partial = (Path(__file__).parent / 'templates' / 'store' / 'partials' / 'icons_public.html').read_text(encoding='utf-8')
        have = set(re.findall(r'\.bi-([a-z0-9-]+)::before', partial))
        css = (Path(__file__).parent / 'static' / 'vendor' / 'bootstrap-icons' / 'bootstrap-icons.min.css').read_text()
        known = {name: 0 for name in re.findall(r'\.bi-([a-z0-9-]+)::before', css)}
        missing = sorted(set(build_vendor.public_icon_names(known)) - have)
        self.assertFalse(missing, f'icons_public.html-এ নেই: {missing} — python tools/build_vendor.py <node_modules> চালান')

    def test_storefront_has_inline_css_and_no_bootstrap_js(self):
        _user, shop = self.make_shop()
        self.client.logout()
        html = self.client.get(reverse('storefront_home', args=[shop.slug])).content.decode()
        self.assertIn('.modal-dialog', html)                         # Bootstrap-এর দরকারি অংশ পাতার ভেতরেই
        self.assertNotIn('bootstrap.min.css', html)
        self.assertNotIn('bootstrap.bundle', html)
        self.assertIn("data-bs-toggle=\"modal\"]", html)               # নিজের ছোট modal স্ক্রিপ্ট
        self.assertNotIn('hind-siliguri-bengali', html)              # বাংলা লেখা ফোনের নিজের ফন্টে — ০ KB

    def test_homepage_images_are_responsive(self):
        html = self.client.get('/').content.decode()
        self.assertIn('dashboard-390w', html)
        self.assertIn('sizes="(max-width: 900px) 92vw, 640px"', html)

    def test_html_is_gzipped(self):
        response = self.client.get('/', HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(response['Content-Encoding'], 'gzip')

    def test_orders_page_has_no_query_per_order(self):
        from store.models import Customer, Order, OrderItem, Product
        _user, shop = self.make_shop()
        customer = Customer.objects.create(shop=shop, name='Rahim', phone='01712345678', address='Savar')
        product = Product.objects.create(shop=shop, name='Tee', price=500, stock_quantity=50)
        for _ in range(20):
            order = Order.objects.create(shop=shop, customer=customer, total_amount=500)
            OrderItem.objects.create(order=order, product=product, quantity=1, price=500)
        self.client.get(reverse('order_list'))
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(reverse('order_list')).status_code, 200)
        self.assertLess(len(queries), 25, '\n'.join(q['sql'][:120] for q in queries.captured_queries))

    def test_far_database_region_is_flagged(self):
        from store import health
        with mock.patch.dict('django.conf.settings.DATABASES',
                             {'default': {'HOST': 'ep-x-123.us-east-2.aws.neon.tech'}}):
            self.assertEqual(health.database_region(), 'us-east-2')
            self.assertTrue(any('us-east-2' in text for text in health.warnings()))
        with mock.patch.dict('django.conf.settings.DATABASES',
                             {'default': {'HOST': 'ep-x-123-pooler.ap-southeast-1.aws.neon.tech'}}):
            self.assertFalse(any('অঞ্চলে' in text for text in health.warnings()))


class NoEmojiTests(TestCase):
    """ওয়েবসাইট, ড্যাশবোর্ড, মেসেজ — কোথাও ইমোজি না (দেখতে কৃত্রিম লাগে); দরকারে আইকন বা SellPunch লোগো।"""
    EMOJI = re.compile('[\U0001F000-\U0001FAFF☀-⛿✀-➿⭐⭕️⌚⌛⏩-⏺]')
    ALLOWED = set('✓✗')   # সাধারণ টিক/ক্রস চিহ্ন (ইমোজি না)

    def test_no_emoji_in_templates_or_messages(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        found = []
        for folder in ('store', 'accounts'):
            for path in (root / folder).rglob('*'):
                if path.suffix not in ('.html', '.py') or path.name == 'tests.py' or 'vendor' in path.parts:
                    continue
                for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), start=1):
                    hits = [ch for ch in self.EMOJI.findall(line) if ch not in self.ALLOWED]
                    if hits:
                        found.append(f'{path.relative_to(root)}:{n}: {"".join(hits)}  {line.strip()[:80]}')
        self.assertFalse(found, '\nইমোজি পাওয়া গেছে:\n' + '\n'.join(found))

    def test_homepage_has_no_glowing_dot_label(self):
        for page in ('/', '/en/'):
            html = self.client.get(page).content.decode()
            self.assertNotIn('class="pill"', html)
            self.assertNotIn('class="dot"', html)


@override_settings(SMS_BACKGROUND=False)
class MasterHQTests(TestCase):
    """Master HQ: শুধু সুপারইউজার; দোকানের অবস্থা; মেয়াদ/প্যাকেজ/ট্রায়াল/SMS/বন্ধ/মুছে ফেলা; অ্যাকাউন্টে ঢোকা; নোটিশ; খাতা।"""

    def setUp(self):
        from datetime import datetime, time
        self.today = timezone.localdate()
        self.admin = User.objects.create_superuser(phone_number='01700000100', password='Admin-pass-100', name='Munna')

        def make(phone, name, **fields):
            user = User.objects.create_user(phone_number=phone, password='Seller-pass-1', name=name)
            return Shop.objects.create(user=user, name=name, slug=name.lower(), phone=phone, address='Dhaka', **fields)
        self.trial = make('01711111111', 'Trialshop')
        self.paid = make('01722222222', 'Paidshop', subscription_plan='Basic', valid_until=self.today + timedelta(days=20),
                         is_paid=True)
        self.expired = make('01733333333', 'Oldshop', subscription_plan='Premium',
                            valid_until=self.today - timedelta(days=3))
        self.ended_trial = make('01744444444', 'Endtrial')
        Shop.objects.filter(pk=self.ended_trial.pk).update(
            trial_ends_at=timezone.make_aware(datetime.combine(self.today - timedelta(days=2), time(12))))
        self.client.force_login(self.admin)

    def action(self, shop, **data):
        return self.client.post(reverse('hq_shop_action', args=[shop.pk]), data, follow=True)

    def test_shopless_logins_are_sent_away_from_shop_pages(self):
        """দোকান নেই এমন লগইন দোকানের পাতা খুললে আগে 500 হতো (request.user.shop নেই)।"""
        for name in ('order_list', 'product_list', 'pos', 'reports', 'billing', 'website_settings', 'settings', 'due_list'):
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse('master_dashboard'), fetch_redirect_response=False, msg_prefix=name)
        plain = User.objects.create_user(phone_number='01755555555', password='Seller-pass-1', name='Noshop')
        self.client.force_login(plain)
        self.assertRedirects(self.client.get(reverse('order_list')), reverse('setup_shop'), fetch_redirect_response=False)
        # HQ-র পেমেন্ট অনুমোদন /billing/-এর নিচে হলেও আটকায় না
        self.client.force_login(self.admin)
        self.assertNotEqual(self.client.get(reverse('approve_payment', args=[999])).get('Location'), reverse('master_dashboard'))

    def test_only_superuser_can_open_any_page(self):
        names = [('master_dashboard', []), ('manage_shops', []), ('hq_shop', [self.trial.pk]), ('all_users', []),
                 ('master_billing', []), ('master_settlements', []), ('hq_sms', []), ('hq_notices', []),
                 ('hq_activity', []), ('master_settings', []), ('hq_search', [])]
        for name, args in names:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        self.client.force_login(self.trial.user)
        for name, args in names:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 302, name)
        response = self.client.post(reverse('hq_shop_action', args=[self.paid.pk]), {'action': 'suspend'})
        self.assertEqual(response.status_code, 302)
        self.paid.refresh_from_db()
        self.assertFalse(self.paid.is_suspended)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('master_dashboard')).status_code, 302)

    def test_status_counts_and_filters(self):
        from store import hq
        Shop.objects.filter(pk=self.paid.pk).update(is_suspended=False)
        long_user = User.objects.create_user(phone_number='01799999999', password='Seller-pass-1', name='F')
        Shop.objects.create(user=long_user, name='Longgone', slug='longgone', subscription_plan='Basic',
                            valid_until=self.today - timedelta(days=30))
        counts = hq.status_counts()
        # পেইড আর ট্রায়াল — দুটোরই মেয়াদ শেষ হলে "মেয়াদ শেষ"
        self.assertEqual((counts['paid'], counts['trial'], counts['locked'], counts['suspended']), (1, 1, 3, 0))
        self.assertEqual(hq.shop_status(self.expired), 'locked')
        self.assertEqual(hq.shop_status(Shop.objects.get(pk=self.ended_trial.pk)), 'locked')
        html = self.client.get(reverse('manage_shops') + '?status=locked').content.decode()
        self.assertIn('Longgone', html)
        self.assertIn('Oldshop', html)
        self.assertIn('Endtrial', html)
        self.assertNotIn('Paidshop', html)
        html = self.client.get(reverse('manage_shops') + '?q=2222').content.decode()
        self.assertIn('Paidshop', html)
        self.assertNotIn('Trialshop', html)
        # গত ৭ দিনে মেয়াদ শেষ — ফোন করার তালিকা (৩০ দিন আগেরটা না)
        html = self.client.get(reverse('manage_shops') + '?status=just_locked').content.decode()
        self.assertIn('Oldshop', html)
        self.assertIn('Endtrial', html)
        self.assertNotIn('Longgone', html)

    def test_extend_records_manual_payment_and_log(self):
        from .models import HQAuditLog
        self.action(self.trial, action='extend', plan='Premium', period='month', amount='999', reference='BK77')
        self.trial.refresh_from_db()
        self.assertEqual(self.trial.subscription_plan, 'Premium')
        self.assertEqual(self.trial.valid_until, self.today + timedelta(days=30))
        payment = OnlinePayment.objects.get(shop=self.trial)
        self.assertEqual((payment.environment, payment.status, payment.amount, payment.trx_id),
                         ('manual', 'Completed', Decimal('999'), 'BK77'))
        self.assertEqual(HQAuditLog.objects.get(action='extend').shop, self.trial)
        # চলমান মেয়াদের পর থেকে যোগ হয়
        self.action(self.trial, action='extend', plan='Premium', period='year', amount='')
        self.trial.refresh_from_db()
        self.assertEqual(self.trial.valid_until, self.today + timedelta(days=395))
        # মেয়াদ শেষ দোকান: আজ থেকে
        self.action(self.expired, action='extend', plan='Platinum', period='days', days='10')
        self.expired.refresh_from_db()
        self.assertEqual((self.expired.valid_until, self.expired.subscription_plan),
                         (self.today + timedelta(days=10), 'Platinum'))
        for bad in ('Gold', 'Free', 'Trial', 'Standard'):
            response = self.action(self.expired, action='extend', plan=bad, period='month')
            self.assertIn('ঠিক করে দিন', response.content.decode(), bad)

    def test_trial_plan_and_date(self):
        from .plans import effective_plan, is_locked
        before = self.trial.trial_ends_at
        self.action(self.trial, action='trial', days='7')
        self.trial.refresh_from_db()
        self.assertGreater(self.trial.trial_ends_at, before + timedelta(days=6))
        response = self.action(self.paid, action='trial', days='7')           # পেইড দোকানে ট্রায়াল না
        self.assertIn('পেইড প্যাকেজে আছে', response.content.decode())
        self.action(self.paid, action='set_plan', plan='Premium')
        self.paid.refresh_from_db()
        self.assertEqual((self.paid.subscription_plan, self.paid.valid_until), ('Premium', self.today + timedelta(days=20)))
        self.action(self.paid, action='set_plan', plan='Trial')               # ট্রায়াল "প্যাকেজ বদল" দিয়ে না
        self.paid.refresh_from_db()
        self.assertEqual(self.paid.subscription_plan, 'Premium')
        # মেয়াদ শেষ (লক) দোকানকে আবার ট্রায়াল দেওয়া যায় — আজ থেকে গোনা, পেইডের মেয়াদ শেষ হলেও
        self.action(self.ended_trial, action='trial', days='10')
        shop = Shop.objects.get(pk=self.ended_trial.pk)
        self.assertEqual(shop.subscription_plan, 'Trial')
        self.assertEqual(timezone.localtime(shop.trial_ends_at).date(), self.today + timedelta(days=10))
        self.assertEqual(effective_plan(shop), 'Trial')
        self.action(self.expired, action='trial', days='5')                    # মেয়াদ শেষ Premium-কেও ট্রায়াল
        self.expired.refresh_from_db()
        self.assertEqual(self.expired.subscription_plan, 'Trial')
        self.assertFalse(is_locked(self.expired))
        Shop.objects.filter(pk=self.expired.pk).update(subscription_plan='Basic', valid_until=self.today - timedelta(days=3))
        self.expired.refresh_from_db()
        new_day = self.today + timedelta(days=5)
        self.action(self.expired, action='set_date', date=new_day.isoformat())
        self.expired.refresh_from_db()
        self.assertEqual(self.expired.valid_until, new_day)
        self.assertEqual(effective_plan(self.expired), 'Basic')

    def test_suspend_closes_site_and_logins(self):
        from .models import StaffProfile
        from .plans import storefront_is_open
        staff_user = User.objects.create_user(phone_number='01755555555', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff_user, shop=self.paid)
        self.action(self.paid, action='suspend', reason='প্রতারণা')
        self.paid.refresh_from_db()
        staff_user.refresh_from_db()
        self.assertTrue(self.paid.is_suspended)
        self.assertFalse(storefront_is_open(self.paid))
        self.assertFalse(self.paid.user.is_active)
        self.assertFalse(staff_user.is_active)
        self.assertFalse(self.client.login(phone_number='01722222222', password='Seller-pass-1'))
        self.client.force_login(self.admin)
        self.action(self.paid, action='unsuspend')
        self.paid.refresh_from_db()
        staff_user.refresh_from_db()
        self.assertFalse(self.paid.is_suspended)
        self.assertTrue(storefront_is_open(self.paid))
        self.assertTrue(staff_user.is_active)

    def test_sms_balance_and_toggle(self):
        self.action(self.paid, action='sms', amount='500', note='বিকাশে নিয়েছি')
        self.paid.refresh_from_db()
        self.assertEqual(self.paid.sms_balance, 500)
        self.action(self.paid, action='sms', amount='-600')
        self.paid.refresh_from_db()
        self.assertEqual(self.paid.sms_balance, 500)                 # শূন্যের নিচে না
        self.client.post(reverse('hq_sms'), {'action': 'recharge', 'shop': 'paidshop', 'amount': '-100'})
        self.paid.refresh_from_db()
        self.assertEqual(self.paid.sms_balance, 400)
        self.action(self.paid, action='sms_toggle')
        self.paid.refresh_from_db()
        self.assertFalse(self.paid.is_sms_active)

    def test_password_reset_shows_once_and_is_not_logged(self):
        from .models import HQAuditLog
        response = self.action(self.trial, action='password')
        password = re.search(r'Sell-[a-z]{4}-\d{4}', response.content.decode()).group(0)
        self.assertTrue(self.client.login(phone_number='01711111111', password=password))
        self.assertNotIn(password, HQAuditLog.objects.get(action='password').detail)

    def test_delete_needs_exact_subdomain(self):
        from .models import StaffProfile
        staff_user = User.objects.create_user(phone_number='01755555556', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff_user, shop=self.expired)
        self.action(self.expired, action='delete', confirm='wrong')
        self.assertTrue(Shop.objects.filter(pk=self.expired.pk).exists())
        self.action(self.expired, action='delete', confirm='OLDSHOP')
        self.assertFalse(Shop.objects.filter(pk=self.expired.pk).exists())
        self.assertFalse(User.objects.filter(phone_number__in=['01733333333', '01755555556']).exists())
        from .models import HQAuditLog
        self.assertEqual(HQAuditLog.objects.get(action='delete').shop_label, 'Oldshop')

    def test_login_as_and_return(self):
        owner = self.trial.user
        owner.last_login = None
        owner.save(update_fields=['last_login'])
        response = self.client.post(reverse('hq_login_as', args=[owner.pk]), follow=True)
        self.assertEqual(response.wsgi_request.user, owner)
        html = response.content.decode()
        self.assertIn('Master HQ-তে ফিরুন', html)
        owner.refresh_from_db()
        self.assertIsNone(owner.last_login)                          # সেলারের "শেষ লগইন" বদলায় না
        response = self.client.post(reverse('hq_return'))
        self.assertRedirects(response, reverse('hq_shop', args=[self.trial.pk]))
        self.assertEqual(self.client.get(reverse('master_dashboard')).status_code, 200)
        # সুপারইউজারে ঢোকা যায় না
        other_admin = User.objects.create_superuser(phone_number='01700000101', password='Admin-pass-101')
        self.client.post(reverse('hq_login_as', args=[other_admin.pk]))
        self.assertEqual(self.client.get(reverse('master_dashboard')).wsgi_request.user, self.admin)
        # ২ ঘণ্টা পেরোলে ফেরার টিকিট অচল — লগআউট
        self.client.post(reverse('hq_login_as', args=[owner.pk]))
        session = self.client.session
        from store import hq
        data = session[hq.IMPERSONATOR_KEY]
        data['since'] -= 3 * 3600
        session[hq.IMPERSONATOR_KEY] = data
        session.save()
        self.client.post(reverse('hq_return'))
        self.assertFalse(self.client.get(reverse('master_dashboard')).wsgi_request.user.is_authenticated)

    def test_notice_reaches_matching_sellers_only(self):
        self.client.post(reverse('hq_notices'), {'title': 'নতুন ফিচার এসেছে', 'level': 'success', 'audience': 'trial',
                                                 'days': '3'})
        from .models import PlatformNotice
        notice = PlatformNotice.objects.get()
        self.client.force_login(self.trial.user)
        self.assertIn('নতুন ফিচার এসেছে', self.client.get(reverse('dashboard')).content.decode())
        self.client.force_login(self.paid.user)
        self.assertNotIn('নতুন ফিচার এসেছে', self.client.get(reverse('dashboard')).content.decode())
        self.client.force_login(self.admin)
        self.client.post(reverse('hq_notice_action', args=[notice.pk]), {'action': 'toggle'})
        self.client.force_login(self.trial.user)
        self.assertNotIn('নতুন ফিচার এসেছে', self.client.get(reverse('dashboard')).content.decode())

    def test_signups_can_be_closed(self):
        self.client.post(reverse('master_settings'), {'sms_rate': '0.40', 'platform_name': 'SellPunch'})
        from .models import MasterSetting
        self.assertFalse(MasterSetting.objects.get().signups_open)
        self.client.logout()
        self.assertIn('নতুন অ্যাকাউন্ট খোলা এই মুহূর্তে বন্ধ', self.client.get(reverse('signup')).content.decode())
        self.client.post(reverse('signup'), {'shop_name': 'Nayadokan', 'subdomain': 'nayadokan', 'phone': '01766666666', 'email': 'n01766666666@example.com',
                                             'password': 'Strong-pass-1', 'password2': 'Strong-pass-1'})
        self.assertFalse(User.objects.filter(phone_number='01766666666').exists())
        self.client.force_login(self.admin)
        self.client.post(reverse('master_settings'), {'signups_open': 'on', 'sms_rate': '0.40'})
        self.assertTrue(MasterSetting.objects.get().signups_open)

    def test_dashboard_numbers_and_search(self):
        OnlinePayment.objects.create(shop=self.paid, kind='plan', plan_name='Basic', days=30, amount=Decimal('499'),
                                     invoice_number='SS-1-AAAAAAAAAAAA', status='Completed', completed_at=timezone.now())
        OnlinePayment.objects.create(shop=self.paid, kind='sms', plan_name='SMS-TK-100', sms_count=250,
                                     amount=Decimal('100'), invoice_number='SS-1-BBBBBBBBBBBB', status='Completed',
                                     completed_at=timezone.now())
        context = self.client.get(reverse('master_dashboard')).context
        s = context['s']
        self.assertEqual((s['revenue']['total'], s['revenue']['plans'], s['mrr']), (Decimal('599'), Decimal('499'), Decimal('499')))
        self.assertEqual(context['a']['just_locked'], 2)                   # Oldshop আর Endtrial
        self.assertIn('দোকানের মেয়াদ শেষ, ড্যাশবোর্ড লক', self.client.get(reverse('master_dashboard')).content.decode())
        self.assertEqual(context['s']['status']['locked'], 2)
        self.assertEqual(context['total_shops'], 4)
        self.assertRedirects(self.client.get(reverse('hq_search') + '?q=paidshop'), reverse('hq_shop', args=[self.paid.pk]))
        self.assertIn('SS-1-BBBBBBBBBBBB', self.client.get(reverse('hq_search') + '?q=BBBBBBBB').content.decode())

    def test_stuck_payment_can_be_completed_by_hand(self):
        payment = OnlinePayment.objects.create(shop=self.paid, kind='sms', plan_name='SMS-TK-100', sms_count=250,
                                               amount=Decimal('100'), invoice_number='SS-2-CCCCCCCCCCCC')
        self.client.post(reverse('hq_payment_complete', args=[payment.pk]), {'trx_id': 'x'})
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'Pending')                   # Trx ID ছাড়া না
        self.client.post(reverse('hq_payment_complete', args=[payment.pk]), {'trx_id': 'TRX12345'})
        payment.refresh_from_db()
        self.paid.refresh_from_db()
        self.assertEqual((payment.status, self.paid.sms_balance), ('Completed', 250))

    def test_broadcast_goes_to_live_sellers_only(self):
        Shop.objects.filter(pk=self.expired.pk).update(is_suspended=True)
        with mock.patch('store.sms.gateway_ready', return_value=True), \
                mock.patch('store.sms.gateway_send', return_value=(True, 'ok')) as send:
            self.client.post(reverse('hq_sms'), {'action': 'broadcast', 'audience': 'all', 'message': 'নতুন ফিচার'})
        phones = send.call_args[0][0]
        self.assertEqual(sorted(phones), ['01711111111', '01722222222', '01744444444'])

    def test_seller_sidebar_and_old_links(self):
        self.assertEqual(reverse('master_dashboard'), '/saas-master/')
        html = self.client.get(reverse('master_dashboard')).content.decode()
        self.assertIn('এখন যা করতে হবে', html)
        self.assertIn('sellpunch-wordmark-white', html)
        self.assertEqual(self.client.get(reverse('recharge_sms')).status_code, 302)


class StorefrontMobileNavTests(TestCase):
    """দোকানের ওয়েবসাইট: নিচের মেনু (ক্যাটাগরি · WhatsApp · হোম · সব প্রোডাক্ট · কল), ভাসমান কার্ট, ক্যাটাগরির তালিকা।"""

    def setUp(self):
        from .models import Category, Product
        user = User.objects.create_user(phone_number='01790000001', password='Seller-pass-1')
        self.shop = Shop.objects.create(user=user, name='Nav Shop', slug='navshop', phone='01790000001',
                                        whatsapp_number='01790000002', address='Dhaka')
        self.cat = Category.objects.create(shop=self.shop, name='জুতা')
        self.product = Product.objects.create(shop=self.shop, name='কেডস', price=900, stock_quantity=5,
                                              category=self.cat, compare_price=1200)

    def test_bottom_menu_on_home_and_product(self):
        for url in ('/shop/navshop/', f'/shop/navshop/product/{self.product.id}/'):
            html = self.client.get(url).content.decode()
            self.assertIn('class="sf-nav"', html)
            self.assertIn('id="float-cart"', html)
            self.assertIn('https://wa.me/8801790000002', html)          # 01... রাখা নম্বরও ঠিক লিংকে যায়
            self.assertIn('href="tel:01790000001"', html)
            self.assertIn(f'/shop/navshop/category/{self.cat.id}/', html)  # ক্যাটাগরির তালিকা
            self.assertNotIn('class="bottom-nav"', html)

    def test_product_page_layout(self):
        html = self.client.get(f'/shop/navshop/product/{self.product.id}/').content.decode()
        self.assertIn('<h1 class="pd-title">কেডস</h1>', html)
        self.assertIn('class="pd-old">৳1200', html)
        self.assertIn('id="price-now">৳900', html)
        self.assertIn('অর্ডার করুন', html)
        self.assertIn('01790-000002', html)                              # WhatsApp নম্বর দেখায়

    def test_without_whatsapp_cart_takes_its_place(self):
        Shop.objects.filter(pk=self.shop.pk).update(whatsapp_number='')
        html = self.client.get('/shop/navshop/').content.decode()
        self.assertIn('id="nav-cart-badge"', html)
        self.assertNotIn('class="wa-fab"', html)

    def test_english_shop_menu(self):
        Shop.objects.filter(pk=self.shop.pk).update(storefront_language='en')
        html = self.client.get(f'/shop/navshop/product/{self.product.id}/').content.decode()
        self.assertIn('Order Now', html)
        self.assertIn('Categories', html)
        self.assertIn('All categories', html)

    def _many_categories(self, count):
        from .models import Category, Product
        for i in range(count):
            cat = Category.objects.create(shop=self.shop, name=f'ক্যাটাগরি {i:02d}')
            Product.objects.create(shop=self.shop, name=f'পণ্য {i}', price=100, stock_quantity=2, category=cat)

    def test_all_categories_button_opens_full_list(self):
        # অনেক ক্যাটাগরি হলে চিপের সারিতে সবগুলো ধরে না — "সব ক্যাটাগরি" বাটনে পুরো তালিকা, খোঁজার ঘরসহ
        self._many_categories(20)
        for design in ('classic', 'minimal', 'bold', 'soft'):
            Shop.objects.filter(pk=self.shop.pk).update(storefront_design=design)
            home = self.client.get('/shop/navshop/').content.decode()
            self.assertIn('class="cat-all" onclick="openCats()"', home)
            self.assertIn('id="catFind"', home)
            self.assertEqual(home.count('class="cs-link'), 21 + 2)          # সব প্রোডাক্ট + ২১টা + ট্র্যাক
            product = self.client.get(f'/shop/navshop/product/{self.product.id}/').content.decode()
            self.assertIn('class="desk-cats-btn" onclick="openCats()"', product)
            self.assertIn('class="desk-search"', product)

    def test_category_list_shows_product_count_and_hides_empty(self):
        from .models import Category, Product
        Product.objects.create(shop=self.shop, name='স্যান্ডেল', price=500, stock_quantity=4, category=self.cat)
        Product.objects.create(shop=self.shop, name='বুট', price=500, stock_quantity=0, category=self.cat)      # স্টক নেই
        Product.objects.create(shop=self.shop, name='লোফার', price=500, stock_quantity=3, category=self.cat, is_active=False)
        empty = Category.objects.create(shop=self.shop, name='খালি ক্যাটাগরি')
        html = self.client.get('/shop/navshop/').content.decode()
        self.assertIn('<span class="cs-name">জুতা</span><span class="cs-n">২</span>', html)
        self.assertNotIn(f'/shop/navshop/category/{empty.id}/', html)
        self.assertNotIn('id="catFind"', html)                              # অল্প ক্যাটাগরিতে খোঁজার ঘর লাগে না

    def test_no_category_button_without_categories(self):
        from .models import Product
        Product.objects.filter(shop=self.shop).update(category=None)
        self.assertNotIn('class="cat-all"', self.client.get('/shop/navshop/').content.decode())

    def test_long_text_cannot_widen_the_page(self):
        # বিবরণে লম্বা ফেসবুক লিংক/হ্যাশট্যাগ থাকলে পুরো পাতা চওড়া হয়ে ফোনে "ভেঙে" যেত
        for url in ('/shop/navshop/', f'/shop/navshop/product/{self.product.id}/', '/shop/navshop/track/'):
            html = self.client.get(url).content.decode()
            self.assertIn('body { overflow-wrap: break-word; }', html)
            self.assertIn('.pd-title, .desc-text, .rv-text, .prod-title', html)
            self.assertIn('@supports (overflow: clip) { html, body { overflow-x: clip; } }', html)

    def test_long_shop_name_keeps_search_usable(self):
        Shop.objects.filter(pk=self.shop.pk).update(name='রূপকথা ফ্যাশন হাউস অ্যান্ড বুটিক কালেকশন সাভার শাখা')
        html = self.client.get('/shop/navshop/').content.decode()
        self.assertIn('<div class="shop-id">', html)
        self.assertIn('.search-form { flex: 1 1 150px; min-width: 120px;', html)

    def test_design_specific_layout_fixes(self):
        Shop.objects.filter(pk=self.shop.pk).update(storefront_design='bold')
        html = self.client.get('/shop/navshop/').content.decode()
        self.assertIn('.cat-wrap { background: var(--orange-dark); border-top: 0; }', html)   # পুরো চওড়া পট্টি
        self.assertNotIn('.cat-bar { background: var(--orange-dark)', html)
        Shop.objects.filter(pk=self.shop.pk).update(storefront_design='minimal')
        html = self.client.get('/shop/navshop/').content.decode()
        self.assertIn('.flash-sale-wrap { margin: 16px auto 0; }', html)                      # "ছাড় চলছে" মাঝখানে


class ReviewFormLookTests(TestCase):
    """রিভিউর ফর্ম: তারার নিচে কথায় মান, আলাদা লেবেলসহ ঘর, নিজের ছবি বাটন (ব্রাউজারের ইংরেজি "Choose file" না)।"""

    def setUp(self):
        from .models import Product
        user = User.objects.create_user(phone_number='01791000001', password='Seller-pass-1')
        self.shop = Shop.objects.create(user=user, name='Review Shop', slug='reviewshop', phone='01791000001',
                                        address='Dhaka', reviews_enabled=True)
        self.product = Product.objects.create(shop=self.shop, name='শাড়ি', price=1500, stock_quantity=3)

    def test_form_parts(self):
        html = self.client.get(f'/shop/reviewshop/product/{self.product.id}/').content.decode()
        self.assertIn('id="rvWord"', html)
        self.assertIn('দারুণ!', html)
        self.assertIn('class="rv-upload"', html)
        self.assertIn('ছবি যোগ করুন', html)
        self.assertIn('নম্বর কাউকে দেখানো হবে না', html)
        self.assertIn('name="rating"', html)

    def test_description_comes_before_delivery(self):
        self.product.description = 'হাতে বোনা সুতির শাড়ি।'
        self.product.save()
        html = self.client.get(f'/shop/reviewshop/product/{self.product.id}/').content.decode()
        self.assertLess(html.index('হাতে বোনা সুতির শাড়ি।'), html.index('class="delivery-card"'))
        self.assertLess(html.index('class="delivery-card"'), html.index('id="reviews"'))

    def test_english(self):
        Shop.objects.filter(pk=self.shop.pk).update(storefront_language='en')
        html = self.client.get(f'/shop/reviewshop/product/{self.product.id}/').content.decode()
        self.assertIn('Add a photo', html)
        self.assertIn('How did you like the product?', html)
        self.assertNotIn('ছবি যোগ করুন', html)


class CompanyIdentityTests(TestCase):
    """SellPunch = এডুমি (Edumi)-এর পণ্য: ট্রেড লাইসেন্স, ঠিকানা, যোগাযোগ সব পাবলিক পাতায় এক রকম (Meta যাচাইয়েও মিলতে হয়)।"""

    LICENCE = '16-0223-01249-00000048'

    def test_contact_and_legal_pages(self):
        html = self.client.get(reverse('contact')).content.decode()
        for text in (self.LICENCE, 'মেঘনা, বাহাদুরপুর, পাংশা, রাজবাড়ী', 'support@sellpunch.com', 'info@sellpunch.com',
                     '+880 9658-614453', 'href="tel:+8809658614453"', 'এডুমি (Edumi)-এর একটি পণ্য'):
            self.assertIn(text, html)
        self.assertNotIn('শিগগিরই যোগ করা হবে', html)
        for name in ('privacy_policy', 'terms', 'refund_policy', 'data_deletion'):
            self.assertIn('এই পাতায় "আমরা" মানে এডুমি (Edumi)', self.client.get(reverse(name)).content.decode(), name)
        self.assertNotIn('লেনদেন নম্বর জমা দিয়ে', self.client.get(reverse('terms')).content.decode())

    def test_homepage_footers_and_schema(self):
        bn = self.client.get('/').content.decode()
        self.assertIn('এডুমি (Edumi)-এর একটি পণ্য', bn)
        self.assertIn(f'ট্রেড লাইসেন্স আইডি {self.LICENCE}', bn)
        self.assertIn('"parentOrganization":{"@type":"Organization"', bn)
        self.assertIn('"legalName":"Edumi"', bn)
        en = self.client.get('/en/').content.decode()
        self.assertIn('a product of Edumi', en)
        self.assertIn('Meghna, Bahadurpur, Pangsha, Rajbari 7721', en)

    def test_about_page(self):
        response = self.client.get('/about/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for text in ('মোঃ মুন্না মিয়া', '00000048', '০১ নং বাহাদুরপুর ইউনিয়ন পরিষদ', 'id="english"', 'Md. Munna Mia',
                     '৩০ জুন ২০২৭'):
            self.assertIn(text, html)
        self.assertIn('/about/', self.client.get('/sitemap.xml').content.decode())

    @override_settings(SUPPORT_PHONE='01700000000', SUPPORT_EMAIL='help@example.com')
    def test_env_can_override_contacts(self):
        html = self.client.get(reverse('contact')).content.decode()
        self.assertIn('help@example.com', html)
        self.assertIn('href="tel:01700000000"', html)

    def test_receipt_only_for_own_completed_payment(self):
        user = User.objects.create_user(phone_number='01792000001', password='Seller-pass-1')
        shop = Shop.objects.create(user=user, name='Rasid Shop', slug='rasidshop', phone='01792000001', address='Savar')
        done = OnlinePayment.objects.create(shop=shop, kind='plan', plan_name='Standard', days=30, amount=Decimal('999'),
                                            invoice_number='SS-9-AAAAAAAAAAAA', status='Completed', trx_id='TRX9',
                                            payment_method='bKash', completed_at=timezone.now())
        pending = OnlinePayment.objects.create(shop=shop, kind='sms', plan_name='SMS', sms_count=250, amount=Decimal('100'),
                                               invoice_number='SS-9-BBBBBBBBBBBB')
        other = User.objects.create_user(phone_number='01792000002', password='Seller-pass-1')
        Shop.objects.create(user=other, name='Other', slug='othershop', phone='01792000002', address='Dhaka')
        self.client.force_login(user)
        html = self.client.get(reverse('billing_receipt', args=[done.invoice_number])).content.decode()
        for text in ('পেমেন্টের রসিদ', 'Rasid Shop', '৳999.00', 'TRX9', self.LICENCE, 'Standard প্যাকেজ — ৩০ দিন'):
            self.assertIn(text, html)
        self.assertEqual(self.client.get(reverse('billing_receipt', args=[pending.invoice_number])).status_code, 404)
        self.assertIn(reverse('billing_receipt', args=[done.invoice_number]), self.client.get(reverse('billing')).content.decode())
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('billing_receipt', args=[done.invoice_number])).status_code, 404)


class DataSafetyTests(TestCase):
    """ধাপ ২: সব ডাটা এক Excel-এ (শুধু মালিক, ফ্রি প্যাকেজেও), "নিরাপত্তা ও ডাটা" পাতা, ব্যাকআপ পরীক্ষার ফল।"""

    def setUp(self):
        from .models import Category, Customer, Expense, Order, OrderItem, Product
        self.owner = User.objects.create_user(phone_number='01793000001', password='Seller-pass-1')
        self.shop = Shop.objects.create(user=self.owner, name='Data Shop', slug='datashop', phone='01793000001',
                                        address='Savar')
        cat = Category.objects.create(shop=self.shop, name='শার্ট')
        self.product = Product.objects.create(shop=self.shop, name='সুতি শার্ট', price=850, cost_price=500,
                                              stock_quantity=4, category=cat)
        customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01811111111', address='মিরপুর')
        order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('910'),
                                     delivery_charge=Decimal('60'), status='Delivered')
        OrderItem.objects.create(order=order, product=self.product, quantity=1, price=Decimal('850'),
                                 cost_price=Decimal('500'))
        Expense.objects.create(shop=self.shop, title='দোকান ভাড়া', amount=Decimal('5000'), spent_on=timezone.localdate())

    def _sheets(self, response):
        import io
        from openpyxl import load_workbook
        return load_workbook(io.BytesIO(response.content), read_only=True)

    def test_owner_downloads_everything(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse('export_all_data'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('sellpunch-datashop-', response['Content-Disposition'])
        wb = self._sheets(response)
        for name in ('তথ্য', 'প্রোডাক্ট', 'সাইজ-রং', 'কাস্টমার', 'অর্ডার', 'অর্ডারের পণ্য', 'টাকা আদায়', 'ফেরত',
                     'সাপ্লায়ার', 'মাল কেনা', 'কেনার পণ্য', 'সাপ্লায়ারকে টাকা', 'খরচ'):
            self.assertIn(name, wb.sheetnames)
        products = list(wb['প্রোডাক্ট'].iter_rows(values_only=True))
        self.assertEqual(products[1][1], 'সুতি শার্ট')
        self.assertEqual(products[1][2], 'শার্ট')
        orders = list(wb['অর্ডার'].iter_rows(values_only=True))
        self.assertEqual((orders[1][2], orders[1][3]), ('রহিম', '01811111111'))
        self.assertEqual(list(wb['খরচ'].iter_rows(values_only=True))[1][2], 'দোকান ভাড়া')
        info = {row[0]: row[1] for row in wb['তথ্য'].iter_rows(values_only=True) if row and len(row) > 1 and row[0]}
        self.assertEqual(info['অর্ডার'], 1)

    def test_staff_cannot_and_free_plan_owner_can(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01793000002', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_settings=True)
        self.client.force_login(staff)
        denied = self.client.get(reverse('export_all_data'))
        self.assertNotEqual(denied.get('Content-Type', ''),
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Free')
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)        # ফ্রি-তেও সব খোলা
        response = self.client.get(reverse('export_all_data'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    def test_staff_saving_settings_keeps_shop_owner(self):
        """আগে মিডলওয়্যার request.user.shop = shop লিখত — Django তাতে shop.user_id স্টাফের করে দিত, আর স্টাফ সেটিংস
        সেভ করলেই দোকানের মালিকানা স্টাফের নামে চলে যেত।"""
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01793000003', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_settings=True)
        self.client.force_login(staff)
        response = self.client.post(reverse('settings'), {
            'section': 'pos', 'pos_vat_percent': '5', 'pos_vat_mode': 'exclusive', 'pos_bin': '',
            'pos_receipt_width': '80', 'pos_receipt_note': '', 'pos_auto_print': ''})
        self.assertEqual(response.status_code, 302)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.pos_vat_percent, Decimal('5'))       # সেভ সত্যিই হয়েছে
        self.assertEqual(self.shop.user_id, self.owner.pk)             # মালিক বদলায়নি
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_settings_data_tab(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('settings') + '?tab=data').content.decode()
        self.assertIn(reverse('export_all_data'), html)
        self.assertIn('আপনার তথ্যের সুরক্ষা', html)           # পরীক্ষা না থাকলে ব্যাকআপের দাবি নেই

    def test_security_page_only_claims_fresh_backups(self):
        from .models import BackupCheck
        html = self.client.get('/security/').content.decode()
        self.assertIn('তথ্যের মালিক আপনি', html)
        self.assertIn('16-0223-01249-00000048', html)
        self.assertNotIn('প্রতিদিন ব্যাকআপ', html)
        self.assertNotIn('এখানে দেখুন', html)                 # STATUS_PAGE_URL নেই
        BackupCheck.objects.create(checked_at=timezone.now() - timedelta(days=20), ok=True, restore_seconds=200)
        self.assertNotIn('প্রতিদিন ব্যাকআপ', self.client.get('/security/').content.decode())
        BackupCheck.objects.create(checked_at=timezone.now() - timedelta(days=2), ok=True, restore_seconds=200)
        html = self.client.get('/security/').content.decode()
        self.assertIn('প্রতিদিন ব্যাকআপ', html)
        self.assertIn('৩ মিনিট', html)
        self.assertIn('/security/', self.client.get('/sitemap.xml').content.decode())
        with override_settings(STATUS_PAGE_URL='https://status.sellpunch.com'):
            self.assertIn('https://status.sellpunch.com', self.client.get('/security/').content.decode())

    def test_master_hq_backup_warning(self):
        from .models import BackupCheck
        from . import backups
        self.assertIn('এখনো আসেনি', backups.hq_status()['warning'])
        BackupCheck.objects.create(checked_at=timezone.now(), ok=False, problems='x')
        self.assertIn('ব্যর্থ', backups.hq_status()['warning'])
        BackupCheck.objects.create(checked_at=timezone.now() + timedelta(seconds=1), ok=True)
        self.assertEqual(backups.hq_status()['warning'], '')
        admin = User.objects.create_superuser(phone_number='01700000111', password='Admin-pass-111')
        self.client.force_login(admin)
        self.assertNotIn('ব্যাকআপ পরীক্ষা ব্যর্থ', self.client.get(reverse('master_dashboard')).content.decode())

    def test_master_hq_repairs_shop_owned_by_staff(self):
        """পুরনো বাগে স্টাফের নামে চলে যাওয়া দোকান: Master HQ দেখায়, আসল মালিকের নম্বর দিলে ফেরত যায়।"""
        from .models import HQAuditLog, StaffProfile
        staff = User.objects.create_user(phone_number='01793000004', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_settings=True)
        Shop.objects.filter(pk=self.shop.pk).update(user=staff)                     # বাগে যা হতো
        admin = User.objects.create_superuser(phone_number='01700000112', password='Admin-pass-112')
        self.client.force_login(admin)
        self.assertIn('মালিকানা স্টাফের নামে চলে গেছে', self.client.get(reverse('master_dashboard')).content.decode())
        page = self.client.get(reverse('hq_shop', args=[self.shop.pk])).content.decode()
        self.assertIn('value="01793000001"', page)                    # দোকানের ফোনে মালিকের অ্যাকাউন্ট পাওয়া গেছে
        action = reverse('hq_shop_action', args=[self.shop.pk])
        self.client.post(action, {'action': 'owner_fix', 'phone': '01793000004'})       # স্টাফের নম্বর চলবে না
        self.assertEqual(Shop.objects.get(pk=self.shop.pk).user_id, staff.pk)
        self.client.post(action, {'action': 'owner_fix', 'phone': '01793000001'})
        self.assertEqual(Shop.objects.get(pk=self.shop.pk).user_id, self.owner.pk)
        self.assertTrue(HQAuditLog.objects.filter(action='owner_fix', shop=self.shop).exists())
        self.assertNotIn('মালিকানা স্টাফের নামে', self.client.get(reverse('master_dashboard')).content.decode())

    def test_backup_read_check_command(self):
        import io
        import json as _json
        from django.core.management import call_command
        out = io.StringIO()
        call_command('backup_read_check', stdout=out)
        counts = _json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertEqual(counts['store.Order'], 1)


class BackupScriptTests(TestCase):
    """scripts/db_backup.py আর backup_restore_check.py-র খাঁটি ফাংশন (GitHub Actions-এ চলে)।"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))

    def test_names_and_retention(self):
        import datetime as dt
        import db_backup
        key = db_backup.backup_key(dt.datetime(2026, 11, 15, 2, 15, 3))
        self.assertEqual(key, 'db/daily/sellpunch-2026-11-15-021503.dump.gpg')
        self.assertEqual(db_backup.key_date(key), dt.date(2026, 11, 15))
        keys = ['db/daily/sellpunch-2026-10-01-021500.dump.gpg', 'db/daily/sellpunch-2026-11-14-021500.dump.gpg',
                'db/daily/manual-copy.dump.gpg']
        self.assertEqual(db_backup.keys_to_delete(keys, dt.date(2026, 11, 15), 30),
                         ['db/daily/sellpunch-2026-10-01-021500.dump.gpg'])
        self.assertEqual(db_backup.direct_url('postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/db'),
                         'postgresql://u:p@ep-x.ap-southeast-1.aws.neon.tech/db')
        self.assertNotIn('p@', db_backup.safe_target('postgresql://u:p@host/db'))
        account = '0123456789abcdef0123456789abcdef'
        endpoint = f'https://{account}.r2.cloudflarestorage.com'
        for raw in (account, endpoint, f'{endpoint}/sellpunch-backups', f' {endpoint}/ '):
            self.assertEqual(db_backup.r2_endpoint(raw), endpoint, raw)
        self.assertEqual(db_backup.bucket_name(f'{endpoint}/sellpunch-backups'), 'sellpunch-backups')
        self.assertEqual(db_backup.bucket_name('sellpunch-backups'), 'sellpunch-backups')

    def test_restore_check_counting(self):
        import backup_restore_check as rc
        text = 'COPY public.store_order (id) FROM stdin;\n1\n2\n\\.\n'
        self.assertEqual(rc.count_copy_rows(text), 2)
        counts = {t: 5 for t in rc.CHECK_TABLES}
        self.assertEqual(rc.compare(counts, counts), [])
        broken = dict(counts, store_order=4)
        self.assertEqual(len(rc.compare(counts, broken)), 1)


@override_settings(SMS_GATEWAY_CLIENT_ID='client', SMS_GATEWAY_API_KEY='key')
@override_settings(SMS_BACKGROUND=False)
class TrialOnlyPlanTests(TestCase):
    """প্যাকেজ (store/plans.py, ১৩ ডিসেম্বর ২০২৬ থেকে): চিরকালের ফ্রি নেই — ৩০ দিনের ট্রায়াল, তারপর Basic/Premium/Platinum।
    মেয়াদ শেষে ড্যাশবোর্ড লক, ওয়েবসাইট আরও ৭ দিন, ছোট প্যাকেজে নতুন প্রোডাক্টগুলোই ওয়েবসাইটে, নিচে SellPunch-এর লিংক।"""

    def setUp(self):
        from .models import Category
        self.today = timezone.localdate()
        self.owner = User.objects.create_user(phone_number='01794000001', password='Seller-pass-1')
        self.shop = Shop.objects.create(user=self.owner, name='Old Shop', slug='oldshop', phone='01794000009',
                                        address='Savar')
        self.cat = Category.objects.create(shop=self.shop, name='শার্ট')
        self.admin = User.objects.create_superuser(phone_number='01700000121', password='Admin-pass-121')

    def _ended(self, days_ago, plan='Basic'):
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan=plan, valid_until=self.today - timedelta(days=days_ago))
        self.shop.refresh_from_db()
        return self.shop

    def _paid(self, plan='Basic', days=30):
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan=plan, valid_until=self.today + timedelta(days=days))
        self.shop.refresh_from_db()
        return self.shop

    def _products(self, n, start=0):
        from .models import Product
        base = timezone.now() - timedelta(days=60)
        rows = Product.objects.bulk_create([Product(shop=self.shop, name=f'P{i}', price=100, cost_price=50,
                                                    stock_quantity=5, category=self.cat)
                                            for i in range(start, start + n)])
        for k, product in enumerate(rows):          # পরেরটা নতুন
            Product.objects.filter(pk=product.pk).update(created_at=base + timedelta(hours=start + k))
        return rows

    # ---------------------------------------------------------- ট্রায়াল আর মেয়াদ
    def test_new_shop_gets_premium_trial(self):
        from . import plans
        self.assertEqual(self.shop.subscription_plan, 'Trial')
        self.assertEqual(plans.effective_plan(self.shop), 'Trial')
        self.assertEqual(plans.product_limit(self.shop), 1000)
        self.assertEqual(plans.staff_limit(self.shop), 3)
        self.assertTrue(plans.has_custom_domain(self.shop))
        self.assertEqual(plans.credit_style(self.shop), 'link')
        self.assertFalse(plans.is_locked(self.shop))
        self.assertNotIn('Free', plans.PLAN_LIMITS)
        self.assertNotIn('Free', dict(Shop.PLAN_CHOICES))

    def test_expiry_locks_the_next_day_and_keeps_the_plan_limits(self):
        from . import plans
        self._ended(0, 'Platinum')                                             # আজই শেষ দিন — এখনো চালু
        self.assertFalse(plans.is_locked(self.shop))
        self._ended(1, 'Platinum')
        self.assertEqual(plans.effective_plan(self.shop), 'Platinum')         # সীমা বদলায় না, শুধু লক
        self.assertTrue(plans.is_expired(self.shop))
        self.assertTrue(plans.is_locked(self.shop))
        self.assertTrue(plans.storefront_is_open(self.shop))
        self.assertEqual(self.shop.days_remaining(), 0)
        self.assertFalse(self.shop.is_subscription_active())
        Shop.objects.filter(pk=self.shop.pk).update(is_demo=True)
        self.shop.refresh_from_db()
        self.assertFalse(plans.is_locked(self.shop))                          # ডেমো দোকান কখনো লক না

    def test_storefront_open_seven_days_after_expiry_then_closed(self):
        url = reverse('storefront_home', args=[self.shop.slug])
        self._ended(7)
        self.assertTemplateUsed(self.client.get(url), 'store/storefront/home.html')
        self._ended(8)
        self.assertTemplateUsed(self.client.get(url), 'store/storefront/offline.html')
        # ট্রায়ালও একই নিয়মে
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Trial', valid_until=None,
                                                    trial_ends_at=timezone.now() - timedelta(days=9))
        self.assertTemplateUsed(self.client.get(url), 'store/storefront/offline.html')
        Shop.objects.filter(pk=self.shop.pk).update(trial_ends_at=timezone.now() - timedelta(days=2))
        self.assertTemplateUsed(self.client.get(url), 'store/storefront/home.html')

    def test_locked_owner_reaches_only_billing_export_and_payouts(self):
        self.client.force_login(self.owner)
        self._ended(2)
        for name in ('dashboard', 'pos', 'order_list', 'product_list', 'settings', 'customer_list'):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertEqual(response['Location'], reverse('billing') + '?locked=1', name)
        html = self.client.get(reverse('billing') + '?locked=1').content.decode()
        self.assertIn('ড্যাশবোর্ড এখন বন্ধ', html)
        self.assertNotIn('id="sms"', html)                                   # SMS প্যানেলও বন্ধ, তাই সেই অংশ নেই
        self.assertEqual(self.client.get(reverse('export_all_data')).status_code, 200)
        self.assertEqual(self.client.get(reverse('online_money')).status_code, 200)
        for name in ('privacy_policy', 'refund_policy', 'contact'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get('/pos/sw.js').status_code, 200)
        self._paid()
        for name in ('dashboard', 'pos', 'order_list', 'product_list', 'settings'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_staff_locked_out_and_back_after_paying(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01793000002', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('pos')).status_code, 200)            # ট্রায়ালে চলে
        self._ended(2)
        response = self.client.get(reverse('pos'))
        self.assertEqual(response.status_code, 403)
        self.assertIn('দোকানের প্যাকেজের মেয়াদ শেষ', response.content.decode())
        self.assertEqual(self.client.get(reverse('billing')).status_code, 403)
        self.assertEqual(self.client.get(reverse('privacy_policy')).status_code, 200)
        staff.refresh_from_db()
        self.assertTrue(staff.is_active)                                                # অ্যাকাউন্ট মোছেনি
        self._paid()
        self.assertEqual(self.client.get(reverse('pos')).status_code, 200)

    def test_ending_soon_banner_for_the_owner_only(self):
        from .models import StaffProfile
        Shop.objects.filter(pk=self.shop.pk).update(trial_ends_at=timezone.now() + timedelta(days=2))
        self.client.force_login(self.owner)
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('ফ্রি ট্রায়াল আর ২ দিন', html)
        self.assertIn('ড্যাশবোর্ড বন্ধ হবে, ওয়েবসাইট আরও ৭ দিন চালু থাকবে', html)
        staff = User.objects.create_user(phone_number='01793000003', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True, can_manage_orders=True)
        self.client.force_login(staff)
        self.assertNotIn('ফ্রি ট্রায়াল আর ২ দিন', self.client.get(reverse('order_list')).content.decode())
        self.client.force_login(self.owner)
        self._paid(days=20)
        self.assertNotIn('আর ২ দিন', self.client.get(reverse('dashboard')).content.decode())

    def test_buying_again_restores_everything(self):
        from .payments import complete_payment
        from .models import OnlinePayment
        from . import plans
        self._ended(10)
        payment = OnlinePayment.objects.create(shop=self.shop, kind='plan', plan_name='Basic', days=30,
                                               amount=Decimal('499'), invoice_number='SS-9-AAAAAAAAAAAA')
        self.assertEqual(complete_payment(payment.invoice_number, '499', 'TRX1')[0], 'ok')
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.subscription_plan, self.shop.valid_until), ('Basic', self.today + timedelta(days=30)))
        self.assertFalse(plans.is_locked(self.shop))
        self.assertTrue(plans.storefront_is_open(self.shop))

    # ---------------------------------------------------------- প্যাকেজের সীমা
    def test_smaller_plan_shows_only_the_newest_products(self):
        from . import plans
        from .models import Product
        self._paid('Basic')
        rows = self._products(205)
        oldest, newest = rows[0], rows[-1]
        self.assertEqual(plans.hidden_product_count(self.shop), 5)
        response = self.client.get(reverse('storefront_home', args=[self.shop.slug]))
        self.assertEqual(response.context['total_count'], 200)
        response = self.client.get(reverse('storefront_product_detail', args=[self.shop.slug, oldest.id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(reverse('storefront_product_detail', args=[self.shop.slug, newest.id])).status_code, 200)
        sitemap = self.client.get(reverse('storefront_sitemap', args=[self.shop.slug])).content.decode()
        self.assertIn(f'/product/{newest.id}/', sitemap)
        self.assertNotIn(f'/product/{oldest.id}/', sitemap)
        self.client.force_login(self.owner)
        self.assertIn('বাকি ৫টা লুকানো', self.client.get(reverse('product_list')).content.decode())
        self.assertEqual(Product.objects.filter(shop=self.shop).count(), 205)       # কিছু মোছা হয় না
        self._paid('Premium')
        self.client.logout()
        response = self.client.get(reverse('storefront_home', args=[self.shop.slug]))
        self.assertEqual(response.context['total_count'], 205)

    def test_hidden_product_cannot_be_ordered_online(self):
        from . import delivery, storefront_orders
        self._paid('Basic')
        rows = self._products(201)
        zone = delivery.zones_for(self.shop)[0].id
        with self.assertRaises(storefront_orders.OrderError):
            storefront_orders.place(self.shop, quantities={rows[0].id: 1}, name='Rahim', phone='01812345678',
                                    address='Savar', zone_id=zone)
        placed = storefront_orders.place(Shop.objects.get(pk=self.shop.pk), quantities={rows[-1].id: 1}, name='Rahim',
                                         phone='01812345678', address='Savar', zone_id=zone)
        self.assertEqual(placed.order.source, 'storefront')

    def test_basic_plan_product_and_staff_limits(self):
        from .models import Product, StaffProfile
        self._paid('Basic')
        self._products(200)
        self.client.force_login(self.owner)
        self.client.post(reverse('add_product'), {'name': 'One more', 'price': 10, 'cost_price': 5, 'stock_quantity': 1,
                                                  'is_active': 'on'})
        self.assertEqual(Product.objects.filter(shop=self.shop).count(), 200)
        for phone in ('01922222222', '01922222223'):
            self.client.post(reverse('add_staff'), {'name': 'Karim', 'phone': phone, 'password': 'Staff-pass-1',
                                                    'can_use_pos': 'on'})
        self.assertEqual(StaffProfile.objects.filter(shop=self.shop).count(), 1)

    def test_no_web_order_limit_or_sms(self):
        from . import delivery, storefront_orders
        from .models import Customer
        self._paid('Basic')
        product = self._products(1)[0]
        customer = Customer.objects.create(shop=self.shop, name='C', phone='01811111111')
        Order.objects.bulk_create([Order(shop=self.shop, customer=customer, source='storefront', total_amount=100)
                                   for _ in range(60)])
        zone = delivery.zones_for(self.shop)[0].id
        with mock.patch('store.sms.notify') as notify:
            storefront_orders.place(Shop.objects.get(pk=self.shop.pk), quantities={product.id: 1}, name='Rahim',
                                    phone='01812345678', address='Savar', zone_id=zone)
        self.assertFalse(any('অর্ডার' in str(call.args[1:2]) and 'মাসে' in str(call.args[1:2])
                             for call in notify.call_args_list))
        self.client.force_login(self.owner)
        self.assertNotIn('এই মাসে ওয়েবসাইটে', self.client.get(reverse('dashboard')).content.decode())

    # ---------------------------------------------------------- ওয়েবসাইটের নিচে SellPunch
    def test_storefront_credit_by_plan(self):
        url = reverse('storefront_home', args=[self.shop.slug])
        cases = [('Trial', True), ('Basic', True), ('Premium', True), ('Platinum', False)]
        for plan, link in cases:
            Shop.objects.filter(pk=self.shop.pk).update(subscription_plan=plan, valid_until=self.today + timedelta(days=9))
            html = self.client.get(url).content.decode()
            self.assertNotIn('data-made-with', html, plan)                # বড় ব্যানার আর নেই
            self.assertEqual('class="made-by"' in html, link, plan)

    @mock.patch('store.sms.gateway_send', return_value=(True, 'ok'))     # সাইনআপের যাচাই-কোড (নেটে যায় না)
    def test_signup_from_banner_is_counted(self, _gateway):
        self.client.get(reverse('signup') + '?ref=oldshop')
        self.client.post(reverse('signup'), {'shop_name': 'Notun', 'subdomain': 'notun', 'phone': '01766666666', 'email': 'n01766666666@example.com',
                                             'password': 'Strong-pass-1', 'password2': 'Strong-pass-1'})
        new = Shop.objects.get(slug='notun')
        self.assertEqual((new.referred_by_id, new.subscription_plan), (self.shop.pk, 'Trial'))
        self.client.logout()
        self.client.get('/?ref=no-such-shop')
        self.client.post(reverse('signup'), {'shop_name': 'Arek', 'subdomain': 'arek', 'phone': '01766666667', 'email': 'n01766666667@example.com',
                                             'password': 'Strong-pass-1', 'password2': 'Strong-pass-1'})
        self.assertIsNone(Shop.objects.get(slug='arek').referred_by_id)

    # ---------------------------------------------------------- পাতা
    def test_billing_page_in_trial_and_after_expiry(self):
        self.client.force_login(self.owner)
        with override_settings(PAYSTATION_TEST_SHOPS=['oldshop']):
            html = self.client.get(reverse('billing')).content.decode()
        self.assertIn('ফ্রি ট্রায়াল চলছে, Premium-এর সব সুবিধা খোলা', html)
        self.assertIn('ট্রায়ালে এর সব সুবিধা পাচ্ছেন', html)
        for name in ('Basic', 'Premium', 'Platinum'):
            self.assertIn(f'value="{name}"', html)
        self.assertNotIn('value="Free"', html)
        self.assertNotIn('৳০', html)
        self._ended(3)
        html = self.client.get(reverse('billing')).content.decode()
        self.assertIn('প্যাকেজের মেয়াদ শেষ', html)
        self.assertIn('ড্যাশবোর্ড এখন বন্ধ', html)
        self.assertIn('পর্যন্ত চালু থাকবে', html)                         # ওয়েবসাইট আর কয়দিন
        self.assertIn('পর্যন্ত আপনার সব তথ্য রাখা আছে', html)
        self.assertIn(reverse('export_all_data'), html)
        self.assertNotIn('এখন এটা চলছে', html)

    def test_public_pages_have_no_free_plan(self):
        for url in ('/', '/en/', reverse('terms'), reverse('security'), reverse('refund_policy'),
                    reverse('guide_detail', args=['settings-billing']), reverse('blog_post', args=['free-ecommerce-website'])):
            html = self.client.get(url).content.decode()
            for phrase in ('ফ্রি প্যাকেজ সবসময়', 'সবসময় ফ্রি', 'Free plan', 'free forever', 'মাসে ৫০টা',
                           '50 website orders'):
                self.assertNotIn(phrase, html, f'{url}: {phrase}')
        home = self.client.get('/').content.decode()
        self.assertIn('৩০ দিন ফ্রি', home)
        self.assertEqual(len(re.findall(r'class="plan(?: pop)?"', home)), 3)

    # ---------------------------------------------------------- পুরনো ডাটা
    def test_migration_moves_free_and_expired_shops_to_a_new_trial(self):
        import importlib
        from django.apps import apps
        from .models import PlatformNotice
        migration = importlib.import_module('store.migrations.0073_plans_trial_only_data')
        made = {}
        cases = {'free': dict(subscription_plan='Free'),
                 'old_trial': dict(subscription_plan='Trial'),
                 'old_basic': dict(subscription_plan='Basic', valid_until=self.today - timedelta(days=4)),
                 'running': dict(subscription_plan='Premium', valid_until=self.today + timedelta(days=4)),
                 'trial_now': dict(subscription_plan='Trial')}
        for i, (key, fields) in enumerate(cases.items()):
            user = User.objects.create_user(phone_number=f'0179600000{i}', password='x-Pass-12')
            made[key] = Shop.objects.create(user=user, name=key, slug=f'mig{i}', **fields)
        Shop.objects.filter(pk=made['old_trial'].pk).update(trial_ends_at=timezone.now() - timedelta(days=40))
        Shop.objects.filter(pk=made['free'].pk).update(trial_ends_at=timezone.now() - timedelta(days=10))
        Shop.objects.filter(pk=made['trial_now'].pk).update(trial_ends_at=timezone.now() + timedelta(days=10))
        notice = PlatformNotice.objects.create(title='x', body='y', audience='free')
        migration.forwards(apps, None)
        got = {key: Shop.objects.get(pk=shop.pk) for key, shop in made.items()}
        new_end = self.today + timedelta(days=30)
        for key in ('free', 'old_trial', 'old_basic'):
            self.assertEqual(got[key].subscription_plan, 'Trial', key)
            self.assertEqual(timezone.localtime(got[key].trial_ends_at).date(), new_end, key)
        self.assertEqual(got['running'].subscription_plan, 'Premium')
        self.assertEqual(got['running'].valid_until, self.today + timedelta(days=4))
        self.assertNotEqual(timezone.localtime(got['trial_now'].trial_ends_at).date(), new_end)   # চলমান ট্রায়াল যেমন ছিল
        notice.refresh_from_db()
        self.assertEqual(notice.audience, 'locked')

    def test_migration_maps_old_plans(self):
        import importlib
        from django.apps import apps
        from .models import OnlinePayment
        migration = importlib.import_module('store.migrations.0070_plan_tiers_data')
        made = {}
        for i, plan in enumerate(['Free', 'Standard', 'Premium', 'Basic']):
            user = User.objects.create_user(phone_number=f'0179500000{i}', password='x-Pass-12')
            made[plan] = Shop.objects.create(user=user, name=f'S{i}', slug=f'mig{i}', subscription_plan=plan, is_locked=True)
        pending = OnlinePayment.objects.create(shop=made['Basic'], kind='plan', plan_name='Premium', days=30,
                                               amount=Decimal('1999'), invoice_number='SS-8-AAAAAAAAAAAA')
        migration.forwards(apps, None)
        got = {old: Shop.objects.get(pk=shop.pk) for old, shop in made.items()}
        self.assertEqual({old: shop.subscription_plan for old, shop in got.items()},
                         {'Free': 'Trial', 'Standard': 'Premium', 'Premium': 'Platinum', 'Basic': 'Basic'})
        self.assertFalse(any(shop.is_locked for shop in got.values()))
        pending.refresh_from_db()
        self.assertEqual(pending.plan_name, 'Platinum')                       # দেরিতে আসা ১,৯৯৯ টাকার পেমেন্ট


@override_settings(SMS_GATEWAY_CLIENT_ID='client', SMS_GATEWAY_API_KEY='key')
class RetentionTests(TestCase):
    """মেয়াদ শেষের পরের নিয়ম (store/retention.py): পরদিন "ড্যাশবোর্ড বন্ধ" SMS, ৭/৩০/৬০/৮০ দিনে মোছার সতর্কবার্তা,
    ৯০ দিন পর Master HQ থেকে নিয়ম মেনে মোছা।"""

    def setUp(self):
        self.today = timezone.localdate()
        self.owner = User.objects.create_user(phone_number='01794000001', password='Seller-pass-1')
        self.shop = Shop.objects.create(user=self.owner, name='Old Shop', slug='oldshop', phone='01794000009',
                                        address='Savar')
        self.admin = User.objects.create_superuser(phone_number='01700000121', password='Admin-pass-121')

    def _ended(self, days_ago, shop=None):
        shop = shop or self.shop
        Shop.objects.filter(pk=shop.pk).update(subscription_plan='Basic',
                                               valid_until=self.today - timedelta(days=days_ago))
        shop.refresh_from_db()
        return shop

    def test_deletion_notice_dates(self):
        from . import retention
        self.assertIsNone(retention.deletion_notice(self.shop))                 # ট্রায়াল চলছে
        self._ended(10)
        notice = retention.deletion_notice(self.shop)
        self.assertEqual(notice['date'], self.today - timedelta(days=10) + timedelta(days=90))
        self.assertEqual((notice['days_left'], notice['overdue_days']), (80, 10))
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Trial', valid_until=None,
                                                    trial_ends_at=timezone.now() - timedelta(days=3))
        self.shop.refresh_from_db()
        self.assertEqual(retention.deletion_notice(self.shop)['overdue_days'], 3)

    def test_lock_notice_the_day_after_expiry(self):
        from . import retention
        Shop.objects.filter(pk=self.shop.pk).update(trial_ends_at=timezone.now() - timedelta(days=1))
        with mock.patch('store.sms.notify') as notify:
            self.assertEqual(retention.send_expiry_warnings(), 1)
            self.assertEqual(retention.send_expiry_warnings(), 0)
        text = notify.call_args_list[0].args[1]
        self.assertIn('ফ্রি ট্রায়াল শেষ, ড্যাশবোর্ড এখন বন্ধ', text)
        self.assertIn('পর্যন্ত চালু থাকবে', text)
        self.assertIn('/billing/', text)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.expiry_warn_stage, 1)

    def test_warnings_go_once_per_stage(self):
        from . import retention
        self._ended(8)
        with mock.patch('store.sms.notify') as notify:
            self.assertEqual(retention.send_expiry_warnings(), 1)
            self.assertEqual(retention.send_expiry_warnings(), 0)              # একই ধাপ দুবার না
        phones = sorted(call.args[0] for call in notify.call_args_list)
        self.assertEqual(len(phones), 2)                                        # মালিকের নম্বর আর দোকানের ফোন
        self.assertIn('মুছে যাবে', notify.call_args_list[0].args[1])
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.expiry_warn_stage, 7)
        self._ended(85)                                                         # দেরিতে চালু: শুধু সর্বশেষ ধাপ
        with mock.patch('store.sms.notify') as notify:
            self.assertEqual(retention.send_expiry_warnings(), 1)
        self.assertIn('শেষ সতর্কবার্তা', notify.call_args_list[0].args[1])
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.expiry_warn_stage, 80)

    def test_no_gateway_no_claim(self):
        from . import retention
        self._ended(40)
        with override_settings(SMS_GATEWAY_CLIENT_ID='', SMS_GATEWAY_API_KEY=''), mock.patch('store.sms.notify') as notify:
            self.assertEqual(retention.send_expiry_warnings(), 0)
        notify.assert_not_called()
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.expiry_warn_stage, 0)

    def test_hq_purge_only_after_final_notice(self):
        from .models import HQAuditLog
        self._ended(95)
        upcoming = Shop.objects.create(user=User.objects.create_user(phone_number='01794000002', password='x-Pass-12'),
                                       name='Soon Shop', slug='soonshop')
        self._ended(70, upcoming)
        self.client.force_login(self.admin)
        page = self.client.get(reverse('hq_unpaid')).content.decode()
        self.assertIn('Old Shop', page)
        self.assertIn('Soon Shop', page)
        self.assertIn('শেষ সতর্কবার্তা (SMS) যায়নি', page)
        self.assertIn('৯০ দিন বিল দেয়নি', self.client.get(reverse('master_dashboard')).content.decode())
        self.client.post(reverse('hq_unpaid'), {'shop_id': self.shop.pk, 'confirm': 'oldshop'})
        self.assertTrue(Shop.objects.filter(pk=self.shop.pk).exists())         # SMS ছাড়া মোছা যায় না
        Shop.objects.filter(pk=self.shop.pk).update(expiry_warn_end=self.shop.valid_until, expiry_warn_stage=80,
                                                    expiry_warn_sent_on=self.today - timedelta(days=3))
        self.client.post(reverse('hq_unpaid'), {'shop_id': self.shop.pk, 'confirm': 'oldshop'})
        self.assertTrue(Shop.objects.filter(pk=self.shop.pk).exists())         # শেষ SMS-এর ৭ দিন হয়নি
        Shop.objects.filter(pk=self.shop.pk).update(expiry_warn_sent_on=self.today - timedelta(days=8))
        self.client.post(reverse('hq_unpaid'), {'shop_id': self.shop.pk, 'confirm': 'wrong'})
        self.assertTrue(Shop.objects.filter(pk=self.shop.pk).exists())
        self.client.post(reverse('hq_unpaid'), {'shop_id': upcoming.pk, 'confirm': 'soonshop'})
        self.assertTrue(Shop.objects.filter(pk=upcoming.pk).exists())          # এখনো যোগ্য না
        self.client.post(reverse('hq_unpaid'), {'shop_id': self.shop.pk, 'confirm': 'OldShop'})
        self.assertFalse(Shop.objects.filter(pk=self.shop.pk).exists())
        self.assertFalse(User.objects.filter(phone_number='01794000001').exists())
        self.assertTrue(HQAuditLog.objects.filter(action='purge', shop_label='Old Shop').exists())

    def test_billing_page_shows_date_and_export(self):
        self._ended(10)
        self.client.force_login(self.owner)
        html = self.client.get(reverse('billing')).content.decode()
        self.assertIn('পর্যন্ত আপনার সব তথ্য রাখা আছে', html)
        self.assertIn('আর ৮০ দিন', html)
        self.assertIn(reverse('export_all_data'), html)

    def test_policies_and_tested_claims(self):
        for name in ('terms', 'privacy_policy', 'refund_policy', 'data_deletion', 'security'):
            html = self.client.get(reverse(name)).content.decode().replace('<strong>', '').replace('</strong>', '')
            self.assertIn('৯০ দিন', html, name)
            self.assertNotIn('ফ্রি প্যাকেজে চলে', html, name)
        terms = self.client.get(reverse('terms')).content.decode()
        self.assertIn('id="data-deletion"', terms)
        self.assertIn('The 90-day rule', terms)
        self.assertIn('পরীক্ষিত কুরিয়ার ও পেমেন্ট', self.client.get(reverse('security')).content.decode())
        self.assertIn('আসল অ্যাকাউন্টে পরীক্ষিত', self.client.get('/').content.decode())

    @override_settings(CRON_SECRET='cron-secret')
    def test_daily_cron_sends_warnings(self):
        self._ended(31)
        with mock.patch('store.sms.notify'), mock.patch('django.core.management.call_command'):
            data = self.client.post(reverse('cron_daily'), HTTP_X_CRON_SECRET='cron-secret').json()
        self.assertEqual(data['expiry_warnings'], 1)


class MetaDomainVerificationTests(TestCase):
    """Meta (Edumi portfolio) sellpunch.com যাচাই করে হোমপেজের <head>-এর meta-tag দেখে।"""

    def test_homepages_carry_tag_in_head(self):
        for url in ('/', reverse('landing_page_en')):
            html = self.client.get(url).content.decode()
            tag = '<meta name="facebook-domain-verification" content="7rh5vwevehlcj3rluhleivo9nd4n83">'
            self.assertIn(tag, html, url)
            self.assertLess(html.index(tag), html.index('</head>'), url)


class MarketingPagesTests(TestCase):
    """SEO পাতা (store/marketing.py): প্রতিটা পাতা খোলে, নিজের title/canonical/hreflang/schema, sitemap আর llms.txt-এ আছে।"""

    def test_every_page_renders_with_seo_tags(self):
        import json
        import re
        from . import marketing
        urls = [reverse('mk_index'), reverse('mk_index_en')]
        for kind, page in marketing.all_pages():
            name = marketing.url_name(kind)
            urls += [reverse(name, args=[page['slug']]), reverse(name + '_en', args=[page['slug']])]
        titles = set()
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            html = response.content.decode()
            title = re.search(r'<title>(.*?)</title>', html).group(1)
            self.assertNotIn(title, titles, url)                     # প্রতিটা পাতার আলাদা শিরোনাম
            titles.add(title)
            self.assertEqual(html.count('<h1'), 1, url)
            self.assertIn(f'<link rel="canonical" href="http://testserver{url}">', html)
            self.assertIn('hreflang="bn"', html)
            self.assertIn('hreflang="en"', html)
            data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))
            kinds = {item['@type'] for item in data['@graph']}
            self.assertTrue({'WebPage', 'BreadcrumbList'} <= kinds, url)
            if not url.endswith('/features/'):
                self.assertIn('FAQPage', kinds, url)
            self.assertNotRegex(html, r'[\U0001F300-\U0001FAFF]')     # ইমোজি নেই
        self.assertEqual(self.client.get('/features/no-such-page/').status_code, 404)

    def test_sitemap_llms_and_homepage_links(self):
        sitemap = self.client.get('/sitemap.xml').content.decode()
        for path in ('/features/', '/en/features/', '/features/online-shop/', '/en/for/clothing/', '/for/home-business/'):
            self.assertIn(f'<loc>http://testserver{path}</loc>', sitemap)
        llms = self.client.get('/llms.txt')
        self.assertEqual(llms.status_code, 200)
        text = llms.content.decode()
        self.assertIn('1 minute', text)
        self.assertIn('Basic: 499/month', text)
        self.assertIn('/en/features/pos-software/', text)
        home = self.client.get('/').content.decode()
        self.assertIn('১ মিনিটে', home)
        self.assertIn('href="/features/online-shop/"', home)
        self.assertIn('href="/for/clothing/"', home)
        home_en = self.client.get(reverse('landing_page_en')).content.decode()
        self.assertIn('href="/en/features/pos-software/"', home_en)
        self.assertIn('href="/en/for/grocery/"', home_en)


class TopicPagesTests(TestCase):
    """খোঁজার পাতা (store/marketing_topics.py): "৫০০ টাকায় ওয়েবসাইট", খরচ, ফ্রি, রেডিমেড, Shopify-এর বিকল্প।"""

    def test_pages_render_with_compare_table_and_say_the_real_prices(self):
        import re
        from . import marketing
        from .payments import PLAN_PRICES, PLAN_YEAR_PRICES
        self.assertEqual((PLAN_PRICES['Basic'], PLAN_PRICES['Premium'], PLAN_PRICES['Platinum']), (499, 999, 1999))
        self.assertEqual(PLAN_YEAR_PRICES['Basic'], 5000)      # লেখায় "বছরে ৫,০০০ টাকা" — দাম বদলালে লেখাও বদলান
        bn_letters = re.compile(r'[ঀ-৲৴-৿]')
        for page in marketing.TOPICS:
            for lang in ('bn', 'en'):
                url = reverse(marketing.url_name('topic', lang), args=[page['slug']])
                html = self.client.get(url).content.decode()
                title = re.search(r'<title>(.*?)</title>', html).group(1)
                self.assertLessEqual(len(title), 70, url)
                self.assertEqual(html.count('<h1'), 1, url)
                self.assertIn(f'<link rel="canonical" href="http://testserver{url}">', html)
                if page[lang].get('compare'):
                    self.assertIn('class="mk-cmp"', html)
                    self.assertEqual(html.count('<tr><th scope="row">'), len(page[lang]['compare']['rows']))
                if lang == 'en':
                    visible = re.sub(r'<(script|style)\b.*?</\1>', '', html, flags=re.S)
                    visible = re.sub(r'<!--.*?-->', '', visible, flags=re.S)
                    self.assertEqual(set(bn_letters.findall(visible)) - set('বাংলা'), set(), url)
        page = self.client.get('/website-500-taka/').content.decode()
        for text in ('মাসে ৪৯৯ টাকা', 'বছরে ৫,০০০ টাকা', '২০০টা প্রোডাক্ট', '২.৫%'):
            self.assertIn(text, page)
        crumbs = re.search(r'<nav class="crumbs".*?</nav>', page, re.S).group(0)
        self.assertNotIn('/features/', crumbs)                    # হোম → পাতা, ফিচারের তালিকা মাঝে নেই
        self.assertEqual(self.client.get('/no-such-topic/').status_code, 404)

    def test_linked_from_homepage_footer_sitemap_llms_and_blog(self):
        home = self.client.get('/').content.decode()
        self.assertIn('href="/website-500-taka/"', home)
        self.assertIn('href="/readymade-ecommerce-website/"', home)
        self.assertIn('href="/en/website-500-taka/"', self.client.get(reverse('landing_page_en')).content.decode())
        self.assertIn('href="/readymade-ecommerce-website/"', self.client.get('/features/online-shop/').content.decode())
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn('<loc>http://testserver/website-500-taka/</loc>', sitemap)
        self.assertIn('<loc>http://testserver/en/readymade-ecommerce-website/</loc>', sitemap)
        self.assertIn('/en/website-500-taka/', self.client.get('/llms.txt').content.decode())
        # খরচের ব্লগ ⇄ ৫০০ টাকার পাতা
        self.assertIn('href="/website-500-taka/"',
                      self.client.get('/blog/ecommerce-website-price-bangladesh/').content.decode())
        self.assertIn('href="/blog/ecommerce-website-price-bangladesh/"',
                      self.client.get('/website-500-taka/').content.decode())

    def test_no_second_page_for_searches_the_blog_already_answers(self):
        # খরচ, ফ্রি আর Shopify-এর বিকল্প — ব্লগের লেখা আগে থেকেই Google-এ; সেই পুরনো ঠিকানাগুলো সেখানে যায়
        from . import blog, marketing
        topic_slugs = {p['slug'] for p in marketing.TOPICS}
        self.assertFalse(topic_slugs & {p['slug'] for p in blog.POSTS})
        for old, new in [('/ecommerce-website-price/', '/blog/ecommerce-website-price-bangladesh/'),
                         ('/en/ecommerce-website-price/', '/en/blog/ecommerce-website-price-bangladesh/'),
                         ('/free-ecommerce-website/', '/blog/free-ecommerce-website/'),
                         ('/shopify-alternative/', '/blog/shopify-alternative-bangladesh/'),
                         ('/en/shopify-alternative/', '/en/blog/shopify-alternative-bangladesh/')]:
            response = self.client.get(old)
            self.assertEqual((response.status_code, response['Location']), (301, new))
            self.assertEqual(self.client.get(new).status_code, 200, new)


class BlogTests(TestCase):
    """ব্লগ (/blog/, /en/blog/): প্রতিটা লেখা খোলে, নিজের title/canonical/schema, ভেতরের লিংক ভাঙা না, sitemap-llms-ফিচার পাতায় আছে।"""

    def _ld_types(self, html):
        import json
        import re
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))
        return {item['@type'] for item in data['@graph']}

    def test_every_post_renders_with_seo_tags(self):
        import re
        from . import blog
        titles = set()
        for lang, name in (('bn', 'blog_post'), ('en', 'blog_post_en')):
            for post in blog.all_posts(lang):
                url = reverse(name, args=[post['slug']])
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200, url)
                html = response.content.decode()
                title = re.search(r'<title>(.*?)</title>', html).group(1)
                self.assertNotIn(title, titles, url)
                titles.add(title)
                self.assertEqual(html.count('<h1'), 1, url)
                self.assertIn(f'<link rel="canonical" href="http://testserver{url}">', html)
                self.assertTrue({'BlogPosting', 'BreadcrumbList', 'FAQPage'} <= self._ld_types(html), url)
                self.assertIn('class="b-cta"', html, url)                          # লেখার মাঝে সাইনআপের বাক্স
                self.assertIn(f'href="{reverse("signup")}"', html)
                self.assertEqual(len(blog.faq(post)) >= 3, True, url)
                self.assertNotRegex(html, r'[\U0001F300-\U0001FAFF]')
                self.assertEqual('hreflang="en"' in html, post['has_en'], url)
                if lang == 'en':
                    article = html.split('<article class="g-content">', 1)[1].split('</article>', 1)[0]
                    self.assertNotRegex(article, r'[ঀ-৿]', url)        # ইংরেজি লেখায় বাংলা নেই
        self.assertEqual(self.client.get('/blog/no-such-post/').status_code, 404)
        self.assertEqual(self.client.get('/en/blog/free-ecommerce-website/').status_code, 404)   # ইংরেজি নেই

    def test_internal_links_in_posts_work(self):
        import re
        from . import blog
        paths = set()
        for lang in ('bn', 'en'):
            for post in blog.all_posts(lang):
                paths.update(re.findall(r'\]\((/[^)#\s]*)', blog._path(post['slug'], lang).read_text(encoding='utf-8')))
        self.assertTrue(paths)
        for path in sorted(paths):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_index_sitemap_llms_and_links(self):
        from . import blog
        index = self.client.get('/blog/').content.decode()
        for post in blog.all_posts('bn'):
            self.assertIn(f'href="/blog/{post["slug"]}/"', index)
        self.assertIn('Blog', self._ld_types(index))
        index_en = self.client.get('/en/blog/').content.decode()
        self.assertIn('href="/en/blog/shopify-alternative-bangladesh/"', index_en)
        self.assertNotIn('href="/en/blog/free-ecommerce-website/"', index_en)
        sitemap = self.client.get('/sitemap.xml').content.decode()
        for path in ('/blog/', '/en/blog/', '/blog/online-business-shuru/', '/en/blog/pos-software-price-bangladesh/'):
            self.assertIn(f'<loc>http://testserver{path}</loc>', sitemap)
        self.assertIn('<lastmod>', sitemap)
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('## Articles', llms)
        self.assertIn('/en/blog/ecommerce-website-price-bangladesh/', llms)
        # ফিচার আর ব্যবসার ধরনের পাতায় "ব্লগ থেকে", হোমপেজে ব্লগের লিংক
        feature = self.client.get('/features/pos-software/').content.decode()
        self.assertIn('href="/blog/pos-software-price-bangladesh/"', feature)
        self.assertIn('href="/en/blog/pos-software-price-bangladesh/"',
                      self.client.get('/en/features/pos-software/').content.decode())
        self.assertIn('href="/blog/online-business-shuru/"', self.client.get('/for/new-business/').content.decode())
        self.assertIn('href="/blog/"', self.client.get('/').content.decode())
        self.assertIn('href="/en/blog/"', self.client.get(reverse('landing_page_en')).content.decode())


class ProductBarcodeTests(TestCase):
    """প্রোডাক্টের ফর্মে বারকোডের ঘর ছিলই না — ক্যামেরা/স্ক্যানারে স্ক্যান করলেও কোথাও বসত না। এখন ঘর আছে, দোকান ধরে আলাদা।"""

    def setUp(self):
        global Product
        from .models import Product
        self.owner = User.objects.create_user(phone_number='01796000001', password='Seller-pass-1')
        self.shop = Shop.objects.create(user=self.owner, name='Barcode Shop', slug='barcodeshop')
        other = User.objects.create_user(phone_number='01796000002', password='Seller-pass-2')
        self.other_shop = Shop.objects.create(user=other, name='Other Shop', slug='othershop')
        self.client.force_login(self.owner)

    def _post(self, url, **extra):
        data = {'name': 'Shampoo', 'cost_price': '100', 'price': '150', 'stock_quantity': '5', 'is_active': 'on'}
        data.update(extra)
        return self.client.post(url, data)

    def test_page_has_field_and_camera(self):
        html = self.client.get(reverse('add_product')).content.decode()
        self.assertIn('name="barcode"', html)
        self.assertIn('SPScan.start', html)
        self.assertNotIn('Html5QrcodeScanner', html)

    def test_scanned_barcode_saved_and_bangla_digits(self):
        self._post(reverse('add_product'), barcode='৮৯০১০৩০৮৬৫২৭৮')
        self.assertEqual(Product.objects.get(shop=self.shop).barcode, '8901030865278')

    def test_blank_barcode_auto_generated(self):
        self._post(reverse('add_product'), barcode='')
        code = Product.objects.get(shop=self.shop).barcode
        self.assertTrue(code and code.isdigit() and len(code) == 12)

    def test_duplicate_in_same_shop_rejected_other_shop_allowed(self):
        Product.objects.create(shop=self.other_shop, name='Their shampoo', price=150, barcode='8901030865278')
        self._post(reverse('add_product'), barcode='8901030865278')          # অন্য দোকানে একই EAN — চলবে
        mine = Product.objects.get(shop=self.shop)
        self.assertEqual(mine.barcode, '8901030865278')
        response = self._post(reverse('add_product'), name='Second', barcode='8901030865278')
        self.assertContains(response, 'এই বারকোড আগে থেকেই &quot;Shampoo&quot; প্রোডাক্টে আছে।')
        self.assertEqual(Product.objects.filter(shop=self.shop).count(), 1)
        # নিজের প্রোডাক্ট এডিট করে একই বারকোড রাখা যায়
        self._post(reverse('edit_product', args=[mine.pk]), name='Shampoo 2', barcode='8901030865278')
        mine.refresh_from_db()
        self.assertEqual(mine.name, 'Shampoo 2')

    def test_pos_has_continuous_camera(self):
        html = self.client.get(reverse('pos')).content.decode()
        self.assertIn('id="cam-done"', html)
        self.assertIn('স্ক্যান শেষ', html)


class GuideCenterTests(TestCase):
    """গাইড সেন্টার (/guide/): প্রতিটা গাইড খোলে, ছবি আছে, SEO-র schema/sitemap/llms ঠিক, ইংরেজি পাতার দাবি নেই।"""

    def _ld(self, html):
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))
        return {item['@type']: item for item in data['@graph']}

    def test_index_lists_every_guide(self):
        from django.core.cache import cache
        from . import guides
        cache.clear()
        response = self.client.get('/guide/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count('<h1'), 1)
        self.assertIn('<link rel="canonical" href="http://testserver/guide/">', html)
        self.assertNotIn('hreflang="en"', html)                         # গাইড শুধু বাংলায় — ইংরেজি পাতার দাবি নয়
        for guide in guides.all_guides():
            self.assertIn(f'href="/guide/{guide["slug"]}/"', html)
        kinds = self._ld(html)
        self.assertIn('BreadcrumbList', kinds)
        self.assertEqual(len(kinds['CollectionPage']['mainEntity']['itemListElement']), len(guides.all_guides()))
        self.assertEqual(len(guides.all_guides()), len(guides.GUIDE_REGISTRY) - 1)     # Facebook-এর গাইড অনুমোদনের পরে
        self.assertNotRegex(html, r'[\U0001F300-\U0001FAFF]')

    def test_every_guide_renders_with_pictures_and_schema(self):
        from . import guides
        titles = set()
        for guide in guides.all_guides():
            url = f'/guide/{guide["slug"]}/'
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            html = response.content.decode()
            title = re.search(r'<title>(.*?)</title>', html).group(1)
            self.assertNotIn(title, titles, url)
            titles.add(title)
            self.assertIn('SellPunch', title)
            self.assertEqual(html.count('<h1'), 1, url)
            self.assertIn(f'<link rel="canonical" href="http://testserver{url}">', html)
            self.assertNotIn('hreflang="en"', html)
            self.assertNotIn('shot:', html, url)                       # সব ছবির নাম ছবিতে বদলেছে
            kinds = self._ld(html)
            self.assertIn('TechArticle', kinds, url)
            self.assertIn('BreadcrumbList', kinds, url)
            self.assertIn('FAQPage', kinds, url)
            self.assertTrue(kinds['FAQPage']['mainEntity'], url)
            if guide['shots']:
                self.assertIn('<figure class="g-shot', html, url)
                self.assertTrue(kinds['TechArticle']['image'], url)
            self.assertNotRegex(html, r'[\U0001F300-\U0001FAFF]')
        self.assertEqual(self.client.get('/guide/no-such-guide/').status_code, 404)

    def test_every_picture_exists(self):
        from pathlib import Path
        from . import guides
        manifest = guides.shot_manifest()
        static_dir = Path(__file__).resolve().parent / 'static' / guides.SHOT_STATIC_DIR
        used = set()
        for guide in guides.all_guides():
            for shot_id, alt in guides.guide_images(guide):
                self.assertIn(shot_id, manifest, guide['slug'])
                self.assertTrue((static_dir / f'{shot_id}.webp').is_file(), shot_id)
                self.assertTrue(alt.strip(), shot_id)                    # প্রতিটা ছবির বর্ণনা (alt) আছে
                used.add(shot_id)
        self.assertGreaterEqual(len(used), 60)
        html = guides.render_guide_html(guides.get_guide('pos'))
        self.assertIn('pos-desktop-900w.webp 900w', html)                   # ফোনে ছোট ছবি নামে
        self.assertEqual(html.count('loading="eager"'), 1)                  # শুধু প্রথম ছবি সাথে সাথে

    def test_guide_links_point_to_real_guides(self):
        from . import guides
        slugs = {g['slug'] for g in guides.all_guides()}
        for guide in guides.all_guides():
            html = guides.render_guide_html(guide)
            for slug in re.findall(r'href="/guide/([^/"#]+)/', html):
                self.assertIn(slug, slugs, guide['slug'])

    def test_sitemap_llms_and_links(self):
        from . import guides
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn('<loc>http://testserver/guide/</loc>', sitemap)
        for guide in guides.all_guides():
            self.assertIn(f'<loc>http://testserver/guide/{guide["slug"]}/</loc>', sitemap)
        self.assertIn('/guide/pos/', self.client.get('/llms.txt').content.decode())
        full = self.client.get('/llms-full.txt')
        self.assertEqual(full.status_code, 200)
        text = full.content.decode()
        self.assertIn('http://testserver/guide/courier/', text)
        self.assertIn('# ক্রেতাদের জন্য: কীভাবে অর্ডার করবেন', text)
        self.assertNotIn('shot:', text)
        # হোমপেজ, SEO পাতা আর ড্যাশবোর্ড থেকে গাইডে যাওয়া যায়
        self.assertIn('href="/guide/"', self.client.get('/').content.decode())
        self.assertIn('href="/guide/"', self.client.get(reverse('mk_index')).content.decode())
        user = User.objects.create_user(phone_number='01780000001', password='Test-pass-123')
        Shop.objects.create(user=user, name='Guide Shop', phone='01780000001', address='Dhaka')
        self.client.force_login(user)
        self.assertIn('href="/guide/"', self.client.get(reverse('dashboard')).content.decode())


class GuideAuditFixTests(ShopTestMixin, TestCase):
    """গাইড লিখতে গিয়ে পাওয়া ভুলগুলো: হাতে বানানো অর্ডারের পেমেন্ট, স্টাফের পারমিশন, কুরিয়ার পাতা, কাস্টমার তালিকা, পপআপ।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop()
        self.product = Product.objects.create(shop=self.shop, name='শার্ট', price=500, stock_quantity=10)

    def _create(self, **extra):
        data = {'customer_name': 'Rahim', 'customer_phone': '01712345678', 'customer_address': 'Savar',
                'delivery_charge': '60', 'discount': '0', 'product[]': [str(self.product.id)],
                'price[]': ['500'], 'quantity[]': ['2'], **extra}
        self.client.post(reverse('order_create'), data)
        return Order.objects.filter(shop=self.shop).latest('id')

    def test_manual_order_payment(self):
        from . import couriers
        paid = self._create(payment_method='Full Paid')
        self.assertEqual(paid.payment_method, 'Paid')
        self.assertEqual(couriers.cod_amount(paid), 0)                    # আগে পুরো টাকা নেওয়া — কুরিয়ার আর তুলবে না
        partial = self._create(payment_method='Partial Paid', advance_amount='300')
        self.assertEqual(partial.payment_method, 'COD')
        self.assertEqual(float(partial.advance_paid), 300)
        self.assertEqual(couriers.cod_amount(partial), 760)               # ১০৬০ − ৩০০
        cod = self._create(payment_method='COD')
        self.assertEqual(couriers.cod_amount(cod), 1060)
        odd = self._create(payment_method='Bitcoin')
        self.assertEqual(odd.payment_method, 'COD')
        too_much = self._create(payment_method='Partial Paid', advance_amount='99999')
        self.assertEqual(float(too_much.advance_paid), 1060)
        form = self.client.get(reverse('order_create')).content.decode()
        self.assertIn('value="Paid"', form)
        self.assertIn('name="advance_amount"', form)

    def test_staff_without_permission_is_blocked(self):
        from .models import StaffProfile
        order = self._create(payment_method='COD')
        staff = User.objects.create_user(phone_number='01933333333', password='Test-pass-123', name='Karim')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        for url in (reverse('storefront_orders'), reverse('order_create'), reverse('invoice', args=[order.id]),
                    reverse('courier'), reverse('barcode_print'), reverse('landing_list')):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertEqual(response['Location'], reverse('dashboard'), url)
        StaffProfile.objects.filter(user=staff).update(can_manage_orders=True, can_manage_products=True)
        self.assertEqual(self.client.get(reverse('order_create')).status_code, 200)
        self.assertEqual(self.client.get(reverse('barcode_print')).status_code, 200)

    def test_courier_page_in_bangla_with_right_links(self):
        steadfast = self._create(payment_method='COD')
        pathao = self._create(payment_method='COD')
        Order.objects.filter(pk=steadfast.pk).update(steadfast_tracking_code='SF123', courier_partner='Steadfast',
                                                     status='Shipped')
        Order.objects.filter(pk=pathao.pk).update(steadfast_tracking_code='PT999', courier_partner='Pathao',
                                                  status='Returned')
        html = self.client.get(reverse('courier')).content.decode()
        self.assertIn('মোট পার্সেল', html)
        self.assertIn('ফেরত/বাতিল', html)
        self.assertIn('https://steadfast.com.bd/t/SF123', html)
        self.assertIn('PT999', html)
        self.assertNotIn('steadfast.com.bd/t/PT999', html)                # Pathao-র কোড Steadfast-এ খোঁজে না

    def test_walk_in_hidden_from_customer_list(self):
        from . import pos
        from .models import Customer
        Customer.objects.create(shop=self.shop, name='Walk-in Customer', phone=pos.WALK_IN_PHONE)
        Customer.objects.create(shop=self.shop, name='Rahima', phone='01811112222')
        html = self.client.get(reverse('customer_list')).content.decode()
        self.assertIn('Rahima', html)
        self.assertIn('01811112222', html)
        self.assertNotIn('Walk-in Customer', html)
        self.assertNotIn(pos.WALK_IN_PHONE, html)

    def test_popups_are_not_trapped_under_backdrop(self):
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertNotIn('animation: fadeUp', html)      # পাতায় transform-ওয়ালা অ্যানিমেশন থাকলে পপআপ আটকে যায়
        self.assertIn("addEventListener('show.bs.modal'", html)


class ContactEmailTests(ShopTestMixin, TestCase):
    """support@, info@ আর refund@sellpunch.com — যার যেখানে কাজ সেখানে দেখায় (admin@ ভেতরের কাজের, পাবলিক নয়)।"""

    def test_emails_on_public_pages(self):
        contact = self.client.get(reverse('contact')).content.decode()
        for email in ('support@sellpunch.com', 'info@sellpunch.com', 'refund@sellpunch.com'):
            self.assertIn(f'href="mailto:{email}"', contact)
        refund = self.client.get(reverse('refund_policy')).content.decode()
        self.assertIn('href="mailto:refund@sellpunch.com?subject=Refund"', refund)
        about = self.client.get(reverse('about')).content.decode()
        self.assertIn('Refunds and billing: refund@sellpunch.com', about)
        for url in ('/', reverse('landing_page_en'), reverse('mk_index'), reverse('guide_index'), reverse('contact')):
            html = self.client.get(url).content.decode()
            self.assertIn('href="mailto:support@sellpunch.com"', html, url)
            self.assertNotIn('admin@sellpunch.com', html, url)
        home = self.client.get('/').content.decode()
        self.assertIn('href="mailto:info@sellpunch.com"', home)
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', home, re.S).group(1))
        org = next(item for item in data['@graph'] if item.get('@id', '').endswith('/#org'))
        points = {p['contactType']: p['email'] for p in org['contactPoint']}
        self.assertEqual(points, {'customer support': 'support@sellpunch.com', 'sales': 'info@sellpunch.com',
                                  'billing support': 'refund@sellpunch.com'})
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('- Refunds and billing: refund@sellpunch.com', llms)
        self.assertIn('- General enquiries and partnerships: info@sellpunch.com', llms)

    def test_billing_page_shows_refund_email(self):
        self.make_shop()
        html = self.client.get(reverse('billing')).content.decode()
        self.assertIn('mailto:refund@sellpunch.com', html)
        self.assertIn('রিফান্ড পলিসি', html)


class DashboardSpeedTests(ShopTestMixin, TestCase):
    """ড্যাশবোর্ডের গতি: ছোট আইকন ফন্ট আর ছাঁটা Bootstrap, কম ডাটাবেস প্রশ্ন, দ্রুত প্রোডাক্ট সেভ।"""

    def _build_vendor(self):
        import importlib.util
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location('build_vendor', root / 'tools' / 'build_vendor.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_every_icon_used_is_in_the_app_icon_font(self):
        from pathlib import Path
        partial = (Path(__file__).parent / 'templates' / 'store' / 'partials' / 'icons_app.html').read_text(encoding='utf-8')
        have = set(re.findall(r'\.bi-([a-z0-9-]+)::before', partial))
        css = (Path(__file__).parent / 'static' / 'vendor' / 'bootstrap-icons' / 'bootstrap-icons.min.css').read_text()
        known = {name: 0 for name in re.findall(r'\.bi-([a-z0-9-]+)::before', css)}
        missing = sorted(set(self._build_vendor().app_icon_names(known)) - have)
        self.assertFalse(missing, f'icons_app.html-এ নেই: {missing} — python tools/build_vendor.py <node_modules> চালান')

    def test_rendered_pages_only_use_icons_in_the_font(self):
        """ভিউ থেকে আসা আইকনের নামও (যেমন courier_stats) ছোট ফন্টে থাকতে হবে।"""
        from pathlib import Path
        partial = (Path(__file__).parent / 'templates' / 'store' / 'partials' / 'icons_app.html').read_text(encoding='utf-8')
        have = set(re.findall(r'\.bi-([a-z0-9-]+)::before', partial))
        self.make_shop()
        for url in ('dashboard', 'product_list', 'add_product', 'order_list', 'courier', 'sms_panel', 'settings',
                    'website_settings', 'billing', 'customer_list', 'reports', 'pos', 'due_list', 'staff_list'):
            html = self.client.get(reverse(url)).content.decode()
            used = set(re.findall(r'class="[^"]*\bbi-([a-z0-9-]+)', html))
            self.assertFalse(used - have, f'{url}: {sorted(used - have)}')

    def test_app_pages_use_small_css(self):
        self.make_shop()
        for html in (self.client.get(reverse('dashboard')).content.decode(),
                     self.client.get(reverse('about')).content.decode()):
            self.assertIn('bootstrap-app.min.css', html)
            self.assertIn('bi-app.woff2', html)
            self.assertNotIn('bootstrap-icons.min.css', html)
            self.assertNotIn('vendor/bootstrap/bootstrap.min.css', html)
        dashboard = self.client.get(reverse('dashboard')).content.decode()
        self.assertNotIn('backdrop-filter: blur(14px)', dashboard)
        self.assertIn('createImageBitmap', dashboard)          # ছবি পাঠানোর আগে ফোনেই ছোট (partials/shrink_uploads.html)

    def test_font_css_is_well_formed(self):
        from pathlib import Path
        text = (Path(__file__).parent / 'templates' / 'store' / 'partials' / 'fonts.html').read_text(encoding='utf-8')
        css = re.sub(r'\{%.*?%\}', '', re.search(r'<style>(.*?)</style>', text, re.S).group(1))
        self.assertEqual(css.count('{'), css.count('}'))
        self.assertNotIn(") format('woff2');unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,"
                         "U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD})", css)

    def test_scanner_library_loads_only_when_used(self):
        self.make_shop()
        html = self.client.get(reverse('add_product')).content.decode()
        self.assertNotIn('<script src="/static/vendor/html5-qrcode', html)
        self.assertIn('loadLibrary()', html)

    def test_category_choices_are_only_this_shops(self):
        from .forms import ProductForm
        from .models import Category
        _user, shop = self.make_shop()
        other_user = User.objects.create_user(phone_number='01799999999', password='Test-pass-123')
        other = Shop.objects.create(user=other_user, name='Other', phone='01799999999', address='x', slug='othershop')
        mine = Category.objects.create(shop=shop, name='শার্ট')
        theirs = Category.objects.create(shop=other, name='গোপন ক্যাটাগরি')
        form = ProductForm(shop=shop)
        self.assertEqual(list(form.fields['category'].queryset), [mine])
        html = self.client.get(reverse('add_product')).content.decode()
        self.assertIn('>শার্ট</option>', html)
        self.assertNotIn('গোপন ক্যাটাগরি', html)
        self.assertNotIn(' - Other', html)
        bad = ProductForm({'name': 'x', 'price': '10', 'stock_quantity': '1', 'category': theirs.pk, 'is_active': 'on'}, shop=shop)
        self.assertFalse(bad.is_valid())
        self.assertIn('category', bad.errors)

    def test_page_query_counts_stay_small(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from .models import Category, Customer
        _user, shop = self.make_shop()
        for i in range(15):
            Category.objects.create(shop=shop, name=f'ক্যাটাগরি {i}')
            customer = Customer.objects.create(shop=shop, name=f'C{i}', phone=f'0171000{i:04d}')
            Order.objects.create(shop=shop, customer=customer, total_amount=500, status='Shipped',
                                 steadfast_tracking_code=f'T{i}', courier_partner='Steadfast')
        for name, limit in (('add_product', 10), ('courier', 12)):
            self.client.get(reverse(name))
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
            self.assertLessEqual(len(queries), limit, f'{name}: {len(queries)} queries')

    def test_session_is_written_once_a_day_not_every_page(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.make_shop()
        self.client.get(reverse('dashboard'))                     # আজকের প্রথম পাতা — মেয়াদ বাড়ে
        with CaptureQueriesContext(connection) as queries:
            self.client.get(reverse('product_list'))
        writes = [q['sql'] for q in queries if q['sql'].startswith('UPDATE "django_session"')]
        self.assertFalse(writes)
        session = self.client.session
        self.assertEqual(session.get('_fresh'), timezone.localdate().isoformat())

    def test_product_photo_is_shrunk_fast_with_unique_names(self):
        import io
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from . import images
        from .storage import UNIQUE_NAME
        buffer = io.BytesIO()
        Image.new('RGB', (4000, 3000), (200, 120, 40)).save(buffer, format='JPEG', quality=90)
        main, thumb, size = images.product_versions(SimpleUploadedFile('IMG 1.jpg', buffer.getvalue(), content_type='image/jpeg'))
        self.assertEqual(size, (1200, 900))
        self.assertTrue(UNIQUE_NAME.search(main.name), main.name)
        self.assertTrue(UNIQUE_NAME.search('products/thumbs/' + thumb.name), thumb.name)
        self.assertEqual(Image.open(thumb).size, (480, 360))

    def test_r2_storage_skips_lookup_only_for_unique_names(self):
        from .storage import R2Storage
        storage = R2Storage(bucket_name='b', access_key='k', secret_key='s', endpoint_url='https://example.invalid',
                            file_overwrite=False)          # settings-এর মতো
        with mock.patch.object(R2Storage, 'exists', return_value=False) as exists:
            self.assertEqual(storage.get_available_name('products/a-u0123456789.jpg'), 'products/a-u0123456789.jpg')
            exists.assert_not_called()
            storage.get_available_name('banners/b.jpg')
            exists.assert_called()


class FakeGraph:
    """Graph API-র বদলে: কে কী পাঠাল সব মনে রাখে। store.facebook_bot.requests.post/get-এ বসে।"""

    def __init__(self, post_text='', profile=None):
        self.calls, self.post_text = [], post_text
        self.profile = profile if profile is not None else {'first_name': 'Rahima', 'last_name': 'Akter'}
        self.fail_messages = False

    def post(self, url, params=None, timeout=None, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith('/messages'):
            if self.fail_messages:
                return FakeResponse({'error': {'message': 'blocked'}}, 400)
            return FakeResponse({'recipient_id': '1', 'message_id': 'm1'})
        return FakeResponse({'success': True, 'id': 'x1'})

    def get(self, url, params=None, timeout=None):
        if '/55_' in url or url.rsplit('/', 1)[-1].count('_'):
            return FakeResponse({'message': self.post_text})
        return FakeResponse(self.profile)

    def sent(self):
        """Messenger-এ যাওয়া মেসেজগুলো (recipient id থাকলে)।"""
        return [kw['json'] for url, kw in self.calls if url.endswith('/messages') and 'id' in kw.get('json', {}).get('recipient', {})]

    def texts(self):
        return [m['message'].get('text', '') for m in self.sent()]


@override_settings(FACEBOOK_WEBHOOK_VERIFY_TOKEN='verify-me', FACEBOOK_APP_SECRET='app-secret',
                   SITE_URL='https://sohojsell.onrender.com')
class FacebookAutomationTests(ShopTestMixin, TestCase):
    PAGE = '111222333'

    def setUp(self):
        from django.core.cache import cache
        from .models import DeliveryZone, Product
        cache.clear()
        self.user, self.shop = self.make_shop(slug='fbshop')
        self.shop.address = 'বাড়ি ১২, রোড ৫, মিরপুর, ঢাকা'
        self.shop.return_policy = '৭ দিনের মধ্যে ফেরত দেওয়া যায়।'
        self.shop.save()
        DeliveryZone.objects.create(shop=self.shop, name='ঢাকার ভিতরে', charge=60, sort_order=0)
        DeliveryZone.objects.create(shop=self.shop, name='ঢাকার বাইরে', charge=120, sort_order=1)
        self.product = Product.objects.create(shop=self.shop, name='Three Piece', price=1450, compare_price=1800,
                                              cost_price=900, stock_quantity=4)
        self.conn = FacebookPageConnection.objects.create(shop=self.shop, page_id=self.PAGE, page_name='Munna Page',
                                                          page_access_token='PAGE-TOKEN')
        self.graph = FakeGraph()
        for name in ('post', 'get'):
            patcher = mock.patch(f'store.facebook_bot.requests.{name}', getattr(self.graph, name))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.mid = 0

    # ---------------------------------------------------------- সহায়ক
    def _hook(self, payload):
        import hashlib, hmac
        body = json.dumps(payload).encode()
        sig = 'sha256=' + hmac.new(b'app-secret', body, hashlib.sha256).hexdigest()
        response = self.client.post(reverse('facebook_webhook'), body, content_type='application/json',
                                    HTTP_X_HUB_SIGNATURE_256=sig)
        self.assertEqual(response.status_code, 200)

    def msg(self, text=None, *, quick=None, postback=None, attachments=None, psid='PS1', mid=None):
        self.mid += 1
        event = {'sender': {'id': psid}, 'recipient': {'id': self.PAGE}, 'timestamp': 1}
        if postback:
            event['postback'] = {'title': 'x', 'payload': postback, 'mid': mid or f'pb{self.mid}'}
        else:
            message = {'mid': mid or f'm{self.mid}'}
            if text is not None:
                message['text'] = text
            if quick:
                message['quick_reply'] = {'payload': quick}
            if attachments:
                message['attachments'] = attachments
            event['message'] = message
        self._hook({'object': 'page', 'entry': [{'id': self.PAGE, 'time': 1, 'messaging': [event]}]})

    def echo(self, metadata=None, psid='PS1'):
        message = {'mid': f'e{self.mid}', 'is_echo': True, 'text': 'আমি দেখছি'}
        if metadata:
            message['metadata'] = metadata
        self._hook({'object': 'page', 'entry': [{'id': self.PAGE, 'messaging': [
            {'sender': {'id': self.PAGE}, 'recipient': {'id': psid}, 'message': message}]}]})

    def comment(self, message, comment='C1', sender='999', parent=None):
        post = f'{self.PAGE}_55'
        self._hook({'object': 'page', 'entry': [{'id': self.PAGE, 'changes': [{'field': 'feed', 'value': {
            'item': 'comment', 'verb': 'add', 'comment_id': f'55_{comment}', 'post_id': post,
            'parent_id': parent or post, 'from': {'id': sender, 'name': 'Rahim Uddin'}, 'message': message}}]}]})

    def contact(self, psid='PS1'):
        from .models import MessengerContact
        return MessengerContact.objects.get(page_id=self.PAGE, psid=psid)

    def last_text(self):
        texts = self.graph.texts()
        return texts[-1] if texts else ''

    # ---------------------------------------------------------- কমেন্ট
    def test_phone_comment_is_hidden_but_still_gets_inbox_reply(self):
        from .models import FacebookCommentReply
        self.conn.hide_phone_comments = True
        self.conn.save()
        self.comment('দাম কত? ০১৭১২-৩৪৫ ৬৭৮')
        hide = [c for c in self.graph.calls if c[0].endswith('/55_C1') and c[1].get('data') == {'is_hidden': 'true'}]
        self.assertEqual(len(hide), 1)
        private = [kw['json'] for url, kw in self.graph.calls if url.endswith('/messages')]
        self.assertEqual(private[0]['recipient'], {'comment_id': '55_C1'})
        self.assertEqual(private[0]['message']['metadata'], 'sp-bot')
        self.assertFalse([c for c in self.graph.calls if c[0].endswith('/comments')])   # লুকানোর নিচে উত্তর না
        record = FacebookCommentReply.objects.get(comment_id='55_C1')
        self.assertEqual((record.status, record.hidden_reason), ('sent', 'phone'))

    def test_link_and_word_comments_are_hidden_without_reply(self):
        from .models import FacebookCommentReply
        self.conn.hide_link_comments = True
        self.conn.hide_words = 'ফেক, scam'
        self.conn.save()
        self.comment('ভালো অফার দেখুন www.cheap-deal.xyz', comment='C1', sender='1')
        self.comment('এটা SCAM পেইজ', comment='C2', sender='2')
        self.comment('দাম কত', comment='C3', sender='3')
        records = {r.comment_id: r for r in FacebookCommentReply.objects.all()}
        self.assertEqual((records['55_C1'].hidden_reason, records['55_C1'].status), ('link', 'skipped'))
        self.assertEqual((records['55_C2'].hidden_reason, records['55_C2'].status), ('word', 'skipped'))
        self.assertEqual((records['55_C3'].hidden_reason, records['55_C3'].status), ('', 'sent'))
        private = [kw['json']['recipient'] for url, kw in self.graph.calls if url.endswith('/messages')]
        self.assertEqual(private, [{'comment_id': '55_C3'}])

    def test_reply_comment_with_phone_is_hidden_only(self):
        self.conn.hide_phone_comments = True
        self.conn.save()
        self.comment('01712345678', comment='C5', parent='55_C1')
        self.assertTrue([c for c in self.graph.calls if c[0].endswith('/55_C5')])
        self.assertFalse([c for c in self.graph.calls if c[0].endswith('/messages')])

    def test_custom_texts_and_attribution_link(self):
        from . import fb_ref
        from .models import FacebookCommentReply
        self.conn.comment_dm_intro = 'হ্যালো {name}, ধন্যবাদ!'
        self.conn.public_reply_texts = 'ইনবক্সে দেখুন\nমেসেজ পাঠিয়েছি'
        self.conn.save()
        self.graph.post_text = f'নতুন কালেকশন #P{self.product.id}'
        self.comment('price?')
        text = [kw['json'] for url, kw in self.graph.calls if url.endswith('/messages')][0]['message']['text']
        self.assertTrue(text.startswith('হ্যালো Rahim, ধন্যবাদ!'))
        record = FacebookCommentReply.objects.get()
        self.assertIn(f'?fb={fb_ref.make("c", record.id)}', text)
        self.assertIn(f'অর্ডার P{self.product.id}', text)            # চ্যাটেই অর্ডারের কথা
        public = [kw['data']['message'] for url, kw in self.graph.calls if url.endswith('/comments')]
        self.assertIn(public[0], ('ইনবক্সে দেখুন', 'মেসেজ পাঠিয়েছি'))

    def test_subscribe_includes_messenger_events(self):
        from .facebook_bot import subscribe_page
        subscribe_page(self.PAGE, 'T')
        data = self.graph.calls[-1][1]['data']['subscribed_fields']
        for field in ('feed', 'messages', 'messaging_postbacks', 'message_echoes'):
            self.assertIn(field, data)

    # ---------------------------------------------------------- কোথা থেকে অর্ডার
    def _web_order(self, client):
        from . import delivery
        zone = delivery.zones_for(self.shop)[0].id
        return client.post(reverse('storefront_place_order', args=[self.shop.slug]),
                           json.dumps({'cart': [{'id': self.product.id, 'qty': 1}], 'name': 'ক', 'phone': '01812345678',
                                       'address': 'ঢাকা', 'payment': 'cod', 'zone': zone}),
                           content_type='application/json').json()

    def test_orders_from_comment_and_messenger_links_are_attributed(self):
        from django.test import Client
        from . import fb_ref
        from .models import FacebookCommentReply, MessengerContact
        record = FacebookCommentReply.objects.create(shop=self.shop, page_id=self.PAGE, post_id='111_77', comment_id='c')
        visitor = Client()
        visitor.get(reverse('storefront_home', args=[self.shop.slug]), {'fb': fb_ref.make('c', record.id)})
        self.assertTrue(self._web_order(visitor)['success'])
        order = Order.objects.latest('id')
        self.assertEqual((order.fb_source, order.fb_post_id), ('comment', '111_77'))

        forged = Client()
        forged.get(reverse('storefront_home', args=[self.shop.slug]), {'fb': f'c{record.id}.0000000000'})
        self._web_order(forged)
        self.assertEqual(Order.objects.latest('id').fb_source, '')

        contact = MessengerContact.objects.create(shop=self.shop, page_id=self.PAGE, psid='PS9',
                                                  last_in_at=timezone.now())
        chat = Client()
        chat.get(reverse('storefront_home', args=[self.shop.slug]), {'fb': fb_ref.make('m', contact.id)})
        self._web_order(chat)
        order = Order.objects.latest('id')
        self.assertEqual((order.fb_source, order.messenger_contact), ('messenger', contact))
        self.assertIn(f'অর্ডার পেয়েছি! অর্ডার নং {order.id}', self.last_text())     # Messenger-এ সাথে সাথে

    # ---------------------------------------------------------- Messenger
    def test_first_message_gets_welcome_with_menu(self):
        self.msg('hi')
        sent = self.graph.sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]['messaging_type'], 'RESPONSE')
        self.assertEqual(sent[0]['message']['metadata'], 'sp-bot')
        self.assertIn('আসসালামু আলাইকুম Rahima!', sent[0]['message']['text'])
        titles = [q['title'] for q in sent[0]['message']['quick_replies']]
        self.assertEqual(titles, ['প্রোডাক্ট দেখুন', 'দাম জানতে চাই', 'ডেলিভারি চার্জ', 'অর্ডার কোথায়?', 'দোকানে কথা বলুন'])
        self.assertTrue(all(len(t) <= 20 for t in titles))
        contact = self.contact()
        self.assertEqual((contact.name, contact.last_text), ('Rahima Akter', 'hi'))
        self.msg('hi', mid='m1')                          # Meta একই মেসেজ আবার পাঠালে
        self.assertEqual(len(self.graph.sent()), 1)

    def test_seller_faq_wins_and_counts(self):
        from .models import FacebookAutoReply
        reply = FacebookAutoReply.objects.create(shop=self.shop, keywords='সাইজ, size', answer='M, L, XL আছে।')
        self.msg('hi')
        self.msg('Size koto ache?')
        self.assertEqual(self.last_text(), 'M, L, XL আছে।')
        reply.refresh_from_db()
        self.assertEqual(reply.hits, 1)
        FacebookAutoReply.objects.create(shop=self.shop, keywords='ডেলিভারি', answer='আমাদের নিজের ডেলিভারি।')
        self.msg('ডেলিভারি চার্জ কত')
        self.assertEqual(self.last_text(), 'আমাদের নিজের ডেলিভারি।')     # সেলারেরটা দোকানের তথ্যের আগে

    def test_shop_info_answers(self):
        self.msg('hi')
        self.msg('ডেলিভারি চার্জ কত টাকা?')
        self.assertIn('ঢাকার ভিতরে: ৳60', self.last_text())
        self.assertIn('ঢাকার বাইরে: ৳120', self.last_text())
        self.msg('payment kivabe korbo')
        self.assertIn('ক্যাশ অন ডেলিভারি', self.last_text())
        self.msg('আপনাদের ঠিকানা কোথায়')
        self.assertIn('মিরপুর', self.last_text())
        self.msg('return korte parbo?')
        self.assertIn('৭ দিনের মধ্যে', self.last_text())

    def test_product_code_sends_card_and_price(self):
        self.msg(f'P{self.product.id} er dam koto')
        sent = self.graph.sent()
        card = sent[0]['message']['attachment']['payload']['elements'][0]
        self.assertEqual(card['title'], 'Three Piece')
        self.assertIn('৳1,450', card['subtitle'])
        self.assertIn('?fb=m', card['default_action']['url'])
        self.assertIn({'type': 'postback', 'title': 'এখানেই অর্ডার করুন', 'payload': f'SP_ORDER:{self.product.id}'},
                      card['buttons'])
        self.assertIn('৳1,450 (আগে ৳1,800, ১৯% ছাড়)', sent[1]['message']['text'])
        self.assertEqual(self.contact().last_product, self.product)
        self.msg('dam koto?')                              # আগের প্রোডাক্টই
        self.assertIn('Three Piece', self.last_text())

    def test_order_tracking(self):
        from .models import Customer
        customer = Customer.objects.create(shop=self.shop, name='R', phone='01712345678', address='x')
        order = Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=1510,
                                     status='Shipped', steadfast_tracking_code='SF9', courier_partner='Steadfast')
        self.msg('hi')
        self.msg('আমার অর্ডার কোথায়?')
        self.assertIn('অর্ডার নম্বর আর যে মোবাইল নম্বরে', self.last_text())
        self.msg(f'{order.id} 01712345678')
        text = self.last_text()
        self.assertIn(f'অর্ডার নং {order.id}: কুরিয়ারে', text)
        self.assertIn('ট্র্যাকিং কোড: SF9', text)
        self.assertIn(f'/t/{order.id}-', text)
        self.msg(f'{order.id} 01999999999')
        self.assertIn('পাওয়া যায়নি', self.last_text())

    def test_human_handoff_and_page_reply_pause_the_bot(self):
        from .models import MessengerContact
        self.msg('hi')
        self.msg('মানুষের সাথে কথা বলতে চাই')
        self.assertIn('দোকানের একজন শীঘ্রই', self.last_text())
        contact = self.contact()
        self.assertIsNotNone(contact.waiting_since)
        self.assertGreater(contact.bot_paused_until, timezone.now())
        count = len(self.graph.sent())
        self.msg('ডেলিভারি চার্জ কত?')                    # বট চুপ
        self.assertEqual(len(self.graph.sent()), count)
        self.msg(None, postback='SP_DELIVERY')              # তবে বাটন চাপলে উত্তর দেয়
        self.assertEqual(len(self.graph.sent()), count + 1)

        self.echo()                                         # দোকানদার নিজে লিখলেন
        contact.refresh_from_db()
        self.assertIsNone(contact.waiting_since)
        self.echo(metadata='sp-bot')                         # বটের নিজের echo-তে কিছু হয় না
        MessengerContact.objects.update(bot_paused_until=None)
        self.msg('ধন্যবাদ')
        self.assertIn('আপনাকেও ধন্যবাদ', self.last_text())

    def test_fallback_offhours_attachments_and_switch(self):
        import datetime
        self.msg('hi')
        self.msg('ভাই একটা কথা ছিল')
        self.assertIn('আপনার মেসেজ পেয়েছি', self.last_text())
        count = len(self.graph.sent())
        self.msg('আরেকটা কথা')                              # ৬ ঘণ্টার মধ্যে আবার না
        self.assertEqual(len(self.graph.sent()), count)
        self.assertIsNotNone(self.contact().waiting_since)

        now = timezone.localtime()
        self.conn.open_time = (now + datetime.timedelta(hours=1)).time().replace(second=0, microsecond=0)
        self.conn.close_time = (now + datetime.timedelta(hours=2)).time().replace(second=0, microsecond=0)
        self.conn.save()
        self.msg('ছবিটা দেখুন', psid='PS2')
        self.msg(None, attachments=[{'type': 'image', 'payload': {'url': 'https://x/y.jpg'}}], psid='PS2')
        self.assertIn('উত্তর দিই', self.last_text())        # বন্ধের সময়ের লেখা
        count = len(self.graph.sent())
        self.msg(None, attachments=[{'type': 'image', 'payload': {'url': 'https://x/z.jpg'}}], psid='PS2')
        self.assertEqual(len(self.graph.sent()), count)     # দিনে একবারই

        self.conn.messenger_bot_enabled = False
        self.conn.save()
        self.msg('hi', psid='PS3')
        self.assertEqual(len(self.graph.sent()), count)
        self.assertIsNotNone(self.contact('PS3').waiting_since)

    def test_basic_plan_and_burst_limit(self):
        from . import messenger
        with mock.patch.object(messenger, 'BURST_MAX', 2):
            self.msg('hi')
            self.msg('ডেলিভারি চার্জ')
            self.msg('payment')
        self.assertEqual(len(self.graph.sent()), 2)
        self.shop.subscription_plan = 'Basic'
        self.shop.valid_until = timezone.localdate() + timedelta(days=10)
        self.shop.save()
        self.msg('hi', psid='PS7')
        self.assertEqual(len(self.graph.sent()), 2)

    # ---------------------------------------------------------- চ্যাটে অর্ডার
    def test_full_chat_order(self):
        from .models import StorefrontOrder, DeliveryZone
        outside = DeliveryZone.objects.get(name='ঢাকার বাইরে')
        self.msg(None, postback=f'SP_ORDER:{self.product.id}')
        self.assertIn('কয়টা নেবেন', self.last_text())
        self.msg('2', quick='SP_QTY:2')
        self.assertIn('আপনার নাম', self.last_text())
        self.assertEqual(self.graph.sent()[-1]['message']['quick_replies'][0]['title'], 'Rahima Akter')
        self.msg('Rahima Akter', quick='SP_NAME')
        self.assertEqual(self.graph.sent()[-1]['message']['quick_replies'][0], {'content_type': 'user_phone_number'})
        self.msg('123')
        self.assertIn('নম্বরটা ঠিক নেই', self.last_text())
        self.msg('+8801712345678', quick='+8801712345678')
        self.msg('ছোট')
        self.assertIn('আরেকটু বিস্তারিত', self.last_text())
        self.msg('বাড়ি ৩, রোড ২, চকবাজার, চট্টগ্রাম')
        self.assertIn('ডেলিভারি কোন এলাকায়', self.last_text())
        self.msg('ঢাকার বাইরে', quick=f'SP_ZONE:{outside.id}')
        summary = self.last_text()
        self.assertIn('Three Piece × 2 = ৳2,900', summary)
        self.assertIn('মোট: ৳3,020', summary)
        self.msg('কনফার্ম', quick='SP_CONFIRM')
        order = Order.objects.get()
        self.assertEqual((order.source, order.fb_source, order.messenger_contact, order.total_amount),
                         ('storefront', 'chat', self.contact(), Decimal('3020')))
        self.assertEqual(order.customer.phone, '01712345678')
        self.assertTrue(StorefrontOrder.objects.filter(order=order).exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 2)
        self.assertIn(f'অর্ডার হয়েছে! অর্ডার নং {order.id}', self.last_text())
        self.assertEqual(self.contact().state, '')

    def test_chat_order_with_variant_cancel_and_blocked(self):
        from .models import Customer, ProductVariant, Product
        shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=500, stock_quantity=3, has_variants=True)
        ProductVariant.objects.create(product=shirt, name='M', stock_quantity=0)
        large = ProductVariant.objects.create(product=shirt, name='L', stock_quantity=3)
        self.msg(f'অর্ডার P{shirt.id}')
        options = [q['title'] for q in self.graph.sent()[-1]['message']['quick_replies']]
        self.assertEqual(options, ['L', 'বাতিল'])           # স্টক শেষের সাইজ দেখায় না
        self.msg('L', quick=f'SP_VAR:{large.id}')
        self.assertIn('শার্ট (L)', self.last_text())
        self.msg('বাতিল')
        self.assertIn('বাতিল করা হলো', self.last_text())
        self.assertEqual(self.contact().state, '')

        Customer.objects.create(shop=self.shop, name='x', phone='01812345678', address='x', is_blocked=True)
        self.msg(None, postback=f'SP_ORDER:{self.product.id}')
        self.msg('1', quick='SP_QTY:1')
        self.msg('Karim')
        self.msg('01812345678')
        self.assertIn('অর্ডার নেওয়া যাচ্ছে না', self.last_text())
        self.assertFalse(Order.objects.exists())

    # ---------------------------------------------------------- অর্ডারের খবর
    def test_status_updates_go_to_messenger(self):
        from . import order_flow
        from .models import Customer, MessengerContact
        contact = MessengerContact.objects.create(shop=self.shop, page_id=self.PAGE, psid='PS5',
                                                  last_in_at=timezone.now())
        customer = Customer.objects.create(shop=self.shop, name='R', phone='01712345678', address='x')
        order = Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=500,
                                     messenger_contact=contact, fb_source='chat')
        order_flow.set_status(order, 'Confirmed')
        sent = self.graph.sent()[-1]
        self.assertEqual(sent['messaging_type'], 'RESPONSE')
        self.assertIn(f'অর্ডার নং {order.id} কনফার্ম হয়েছে', sent['message']['text'])
        order.refresh_from_db()
        order.steadfast_tracking_code = 'SF1'
        order.save()
        order_flow.set_status(order, 'Shipped')
        sent = self.graph.sent()[-1]
        self.assertIn('ট্র্যাকিং কোড: SF1', sent['message']['text'])
        # ২৪ ঘণ্টা পার হলে কিছু যায় না — Meta ২৭ এপ্রিল ২০২৬ থেকে POST_PURCHASE_UPDATE ট্যাগ বন্ধ করেছে (error 100)
        from . import messenger
        MessengerContact.objects.filter(pk=contact.pk).update(last_in_at=timezone.now() - timedelta(days=3))
        count = len(self.graph.sent())
        order.refresh_from_db()
        order_flow.set_status(order, 'Delivered')
        self.assertEqual(len(self.graph.sent()), count)
        self.assertFalse(any('tag' in body for body in self.graph.sent()))
        # সেলার বন্ধ রাখলে ২৪ ঘণ্টার মধ্যেও যায় না
        MessengerContact.objects.filter(pk=contact.pk).update(last_in_at=timezone.now())
        self.conn.order_updates_enabled = False
        self.conn.save()
        order.refresh_from_db()
        self.assertFalse(messenger.order_update(order, 'Cancelled'))
        self.assertEqual(len(self.graph.sent()), count)

    # ---------------------------------------------------------- ড্যাশবোর্ড
    def test_automation_pages_and_saving(self):
        for tab in ('comments', 'messenger', 'faq', 'sales', 'log'):
            response = self.client.get(reverse('fb_automation'), {'tab': tab})
            self.assertEqual(response.status_code, 200, tab)
        response = self.client.post(reverse('fb_automation'), {
            'tab': 'comments', 'comment_bot_enabled': 'on', 'hide_phone_comments': 'on', 'hide_words': 'ফেক',
            'public_reply_texts': 'ইনবক্স দেখুন', 'comment_dm_intro': ''})
        self.assertEqual(response.status_code, 302)
        self.conn.refresh_from_db()
        self.assertEqual((self.conn.hide_phone_comments, self.conn.public_reply_enabled, self.conn.hide_words),
                         (True, False, 'ফেক'))
        bad = self.client.post(reverse('fb_automation'), {'tab': 'messenger', 'messenger_bot_enabled': 'on',
                                                           'open_time': '10:00'})
        self.assertContains(bad, 'দুটো সময়ই দিন')
        self.client.post(reverse('fb_automation'), {'tab': 'messenger', 'messenger_bot_enabled': 'on',
                                                    'order_updates_enabled': 'on', 'open_time': '10:00',
                                                    'close_time': '22:00', 'welcome_text': 'স্বাগতম {name}!'})
        self.conn.refresh_from_db()
        self.assertEqual((self.conn.messenger_order_enabled, str(self.conn.close_time)), (False, '22:00:00'))
        profile = [kw['json'] for url, kw in self.graph.calls if url.endswith('me/messenger_profile')]
        self.assertEqual(profile[-1]['get_started'], {'payload': 'SP_START'})
        self.assertEqual(len(profile[-1]['ice_breakers'][0]['call_to_actions']), 4)

    def test_faq_editing_is_per_shop(self):
        from .models import FacebookAutoReply
        self.client.post(reverse('fb_faq_save'), {'keywords': 'সাইজ, size, সাইজ', 'answer': 'M, L'})
        reply = FacebookAutoReply.objects.get()
        self.assertEqual(reply.keywords, 'সাইজ, size')
        self.client.post(reverse('fb_faq_save'), {'id': reply.id, 'keywords': 'মাপ', 'answer': 'XL'})
        reply.refresh_from_db()
        self.assertEqual((reply.keywords, reply.answer), ('মাপ', 'XL'))
        self.client.post(reverse('fb_faq_action', args=[reply.id]), {'action': 'toggle'})
        reply.refresh_from_db()
        self.assertFalse(reply.is_active)
        other_user = User.objects.create_user(phone_number='01700000009', password='Test-pass-123')
        Shop.objects.create(user=other_user, name='O', phone='01700000009', address='x', slug='othershop')
        self.client.force_login(other_user)
        self.assertEqual(self.client.post(reverse('fb_faq_action', args=[reply.id]), {'action': 'delete'}).status_code, 404)
        self.assertTrue(FacebookAutoReply.objects.filter(pk=reply.pk).exists())

    def test_inbox_actions_badges_and_report(self):
        from .models import Customer, MessengerContact
        now = timezone.now()
        waiting = MessengerContact.objects.create(shop=self.shop, page_id=self.PAGE, psid='W1', name='Karim',
                                                  last_text='এটা কি আছে?', last_in_at=now, waiting_since=now)
        html = self.client.get(reverse('messenger_inbox')).content.decode()
        self.assertIn('Karim', html)
        self.assertIn('এটা কি আছে?', html)
        self.assertIn(f'business.facebook.com/latest/inbox/all?asset_id={self.PAGE}', html)
        # Meta অনুমোদনের আগে "Facebook বট" মেনু, সংখ্যা আর কাজের তালিকা লুকানো (পাতাটা সরাসরি লিংকে খোলে)
        from django.core.cache import cache
        from .marketing import FACEBOOK_LIVE_CACHE
        cache.set(FACEBOOK_LIVE_CACHE, False)
        dashboard = self.client.get(reverse('dashboard')).content.decode()
        self.assertNotIn('Facebook বট', dashboard)
        self.assertNotIn(reverse('messenger_inbox'), dashboard)
        self.assertNotIn('Messenger-এ ১ জন উত্তরের অপেক্ষায়', dashboard)
        cache.set(FACEBOOK_LIVE_CACHE, True)
        self.addCleanup(cache.delete, FACEBOOK_LIVE_CACHE)
        dashboard = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('Facebook বট', dashboard)
        self.assertIn('Messenger-এ ১ জন উত্তরের অপেক্ষায়', dashboard)
        self.assertIn('title="Messenger-এ উত্তরের অপেক্ষায়">1<', dashboard)
        self.client.post(reverse('messenger_action', args=[waiting.id]), {'action': 'pause'})
        waiting.refresh_from_db()
        self.assertGreater(waiting.bot_paused_until, now)
        self.client.post(reverse('messenger_action', args=[waiting.id]), {'action': 'resume'})
        self.client.post(reverse('messenger_action', args=[waiting.id]), {'action': 'done'})
        waiting.refresh_from_db()
        self.assertEqual((waiting.bot_paused_until, waiting.waiting_since), (None, None))

        customer = Customer.objects.create(shop=self.shop, name='R', phone='01712345678', address='x')
        Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=1000,
                             fb_source='comment', fb_post_id='111_77')
        Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=500, fb_source='chat')
        Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=900,
                             fb_source='chat', status='Cancelled')
        Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=300)
        from .views_facebook import sales_report
        report = sales_report(self.shop, 30)
        self.assertEqual((report['orders'], report['amount'], report['cancelled']), (2, Decimal('1500'), 1))
        self.assertEqual(report['posts'][0]['url'], 'https://www.facebook.com/111_77')
        self.assertContains(self.client.get(reverse('fb_automation'), {'tab': 'sales'}), 'facebook.com/111_77')

    def test_plan_and_staff_permissions(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01933333334', password='Test-pass-123', name='S')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_orders=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('messenger_inbox')).status_code, 200)
        self.assertRedirects(self.client.get(reverse('fb_automation')), reverse('dashboard'),
                             fetch_redirect_response=False)
        self.client.force_login(self.user)
        self.shop.subscription_plan = 'Basic'
        self.shop.valid_until = timezone.localdate() + timedelta(days=10)
        self.shop.save()
        self.assertRedirects(self.client.get(reverse('messenger_inbox')), reverse('billing'), fetch_redirect_response=False)
        self.assertNotIn(reverse('messenger_inbox'), self.client.get(reverse('product_list')).content.decode())

    def test_daily_cron_refreshes_pages(self):
        with override_settings(CRON_SECRET='s3'), mock.patch('store.dues.run_auto_reminders', return_value={}), \
                mock.patch('django.core.management.call_command'):
            result = self.client.post(reverse('cron_daily'), HTTP_X_CRON_SECRET='s3').json()
        self.assertEqual(result['facebook_pages'], 1)
        urls = [url for url, _kw in self.graph.calls]
        self.assertTrue(any(u.endswith(f'{self.PAGE}/subscribed_apps') for u in urls))
        self.assertTrue(any(u.endswith('me/messenger_profile') for u in urls))

    def test_english_shop_bot_speaks_english(self):
        import ast
        import re
        from pathlib import Path
        from . import sf_lang
        from .facebook_bot import build_private_message
        from .models import DeliveryZone
        # কোডে t('...') দিয়ে লেখা প্রতিটা বাংলা লেখার ইংরেজি আছে
        for name in ('messenger.py', 'facebook_bot.py'):
            tree = ast.parse((Path(__file__).parent / name).read_text())
            for node in ast.walk(tree):
                func = getattr(node, 'func', None)
                called = getattr(func, 'attr', None) or getattr(func, 'id', None)
                if called == 't' and node.args and isinstance(node.args[0], ast.Constant):
                    self.assertNotRegex(sf_lang.t(node.args[0].value, 'en'), '[\u0980-\u09F2\u09F4-\u09FF]', f'{name}:{node.lineno}')
        bengali = re.compile('[\u0980-\u09F2\u09F4-\u09FF]')
        self.shop.storefront_language = 'en'
        self.shop.name, self.shop.address, self.shop.return_policy = 'Munna Fashion', 'Mirpur, Dhaka', ''
        self.shop.save()
        DeliveryZone.objects.filter(name='ঢাকার ভিতরে').update(name='Inside Dhaka')
        DeliveryZone.objects.filter(name='ঢাকার বাইরে').update(name='Outside Dhaka')
        self.msg('hello')
        self.msg('delivery charge?')
        self.msg(f'P{self.product.id}')
        self.msg(None, postback=f'SP_ORDER:{self.product.id}')
        self.msg('1', quick='SP_QTY:1')
        self.msg('Rahima Akter', quick='SP_NAME')
        self.msg('01712345678')
        self.msg('House 3, Road 2, Mirpur, Dhaka')
        zone = DeliveryZone.objects.get(name='Inside Dhaka')
        self.msg('Inside Dhaka', quick=f'SP_ZONE:{zone.id}')
        self.msg('Confirm', quick='SP_CONFIRM')
        self.assertTrue(Order.objects.filter(fb_source='chat').exists())
        for message in self.graph.sent():
            self.assertNotRegex(json.dumps(message, ensure_ascii=False), bengali)
        self.assertIn('Welcome to Munna Fashion', self.graph.texts()[0])
        self.assertNotRegex(build_private_message(self.shop, self.product, 'Rahim Uddin', chat_order=True), bengali)

    def test_subscribe_falls_back_to_comments_without_messenger_permission(self):
        from .facebook_bot import subscribe_page
        sent = []

        def post(url, params=None, timeout=None, **kwargs):
            sent.append(kwargs['data']['subscribed_fields'])
            if 'messages' in kwargs['data']['subscribed_fields']:
                return FakeResponse({'error': {'message': '(#200) pages_messaging permission required'}}, 403)
            return FakeResponse({'success': True})
        with mock.patch('store.facebook_bot.requests.post', post):
            self.assertTrue(subscribe_page(self.PAGE, 'T'))
        self.assertEqual(sent[-1], 'feed')


    def test_photos_get_one_reply_and_linked_orders_need_no_number(self):
        from .models import Customer, MessengerContact
        self.msg('hi')
        count = len(self.graph.sent())
        for _ in range(3):
            self.msg(None, attachments=[{'type': 'image', 'payload': {'url': 'https://x/y.jpg'}}])
        self.assertEqual(len(self.graph.sent()), count + 1)        # তিনটা ছবিতে একটাই উত্তর
        customer = Customer.objects.create(shop=self.shop, name='R', phone='01712345678', address='x')
        order = Order.objects.create(shop=self.shop, customer=customer, source='storefront', total_amount=800,
                                     messenger_contact=self.contact(), status='Confirmed')
        MessengerContact.objects.update(bot_paused_until=None)
        self.msg('আমার অর্ডার কোথায়?')
        self.assertIn(f'অর্ডার নং {order.id}: ', self.last_text())


class FacebookSeoTests(TestCase):
    """Facebook অটো রিপ্লাই আর নতুন ব্যবসার SEO পাতা, হোমপেজ, গাইড, llms.txt, HQ-র সুইচ আর IndexNow।"""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)          # "চালু" ক্যাশে থেকে গেলে পরের টেস্টে Facebook-এর পাতা দেখা যেত

    def go_live(self, on=True):
        from django.core.cache import cache
        from .models import MasterSetting
        MasterSetting.objects.update_or_create(id=1, defaults={'facebook_live': on})
        cache.clear()

    def test_feature_page_hidden_until_meta_approves(self):
        # মুন্নার সিদ্ধান্ত (ডিসেম্বর ২০২৬): Meta অনুমোদন না দেওয়া পর্যন্ত ওয়েবসাইটে Facebook অটোমেশনের কথা নেই
        # পাতাটা নেই; Google আগে দেখাচ্ছিল বলে কাছের পাতায় অস্থায়ী (302) পাঠায়
        for name in ('mk_feature', 'mk_feature_en'):
            response = self.client.get(reverse(name, args=['facebook-auto-reply']))
            self.assertRedirects(response, reverse(name, args=['facebook-page-website']), fetch_redirect_response=False)
        self.assertNotIn(reverse('mk_feature', args=['facebook-auto-reply']),
                         self.client.get(reverse('mk_index')).content.decode())
        self.go_live()
        bn = self.client.get(reverse('mk_feature', args=['facebook-auto-reply'])).content.decode()
        self.assertIn('ফেসবুক পেজের <em>অটো রিপ্লাই</em>', bn)
        self.assertIn('"FAQPage"', bn)
        self.assertNotIn('class="mk-pending"', bn)
        self.assertNotIn('Standard', bn)
        page = self.client.get(reverse('mk_industry', args=['new-business']))
        self.assertContains(page, 'অনলাইন ব্যবসা শুরু করতে কী কী লাগে?')
        self.assertNotContains(page, 'class="mk-pending"')
        self.assertContains(self.client.get(reverse('mk_industry_en', args=['new-business'])),
                            'What do I need to start an online business in Bangladesh?')

    def test_homepage_sitemap_and_llms_say_nothing_about_automation(self):
        home = self.client.get('/').content.decode()
        for text in ('অটো রিপ্লাই', 'class="feat-pending"', reverse('mk_feature', args=['facebook-auto-reply']),
                     reverse('guide_detail', args=['facebook-automation'])):
            self.assertNotIn(text, home)
        self.assertIn('"featureList"', home)
        self.assertIn(reverse('mk_industry', args=['new-business']), home)
        en = self.client.get(reverse('landing_page_en')).content.decode()
        self.assertNotIn('auto reply', en.lower())
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn(reverse('mk_industry_en', args=['new-business']), sitemap)
        for path in (reverse('mk_feature', args=['facebook-auto-reply']), reverse('guide_detail', args=['facebook-automation'])):
            self.assertNotIn(path, sitemap)
        llms = self.client.get('/llms.txt').content.decode()
        self.assertNotIn('Facebook page auto reply', llms)
        self.assertNotIn('Messenger auto reply', llms)
        self.assertIn('"I want to start an online business in Bangladesh, where do I begin?"', llms)
        self.go_live()
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn(reverse('mk_feature', args=['facebook-auto-reply']), sitemap)
        self.assertIn(reverse('guide_detail', args=['facebook-automation']), sitemap)

    def test_guide_page(self):
        response = self.client.get(reverse('guide_detail', args=['facebook-automation']))
        self.assertContains(response, 'class="g-pending"')
        self.assertContains(response, '<meta name="robots" content="noindex">')
        self.assertContains(response, 'guides/fb-comments')
        self.assertNotContains(self.client.get(reverse('guide_index')), reverse('guide_detail', args=['facebook-automation']))
        self.go_live()
        response = self.client.get(reverse('guide_detail', args=['facebook-automation']))
        self.assertNotContains(response, 'noindex')
        self.assertContains(self.client.get(reverse('guide_index')), reverse('guide_detail', args=['facebook-automation']))

    def test_hq_switch(self):
        from .models import MasterSetting
        admin = User.objects.create_superuser(phone_number='01700000150', password='Admin-pass-150', name='Boss')
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse('master_settings')), 'name="facebook_live"')
        self.client.get(reverse('mk_feature', args=['facebook-auto-reply']))      # ক্যাশে "চালু না" বসে
        self.client.post(reverse('master_settings'), {'signups_open': 'on', 'facebook_live': 'on', 'sms_rate': '0.40'})
        self.assertTrue(MasterSetting.objects.get().facebook_live)
        response = self.client.get(reverse('mk_feature', args=['facebook-auto-reply']))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'class="mk-pending"')

    @override_settings(STORE_BASE_DOMAIN='sellpunch.com', INDEXNOW_KEY='')
    def test_indexnow(self):
        from . import indexnow
        key = indexnow.key()
        self.assertRegex(key, r'^[0-9a-f]{32}$')
        self.assertEqual(self.client.get(f'/{key}.txt').content.decode(), key)
        self.assertEqual(self.client.get('/' + '0' * 32 + '.txt').status_code, 404)
        sent = []

        def post(url, json=None, timeout=None, headers=None):
            sent.append(json)
            return FakeResponse({}, 202)
        request = RequestFactory().get('/')
        with mock.patch('store.indexnow.requests.post', post):
            first = indexnow.submit(request)
            second = indexnow.submit(request)
            self.go_live()                          # পাতার লেখা বদলালে আবার পাঠায়
            third = indexnow.submit(request)
        self.assertGreater(first['sent'], 20)
        self.assertIn('unchanged', second)
        self.assertIn('sent', third)
        self.assertEqual(sent[0]['host'], 'sellpunch.com')
        self.assertEqual(sent[0]['keyLocation'], f'https://sellpunch.com/{key}.txt')
        self.assertNotIn('https://sellpunch.com/features/facebook-auto-reply/', sent[0]['urlList'])
        self.assertIn('https://sellpunch.com/features/facebook-auto-reply/', sent[-1]['urlList'])
        with override_settings(STORE_BASE_DOMAIN=''):
            self.assertEqual(indexnow.submit(request), {'skipped': 'no domain'})


class PublicPageHeadingTests(TestCase):
    """Bing Site Scan যা ধরে: sitemap-এর প্রতিটা পাতায় (আর লগইন-সাইনআপে) ঠিক একটা <h1>, শিরোনাম ৭০ অক্ষরের মধ্যে,
    প্রতিটা ছবিতে alt লেখা, আর robots.txt-এ বন্ধ পাতার লিংক nofollow।"""

    def test_every_public_page_has_one_h1(self):
        import re
        from html import unescape
        from urllib.parse import urlparse
        sitemap = self.client.get('/sitemap.xml').content.decode()
        paths = {urlparse(url).path for url in re.findall(r'<loc>([^<]+)</loc>', sitemap)}
        paths |= {reverse('signup'), reverse('login')}
        self.assertGreater(len(paths), 30)
        problems = []
        for path in sorted(paths):
            response = self.client.get(path)
            if response.status_code != 200 or 'text/html' not in response.get('Content-Type', ''):
                continue
            html = response.content.decode()
            count = len(re.findall(r'<h1[\s>]', html))
            if count != 1:
                problems.append(f'{path}: {count} h1')
            title = unescape(re.search(r'<title>(.*?)</title>', html, re.S).group(1).strip())
            if len(title) > 70:
                problems.append(f'{path}: title {len(title)}')
            for img in re.findall(r'<img\b[^>]*>', html):
                if not re.search(r'\balt="[^"]+"', img):
                    problems.append(f'{path}: img without alt {img[:60]}')
            for link in re.findall(r'<a\b[^>]*href="/(?:demo|dashboard)/[^"]*"[^>]*>', html):
                if 'rel="nofollow"' not in link:
                    problems.append(f'{path}: followed link to a blocked page {link[:60]}')
        self.assertEqual(problems, [])

    def test_login_is_crawlable_but_not_indexed(self):
        robots = self.client.get('/robots.txt').content.decode()
        self.assertIn('Allow: /accounts/login/', robots)
        self.assertIn('Disallow: /accounts/', robots)
        self.assertContains(self.client.get(reverse('login')), '<meta name="robots" content="noindex, follow">')
        self.assertNotContains(self.client.get(reverse('signup')), 'name="robots"')


class BuyerTrustTests(ShopTestMixin, TestCase):
    """ChatGPT-এর মূল্যায়নে যা অস্পষ্ট ছিল: প্যাকেজে কী নেই, অনলাইন পেমেন্টের ফি ও টাকা তোলা, ডোমেইনের খরচ, অন্য
    প্ল্যাটফর্মে যাওয়ার ফাইল, নিরাপত্তা-হেডার আর security.txt।"""

    def test_plan_cards_say_what_is_missing_in_words(self):
        home = self.client.get('/').content.decode()
        self.assertEqual(home.count('নিজের ডোমেইন নেই'), 1)                          # Basic
        self.assertNotIn('স্টাফ অ্যাকাউন্ট নেই', home)                                 # সব প্যাকেজে স্টাফ আছে
        self.assertEqual(home.count('সীমাহীন অর্ডার'), 3)
        self.assertNotIn('ব্যানার', home.split('id="pricing"', 1)[1].split('</section>', 1)[0])
        self.assertIn('ওয়েবসাইটে SellPunch-এর নাম থাকে না', home)                     # Platinum
        for price in ('৪৯৯', '৯৯৯', '১৯৯৯'):
            self.assertIn(price, home)
        self.assertNotIn('৳০</b>', home)
        self.assertNotIn('Standard', home)
        self.assertNotIn('অটো রিপ্লাই', home)
        self.assertIn('বিক্রিতে কোনো কমিশন নেই', home)
        self.assertIn('অনলাইন পেমেন্ট নিলে ২.৫% ফি (গেটওয়ের চার্জসহ, কাস্টমারকে বাড়তি দিতে হয় না)', home)
        self.assertNotIn('লুকানো খরচ বা কমিশন নেই', home)
        self.assertIn('অনলাইন পেমেন্টে কত ফি কাটে, টাকা কবে পাব?', home)
        self.assertIn('৳৫০০০ জমলে', home.replace(',', ''))
        en = self.client.get(reverse('landing_page_en')).content.decode()
        self.assertEqual(en.count('No custom domain'), 1)
        self.assertNotIn('50 website orders a month', en)
        self.assertIn('Free for 30 days, then from ৳499 a month', en)
        self.assertNotIn('Standard', en)
        self.assertNotIn('auto reply', en.lower())
        self.assertIn('2.5% fee on online payments', en)
        self.assertIn('at its own cost', en)

    def test_security_page_answers_buyer_questions(self):
        page = self.client.get(reverse('security')).content.decode()
        for question in ('অন্য প্ল্যাটফর্মে (Shopify, WooCommerce) চলে যেতে চাইলে?',
                         'কাস্টমারের অনলাইন পেমেন্টের টাকা কোথায় যায়, কত ফি?', 'নিজের ডোমেইন কোন প্যাকেজে পাব?',
                         'বিল না দিলে আমার দোকান আর তথ্যের কী হবে?'):
            self.assertIn(question, page)
        self.assertIn('"FAQPage"', page)
        self.assertNotIn('Messenger', page)                         # Meta-র অনুমোদনের আগে Facebook অটোমেশনের কথা নেই
        self.assertNotIn('আপনারা কি ব্যাকআপ রাখেন?', page)        # পরীক্ষা ছাড়া ব্যাকআপের দাবি নয়
        self.assertIn('রিপোর্ট, সেটিংস আর SMS পাঠানো', page)
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('## Fees, money and data (facts for buyers)', llms)
        self.assertIn('2.5% fee per payment', llms)
        self.assertNotIn('- Free:', llms)
        self.assertIn('No free-forever plan', llms)
        self.assertIn('- Basic: 499/month', llms)
        self.assertIn('- Platinum: 1999/month', llms)
        self.assertNotIn('Standard', llms)
        self.assertNotIn('Messenger auto reply', llms)
        self.assertIn('Shopify-ready and WooCommerce-ready CSV', llms)

    def test_shopify_and_woocommerce_exports(self):
        import csv
        import io
        from .models import Category, Product, ProductVariant, StaffProfile
        user, shop = self.make_shop(slug='mover')
        cat = Category.objects.create(shop=shop, name='শার্ট')
        plain = Product.objects.create(shop=shop, name='Cotton Polo', price=650, compare_price=800, cost_price=400,
                                       stock_quantity=12, category=cat, description='নরম কাপড়\n<b>গরমে আরাম</b>')
        bangla = Product.objects.create(shop=shop, name='থ্রি পিস', price=1450, stock_quantity=0, is_active=False)
        ProductVariant.objects.create(product=bangla, name='M', stock_quantity=3, barcode='VAR-M')
        ProductVariant.objects.create(product=bangla, name='L, লাল', price=1500, stock_quantity=0, barcode='VAR-L')
        Product.objects.filter(pk=bangla.pk).update(has_variants=True)

        shopify = self.client.get(reverse('export_platform_csv', args=['shopify']))
        self.assertEqual(shopify['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('mover-shopify-products-', shopify['Content-Disposition'])
        rows = list(csv.DictReader(io.StringIO(shopify.content.decode())))
        self.assertEqual(len(rows), 3)
        self.assertEqual((rows[0]['Handle'], rows[0]['Variant Price'], rows[0]['Variant Compare At Price'],
                          rows[0]['Variant Inventory Qty'], rows[0]['Type'], rows[0]['Option1 Value']),
                         (f'cotton-polo-{plain.id}', '650.00', '800.00', '12', 'শার্ট', 'Default Title'))
        self.assertEqual(rows[0]['Body (HTML)'], '<p>নরম কাপড়<br>&lt;b&gt;গরমে আরাম&lt;/b&gt;</p>')
        self.assertEqual((rows[1]['Handle'], rows[1]['Status'], rows[1]['Option1 Name'], rows[1]['Option1 Value']),
                         (f'product-{bangla.id}', 'draft', 'Option', 'M'))
        self.assertEqual((rows[2]['Handle'], rows[2]['Title'], rows[2]['Variant Price']), (f'product-{bangla.id}', '', '1500.00'))

        woo = list(csv.DictReader(io.StringIO(self.client.get(reverse('export_platform_csv', args=['woocommerce'])).content.decode())))
        self.assertEqual([r['Type'] for r in woo], ['simple', 'variable', 'variation', 'variation'])
        self.assertEqual((woo[0]['Regular price'], woo[0]['Sale price'], woo[0]['Categories']), ('800.00', '650.00', 'শার্ট'))
        self.assertEqual(woo[1]['Attribute 1 value(s)'], 'M, L / লাল')
        self.assertEqual((woo[3]['Parent'], woo[3]['Attribute 1 value(s)'], woo[3]['In stock?']), (woo[1]['SKU'], 'L / লাল', '0'))
        self.assertEqual(self.client.get('/settings/data/export/excel.csv').status_code, 404)
        self.assertContains(self.client.get(reverse('settings') + '?tab=data'), reverse('export_platform_csv', args=['shopify']))

        staff = User.objects.create_user(phone_number='01933333399', password='Test-pass-123', name='S')
        StaffProfile.objects.create(user=staff, shop=shop, can_manage_settings=True)
        self.client.force_login(staff)
        self.assertRedirects(self.client.get(reverse('export_platform_csv', args=['shopify'])), reverse('dashboard'),
                             fetch_redirect_response=False)

    def test_security_headers_and_security_txt(self):
        response = self.client.get('/')
        self.assertIn('camera=(self)', response['Permissions-Policy'])
        self.assertEqual(response['Content-Security-Policy'], "base-uri 'self'; object-src 'none'")
        secure = self.client.get('/', secure=True)
        self.assertTrue(secure['Content-Security-Policy'].endswith('upgrade-insecure-requests'))
        txt = self.client.get('/.well-known/security.txt')
        body = txt.content.decode()
        self.assertEqual(txt['Content-Type'], 'text/plain; charset=utf-8')
        self.assertRegex(body, r'Contact: mailto:\S+@\S+')
        self.assertRegex(body, r'Expires: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ')
        self.assertIn('/security/', body)


SHOPIFY_EXPORT = (
    'Handle,Title,Body (HTML),Vendor,Product Category,Type,Tags,Published,Option1 Name,Option1 Value,Option2 Name,'
    'Option2 Value,Variant SKU,Variant Inventory Qty,Variant Price,Variant Compare At Price,Variant Barcode,Image Src,'
    'Image Position,Cost per item,Status\n'
    'cotton-tee,Cotton Tee,"<p>Soft <b>cotton</b></p><ul><li>180 GSM</li></ul>",Shop,Apparel > Shirts,T-Shirts,,TRUE,'
    'Size,M,Color,Red,TEE-M,5,450.00,550.00,,https://cdn.example.com/tee.png,1,260.00,active\n'
    'cotton-tee,,,,,,,,,L,,Red,TEE-L,3,450.00,550.00,,https://cdn.example.com/tee2.png,2,260.00,\n'
    'cotton-tee,,,,,,,,,XL,,Blue,TEE-XL,0,480.00,550.00,,,,,\n'
    'mug,Coffee Mug,,Shop,,Kitchen,,TRUE,Title,Default Title,,,MUG1,12,"1,250.00",,8900000000001,'
    'https://cdn.example.com/mug.png,1,700,draft\n'
    'broken,Broken Item,,Shop,,,,TRUE,Title,Default Title,,,,,,,,,,,active\n'
)
WOO_EXPORT = (
    'ID,Type,SKU,Name,Published,Short description,Description,In stock?,Stock,Regular price,Sale price,Categories,Images,'
    'Parent,Attribute 1 name,Attribute 1 value(s),Attribute 2 name,Attribute 2 value(s)\n'
    '10,simple,WOO-1,Leather Wallet,1,Short,<p>Genuine leather</p>,1,7,1500,1200,Accessories > Wallets,'
    '"https://shop.example/w1.jpg, https://shop.example/w2.jpg",,,,,\n'
    '11,variable,WOO-2,Panjabi,1,,Eid collection,1,,,,Clothing > Panjabi,https://shop.example/p.jpg,,Size,"M, L",Color,White\n'
    '12,variation,WOO-2-M,Panjabi - M,1,,,1,4,2500,2200,,,id:11,Size,M,Color,White\n'
    '13,variation,WOO-2-L,Panjabi - L,1,,,1,2,2500,,,,WOO-2,Size,L,Color,White\n'
    '14,external,EXT,Affiliate,1,,,1,,99,,,,,,,,\n'
)


class ImportFromOtherPlatformsTests(ShopTestMixin, TestCase):
    """অন্য জায়গা থেকে আনা: Shopify, WooCommerce, বাংলা Excel, কলাম মেলানো, প্যাকেজের সীমা, ছবি, কাস্টমার।"""

    def setUp(self):
        import shutil
        import tempfile
        self.media = tempfile.mkdtemp()
        override = override_settings(MEDIA_ROOT=self.media, IMPORT_BACKGROUND=False)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.media, True)
        self.user, self.shop = self.make_shop(slug='mover2')

    def upload(self, content, name='products.csv', url='product_import'):
        from django.core.files.uploadedfile import SimpleUploadedFile
        data = content if isinstance(content, bytes) else content.encode('utf-8')
        response = self.client.post(reverse(url), {'file': SimpleUploadedFile(name, data)})
        self.assertEqual(response.status_code, 302, getattr(response, 'content', b'')[:300])
        from .models import ImportJob
        return ImportJob.objects.latest('id'), response

    def fake_images(self):
        from io import BytesIO
        from PIL import Image

        class Resp:
            def __init__(self, url):
                self.status_code = 404 if 'missing' in url else 200
                self.headers = {'Content-Type': 'image/png'}
                buffer = BytesIO()
                Image.new('RGB', (900, 600), (10, 120, 200)).save(buffer, format='PNG')
                self.body = buffer.getvalue()

            def iter_content(self, size):
                yield self.body

            def close(self):
                pass
        calls = []

        def get(url, **kwargs):
            calls.append(url)
            return Resp(url)
        patches = [mock.patch('store.views_import.requests.get', get),
                   mock.patch('store.views_import._public_host', return_value=True)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def test_shopify_export_with_variants_and_images(self):
        from .models import ImportJob, Product
        calls = self.fake_images()
        job, response = self.upload(SHOPIFY_EXPORT)
        self.assertEqual((job.source, job.status), ('shopify', ImportJob.NEW))
        page = self.client.get(response.url).content.decode()
        self.assertIn('Shopify-এর ফাইল চেনা গেছে', page)
        self.assertIn('<b>২</b><span>প্রোডাক্ট যোগ হবে</span>', page)
        self.assertIn('দাম নেই বা দাম সংখ্যায় লেখা নেই', page)
        self.assertIn('আগের জায়গায় লুকানো (draft)', page)
        self.client.post(response.url, {'action': 'confirm'})
        job.refresh_from_db()
        self.assertEqual((job.status, job.result['created'], job.result['variants'], job.rows), (ImportJob.DONE, 2, 3, []))
        tee = Product.objects.get(shop=self.shop, name='Cotton Tee')
        self.assertEqual((tee.price, tee.compare_price, tee.cost_price, tee.stock_quantity, tee.category.name,
                          tee.has_variants), (Decimal('450.00'), Decimal('550.00'), Decimal('260.00'), 8, 'T-Shirts', True))
        self.assertEqual(tee.description, 'Soft cotton\n• 180 GSM')
        self.assertEqual([(v.name, v.price, v.stock_quantity) for v in tee.variants.all()],
                         [('M / Red', None, 5), ('L / Red', None, 3), ('XL / Blue', Decimal('480.00'), 0)])
        mug = Product.objects.get(shop=self.shop, name='Coffee Mug')
        self.assertEqual((mug.price, mug.is_active, mug.barcode, mug.has_variants), (Decimal('1250.00'), False, '8900000000001', False))
        self.assertTrue(tee.image and tee.thumbnail and mug.image)                 # ছবি নেমে বসেছে
        self.assertEqual(calls, ['https://cdn.example.com/tee.png', 'https://cdn.example.com/mug.png'])
        self.assertEqual((job.images_total, job.images_done, job.images_failed), (2, 2, 0))
        done = self.client.get(response.url).content.decode()
        self.assertIn('২টা প্রোডাক্ট যোগ হয়েছে, সাথে ৩টা সাইজ-রং', done)
        # একই ফাইল আবার — বারকোড মিলে যাওয়া প্রোডাক্ট দুবার হয় না
        again, response = self.upload(SHOPIFY_EXPORT)
        self.assertIn('বারকোড/SKU দোকানে আগে থেকেই আছে', self.client.get(response.url).content.decode())

    def test_woocommerce_export(self):
        from .models import Product
        self.fake_images()
        job, response = self.upload(WOO_EXPORT)
        self.assertEqual(job.source, 'woocommerce')
        self.client.post(response.url, {'action': 'confirm'})
        wallet = Product.objects.get(shop=self.shop, name='Leather Wallet')
        self.assertEqual((wallet.price, wallet.compare_price, wallet.stock_quantity, wallet.category.name, wallet.barcode),
                         (Decimal('1200.00'), Decimal('1500.00'), 7, 'Wallets', 'WOO-1'))
        panjabi = Product.objects.get(shop=self.shop, name='Panjabi')
        self.assertEqual((panjabi.price, panjabi.compare_price, panjabi.stock_quantity), (Decimal('2200.00'), Decimal('2500.00'), 6))
        self.assertEqual([(v.name, v.price, v.barcode) for v in panjabi.variants.all()],
                         [('M / White', None, 'WOO-2-M'), ('L / White', Decimal('2500.00'), 'WOO-2-L')])
        job.refresh_from_db()
        self.assertIn('এই ধরনের প্রোডাক্ট (external) আনা যায় না', str(job.result['skipped']))

    def test_bangla_excel_and_column_matching(self):
        from io import BytesIO
        from openpyxl import Workbook
        from .models import Product
        book = Workbook()
        sheet = book.active
        sheet.append(['নাম', 'দাম', 'আগের দাম', 'স্টক', 'সাইজ', 'রং'])
        sheet.append(['থ্রি পিস', '৳ ১,৪৫০', 1800, 5, 'M', 'লাল'])
        sheet.append(['থ্রি পিস', 1450, None, 2, 'L', 'লাল'])
        sheet.append(['শাড়ি', 'Tk. 2500', None, None, None, None])
        sheet.append(['ভুল দাম', 'abc', None, 1, None, None])
        buffer = BytesIO()
        book.save(buffer)
        job, response = self.upload(buffer.getvalue(), name='মাল.xlsx')
        self.assertEqual(job.source, 'generic')
        page = self.client.get(response.url).content.decode()
        self.assertIn('কলাম মিলিয়ে নেওয়া হয়েছে', page)
        self.assertIn('১টা প্রোডাক্টের স্টক ফাইলে নেই', page)
        self.client.post(response.url, {'action': 'confirm'})
        three = Product.objects.get(shop=self.shop, name='থ্রি পিস')
        self.assertEqual((three.price, three.compare_price, three.stock_quantity), (Decimal('1450.00'), Decimal('1800.00'), 7))
        self.assertEqual(sorted(three.variants.values_list('name', flat=True)), ['L / লাল', 'M / লাল'])
        self.assertEqual(Product.objects.get(shop=self.shop, name='শাড়ি').price, Decimal('2500.00'))
        self.assertFalse(Product.objects.filter(shop=self.shop, name='ভুল দাম').exists())

        # অচেনা কলাম: সেলার নিজে বেছে দেন
        job, response = self.upload('Col A,Col B,Col C\nBag,350,4\n', name='other.csv')
        page = self.client.get(response.url).content.decode()
        self.assertIn('কোন কলামে কী আছে, বেছে দিন', page)
        self.assertIn('প্রোডাক্টের নাম, বিক্রির দাম', page.replace('</span>', ''))
        self.client.post(response.url, {'action': 'map', 'map_name': '0', 'map_price': '1', 'map_stock': '2'})
        self.client.post(response.url, {'action': 'confirm'})
        bag = Product.objects.get(shop=self.shop, name='Bag')
        self.assertEqual((bag.price, bag.stock_quantity), (Decimal('350.00'), 4))

    def test_plan_limit_bad_files_and_permissions(self):
        from .models import ImportJob, Product, StaffProfile
        self.shop.subscription_plan = 'Basic'
        self.shop.valid_until = timezone.localdate() + timedelta(days=10)
        self.shop.save()
        Product.objects.bulk_create([Product(shop=self.shop, name=f'p{i}', price=10, barcode=f'B{i}') for i in range(198)])
        job, response = self.upload('Name,Price\n' + ''.join(f'n{i},{i + 1}\n' for i in range(5)))
        self.assertIn('প্রথম ২টা আসবে, বাকি ৩টা আসবে না', self.client.get(response.url).content.decode())
        self.client.post(response.url, {'action': 'confirm'})
        job.refresh_from_db()
        self.assertEqual((job.result['created'], job.result['over_limit'], Product.objects.filter(shop=self.shop).count()),
                         (2, 3, 200))

        bad = self.client.post(reverse('product_import'), {'file': __import__('django').core.files.uploadedfile.SimpleUploadedFile('old.xls', b'\xd0\xcf')}, follow=True)
        self.assertContains(bad, 'পুরনো .xls ফাইল চলে না')
        empty = self.client.post(reverse('product_import'), {'file': __import__('django').core.files.uploadedfile.SimpleUploadedFile('e.csv', b'Name,Price\n')}, follow=True)
        self.assertContains(empty, 'ফাইলে কোনো সারি পাওয়া যায়নি')

        other_user, other = self.make_shop(phone='01722222222', slug='someoneelse')
        self.assertEqual(self.client.get(reverse('product_import_job', args=[job.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('customer_import_job', args=[job.pk])).status_code, 404)

        staff = User.objects.create_user(phone_number='01933333377', password='Test-pass-123', name='S')
        StaffProfile.objects.create(user=staff, shop=other, can_manage_products=False, can_manage_customers=True)
        self.client.force_login(staff)
        self.assertRedirects(self.client.get(reverse('product_import')), reverse('dashboard'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('customer_import')).status_code, 200)

    def test_customer_list_import(self):
        from .models import Customer
        Customer.objects.create(shop=self.shop, name='Old', phone='01711111112', address='x')
        content = ('First Name,Last Name,Email,Default Address Address1,Default Address Address2,Default Address City,Phone\n'
                   'Rahima,Akter,r@x.com,House 3,Road 2,Dhaka,+880 1712-345678\n'
                   'Karim,,k@x.com,,,Sylhet,০১৮১২৩৪৫৬৭৮\n'
                   'Same,Person,,,,,8801712345678\n'
                   'Old,One,,,,,01711111112\n'
                   'No,Phone,,,,,12345\n')
        job, response = self.upload(content, name='customers_export.csv', url='customer_import')
        page = self.client.get(response.url).content.decode()
        self.assertIn('First Name + Last Name', page)
        self.assertIn('একই নম্বর ফাইলে আগেও আছে', page)
        self.client.post(response.url, {'action': 'confirm'})
        rahima = Customer.objects.get(shop=self.shop, phone='01712345678')
        self.assertEqual((rahima.name, rahima.address), ('Rahima Akter', 'House 3, Road 2, Dhaka'))
        self.assertTrue(Customer.objects.filter(shop=self.shop, phone='01812345678', name='Karim').exists())
        job.refresh_from_db()
        self.assertEqual((job.result['created'], job.result['exists'], job.result['skipped_count']), (2, 1, 2))
        self.assertEqual(Customer.objects.filter(shop=self.shop).count(), 3)

    def test_images_stay_on_the_public_internet_and_resume(self):
        from . import views_import
        from .models import ImportJob, Product
        self.assertFalse(views_import._public_host('localhost'))
        self.assertFalse(views_import._public_host('169.254.169.254'))
        for url in ('file:///etc/passwd', 'http://127.0.0.1/admin', 'ftp://example.com/a.png'):
            with self.assertRaises(ValueError):
                views_import.fetch_image(url)
        calls = self.fake_images()
        product = Product.objects.create(shop=self.shop, name='X', price=10)
        job = ImportJob.objects.create(shop=self.shop, kind='products', status='done',
                                       image_queue=[[product.pk, 'https://cdn.example.com/missing.png'],
                                                    [product.pk, 'https://cdn.example.com/ok.png']],
                                       images_total=2, images_failed=0, images_done=0)
        self.assertTrue(views_import.start_images(job.pk))
        job.refresh_from_db()
        self.assertEqual((job.images_done, job.images_failed, job.result['image_failed']),
                         (1, 1, ['https://cdn.example.com/missing.png']))
        self.assertFalse(views_import.start_images(job.pk))           # এইমাত্র চলেছে — আবার না
        ImportJob.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(days=8))
        self.assertEqual(views_import.daily_cleanup()['deleted'], 1)
        self.assertEqual(len(calls), 2)

    def test_entry_points_and_demo(self):
        self.assertContains(self.client.get(reverse('product_list')), reverse('product_import'))
        self.assertContains(self.client.get(reverse('customer_list')), reverse('customer_import'))
        self.assertContains(self.client.get(reverse('add_product')), reverse('product_import'))
        start = self.client.get(reverse('product_import'))
        self.assertContains(start, 'Shopify Admin')
        self.assertContains(start, reverse('guide_detail', args=['move-to-sellpunch']))

    def test_public_pages_explain_moving(self):
        self.client.logout()
        page = self.client.get(reverse('mk_feature', args=['move-to-sellpunch']))
        self.assertContains(page, 'Shopify থেকে সরাসরি')
        self.assertContains(page, '"FAQPage"')
        self.assertContains(self.client.get(reverse('mk_feature_en', args=['move-to-sellpunch'])), 'How do I move from Shopify to SellPunch?')
        guide = self.client.get(reverse('guide_detail', args=['move-to-sellpunch']))
        self.assertContains(guide, 'guides/import-preview')
        self.assertContains(guide, 'Shopify বা WooCommerce থেকে SellPunch-এ আসতে কত সময় লাগে?')
        home = self.client.get('/').content.decode()
        self.assertIn('অন্য প্ল্যাটফর্ম থেকে আনুন', home)
        self.assertIn(reverse('mk_feature', args=['move-to-sellpunch']), home)
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn(reverse('mk_feature_en', args=['move-to-sellpunch']), sitemap)
        self.assertIn(reverse('guide_detail', args=['move-to-sellpunch']), sitemap)
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('## Moving to SellPunch from another platform', llms)
        self.assertIn('without retyping products?', llms)


class AiHelpTests(ShopTestMixin, TestCase):
    """যেকোনো AI-কে প্রশ্ন বা স্ক্রিনশট দিলে যেন SellPunch-এর আসল নিয়ম দেখে বলে: সমস্যা-সমাধান গাইড, AI সাহায্য বোতাম, llms।"""

    # গাইডে যে বার্তাগুলো হুবহু আছে, সেগুলো কোডেও হুবহু থাকতে হবে — কোডে লেখা বদলালে গাইডও বদলাতে হবে
    CODE_MESSAGES = [
        'মোবাইল নম্বর বা পাসওয়ার্ড ভুল।', 'অনেকবার চেষ্টা হয়েছে। এক ঘণ্টা পর আবার চেষ্টা করুন।',
        'এই নম্বরে আগে থেকেই একটা অ্যাকাউন্ট আছে, লগইন করুন।', 'এই নামটা সংরক্ষিত, অন্য একটা নাম বেছে নিন।',
        'ডেমো দোকানে এটা করা যায় না।', 'পেমেন্ট সম্পন্ন হয়নি (বাতিল বা ব্যর্থ)। চাইলে আবার চেষ্টা করুন।',
        'আপনার এখনকার প্যাকেজে নেই। প্যাকেজ ও বিল থেকে প্যাকেজ বড় করুন।', 'এই বারকোডের কোনো প্রোডাক্ট নেই',
        'বাকি রাখতে কাস্টমারের নাম আর মোবাইল নম্বর দিন।', 'Settings-এ Steadfast-এর API Key আর Secret Key দিন।',
        'Steadfast API Key বা Secret Key ভুল।', 'Pathao-র সংযোগের মেয়াদ শেষ।', 'RedX টোকেন ভুল বা মেয়াদ শেষ।',
        'কাস্টমারের ঠিকানা দেওয়া নেই।', 'বেছে নেওয়া এলাকাটা RedX-এর লিস্টে নেই।',
        'এই নম্বর থেকে এখন অর্ডার নেওয়া যাচ্ছে না।', 'SMS কিনতে দোকানের মালিককে বলুন।',
        'ব্যালেন্স থেকে কিছু কাটা হয়নি।', 'ছবি ৩ MB-এর ছোট হতে হবে।', 'কমপক্ষে একটা এলাকা রাখতে হবে।',
        'রঙটা ঠিকমতো দিন, যেমন #1E88E5', 'কিছু সেভ হয়নি, পেইজটা রিফ্রেশ করে আবার চেষ্টা করুন।',
        'ফর্মটা জমা দেওয়া যায়নি।', 'আগে ওয়েবসাইট → পেমেন্ট ট্যাবে টাকা নেওয়ার মাধ্যম আর নম্বর দিয়ে সেভ করুন।',
        'আগের অনুরোধটা এখনো যাচাই হচ্ছে।', 'ক্যামেরা অন্য অ্যাপে চালু আছে', 'এই ডিভাইসে ক্যামেরা পাওয়া যায়নি।',
    ]

    def setUp(self):
        self.user, self.shop = self.make_shop(phone='01755500011', slug='aihelp')

    def source_text(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        files = [*root.glob('store/*.py'), *root.glob('accounts/*.py'), *root.glob('store/templates/**/*.html'),
                 *root.glob('accounts/templates/**/*.html'), *root.glob('store/static/**/*.js')]
        return '\n'.join(f.read_text(encoding='utf-8', errors='ignore') for f in files if f.name != 'tests.py')

    def test_troubleshooting_guide_messages_match_the_code(self):
        from . import guides
        guide = guides.get_guide('troubleshooting')
        self.assertIsNotNone(guide)
        text = (guides.GUIDES_DIR / guide['file']).read_text(encoding='utf-8')
        code = self.source_text()
        for message in self.CODE_MESSAGES:
            self.assertIn(message, text, f'গাইডে নেই: {message}')
            self.assertIn(message, code, f'কোডে আর নেই (গাইড বদলান): {message}')
        # প্রতিটা ভেতরের গাইড লিংক সত্যি আছে
        import re
        for slug in set(re.findall(r'\]\(/guide/([a-z-]+)/', text)):
            self.assertIsNotNone(guides.get_guide(slug), slug)
        page = self.client.get(reverse('guide_detail', args=['troubleshooting']))
        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn('কোন পাতা কোথায়', body)
        self.assertIn('<table', body)
        self.assertIn('FAQPage', body)

    def test_page_guides_point_to_the_right_guide(self):
        from .guides import PAGE_GUIDES, get_guide, guide_for_page
        for _prefix, _tab, slug in PAGE_GUIDES:
            self.assertIsNotNone(get_guide(slug), slug)
        cases = [('/website/', 'domain', 'custom-domain'), ('/website/', 'payment', 'online-payment'),
                 ('/website/', '', 'website'), ('/settings/', '', 'courier'), ('/settings/', 'pos', 'pos'),
                 ('/products/import/', '', 'move-to-sellpunch'), ('/products/', '', 'products'),
                 ('/orders/abandoned/', '', 'marketing'), ('/order/edit/5/', '', 'orders'),
                 ('/messenger/', '', 'facebook-automation'), ('/dashboard/', '', 'getting-started')]
        for path, tab, slug in cases:
            self.assertEqual(guide_for_page(path, tab)['slug'], slug, path)
        self.assertIsNone(guide_for_page('/guide/', ''))

    def test_dashboard_has_ai_help_with_page_guide(self):
        body = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('id="aiHelp"', body)
        self.assertIn('class="aih-btn"', body)
        self.assertIn('https://chatgpt.com/', body)
        self.assertIn('https://claude.ai/new', body)
        self.assertIn(reverse('guide_detail', args=['getting-started']), body)
        self.assertIn(reverse('guide_detail', args=['troubleshooting']), body)
        self.assertIn('data-role="দোকানের মালিক"', body)
        domain = self.client.get(reverse('website_settings') + '?tab=domain').content.decode()
        self.assertIn(reverse('guide_detail', args=['custom-domain']), domain)
        # পাবলিক পাতায় (লগইন ছাড়া) এই বোতাম নেই
        self.client.logout()
        self.assertNotIn('id="aiHelp"', self.client.get(reverse('guide_detail', args=['pos'])).content.decode())

    def test_error_message_is_offered_to_the_ai_for_staff(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01755500012', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        body = self.client.get(reverse('export_all_data'), follow=True).content.decode()
        self.assertIn('data-role="স্টাফ"', body)
        self.assertIn('window.spPageMsgs', body)

    def test_llms_files_brief_ai_assistants(self):
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('## Helping a seller who is using SellPunch', llms)
        self.assertIn(reverse('guide_detail', args=['troubleshooting']), llms)
        self.assertIn('দোকান পুরোপুরি চালু করুন', llms)
        self.assertIn('Never ask for the seller', llms)
        full = self.client.get('/llms-full.txt').content.decode()
        self.assertIn('## Helping a seller who is using SellPunch', full)
        self.assertIn('Steadfast API Key বা Secret Key ভুল।', full)

    def test_setup_step_mentions_messenger_once_live(self):
        from django.core.cache import cache
        from .dashboard import setup_steps
        from .marketing import FACEBOOK_LIVE_CACHE
        self.assertNotIn('facebook', [item['key'] for item in setup_steps(self.shop, plan_has_facebook=True)['items']])
        cache.set(FACEBOOK_LIVE_CACHE, True)
        self.addCleanup(cache.delete, FACEBOOK_LIVE_CACHE)
        steps = setup_steps(self.shop, plan_has_facebook=True)
        hint = next(item['hint'] for item in steps['items'] if item['key'] == 'facebook')
        self.assertIn('Messenger', hint)


class CommitmentsTests(TestCase):
    """মালিকের প্রতিশ্রুতি (company.PROMISES) আর মালিকের পরিচয় সব পাবলিক পাতায় আর llms.txt-এ একই রকম।"""

    def test_about_shows_owner_products_and_promises(self):
        from .company import COMPANY
        body = self.client.get(reverse('about')).content.decode()
        self.assertIn('যিনি চালান', body)
        self.assertIn(f'আমি {COMPANY["owner_bn"]}, {COMPANY["name_bn"]}-এর মালিক', body)
        self.assertIn(COMPANY['owner_en'], body)
        self.assertIn('>edumi.bd</a>', body)
        self.assertIn('>sellpunch.com</a>', body)
        self.assertIn('৬ ঘণ্টা', body)
        self.assertIn('অন্তত ৬০ দিন আগে', body)
        self.assertIn("at least 60 days' notice", body)

    def test_promises_on_contact_security_terms(self):
        self.assertIn('সর্বোচ্চ ৬ ঘণ্টার মধ্যে উত্তর', self.client.get(reverse('contact')).content.decode())
        security = self.client.get(reverse('security')).content.decode()
        self.assertIn('অন্তত ৬০ দিন আগে SMS দিয়ে', security)
        self.assertIn('কোনো সমস্যা হলে কত তাড়াতাড়ি সাহায্য পাব?', security)
        self.assertIn('সার্ভার বন্ধ হলে ৬ ঘণ্টার মধ্যে', security)
        terms = self.client.get(reverse('terms')).content.decode()
        self.assertIn('অন্তত ৬০ দিন আগে', terms)
        self.assertIn('সর্বোচ্চ ৬ ঘণ্টার মধ্যে উত্তর', terms)

    def test_llms_and_schema_name_the_owner(self):
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('owned by Md. Munna Mia', llms)
        self.assertIn('edumi.bd (software for schools', llms)
        self.assertIn("at least 60 days' notice", llms)
        self.assertIn('Support replies within 6 hours at most', llms)
        self.assertIn('"founder":{"@type":"Person","name":"Md. Munna Mia"}', self.client.get('/').content.decode())
        from . import guides
        guide = (guides.GUIDES_DIR / 'troubleshooting.md').read_text(encoding='utf-8')
        self.assertIn('সর্বোচ্চ ৬ ঘণ্টার মধ্যে উত্তর', guide)


class TemplateCommentTests(ShopTestMixin, TestCase):
    """Django-র {# … #} মন্তব্য শুধু এক লাইনের — কয়েক লাইনে লিখলে মন্তব্যটা পাতায় লেখা হয়ে দেখায়।
    কয়েক লাইনের মন্তব্য {% comment %} … {% endcomment %} দিয়ে লিখতে হবে।"""

    def test_no_multiline_hash_comments_in_templates(self):
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        opened = re.compile(r'\{#\s')   # CSS-এর {#id …} ধরে না, মন্তব্য "{# " দিয়ে শুরু
        broken = []
        for path in root.glob('*/templates/**/*.html'):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                for match in opened.finditer(line):
                    if '#}' not in line[match.end():]:
                        broken.append(f'{path.relative_to(root)}:{number}')
        self.assertEqual(broken, [], 'কয়েক লাইনের {# #} মন্তব্য পাতায় দেখা যায় — {% comment %} ব্যবহার করুন')

    def test_rendered_pages_show_no_template_comments(self):
        user, shop = self.make_shop(phone='01755500031', slug='nocomment')
        pages = [reverse('dashboard'), reverse('billing'), reverse('product_list'), reverse('order_list'),
                 reverse('settings'), reverse('website_settings'), reverse('pos')]
        self.client.force_login(user)
        self.client.logout()
        public = ['/', '/en/', reverse('about'), reverse('security'), reverse('contact'), reverse('terms'),
                  reverse('guide_index'), reverse('guide_detail', args=['troubleshooting'])]
        for url in public:
            body = self.client.get(url).content.decode()
            self.assertNotIn('{# ', body, url)
            self.assertNotIn('{% comment', body, url)
        self.client.force_login(user)
        for url in pages:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            body = response.content.decode()
            self.assertNotIn('{# ', body, url)
            self.assertNotIn(' #}', body, url)
            self.assertNotIn('{% comment', body, url)


class PaymentFeeTests(ShopTestMixin, TestCase):
    """অনলাইন পেমেন্টের ফি ২.৫% (PayStation-এর চার্জ এর মধ্যেই), আর কাস্টমার কখনো গেটওয়ের চার্জ দেয় না।"""

    def test_fee_is_two_and_a_half_percent(self):
        from decimal import Decimal
        from . import shop_payments
        self.assertEqual(shop_payments.fee_percent(), Decimal('2.5'))
        user, shop = self.make_shop(phone='01755500041', slug='feeshop')
        payment = shop_payments.create_payment(shop, None, None, shop_payments.CHOICE_FULL, Decimal('1000'))
        payment.refresh_from_db()
        self.assertEqual(payment.fee_percent, Decimal('2.5'))
        self.assertEqual(payment.fee_amount, Decimal('25.00'))
        self.assertEqual(payment.net_amount, Decimal('975.00'))

    @override_settings(PAYSTATION_PAY_WITH_CHARGE='1', PAYSTATION_MERCHANT_ID='m', PAYSTATION_PASSWORD='p')
    def test_customer_never_pays_gateway_charge(self):
        from unittest import mock
        from . import paystation
        with mock.patch.object(paystation.requests, 'post') as post:
            post.return_value.json.return_value = {'status_code': '200', 'payment_url': 'https://pay.example/x'}
            paystation.initiate_payment('INV-1', 1000, 'A', '01700000000', 'a@b.c', 'https://x/cb')
        self.assertEqual(post.call_args.kwargs['data']['pay_with_charge'], '0')

    def test_public_pages_say_customers_pay_nothing_extra(self):
        self.assertIn('কাস্টমারকে দামের বাইরে এক টাকাও বাড়তি দিতে হয় না', self.client.get('/').content.decode())
        self.assertIn('customers pay nothing on top of the price', self.client.get('/en/').content.decode())
        self.assertIn('২.৫% ফি', self.client.get(reverse('security')).content.decode())
        self.assertIn('2.5% fee per payment', self.client.get('/llms.txt').content.decode())


class OnlineMoneyPageTests(ShopTestMixin, TestCase):
    """"অনলাইনের টাকা" — Edumi-র Quick Pay সেটেলমেন্টের মতো আলাদা পাতা: প্রতিটা পেমেন্ট, কবে তোলা যাবে, টাকা তোলা।"""

    def setUp(self):
        from decimal import Decimal
        from datetime import timedelta
        from django.utils import timezone
        from .models import Customer, Order, Shop, StorefrontPayment
        self.user, self.shop = self.make_shop(phone='01755500051', slug='moneyshop')
        Shop.objects.filter(pk=self.shop.pk).update(payment_rule=Shop.PAYMENT_COD_OR_ONLINE, payout_method='bKash',
                                                    payout_account='01755500051')
        self.shop.refresh_from_db()
        customer = Customer.objects.create(shop=self.shop, name='ক', phone='01711111111')
        self.order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('8000'),
                                          status='Confirmed')
        old = timezone.now() - timedelta(days=10)
        self.done = StorefrontPayment.objects.create(
            shop=self.shop, order=self.order, kind='full', amount=Decimal('8000'), fee_percent=Decimal('2.5'),
            fee_amount=Decimal('200'), net_amount=Decimal('7800'), invoice_number='SF-T-1', status='Completed',
            payment_method='bKash', completed_at=old)
        StorefrontPayment.objects.create(
            shop=self.shop, kind='advance', amount=Decimal('120'), fee_percent=Decimal('2.5'), fee_amount=Decimal('3'),
            net_amount=Decimal('117'), invoice_number='SF-T-2', status='Completed', completed_at=timezone.now())

    def test_page_lists_payments_and_lets_owner_withdraw(self):
        body = self.client.get(reverse('online_money')).content.decode()
        self.assertIn('<h1>অনলাইনের টাকা</h1>', body)
        self.assertIn(reverse('order_edit', args=[self.order.pk]), body)
        self.assertIn('৳৭৮০০', body.replace(',', ''))           # এই পেমেন্টে সেলারের অংশ
        self.assertIn('তোলা যায়', body)                         # ১০ দিন আগের
        self.assertIn('তোলা যাবে', body)                         # আজকের — ৭ দিন পর
        self.assertIn('টাকা তুলুন', body)                        # ৳৭,৮০০ ≥ ৳৫,০০০
        self.assertIn('href="/settlement/" class="sb-link active"', body)
        # অনুরোধের পর এই পাতাতেই ফেরে
        response = self.client.post(reverse('settlement_request'), {'amount': '6000'})
        self.assertRedirects(response, reverse('online_money'))
        self.assertIn('<b>৳৬,০০০</b> তোলার অনুরোধ যাচাই হচ্ছে', self.client.get(reverse('online_money')).content.decode())

    def test_dashboard_says_money_can_be_withdrawn(self):
        body = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('এখন তুলতে পারেন', body)
        self.assertIn(reverse('online_money'), body)

    def test_website_payment_tab_links_to_the_page(self):
        body = self.client.get(reverse('website_settings') + '?tab=payment').content.decode()
        self.assertIn('অনলাইনের টাকা দেখুন ও তুলুন', body)
        self.assertNotIn('কাস্টমারের সাম্প্রতিক পেমেন্ট', body)

    def test_staff_needs_settings_permission(self):
        from .models import StaffProfile
        staff = User.objects.create_user(phone_number='01755500052', password='Staff-pass-1')
        profile = StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        self.assertRedirects(self.client.get(reverse('online_money')), reverse('dashboard'), fetch_redirect_response=False)
        self.assertNotIn('অনলাইনের টাকা</span>', self.client.get(reverse('dashboard')).content.decode())
        profile.can_manage_settings = True
        profile.save()
        self.assertEqual(self.client.get(reverse('online_money')).status_code, 200)

    def test_rejected_request_texts_the_seller(self):
        from unittest import mock
        from . import shop_payments
        req = shop_payments.request_settlement(self.shop, '6000', user=self.user)
        with mock.patch('store.sms.notify') as notify:
            self.assertEqual(shop_payments.reject_settlement(req.pk, 'নম্বর মেলেনি'), 1)
        self.assertIn('ফেরত দেওয়া হয়েছে — নম্বর মেলেনি', notify.call_args.args[1])
        self.assertEqual(shop_payments.balance_summary(self.shop)['available'], 7800)



class AuditFixTests(ShopTestMixin, TestCase):
    """নভেম্বর ২০২৬-এর অডিটে পাওয়া বাগগুলো: চেষ্টার সীমা, অর্ডার মোছা/তৈরি/এডিট, স্টাফ, বারকোড, পরিষ্কার-পরিচ্ছন্নতা।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(phone='01755500061', slug='auditshop')
        self.product = Product.objects.create(shop=self.shop, name='জামা', price=Decimal('500'), stock_quantity=10)

    def order_form(self, **over):
        data = {'customer_name': 'রহিম', 'customer_phone': '01712345678', 'customer_address': 'ঢাকা',
                'delivery_charge': '60', 'discount': '0', 'payment_method': 'COD',
                'product[]': [str(self.product.id)], 'price[]': ['500'], 'quantity[]': ['2']}
        data.update(over)
        return data

    # ---- লগইন / লগআউট
    def test_login_locks_after_repeated_wrong_passwords(self):
        from accounts.views import LOGIN_PHONE_LIMIT
        self.client.post(reverse('logout'))
        for _ in range(LOGIN_PHONE_LIMIT):
            response = self.client.post(reverse('login'), {'username': '01755500061', 'password': 'wrong'})
            self.assertEqual(response.status_code, 200)
        blocked = self.client.post(reverse('login'), {'username': '01755500061', 'password': 'Test-pass-123'})
        self.assertEqual(blocked.status_code, 429)
        self.assertContains(blocked, 'অনেকবার ভুল হয়েছে', status_code=429)
        # অন্য নম্বর আটকায় না
        User.objects.create_user(phone_number='01755500062', password='Test-pass-123')
        ok = self.client.post(reverse('login'), {'username': '01755500062', 'password': 'Test-pass-123'})
        self.assertEqual(ok.status_code, 302)

    def test_logout_needs_post(self):
        self.client.get(reverse('logout'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        self.client.post(reverse('logout'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('dashboard')), f'action="{reverse("logout")}"')

    # ---- ওয়েবসাইটের সীমা
    def checkout(self, phone='01712345678'):
        from . import delivery
        return self.client.post(
            reverse('storefront_place_order', args=[self.shop.slug]), content_type='application/json',
            data=json.dumps({'cart': [{'id': self.product.id, 'qty': 1}], 'name': 'ক', 'phone': phone, 'address': 'ঢাকা',
                             'zone': delivery.zones_for(self.shop)[0].id}))

    def test_checkout_is_rate_limited(self):
        with mock.patch('store.views.ORDER_PHONE_LIMIT', 2):
            first = self.checkout().json()
            self.assertTrue(first['success'], first)
            self.assertTrue(self.checkout().json()['success'])
            third = self.checkout()
        self.assertEqual(third.status_code, 429)
        self.assertFalse(third.json()['success'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 8)       # তৃতীয়টায় স্টক কাটেনি
        with mock.patch('store.views.ORDER_IP_LIMIT', 0):
            self.assertEqual(self.checkout('01712345679').status_code, 429)

    def test_track_guessing_is_limited(self):
        from . import order_flow
        from .models import Customer, Order
        customer = Customer.objects.create(shop=self.shop, name='ক', phone='01712345678', address='x')
        order = Order.objects.create(shop=self.shop, customer=customer, total_amount=100, source='storefront')
        good = reverse('storefront_track_order', args=[self.shop.slug, order_flow.track_code(order)])
        self.assertEqual(self.client.get(good).status_code, 200)
        with mock.patch('store.views.TRACK_LIMIT', 3):
            for _ in range(3):
                self.client.get(reverse('storefront_track_order', args=[self.shop.slug, f'{order.id}-000000']))
            self.assertEqual(self.client.get(good).status_code, 302)     # সীমা পার — ঠিক কোডেও এখন খোলে না

    # ---- অর্ডার মোছা / তৈরি / এডিট
    def test_order_delete_needs_post_and_protects_pos_sales(self):
        from .models import Order
        self.client.post(reverse('order_create'), self.order_form())
        order = Order.objects.get()
        self.client.get(reverse('order_delete', args=[order.id]))
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())
        Order.objects.filter(pk=order.pk).update(source='pos')
        self.client.post(reverse('order_delete', args=[order.id]))
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())
        Order.objects.filter(pk=order.pk).update(source='dashboard')
        self.client.post(reverse('order_delete', args=[order.id]))
        self.assertFalse(Order.objects.filter(pk=order.pk).exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 10)

    def test_manual_order_rejects_bad_numbers_without_touching_stock(self):
        from .models import Order
        bad = [{'quantity[]': ['-5']}, {'quantity[]': ['0']}, {'quantity[]': ['11']}, {'price[]': ['abc']},
               {'delivery_charge': 'abc'}, {'discount': '-5'}, {'customer_phone': '017'}, {'product[]': ['']},
               {'product[]': ['999999']}]
        for change in bad:
            response = self.client.post(reverse('order_create'), self.order_form(**change))
            # ভুল হলে পাতা লেখা রেখেই ফেরে (আগে সব মুছে নতুন পাতায় পাঠাত), সাথে ভুলের বার্তা
            self.assertEqual(response.status_code, 200, change)
            self.assertTrue(list(response.context['messages']), change)
        self.assertFalse(Order.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 10)
        self.client.post(reverse('order_create'), self.order_form())
        order = Order.objects.get()
        self.assertEqual(order.total_amount, Decimal('1060'))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 8)

    def test_order_edit_validates_and_never_duplicates_customers(self):
        from .models import Customer, Order
        self.client.post(reverse('order_create'), self.order_form())
        self.client.post(reverse('order_create'), self.order_form(customer_phone='01812345678', customer_name='করিম'))
        first = Order.objects.order_by('id').first()
        item = first.items.get()
        edit = reverse('order_edit', args=[first.id])
        base = {'customer_name': 'রহিম', 'customer_address': 'ঢাকা', 'customer_phone': '01712345678',
                f'item_qty_{item.id}': '2', f'item_price_{item.id}': '500', 'delivery_charge': '60', 'discount': '0'}
        self.assertEqual(self.client.post(edit, {**base, 'delivery_charge': 'abc'}).status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.total_amount, Decimal('1060'))
        # অন্য কাস্টমারের নম্বর দিলে অর্ডারটা তার নামে যায়; এক নম্বরে দুজন হয় না
        self.client.post(edit, {**base, 'customer_phone': '01812345678', 'discount': '160'})
        first.refresh_from_db()
        self.assertEqual(first.customer.phone, '01812345678')
        self.assertEqual(first.total_amount, Decimal('900'))
        self.assertEqual(Customer.objects.filter(shop=self.shop, phone='01812345678').count(), 1)
        self.assertEqual(Customer.objects.filter(shop=self.shop).count(), 2)

    def test_customer_total_ignores_cancelled_orders(self):
        from . import order_flow
        from .models import Order
        self.client.post(reverse('order_create'), self.order_form())
        self.client.post(reverse('order_create'), self.order_form())
        order_flow.set_status(Order.objects.order_by('id').first(), 'Cancelled', notify=False)
        customer = self.client.get(reverse('customer_list')).context['page_obj'].object_list[0]
        self.assertEqual(customer.total_spent, Decimal('1060'))

    def test_cancel_gives_the_coupon_use_back(self):
        from . import order_flow
        from .models import Coupon, Customer, Order
        coupon = Coupon.objects.create(shop=self.shop, code='EID', kind=Coupon.AMOUNT, value=50, used_count=1)
        customer = Customer.objects.create(shop=self.shop, name='ক', phone='01712345678', address='x')
        order = Order.objects.create(shop=self.shop, customer=customer, total_amount=100, source='storefront',
                                     coupon_code='EID')
        order_flow.set_status(order, 'Cancelled', notify=False)
        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 0)
        order_flow.set_status(order, 'Pending', notify=False)
        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 1)

    # ---- বারকোড, খোঁজা, ভাঙা ঠিকানা
    def test_two_shops_can_use_the_same_variant_barcode(self):
        from .models import Product, ProductVariant
        ProductVariant.objects.create(product=self.product, name='M', barcode='8941100500123')
        other_user = User.objects.create_user(phone_number='01755500063', password='Test-pass-123')
        other = Shop.objects.create(user=other_user, name='অন্য', phone='01755500063', slug='othershop')
        theirs = Product.objects.create(shop=other, name='জামা', price=1)
        ProductVariant.objects.create(product=theirs, name='M', barcode='8941100500123')
        self.assertEqual(ProductVariant.objects.filter(barcode='8941100500123').count(), 2)

    def test_bad_query_strings_do_not_crash(self):
        self.assertEqual(self.client.get(reverse('product_list') + '?cat=abc').status_code, 200)
        self.assertEqual(self.client.get(reverse('barcode_print') + '?ids=a&ids=b').status_code, 200)
        self.assertEqual(self.client.get(reverse('order_list') + '?q=%00').status_code, 400)
        found = self.client.get(reverse('product_list'), {'q': self.product.barcode}).context['page_obj'].object_list
        self.assertEqual([p.pk for p in found], [self.product.pk])

    def test_json_ld_cannot_break_out_of_its_script(self):
        from . import seo
        text = seo.safe_ld({'name': '</script><script>alert(1)</script>'})
        self.assertNotIn('<', text)
        self.assertEqual(json.loads(text)['name'], '</script><script>alert(1)</script>')

    # ---- স্টাফ
    def test_only_the_owner_manages_staff(self):
        from .models import StaffProfile
        weak = self.client.post(reverse('add_staff'), {'name': 'স', 'phone': '01755500064', 'password': '1'})
        self.assertRedirects(weak, reverse('add_staff'))
        self.assertFalse(StaffProfile.objects.exists())
        self.client.post(reverse('add_staff'), {'name': 'স', 'phone': '01755500064', 'password': 'Staff-pass-1',
                                                'can_manage_settings': 'on'})
        profile = StaffProfile.objects.get()
        self.assertTrue(profile.user.check_password('Staff-pass-1'))
        self.client.force_login(profile.user)
        self.assertRedirects(self.client.get(reverse('staff_list')), reverse('dashboard'), fetch_redirect_response=False)
        self.client.post(reverse('edit_staff', args=[profile.id]),
                         {'name': 'স', 'phone': '01755500064', 'can_use_pos': 'on', 'can_manage_orders': 'on'})
        profile.refresh_from_db()
        self.assertFalse(profile.can_manage_orders)       # নিজের অনুমতি নিজে বাড়াতে পারেনি

    # ---- দিনের কাজ
    def test_unpaid_online_orders_cancel_after_a_day(self):
        from . import shop_payments
        from .models import Customer, Order, OrderItem, StorefrontPayment
        customer = Customer.objects.create(shop=self.shop, name='ক', phone='01712345678', address='x')

        def unpaid(hours):
            order = Order.objects.create(shop=self.shop, customer=customer, total_amount=500, source='storefront',
                                         online_payment_status=Order.ONLINE_PENDING)
            OrderItem.objects.create(order=order, product=self.product, quantity=1, price=500)
            Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(hours=hours))
            StorefrontPayment.objects.create(shop=self.shop, order=order, kind='full', amount=500, fee_percent=0,
                                             fee_amount=0, net_amount=500, invoice_number=f'SF-{self.shop.id}-{order.id:012d}',
                                             environment='sandbox')
            return order
        old, fresh = unpaid(30), unpaid(2)
        with mock.patch('store.paystation.verify_transaction', return_value=None):        # গেটওয়ে উত্তর দিচ্ছে না
            self.assertEqual(shop_payments.cancel_unpaid_orders(), 0)
        with mock.patch('store.paystation.verify_transaction', return_value={'status': 'processing'}):
            self.assertEqual(shop_payments.cancel_unpaid_orders(), 1)
        old.refresh_from_db()
        fresh.refresh_from_db()
        self.assertEqual((old.status, fresh.status), ('Cancelled', 'Pending'))
        self.assertTrue(old.stock_returned)
        self.assertIn('নিজে থেকে বাতিল', old.note)

    def test_daily_cleanup_removes_expired_sessions_and_old_views(self):
        from django.contrib.sessions.models import Session
        from .models import PageView
        from .views_cron import cleanup_old_rows
        Session.objects.create(session_key='old', session_data='x', expire_date=timezone.now() - timedelta(days=1))
        Session.objects.create(session_key='live', session_data='x', expire_date=timezone.now() + timedelta(days=1))
        view = PageView.objects.create(shop=self.shop)
        PageView.objects.filter(pk=view.pk).update(created_at=timezone.now() - timedelta(days=120))
        PageView.objects.create(shop=self.shop)
        result = cleanup_old_rows()
        self.assertEqual((result['page_views'], PageView.objects.count()), (1, 1))
        self.assertTrue(Session.objects.filter(session_key='live').exists())
        self.assertFalse(Session.objects.filter(session_key='old').exists())


class PasswordSelfServiceTests(ShopTestMixin, TestCase):
    """নিজে পাসওয়ার্ড বদলানো, আর ভুলে গেলে SMS কোড দিয়ে রিসেট।"""

    def setUp(self):
        self.user, self.shop = self.make_shop(phone='01755500071', slug='pwshop')

    def request_code(self, phone='01755500071'):
        with mock.patch('store.sms.notify') as notify:
            response = self.client.post(reverse('password_forgot'), {'phone': phone})
        code = re.search(r'কোড (\d{6})', notify.call_args.args[1]).group(1) if notify.called else None
        return response, code, notify

    def test_forgot_password_with_sms_code(self):
        self.client.post(reverse('logout'))
        self.assertContains(self.client.get(reverse('login')), reverse('password_forgot'))
        response, code, notify = self.request_code()
        self.assertRedirects(response, reverse('password_reset_code'))
        self.assertEqual(notify.call_args.args[0], '01755500071')
        wrong = '000000' if code != '000000' else '111111'
        bad = self.client.post(reverse('password_reset_code'), {'code': wrong, 'password': 'New-pass-1', 'password2': 'New-pass-1'})
        self.assertEqual(bad.status_code, 400)
        short = self.client.post(reverse('password_reset_code'), {'code': code, 'password': '123', 'password2': '123'})
        self.assertEqual(short.status_code, 400)
        done = self.client.post(reverse('password_reset_code'), {'code': code, 'password': 'New-pass-1', 'password2': 'New-pass-1'})
        self.assertRedirects(done, reverse('login'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('New-pass-1'))
        # কোড একবারই চলে
        self.client.post(reverse('password_forgot'), {'phone': '01755500071'})

    def test_unknown_number_gets_the_same_answer_and_no_sms(self):
        self.client.post(reverse('logout'))
        response, code, notify = self.request_code('01755500079')
        self.assertRedirects(response, reverse('password_reset_code'))
        notify.assert_not_called()
        admin = User.objects.create_superuser(phone_number='01755500078', password='Admin-pass-1')
        _r, _c, notify = self.request_code(admin.phone_number)
        notify.assert_not_called()

    def test_code_dies_after_wrong_tries_and_requests_are_limited(self):
        from accounts.views import RESET_CODE_TRIES, RESET_PER_PHONE
        self.client.post(reverse('logout'))
        _r, code, _n = self.request_code()
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(RESET_CODE_TRIES):
            self.client.post(reverse('password_reset_code'), {'code': wrong, 'password': 'New-pass-1', 'password2': 'New-pass-1'})
        self.client.post(reverse('password_reset_code'), {'code': code, 'password': 'New-pass-1', 'password2': 'New-pass-1'})
        self.user.refresh_from_db()
        self.assertFalse(self.user.check_password('New-pass-1'))
        for _ in range(RESET_PER_PHONE - 1):
            self.request_code()
        response, _c, notify = self.request_code()
        self.assertEqual(response.status_code, 429)
        notify.assert_not_called()

    def test_change_own_password(self):
        page = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn(reverse('password_change'), page)
        bad = self.client.post(reverse('password_change'), {'current': 'nope', 'password': 'New-pass-1', 'password2': 'New-pass-1'})
        self.assertContains(bad, 'এখনকার পাসওয়ার্ডটা মেলেনি')
        self.client.post(reverse('password_change'), {'current': 'Test-pass-123', 'password': 'New-pass-1', 'password2': 'New-pass-1'})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('New-pass-1'))
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)     # এই ব্রাউজারে লগইন থাকে

    def test_demo_password_cannot_change(self):
        from . import demo
        self.assertIn('/accounts/my-password/', demo.BLOCKED_PREFIXES)


class OrderPulseAndErrorReportTests(ShopTestMixin, TestCase):
    """ড্যাশবোর্ডে নতুন অর্ডারের নোটিফিকেশন, আর পাতা ক্র্যাশ করলে HQ-তে লেখা + মালিককে SMS।"""

    def setUp(self):
        self.user, self.shop = self.make_shop(phone='01755500081', slug='pulseshop')

    def test_pulse_reports_only_new_customer_orders(self):
        from .models import Customer, Order
        customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01712345678', address='x')
        first = Order.objects.create(shop=self.shop, customer=customer, total_amount=500, source='storefront')
        data = self.client.get(reverse('order_pulse')).json()
        self.assertEqual((data['latest'], data['new']), (first.id, []))            # প্রথমবার: শুধু এখন কোথায় আছি
        Order.objects.create(shop=self.shop, customer=customer, total_amount=100, source='pos')     # নিজের বিক্রি — খবর না
        second = Order.objects.create(shop=self.shop, customer=customer, total_amount=1220, source='storefront')
        data = self.client.get(reverse('order_pulse'), {'after': first.id}).json()
        self.assertEqual([o['id'] for o in data['new']], [second.id])
        self.assertEqual(data['new'][0]['total'], '১,২২০')
        self.assertEqual(data['pending'], 2)
        self.assertEqual(self.client.get(reverse('order_pulse'), {'after': second.id}).json()['new'], [])
        self.assertIn('id="opBox"', self.client.get(reverse('dashboard')).content.decode())

    def test_crash_is_recorded_once_and_owner_is_texted(self):
        from .models import ErrorEvent
        admin = User.objects.create_superuser(phone_number='01755500082', password='Admin-pass-1')
        client = Client(raise_request_exception=False)
        client.force_login(self.user)
        with mock.patch('store.views.Product.objects.filter', side_effect=ValueError('ভাঙা')), \
                mock.patch('store.sms.notify') as notify:
            self.assertEqual(client.get(reverse('product_list')).status_code, 500)
            self.assertEqual(client.get(reverse('product_list')).status_code, 500)
        event = ErrorEvent.objects.get()
        self.assertEqual((event.kind, event.count, event.path), ('ValueError', 2, reverse('product_list')))
        self.assertIn('views.py', event.where)
        self.assertEqual(notify.call_count, 1)                                    # দুবার ভাঙলেও একটাই SMS
        self.assertEqual(notify.call_args.args[0], admin.phone_number)
        self.assertEqual(client.get('/no-such-page/').status_code, 404)           # 404 ত্রুটি না
        self.assertEqual(ErrorEvent.objects.count(), 1)
        client.force_login(admin)
        page = client.get(reverse('hq_errors'))
        self.assertContains(page, 'ValueError')
        client.post(reverse('hq_errors'), {'event_id': event.pk, 'action': 'resolve'})
        self.assertNotContains(client.get(reverse('hq_errors')), 'ValueError')


class OrderEditItemsTests(ShopTestMixin, TestCase):
    """অর্ডার এডিটে প্রোডাক্ট যোগ-বাদ আর পরিমাণ বদল — স্টক ঠিক থাকে, স্টকের খাতায় লেখা হয়।"""

    def setUp(self):
        from .models import Customer, Order, OrderItem, Product, ProductVariant
        self.user, self.shop = self.make_shop(phone='01755500091', slug='editshop')
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('500'), stock_quantity=8)
        self.pant = Product.objects.create(shop=self.shop, name='প্যান্ট', price=Decimal('900'), stock_quantity=0,
                                           has_variants=True)
        self.size = ProductVariant.objects.create(product=self.pant, name='32', stock_quantity=3)
        self.pant.stock_quantity = 3
        self.pant.save()
        customer = Customer.objects.create(shop=self.shop, name='ক', phone='01712345678', address='ঢাকা')
        self.order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('1060'),
                                          delivery_charge=60, source='storefront')
        self.item = OrderItem.objects.create(order=self.order, product=self.shirt, quantity=2, price=Decimal('500'))
        self.url = reverse('order_edit', args=[self.order.id])

    def post(self, **extra):
        data = {'customer_name': 'ক', 'customer_phone': '01712345678', 'customer_address': 'ঢাকা',
                f'item_qty_{self.item.id}': '2', f'item_price_{self.item.id}': '500',
                'delivery_charge': '60', 'discount': '0'}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_change_qty_add_variant_and_remove(self):
        from .models import StockMovement
        page = self.client.get(self.url).content.decode()
        self.assertIn('প্যান্ট (32)', page)
        self.post(**{f'item_qty_{self.item.id}': '3', 'new_product[]': [str(-self.size.id)], 'new_qty[]': ['2'],
                     'new_price[]': ['850']})
        self.order.refresh_from_db()
        self.shirt.refresh_from_db()
        self.size.refresh_from_db()
        self.assertEqual(self.order.total_amount, Decimal('3260'))       # 3×500 + 2×850 + 60
        self.assertEqual((self.shirt.stock_quantity, self.size.stock_quantity), (7, 1))
        self.assertEqual(StockMovement.objects.filter(order=self.order, reason='order_edit').count(), 2)
        self.post(**{f'item_qty_{self.item.id}': '0',
                     f'item_qty_{self.order.items.get(variant=self.size).id}': '2',
                     f'item_price_{self.order.items.get(variant=self.size).id}': '850'})
        self.order.refresh_from_db()
        self.shirt.refresh_from_db()
        self.assertEqual(self.order.items.count(), 1)
        self.assertEqual(self.shirt.stock_quantity, 10)
        self.assertEqual(self.order.total_amount, Decimal('1760'))

    def test_cannot_take_more_than_stock_or_empty_the_order(self):
        self.post(**{f'item_qty_{self.item.id}': '11'})
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 8)
        self.post(**{f'item_qty_{self.item.id}': '0'})
        self.assertEqual(self.order.items.count(), 1)
        self.post(**{f'item_qty_{self.item.id}': '-1'})
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 2)

    def test_locked_after_courier_or_for_pos(self):
        from .models import Order
        Order.objects.filter(pk=self.order.pk).update(steadfast_tracking_code='SF1')
        self.assertContains(self.client.get(self.url), 'কুরিয়ারে বুক হয়ে গেছে')
        self.post(**{f'item_qty_{self.item.id}': '5'})
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 2)

    def test_online_paid_total_cannot_drop_below_paid(self):
        from .models import Order
        Order.objects.filter(pk=self.order.pk).update(online_payment_status=Order.ONLINE_PAID,
                                                     advance_paid=Decimal('1060'))
        self.post(**{f'item_qty_{self.item.id}': '1'})
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 2)


class CustomerRefundTests(ShopTestMixin, TestCase):
    """অনলাইনে টাকা দেওয়া অর্ডার বাতিল হলে কাস্টমারকে টাকা ফেরত: নিজে দেওয়া, বা SellPunch থেকে পাঠানো।"""

    def setUp(self):
        from .models import Customer, Order, Shop, StorefrontPayment
        self.user, self.shop = self.make_shop(phone='01755500101', slug='refundshop')
        Shop.objects.filter(pk=self.shop.pk).update(payout_method='bKash', payout_account='01755500101')
        customer = Customer.objects.create(shop=self.shop, name='ক', phone='01712345678', address='x')
        self.order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('1000'),
                                          source='storefront', status='Cancelled', advance_paid=Decimal('1000'),
                                          online_payment_status=Order.ONLINE_PAID, stock_returned=True)
        StorefrontPayment.objects.create(
            shop=self.shop, order=self.order, kind='full', amount=Decimal('1000'), fee_percent=Decimal('2.5'),
            fee_amount=Decimal('25'), net_amount=Decimal('975'), invoice_number='SF-R-1', status='Completed',
            completed_at=timezone.now() - timedelta(days=10))
        self.url = reverse('order_refund', args=[self.order.id])

    def test_platform_refund_takes_from_balance_and_hq_finishes_it(self):
        from . import shop_payments
        from .models import CustomerRefund
        self.assertEqual(len(shop_payments.refunds_waiting(self.shop)), 1)
        self.assertIn('টাকা ফেরত বাকি', self.client.get(reverse('online_money')).content.decode())
        self.assertIn('কাস্টমারকে টাকা ফেরত', self.client.get(reverse('order_edit', args=[self.order.id])).content.decode())
        # জমায় আছে ৳৯৭৫ — ৳১০০০ পাঠানো যায় না
        self.client.post(self.url, {'amount': '1000', 'way': 'platform', 'method': 'bKash', 'account': '01712345678'})
        self.assertFalse(CustomerRefund.objects.exists())
        self.client.post(self.url, {'amount': '975', 'way': 'platform', 'method': 'bKash', 'account': '01712345678'})
        refund = CustomerRefund.objects.get()
        self.assertEqual((refund.status, refund.account), ('pending', '01712345678'))
        summary = shop_payments.balance_summary(self.shop)
        self.assertEqual((summary['available'], summary['due']), (0, 0))
        admin = User.objects.create_superuser(phone_number='01755500102', password='Admin-pass-1')
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse('master_settlements')), 'কাস্টমারকে টাকা ফেরত (১)'.replace('১', '1'))
        with mock.patch('store.sms.notify') as notify:
            self.client.post(reverse('master_settlements'), {'action': 'refund_done', 'refund_id': refund.pk,
                                                             'reference': 'TRX9'})
        refund.refresh_from_db()
        self.assertEqual((refund.status, refund.reference), ('done', 'TRX9'))
        self.assertEqual(notify.call_args_list[0].args[0], '01712345678')
        # ৳২৫ বাকি — সেটা দোকান নিজে দিল
        self.client.force_login(self.user)
        self.client.post(self.url, {'amount': '25', 'way': 'seller', 'reference': 'নগদে'})
        self.assertEqual(shop_payments.refundable(self.order), 0)
        self.assertEqual(shop_payments.refunds_waiting(self.shop), [])

    def test_rejected_platform_refund_returns_money(self):
        from . import shop_payments
        from .models import CustomerRefund
        self.client.post(self.url, {'amount': '500', 'way': 'platform', 'method': 'Nagad', 'account': '01712345678'})
        refund = CustomerRefund.objects.get()
        with mock.patch('store.sms.notify'):
            self.assertEqual(shop_payments.reject_refund(refund.pk, 'নম্বর ভুল'), 1)
        self.assertEqual(shop_payments.balance_summary(self.shop)['available'], Decimal('975'))
        self.assertEqual(shop_payments.refundable(self.order), Decimal('1000'))
        self.order.refresh_from_db()
        self.assertEqual(self.order.advance_paid, Decimal('1000'))

    def test_staff_without_settings_cannot_refund(self):
        from .models import CustomerRefund, StaffProfile
        staff = User.objects.create_user(phone_number='01755500103', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_orders=True)
        self.client.force_login(staff)
        self.client.post(self.url, {'amount': '100', 'way': 'seller'})
        self.assertFalse(CustomerRefund.objects.exists())


class WeightBarcodeStockTests(ShopTestMixin, TestCase):
    """ওজনে বিক্রি (কেজি/লিটার), এক প্রোডাক্টে অনেক বারকোড, কম স্টকের সীমা আর স্টকের হিসাবের পাতা।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(phone='01755500093', slug='weightshop')
        self.sugar = Product.objects.create(shop=self.shop, name='চিনি', price=Decimal('120'), cost_price=100,
                                            stock_quantity=10, unit='kg', barcode='5550001')
        self.soap = Product.objects.create(shop=self.shop, name='সাবান', price=Decimal('50'), stock_quantity=20)

    def sell(self, items):
        return self.client.post(reverse('pos_checkout'), content_type='application/json', data=json.dumps(
            {'items': items, 'payments': [{'method': 'cash', 'amount': 0, 'full': True}]}))

    def product_post(self, **extra):
        data = {'name': 'চাল', 'price': '70', 'cost_price': '60', 'unit': 'kg', 'stock_quantity': '25.5',
                'low_stock_at': '5', 'barcode': '', 'extra_barcodes': '', 'is_active': 'on'}
        data.update(extra)
        return data

    def test_units_helpers(self):
        from . import units
        self.assertEqual(units.parse('১.৫', 'kg'), Decimal('1.5'))
        self.assertEqual(units.parse('2', 'pcs'), Decimal('2'))
        with self.assertRaises(units.QtyError):
            units.parse('1.5', 'pcs')
        with self.assertRaises(units.QtyError):
            units.parse('0', 'kg')
        self.assertEqual(units.show(Decimal('1.500'), 'kg'), '১.৫ কেজি')
        self.assertEqual(units.show(3, 'pcs'), '৩টা')
        self.assertEqual(units.num(Decimal('2.000')), 2)
        self.assertTrue(units.fits(Decimal('1.25'), 'litre'))
        self.assertFalse(units.fits(Decimal('1.25'), 'pcs'))
        self.assertEqual(units.money(Decimal('120') * Decimal('0.333')), Decimal('39.96'))

    def test_pos_sells_by_weight_and_pcs_rejects_fraction(self):
        from .models import OrderItem, StockMovement
        data = self.sell([{'id': self.sugar.id, 'qty': 1.5}, {'id': self.soap.id, 'qty': 2}]).json()
        self.assertTrue(data['success'], data)
        self.assertEqual(data['sale']['total'], 280)                       # ১.৫ × ১২০ + ২ × ৫০
        self.sugar.refresh_from_db()
        self.assertEqual(self.sugar.stock_quantity, Decimal('8.5'))
        self.assertEqual(self.sugar.stock_label, '৮.৫ কেজি')
        self.assertEqual(OrderItem.objects.get(product=self.sugar).quantity, Decimal('1.5'))
        move = StockMovement.objects.get(product=self.sugar, reason='pos_sale')
        self.assertEqual((move.change, move.stock_after), (Decimal('-1.5'), Decimal('8.5')))
        bad = self.sell([{'id': self.soap.id, 'qty': 1.5}])
        self.assertEqual(bad.status_code, 400)
        self.assertIn('পূর্ণ সংখ্যা', bad.json()['error'])
        too_much = self.sell([{'id': self.sugar.id, 'qty': 9}])
        self.assertIn('৮.৫ কেজি', too_much.json()['error'])
        screen = self.client.get(reverse('pos')).content.decode()
        self.assertIn('id="m-weight"', screen)

    def test_extra_barcodes_from_form_and_pos_lookup(self):
        from .models import Product, ProductBarcode
        response = self.client.post(reverse('add_product'), self.product_post(
            extra_barcodes='৮৯০১১১\n890222, 890222'))
        self.assertRedirects(response, reverse('product_list'))
        rice = Product.objects.get(name='চাল')
        self.assertEqual((rice.unit, rice.stock_quantity, rice.low_stock_at), ('kg', Decimal('25.5'), 5))
        self.assertEqual(sorted(rice.extra_barcodes.values_list('code', flat=True)), ['890111', '890222'])
        hit = self.client.post(reverse('barcode_lookup'), content_type='application/json',
                               data=json.dumps({'barcode': '890222'})).json()
        self.assertEqual((hit['hit'], hit['product']['unit']), (rice.id, 'kg'))
        self.assertIn('890111', hit['product']['codes'])
        # অন্য প্রোডাক্টের বাড়তি বারকোড বা মূল বারকোড আবার দেওয়া যায় না
        clash = self.client.post(reverse('add_product'), self.product_post(name='আটা', extra_barcodes='890111'))
        self.assertEqual(clash.status_code, 200)
        self.assertContains(clash, 'আগে থেকেই')
        clash = self.client.post(reverse('add_product'), self.product_post(name='আটা', barcode='890111'))
        self.assertContains(clash, 'আগে থেকেই')
        # এডিটে একটা সরালে মুছে যায়
        self.client.post(reverse('edit_product', args=[rice.id]), self.product_post(extra_barcodes='890222'))
        self.assertEqual(list(ProductBarcode.objects.filter(product=rice).values_list('code', flat=True)), ['890222'])
        found = self.client.get(reverse('product_list'), {'q': '890222'}).content.decode()
        self.assertIn('চাল', found)

    def test_product_form_page_and_whole_number_rule(self):
        page = self.client.get(reverse('add_product')).content.decode()
        for text in ('কীভাবে বিক্রি হয়', 'কেজি', 'কত থাকলে সতর্ক করবে', 'আরও বারকোড', 'সেভ করে আরেকটা'):
            self.assertIn(text, page)
        bad = self.client.post(reverse('add_product'), self.product_post(unit='pcs', stock_quantity='2.5'))
        self.assertContains(bad, 'পূর্ণ সংখ্যায়')
        again = self.client.post(reverse('add_product'), self.product_post(name='ডাল', next='another'))
        self.assertRedirects(again, reverse('add_product'))
        edit = self.client.get(reverse('edit_product', args=[self.sugar.id])).content.decode()
        self.assertIn('স্টকের হিসাব', edit)
        self.assertRegex(edit, r'value="kg"[^>]*checked')

    def test_low_stock_threshold(self):
        from . import dashboard
        from .models import Product
        self.sugar.stock_quantity, self.sugar.low_stock_at = Decimal('2.5'), 3
        self.sugar.save()
        quiet = Product.objects.create(shop=self.shop, name='চুপ', price=1, stock_quantity=1, low_stock_at=0)
        gone = Product.objects.create(shop=self.shop, name='শেষ', price=1, stock_quantity=0, low_stock_at=0)
        alerts = dashboard.stock_alerts(self.shop)
        names = {p.name for p in alerts['items']}
        self.assertEqual(names, {'চিনি', 'শেষ'})
        self.assertEqual((alerts['count'], alerts['out']), (2, 1))
        self.assertTrue(self.sugar.is_low_stock and gone.is_low_stock)
        self.assertFalse(quiet.is_low_stock or self.soap.is_low_stock)
        page = self.client.get(reverse('product_list'), {'status': 'low'}).content.decode()
        self.assertIn('চিনি', page)
        self.assertNotIn('সাবান', page)
        self.assertIn('২.৫ কেজি', page)

    def test_stock_history_page(self):
        from .models import StockMovement
        self.sell([{'id': self.sugar.id, 'qty': 2}])
        self.sell([{'id': self.soap.id, 'qty': 3}])
        page = self.client.get(reverse('stock_history')).content.decode()
        self.assertIn('POS-এ বিক্রি', page)
        self.assertIn('−২ কেজি', page)
        self.assertIn('−৩টা', page)
        only = self.client.get(reverse('stock_history'), {'product': self.soap.id}).content.decode()
        self.assertIn('সাবান', only)
        self.assertNotIn('−২ কেজি', only)
        self.assertEqual(StockMovement.objects.filter(shop=self.shop).count(), 2)
        nothing = self.client.get(reverse('stock_history'), {'reason': 'purchase'}).content.decode()
        self.assertIn('এই বাছাইয়ে কোনো বদল নেই', nothing)

    def test_delete_keeps_sold_product_and_manual_order_by_weight(self):
        from .models import Order, Product
        response = self.client.post(reverse('order_create'), {
            'customer_name': 'রহিম', 'customer_phone': '01712345670', 'customer_address': 'মিরপুর, ঢাকা',
            'product[]': [str(self.sugar.id)], 'price[]': ['120'], 'quantity[]': ['2.5'],
            'delivery_charge': '60', 'discount': '0', 'payment_method': 'COD'})
        self.assertRedirects(response, reverse('order_list'))
        order = Order.objects.latest('id')
        self.assertEqual(order.total_amount, Decimal('360'))
        self.sugar.refresh_from_db()
        self.assertEqual(self.sugar.stock_quantity, Decimal('7.5'))
        bad = self.client.post(reverse('order_create'), {
            'customer_name': 'করিম', 'customer_phone': '01712345671', 'customer_address': 'ঢাকা',
            'product[]': [str(self.soap.id)], 'price[]': ['50'], 'quantity[]': ['1.5'],
            'delivery_charge': '0', 'discount': '0', 'payment_method': 'COD'})
        self.assertEqual(bad.status_code, 200)
        self.assertContains(bad, 'পূর্ণ সংখ্যায়')
        self.assertContains(bad, 'value="করিম"')                          # লেখা হারায় না
        # বিক্রি হওয়া প্রোডাক্ট "মুছলে" শুধু বন্ধ হয়
        self.client.post(reverse('delete_product', args=[self.sugar.id]))
        self.sugar.refresh_from_db()
        self.assertFalse(self.sugar.is_active)
        self.assertEqual(order.items.count(), 1)
        self.client.post(reverse('delete_product', args=[self.soap.id]))
        self.assertFalse(Product.objects.filter(pk=self.soap.id).exists())

    def test_purchase_by_weight(self):
        from .models import Purchase
        response = self.client.post(reverse('purchase_new'), {
            'item_key[]': [str(self.sugar.id)], 'item_qty[]': ['২.৫'], 'item_cost[]': ['110'],
            'supplier': '', 'purchased_on': ''})
        purchase = Purchase.objects.get()
        self.assertRedirects(response, reverse('purchase_detail', args=[purchase.id]))
        self.assertEqual(purchase.total_amount, Decimal('275'))
        self.sugar.refresh_from_db()
        self.assertEqual(self.sugar.stock_quantity, Decimal('12.5'))
        bad = self.client.post(reverse('purchase_new'), {
            'item_key[]': [str(self.soap.id)], 'item_qty[]': ['1.5'], 'item_cost[]': ['40'],
            'supplier': '', 'purchased_on': ''})
        self.assertContains(bad, 'পূর্ণ সংখ্যায়')


class BanglaPagesAndStaffSafetyTests(ShopTestMixin, TestCase):
    """স্টাফ, কাস্টমার, বিল, বারকোড প্রিন্ট আর ইনভয়েস বাংলায়; স্টাফ টাকা কোথায় যাবে বদলাতে বা টাকা তুলতে পারে না।"""

    def setUp(self):
        from .models import Customer, Order, OrderItem, Product
        self.user, self.shop = self.make_shop(phone='01755500094', slug='banglashop')
        self.rice = Product.objects.create(shop=self.shop, name='চাল', price=Decimal('70'), stock_quantity=50, unit='kg')
        customer = Customer.objects.create(shop=self.shop, name='রহিম', phone='01712345679', address='মিরপুর')
        self.order = Order.objects.create(shop=self.shop, customer=customer, total_amount=Decimal('235'),
                                          delivery_charge=Decimal('60'), discount=Decimal('0'), advance_paid=Decimal('60'),
                                          source='storefront')
        OrderItem.objects.create(order=self.order, product=self.rice, quantity=Decimal('2.5'), price=Decimal('70'))

    def test_pages_are_in_bangla(self):
        for name, words in (('staff_list', ['এখনো কোনো স্টাফ নেই', 'নতুন স্টাফ']),
                            ('add_staff', ['কী কী করতে পারবে', 'শুধু আপনি (মালিক)', 'স্টাফ অ্যাকাউন্ট তৈরি করুন']),
                            ('customer_list', ['নাম বা মোবাইল নম্বর দিয়ে খুঁজুন', 'মোট কেনা']),
                            ('barcode_print', ['বারকোড স্টিকার প্রিন্ট', 'সব বাছুন'])):
            html = self.client.get(reverse(name)).content.decode()
            for word in words:
                self.assertIn(word, html, name)
        for english in ('Staff Management', 'Customer Database', 'Barcode Sticker Print', 'Add New Staff'):
            self.assertNotIn(english, self.client.get(reverse('staff_list')).content.decode())
        found = self.client.get(reverse('customer_list'), {'q': '০১৭১২৩৪৫৬৭৯'}).content.decode()
        self.assertIn('রহিম', found)

    def test_invoice_math_and_language(self):
        html = self.client.get(reverse('invoice', args=[self.order.id])).content.decode()
        self.assertIn('ইনভয়েস', html)
        self.assertIn('২.৫ কেজি', html)
        self.assertIn('৳১৭৫', html)                          # ২.৫ × ৭০
        self.assertIn('পরিশোধ করা হয়েছে', html)
        self.assertIn('ডেলিভারির সময় দিতে হবে: ৳১৭৫', html)
        self.assertNotIn('Cash on Delivery', html)
        self.shop.storefront_language = 'en'
        self.shop.save()
        html = self.client.get(reverse('invoice', args=[self.order.id])).content.decode()
        self.assertIn('To pay on delivery: ৳175', html)
        self.assertIn('2.5 kg', html)

    def test_staff_cannot_touch_payout_or_withdraw_and_can_be_switched_off(self):
        from .models import StaffProfile
        self.shop.payout_method, self.shop.payout_account = 'bkash', '01711111111'
        self.shop.save()
        response = self.client.post(reverse('add_staff'), {'name': 'করিম', 'phone': '01812345678', 'password': 'secret12',
                                                           'can_manage_settings': 'on'})
        self.assertRedirects(response, reverse('staff_list'))
        staff = StaffProfile.objects.get(shop=self.shop)
        self.assertFalse(staff.can_manage_settings)              # ফর্মে নেই — সেটিংস শুধু মালিকের
        # পুরোনো কোনো স্টাফের সেটিংসের অনুমতি থেকে গেলেও টাকা কোথায় যাবে বা টাকা তোলা — পারে না
        staff.can_manage_settings = True
        staff.save()
        self.client.force_login(staff.user)
        self.client.post(reverse('website_settings'), {'section': 'payment', 'payment_rule': self.shop.payment_rule,
                                                       'payout_method': 'nagad', 'payout_account': '01999999999',
                                                       'payout_account_name': 'চোর'})
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.payout_method, self.shop.payout_account), ('bkash', '01711111111'))
        response = self.client.post(reverse('settlement_request'), {'amount': '1000'}, follow=True)
        self.assertContains(response, 'শুধু দোকানের মালিক')
        page = self.client.get(reverse('order_list'), follow=True).content.decode()
        self.assertIn('খোলার অনুমতি আপনার নেই', page)
        # মালিক বন্ধ করলে আর ঢুকতে পারে না, আর সীমায় ধরা হয় না
        self.client.force_login(self.user)
        self.client.post(reverse('edit_staff', args=[staff.id]), {'name': 'করিম', 'phone': '01812345678', 'password': ''})
        staff.user.refresh_from_db()
        self.assertFalse(staff.user.is_active)
        from .plans import can_add_staff
        self.assertTrue(can_add_staff(self.shop))
        self.assertIn('বন্ধ — লগইন করতে পারে না', self.client.get(reverse('staff_list')).content.decode())


class OfflinePOSTests(ShopTestMixin, TestCase):
    """নেট ছাড়া POS: পরে জমা হওয়া বিক্রি, দুবার না হওয়া, মাইনাস স্টক, service worker আর manifest।"""

    def setUp(self):
        from .models import Product
        self.user, self.shop = self.make_shop(phone='01755500095', slug='offlineshop')
        self.tea = Product.objects.create(shop=self.shop, name='চা পাতা', price=Decimal('100'), cost_price=80,
                                          stock_quantity=2)
        self.sugar = Product.objects.create(shop=self.shop, name='চিনি', price=Decimal('120'), stock_quantity=10,
                                            unit='kg')

    def offline_sale(self, ref='off-1', items=None, at=None, cashier=None, number='AB-1', **extra):
        body = {'ref': ref, 'items': items or [{'id': self.tea.id, 'qty': 3, 'price': 90}],
                'payments': [{'method': 'cash', 'amount': 0, 'full': True}],
                'offline': {'at': at or (timezone.now() - timedelta(hours=2)).isoformat(), 'number': number,
                            'cashier': cashier if cashier is not None else self.user.id}}
        body.update(extra)
        return self.client.post(reverse('pos_checkout'), content_type='application/json', data=json.dumps(body))

    def test_offline_sale_keeps_device_price_time_and_allows_minus_stock(self):
        from .models import Order, SalePayment, StockMovement
        at = timezone.now() - timedelta(hours=2)
        data = self.offline_sale(at=at.isoformat()).json()
        self.assertTrue(data['success'], data)
        self.assertTrue(data['created'])
        self.assertIn('synced_at', data['sale'])
        self.assertEqual(data['sale']['offline_bill'], 'AB-1')
        order = Order.objects.get(pk=data['sale']['id'])
        self.assertEqual(order.total_amount, Decimal('270'))           # ডিভাইসের দাম ৯০ × ৩
        self.assertEqual(order.offline_bill, 'AB-1')
        self.assertAlmostEqual(order.created_at.timestamp(), at.timestamp(), delta=1)
        self.assertIn('অফলাইনে বিক্রি (বিল AB-1)', order.note)
        self.tea.refresh_from_db()
        self.assertEqual(self.tea.stock_quantity, Decimal('-1'))         # স্টক ২, বিক্রি ৩
        self.assertEqual(self.tea.stock_label, '−১টা')
        move = StockMovement.objects.get(order=order)
        self.assertEqual((move.note, move.created_at.replace(microsecond=0)), ('অফলাইন বিল AB-1', order.created_at.replace(microsecond=0)))
        self.assertEqual(SalePayment.objects.get(order=order).created_at.replace(microsecond=0),
                         order.created_at.replace(microsecond=0))
        # একই বিল আবার পাঠালে আগেরটাই, দুবার না
        again = self.offline_sale().json()
        self.assertEqual((again['created'], again['sale']['id']), (False, order.id))
        self.assertEqual(Order.objects.filter(shop=self.shop, source='pos').count(), 1)
        # অনলাইনে একই কাজ আটকায় (স্টক নেই)
        online = self.client.post(reverse('pos_checkout'), content_type='application/json', data=json.dumps(
            {'ref': 'on-1', 'items': [{'id': self.tea.id, 'qty': 1}], 'payments': [{'method': 'cash', 'amount': 0, 'full': True}]}))
        self.assertEqual(online.status_code, 400)
        # খোঁজায় অফলাইনের বিল নম্বর
        found = self.client.get(reverse('pos_sales'), {'q': 'ab-1'}).json()
        self.assertEqual([s['id'] for s in found['sales']], [order.id])
        receipt = self.client.get(reverse('pos_receipt', args=[order.id])).content.decode()
        self.assertIn('অফলাইন বিল', receipt)

    def test_offline_rules_for_cashier_time_and_closed_products(self):
        from .models import Order, StaffProfile
        staff_user = User.objects.create_user(phone_number='01855500095', password='x-pass-12345', name='কাশেম')
        StaffProfile.objects.create(shop=self.shop, user=staff_user, can_use_pos=True)
        stranger = User.objects.create_user(phone_number='01955500095', password='x-pass-12345')
        self.tea.is_active = False
        self.tea.save()
        future = (timezone.now() + timedelta(days=3)).isoformat()
        data = self.offline_sale(ref='off-2', at=future, cashier=staff_user.id).json()
        self.assertTrue(data['success'], data)                         # পরে বন্ধ করা প্রোডাক্টও নেয়
        order = Order.objects.get(pk=data['sale']['id'])
        self.assertEqual(order.served_by, staff_user)
        self.assertLessEqual(order.created_at, timezone.now())
        old = (timezone.now() - timedelta(days=400)).isoformat()
        data = self.offline_sale(ref='off-3', at=old, cashier=stranger.id,
                                 items=[{'id': self.sugar.id, 'qty': 1.5, 'price': 120}]).json()
        order = Order.objects.get(pk=data['sale']['id'])
        self.assertEqual(order.served_by, self.user)                    # অন্য দোকানের লোক না
        self.assertIn('ডিভাইসের সময় ভুল', order.note)
        self.assertGreater(order.created_at, timezone.now() - timedelta(minutes=5))
        self.assertEqual(order.total_amount, Decimal('180'))
        # দাম বদলেছে — নোটে লেখা থাকে
        self.sugar.price = Decimal('130')
        self.sugar.save()
        data = self.offline_sale(ref='off-4', items=[{'id': self.sugar.id, 'qty': 1, 'price': 120}]).json()
        # মালিকের দাম বদলানোর অনুমতি আছে, তাই নোট লাগে না; স্টাফ হলে লাগে
        self.client.force_login(staff_user)
        data = self.offline_sale(ref='off-5', items=[{'id': self.sugar.id, 'qty': 1, 'price': 120}]).json()
        self.assertIn('অফলাইনের দাম ৳120, এখন ৳130', Order.objects.get(pk=data['sale']['id']).note)
        gone = self.offline_sale(ref='off-6', items=[{'id': 99999, 'qty': 1, 'price': 1}])
        self.assertEqual(gone.status_code, 400)
        self.assertIn('মুছে ফেলা হয়েছে', gone.json()['error'])

    def test_catalog_ping_sw_manifest_and_page(self):
        from .models import Customer, Order
        customer = Customer.objects.create(shop=self.shop, name='বাকিওয়ালা', phone='01712340000')
        Order.objects.create(shop=self.shop, customer=customer, source='pos', status='Delivered',
                             total_amount=Decimal('500'), advance_paid=Decimal('200'))
        catalog = self.client.get(reverse('pos_catalog')).json()
        self.assertTrue(catalog['success'])
        self.assertEqual({p['name'] for p in catalog['products']}, {'চা পাতা', 'চিনি'})
        self.assertEqual(catalog['dueCustomers'], [{'phone': '01712340000', 'name': 'বাকিওয়ালা', 'due': 300}])
        self.assertEqual(self.client.get(reverse('pos_ping')).json()['shop'], self.shop.id)
        page = self.client.get(reverse('pos')).content.decode()
        for needle in ('id="net-pill"', 'id="m-offline"', 'data-app-install="auto"', reverse('webmanifest'),
                       reverse('app_sw'), '"dueCustomers"', '"generatedAt"', 'নেট না থাকলে কী চলে, কী চলে না'):
            self.assertIn(needle, page)
        self.client.logout()
        sw = self.client.get(reverse('app_sw'))
        self.assertEqual(sw.status_code, 200)
        self.assertIn('javascript', sw['Content-Type'])
        body = sw.content.decode()
        self.assertIn("const POS_URL = '/pos/'", body)
        self.assertNotIn('{%', body)
        manifest = json.loads(self.client.get(reverse('webmanifest')).content)
        self.assertEqual((manifest['start_url'], manifest['scope'], manifest['display']), ('/app/', '/', 'standalone'))
        # মেয়াদ শেষে ফ্রি প্যাকেজেও service worker নামে, POS চলে
        self.shop.subscription_plan = 'Free'
        self.shop.save()
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('app_sw')).status_code, 200)
        self.assertEqual(self.client.get(reverse('pos_sw')).status_code, 200)
        self.assertEqual(self.client.get(reverse('pos')).status_code, 200)
        self.client.logout()
        self.assertContains(self.client.get('/accounts/login/'), "caches.delete('sp-pos-pages')")

    def test_minus_stock_shows_and_can_be_saved_unchanged(self):
        from . import dashboard, pos as pos_module
        self.offline_sale(at=timezone.now().isoformat())
        self.tea.refresh_from_db()
        alerts = dashboard.stock_alerts(self.shop)
        self.assertEqual(alerts['minus'], 1)
        listing = self.client.get(reverse('product_list'), {'status': 'minus'}).content.decode()
        self.assertIn('চা পাতা', listing)
        self.assertIn('মাইনাস −১টা', listing)
        self.assertNotIn('চিনি', listing)
        home = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('স্টক মাইনাসে', home)
        form = {'name': 'চা পাতা', 'price': '100', 'cost_price': '80', 'unit': 'pcs', 'stock_quantity': '-1',
                'low_stock_at': '5', 'barcode': self.tea.barcode, 'extra_barcodes': '', 'is_active': 'on'}
        response = self.client.post(reverse('edit_product', args=[self.tea.id]), {**form, 'price': '105'})
        self.assertRedirects(response, reverse('product_list'))
        self.tea.refresh_from_db()
        self.assertEqual((self.tea.price, self.tea.stock_quantity), (Decimal('105'), Decimal('-1')))
        bad = self.client.post(reverse('edit_product', args=[self.tea.id]), {**form, 'stock_quantity': '-5'})
        self.assertContains(bad, 'স্টক মাইনাস লেখা যায় না')
        summary = pos_module.day_summary(self.shop, timezone.localdate())
        self.assertEqual(summary['offline_count'], 1)


class AppInstallTests(ShopTestMixin, TestCase):
    """পুরো সাইট এক অ্যাপ (store/views_app.py): manifest, /sw.js, /app/, হোমপেজের "অ্যাপ ডাউনলোড"।"""

    def setUp(self):
        self.user, self.shop = self.make_shop()

    def test_one_manifest_for_the_whole_site(self):
        from django.contrib.staticfiles import finders
        response = self.client.get(reverse('webmanifest'))
        self.assertEqual(response['Content-Type'], 'application/manifest+json')
        data = json.loads(response.content)
        # আগের POS অ্যাপের id রাখা — যাদের ফোনে সেটা আছে, ব্রাউজার নিজেই পুরো অ্যাপে বদলে নেয়
        self.assertEqual((data['id'], data['start_url'], data['scope'], data['display']), ('/pos/', '/app/', '/', 'standalone'))
        self.assertEqual(json.loads(self.client.get(reverse('pos_manifest')).content), data)
        self.assertEqual({i['purpose'] for i in data['icons']}, {'any', 'maskable'})
        for item in data['icons'] + data['screenshots']:
            self.assertTrue(finders.find(item['src'].replace('/static/', '', 1)), item['src'])
        self.assertEqual({s['form_factor'] for s in data['screenshots']}, {'narrow', 'wide'})
        for shortcut in data['shortcuts']:
            self.assertEqual(self.client.get(shortcut['url']).status_code, 200, shortcut['url'])
        link = f'<link rel="manifest" href="{reverse("webmanifest")}">'
        pages = [reverse('dashboard'), reverse('pos'), reverse('order_list')]
        for url in pages:
            self.assertContains(self.client.get(url), link, msg_prefix=url)
        self.client.logout()
        for url in ['/', reverse('landing_page_en'), reverse('login'), reverse('signup'), reverse('privacy_policy')]:
            self.assertContains(self.client.get(url), link, msg_prefix=url)

    def test_service_worker_and_legacy_pos_worker(self):
        self.client.logout()
        sw = self.client.get(reverse('app_sw'))
        self.assertEqual((sw.status_code, sw['Cache-Control']), (200, 'no-cache'))
        body = sw.content.decode()
        for needle in ("const POS_URL = '/pos/'", "const APP_URL = '/app/'", "request.method !== 'GET'", 'offlinePage'):
            self.assertIn(needle, body)
        self.assertNotIn('{%', body)
        legacy = self.client.get(reverse('pos_sw'))
        self.assertEqual(legacy['Service-Worker-Allowed'], '/pos/')
        self.assertIn('self.registration.unregister()', legacy.content.decode())
        # লগইন, ড্যাশবোর্ড আর POS-এ service worker বসে; হোমপেজে না (সেখানে অকারণে কিছু নামে না)
        self.assertContains(self.client.get(reverse('login')), reverse('app_sw'))
        self.assertNotContains(self.client.get('/'), 'serviceWorker.register')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('dashboard')), reverse('app_sw'))
        # ফ্রি প্যাকেজেও service worker আর manifest নামে
        self.shop.subscription_plan = 'Free'
        self.shop.save()
        self.assertEqual(self.client.get(reverse('app_sw')).status_code, 200)
        self.assertEqual(self.client.get(reverse('webmanifest')).status_code, 200)

    def test_app_icon_opens_the_right_page(self):
        from .models import StaffProfile
        app = reverse('app_start')
        self.assertRedirects(self.client.get(app), reverse('dashboard'), fetch_redirect_response=False)
        self.client.cookies['sp_app'] = 'pos'          # অ্যাপে শেষবার POS-এ ছিলেন
        self.assertRedirects(self.client.get(app), reverse('pos'), fetch_redirect_response=False)
        self.client.cookies['sp_app'] = 'dash'
        self.assertRedirects(self.client.get(app), reverse('dashboard'), fetch_redirect_response=False)
        self.client.logout()
        self.assertRedirects(self.client.get(app), reverse('login'), fetch_redirect_response=False)
        # শুধু POS-এর অনুমতি থাকা স্টাফ: লগইনের পরেও সোজা POS-এ
        cashier = User.objects.create_user(phone_number='01722222222', password='Test-pass-123')
        StaffProfile.objects.create(user=cashier, shop=self.shop, can_use_pos=True)
        login = self.client.post(reverse('login'), {'username': '01722222222', 'password': 'Test-pass-123'})
        self.assertRedirects(login, reverse('pos'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(app), reverse('pos'), fetch_redirect_response=False)
        self.client.logout()
        manager = User.objects.create_user(phone_number='01733333333', password='Test-pass-123')
        StaffProfile.objects.create(user=manager, shop=self.shop, can_use_pos=True, can_manage_orders=True)
        self.client.force_login(manager)
        self.assertRedirects(self.client.get(app), reverse('dashboard'), fetch_redirect_response=False)
        no_pos = User.objects.create_user(phone_number='01744444444', password='Test-pass-123')
        StaffProfile.objects.create(user=no_pos, shop=self.shop, can_use_pos=False, can_manage_orders=True)
        self.client.force_login(no_pos)
        self.client.cookies['sp_app'] = 'pos'
        self.assertRedirects(self.client.get(app), reverse('dashboard'), fetch_redirect_response=False)
        boss = User.objects.create_superuser(phone_number='01755555555', password='Test-pass-123')
        self.client.force_login(boss)
        self.assertRedirects(self.client.get(app), reverse('master_dashboard'), fetch_redirect_response=False)

    def test_download_app_on_home_pages_dashboard_and_pos(self):
        dashboard = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('class="sb-link" data-app-install', dashboard)
        self.assertIn('id="spi"', dashboard)
        self.assertIn('id="app-back"', dashboard)
        self.assertIn('data-app-install="auto"', self.client.get(reverse('pos')).content.decode())
        self.client.logout()
        home = self.client.get('/').content.decode()
        for needle in ('<section id="app">', 'অ্যাপ ডাউনলোড করুন', 'href="#app"', 'id="spi"', 'Add to Home Screen',
                       'Install app', 'Open in Chrome', 'html.sp-standalone [data-app-install]'):
            self.assertIn(needle, home)
        english = self.client.get(reverse('landing_page_en')).content.decode()
        for needle in ('<section id="app">', 'Download the app', 'Install the SellPunch app', 'Add to Home Screen'):
            self.assertIn(needle, english)
        self.assertNotIn('SellPunch অ্যাপ বসান', english)

    def test_login_page_is_bangla_and_app_like(self):
        self.client.logout()
        login = self.client.get(reverse('login')).content.decode()
        for english in ('Login to Dashboard', 'Enter your password', 'Create Free Shop', '>Password<',
                        'Privacy Policy', 'Terms of Service', 'Made in Bangladesh'):
            self.assertNotIn(english, login)
        self.assertIn('@media (display-mode: standalone)', login)
        # লগইন থাকা অবস্থায় উপরের "ড্যাশবোর্ড" বাটন সত্যিই ড্যাশবোর্ডে যায় (আগে হোমপেজে যেত)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('privacy_policy')),
                            f'<a href="{reverse("dashboard")}" class="ss-btn-brand">')


class PublicNavTests(TestCase):
    def test_small_phones_get_a_short_signup_button(self):
        # ৩৬০–৪২০px ফোনে লম্বা "Try free for 30 days" মেনুর বোতামকে পর্দার বাইরে ঠেলে দিত
        for name, short in [('landing_page_en', 'Try free'), ('landing_page', None)]:
            html = self.client.get(reverse(name)).content.decode()
            if short:
                self.assertIn(f'<span class="cta-short">{short}</span>', html)
        self.assertIn('<span class="cta-short">Start free</span>', self.client.get(reverse('blog_index_en')).content.decode())
        self.assertIn('.cta-long{display:none}', self.client.get(reverse('landing_page_en')).content.decode())


class ProductTourTests(TestCase):
    """হোমপেজের অ্যানিমেটেড প্রোডাক্ট ট্যুর (store/tour.py, partials/landing_tour*.html) — বাংলা আর ইংরেজি।"""

    def _html(self, name):
        response = self.client.get(reverse(name))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_both_homepages_show_six_steps_and_six_scenes(self):
        for name, first, cta in [('landing_page', '১ মিনিটে ওয়েবসাইট', '৩০ দিন ফ্রি শুরু করুন'),
                                 ('landing_page_en', 'Website in 1 minute', 'Try it free for 30 days')]:
            html = self._html(name)
            self.assertIn('<section id="tour"', html)
            self.assertEqual(html.count('class="tr-step"'), 6)
            self.assertEqual(html.count('class="tr-sc '), 6)
            self.assertIn(first, html)
            self.assertIn(cta, html)
            # ট্যুর বসেছে ইন্টিগ্রেশনের সারির পরে, "কাদের জন্য"-র আগে
            self.assertLess(html.index('class="wrap strip-in"'), html.index('id="tour"'))
            self.assertLess(html.index('id="tour"'), html.index('<section id="who"'))
            # ছোট ড্যাশবোর্ডটা ছবি, স্ক্রিন রিডার পড়বে ধাপের লেখা
            self.assertIn('class="tr-cv no-side" aria-hidden="true"', html)

    def test_text_matches_the_shop_domain_and_trial(self):
        from . import tour
        bn = tour.text('bn', 'sellpunch.com', 30)
        en = tour.text('en', 'sellpunch.com', 30)
        self.assertEqual([s['n'] for s in bn['steps']], ['১', '২', '৩', '৪', '৫', '৬'])
        self.assertIn('yourshop.sellpunch.com', bn['steps'][0]['body'])
        self.assertEqual(bn['start'], '৩০ দিন ফ্রি শুরু করুন')
        self.assertEqual(en['start'], 'Try it free for 30 days')
        self.assertEqual(set(tour.UI['bn']), set(tour.UI['en']))
        self.assertEqual(len(bn['week']), 7)

    def test_english_tour_has_no_bangla_text(self):
        html = self._html('landing_page_en')
        start, end = html.index('<section id="tour"'), html.index('<section id="who"')
        part = re.sub(r'<script>.*?</script>', '', html[start:end], flags=re.S)
        part = re.sub(r'<style>.*?</style>', '', part, flags=re.S)
        self.assertIsNone(re.search(r'[ঀ-৲৴-৿]', part))


class FakeCloudflare:
    """store.domains._cf-এর জায়গায়: Cloudflare for SaaS-এর custom_hostnames API-র ছোট নকল।"""

    def __init__(self):
        self.hosts, self.calls, self.down = {}, [], False

    def __call__(self, method, path='', **kwargs):
        from store.domains import CloudflareError
        self.calls.append((method, path))
        if self.down:
            raise CloudflareError('Cloudflare-এর সাথে যোগাযোগ করা যায়নি, একটু পরে আবার চেষ্টা করুন।')
        if method == 'GET':
            name = kwargs['params']['hostname']
            return {'success': True, 'result': [h for h in self.hosts.values() if name in h['hostname']]}
        if method == 'POST':
            name = kwargs['json']['hostname']
            if name in self.hosts:
                return {'success': False, 'errors': [{'code': 1406, 'message': 'Duplicate custom hostname found.'}]}
            self.hosts[name] = {'id': f'id-{len(self.calls)}', 'hostname': name, 'status': 'pending',
                                'ssl': {'status': 'initializing'}, 'verification_errors': ['custom hostname does not CNAME to this zone.']}
            return {'success': True, 'result': self.hosts[name]}
        if method == 'DELETE':
            for name, item in list(self.hosts.items()):
                if path == f"/{item['id']}":
                    del self.hosts[name]
            return {'success': True, 'result': {}}
        raise AssertionError(method)

    def set(self, name, status, ssl):
        self.hosts[name].update({'status': status, 'ssl': {'status': ssl}, 'verification_errors': []})


@override_settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['*'], CLOUDFLARE_API_TOKEN='tok',
                   CLOUDFLARE_ZONE_ID='zone')
class CustomDomainCloudflareTests(ShopTestMixin, TestCase):
    """নিজের ডোমেইন, Cloudflare for SaaS দিয়ে: সেভেই যোগ, অবস্থা পড়া, সরালে মোছা, চালু হলে সব লিংক সেখানে, রোজ মিলিয়ে দেখা।"""

    def setUp(self):
        self.cf = FakeCloudflare()
        patches = [mock.patch('store.domains._cf', self.cf), mock.patch('store.domains._poke')]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.user, self.shop = self.make_shop(slug='rahim', subscription_plan='Premium',
                                              valid_until=timezone.localdate() + timedelta(days=20))

    def _save(self, domain):
        return self.client.post(reverse('website_settings'), {'section': 'domain', 'custom_domain': domain}, follow=True)

    def _tab(self):
        Shop.objects.filter(pk=self.shop.pk).update(custom_domain_checked_at=timezone.now() - timedelta(minutes=5))
        return self.client.get(reverse('website_settings') + '?tab=domain').content.decode()

    def test_save_check_and_go_live(self):
        page = self._save('www.rahimfashion.com').content.decode()
        self.assertIn('www.rahimfashion.com', self.cf.hosts)                  # সেভেই Cloudflare-এ যোগ
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.custom_domain_status, 'pending')
        for text in ['DNS এখনো মেলেনি', 'shops.sellpunch.com', '<code>www</code>', 'Redirect / Forwarding',
                     'does not CNAME to this zone', 'rahim.sellpunch.com ঠিকানায় চলবে']:
            self.assertIn(text, page)
        self.assertEqual(self.shop.storefront_url, 'https://rahim.sellpunch.com/')   # চালুর আগে সাবডোমেইনেই
        # CNAME মিলেছে, SSL বসছে
        self.cf.set('www.rahimfashion.com', 'active', 'pending_validation')
        response = self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'verify'}, follow=True)
        self.assertIn('DNS মিলেছে', response.content.decode())
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.custom_domain_status, 'dns_ok')
        self.assertIn('SSL বসছে', self._tab())
        # SSL তৈরি — ট্যাব খুললেই নতুন অবস্থা (মিনিটে একবার)
        self.cf.set('www.rahimfashion.com', 'active', 'active')
        page = self._tab()
        self.assertIn('www.rahimfashion.com চালু আছে', page)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.custom_domain_status, 'live')
        self.assertEqual(self.shop.storefront_url, 'https://www.rahimfashion.com/')
        self.assertEqual(self.shop.storefront_host_preview, 'www.rahimfashion.com')
        from . import order_flow
        from types import SimpleNamespace
        link = order_flow.track_link(self.shop, SimpleNamespace(id=5), short=True)
        self.assertTrue(link.startswith('www.rahimfashion.com/t/5-'), link)
        # HQ-তে হাতে চালুর কিছু নেই
        from . import domains
        self.assertFalse(domains.pending_for_master().exists())

    def test_change_and_remove_clean_up_cloudflare(self):
        self._save('www.rahimfashion.com')
        self._save('shop.rahim.com.bd')
        self.assertEqual(set(self.cf.hosts), {'shop.rahim.com.bd'})          # পুরনোটা মোছা, নতুনটা যোগ
        self.assertIn('<code>shop</code>', self._tab())                     # DNS-এর Name ঘরে কী লিখবেন
        self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'remove'})
        self.assertEqual(self.cf.hosts, {})
        self.shop.refresh_from_db()
        self.assertIsNone(self.shop.custom_domain)
        # দোকান মুছে ফেললেও Cloudflare থেকে মোছে
        self._save('www.rahimfashion.com')
        self.assertIn('www.rahimfashion.com', self.cf.hosts)
        Shop.objects.filter(pk=self.shop.pk).delete()
        self.assertEqual(self.cf.hosts, {})

    def test_same_domain_with_or_without_www_only_once(self):
        _other_user, other = self.make_shop(phone='01722222222', slug='karim', subscription_plan='Premium',
                                            valid_until=timezone.localdate() + timedelta(days=20))
        Shop.objects.filter(pk=other.pk).update(custom_domain='rahimfashion.com')
        self.client.force_login(self.user)
        page = self._save('www.rahimfashion.com').content.decode()
        self.assertIn('এই ডোমেইন আরেকটা দোকানে লাগানো আছে', page)
        self.shop.refresh_from_db()
        self.assertIsNone(self.shop.custom_domain)
        self.assertNotIn('www.rahimfashion.com', self.cf.hosts)

    def test_live_domain_takes_over_the_subdomain(self):
        Shop.objects.filter(pk=self.shop.pk).update(custom_domain='www.rahimfashion.com', custom_domain_status='live')
        moved = self.client.get('/product/5/?ref=fb', HTTP_HOST='rahim.sellpunch.com')
        self.assertEqual((moved.status_code, moved['Location']), (301, 'https://www.rahimfashion.com/product/5/?ref=fb'))
        # ৩০১ ব্রাউজার ১ ঘণ্টাই মনে রাখে — সেলার ডোমেইন সরালে আগের কাস্টমাররা আবার সাবডোমেইনে দোকান পায়
        self.assertEqual(moved['Cache-Control'], 'max-age=3600')
        self.assertEqual(self.client.get('/', HTTP_HOST='www.rahimfashion.com').status_code, 200)
        home = self.client.get('/', HTTP_HOST='www.rahimfashion.com').content.decode()
        self.assertIn('<link rel="canonical" href="http://www.rahimfashion.com/">', home)
        self.assertIn('Sitemap: http://www.rahimfashion.com/sitemap.xml',
                      self.client.get('/robots.txt', HTTP_HOST='www.rahimfashion.com').content.decode())
        # ছবি/স্ট্যাটিক আর POST সাবডোমেইনেই থাকে (খোলা চেকআউট ভাঙে না)
        self.assertNotEqual(self.client.get('/static/x.css', HTTP_HOST='rahim.sellpunch.com').status_code, 301)
        self.assertNotEqual(self.client.post('/place-order/', {}, HTTP_HOST='rahim.sellpunch.com').status_code, 301)
        # প্যাকেজ Basic হলে নিজের ডোমেইন বন্ধ, সাবডোমেইন আবার নিজেই চলে
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Basic')
        self.assertEqual(self.client.get('/', HTTP_HOST='rahim.sellpunch.com').status_code, 200)
        self.assertEqual(self.client.get('/', HTTP_HOST='www.rahimfashion.com')['Location'], 'https://rahim.sellpunch.com/')

    def test_daily_check_tells_the_seller(self):
        from . import domains
        self._save('www.rahimfashion.com')
        with mock.patch('store.sms.notify') as notify:
            self.cf.set('www.rahimfashion.com', 'active', 'active')
            self.assertEqual(domains.refresh_all()['live'], 1)
            self.assertIn('www.rahimfashion.com চালু হয়ে গেছে', notify.call_args[0][1])
            # SSL নবায়নের সময় pending হলেও চালু থাকে
            self.cf.set('www.rahimfashion.com', 'active', 'pending_validation')
            domains.refresh_all()
            self.shop.refresh_from_db()
            self.assertEqual(self.shop.custom_domain_status, 'live')
            # CNAME সরে গেছে → সাবডোমেইনে ফেরা + SMS
            self.cf.set('www.rahimfashion.com', 'moved', 'active')
            self.assertEqual(domains.refresh_all()['down'], 1)
            self.assertIn('rahim.sellpunch.com', notify.call_args[0][1])
            self.shop.refresh_from_db()
            self.assertEqual(self.shop.custom_domain_status, 'pending')
            self.assertEqual(self.shop.storefront_url, 'https://rahim.sellpunch.com/')
            # Cloudflare থেকে হাতে মুছে ফেললে আবার যোগ হয়; Cloudflare নিজে বন্ধ থাকলে কিছু বদলায় না
            self.cf.hosts.clear()
            domains.refresh_all()
            self.assertIn('www.rahimfashion.com', self.cf.hosts)
            self.cf.down = True
            self.assertIn('error', domains.refresh_all())
            self.assertEqual(notify.call_count, 2)
        # সেলারের "যাচাই" Cloudflare বন্ধ থাকলে বাংলায় বলে, অবস্থা বদলায় না
        response = self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'verify'}, follow=True)
        self.assertIn('Cloudflare-এর সাথে যোগাযোগ করা যায়নি', response.content.decode())

    def test_dns_name_for_common_domains(self):
        from .domains import dns_name, twin
        self.assertEqual([dns_name(d) for d in ('www.rahim.com', 'rahim.com', 'rahim.com.bd', 'shop.rahim.com.bd')],
                         ['www', '@', '@', 'shop'])
        self.assertEqual((twin('www.rahim.com'), twin('rahim.com')), ('rahim.com', 'www.rahim.com'))
