"""অ্যাফিলিয়েট প্রোগ্রাম (store/affiliates.py): লিংক, সাইনআপে ৪৫ দিন, ২৫% কমিশন ১২ মাস, ৩০ দিন অপেক্ষা, টাকা পাঠানো, HQ।"""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import affiliates
from .models import Affiliate, AffiliateClickDay, AffiliateCommission, AffiliatePayout, OnlinePayment, Shop

User = get_user_model()
BROWSER = 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36'


def make_affiliate(phone='01811111111', code='rahim', **fields):
    user = User.objects.create_user(phone_number=phone, password='Test-pass-123', name='Rahim')
    return Affiliate.objects.create(user=user, code=code, name='Rahim Ahmed', phone=phone, **fields)


def make_shop(phone='01711111111', slug='karimshop', affiliate=None, **fields):
    user = User.objects.create_user(phone_number=phone, password='Test-pass-123')
    shop = Shop.objects.create(user=user, name=f'Shop {slug}', slug=slug, phone=phone, **fields)
    if affiliate is not None:
        Shop.objects.filter(pk=shop.pk).update(affiliate=affiliate)
        shop.affiliate = affiliate
    return shop


def plan_payment(shop, amount='999', plan='Premium', days=30, env='live', invoice=None):
    return OnlinePayment.objects.create(shop=shop, kind='plan', plan_name=plan, days=days, amount=Decimal(amount),
                                        invoice_number=invoice or f'SS-{shop.pk}-{OnlinePayment.objects.count():012d}',
                                        environment=env)


class AffiliateLinkTests(TestCase):
    def setUp(self):
        cache.clear()
        self.aff = make_affiliate()

    def test_link_sets_cookie_counts_click_and_goes_home(self):
        response = self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        self.assertRedirects(response, reverse('landing_page'), fetch_redirect_response=False)
        cookie = response.cookies[affiliates.COOKIE_NAME]
        self.assertEqual(cookie.value, 'rahim')
        self.assertEqual(cookie['max-age'], affiliates.COOKIE_DAYS * 86400)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.aff.refresh_from_db()
        self.assertEqual(self.aff.clicks, 1)
        self.assertEqual(AffiliateClickDay.objects.get(affiliate=self.aff).count, 1)

    def test_same_browser_again_and_bots_are_not_counted(self):
        self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)          # কুকি আছে — আবার গোনা না
        self.client.cookies.clear()
        self.client.get('/a/rahim/', HTTP_USER_AGENT='facebookexternalhit/1.1')
        self.client.get('/a/rahim/', HTTP_USER_AGENT='WhatsApp/2.23')
        self.client.get('/a/rahim/')                                    # user-agent নেই
        self.aff.refresh_from_db()
        self.assertEqual(self.aff.clicks, 1)

    def test_upper_case_code_and_target_page(self):
        response = self.client.get('/a/RAHIM/?to=/blog/online-business-shuru/', HTTP_USER_AGENT=BROWSER)
        self.assertEqual(response['Location'], '/blog/online-business-shuru/')
        self.assertEqual(response.cookies[affiliates.COOKIE_NAME].value, 'rahim')

    def test_target_cannot_leave_the_site(self):
        for bad in ('https://evil.com/', '//evil.com/x', '/a/rahim/', 'javascript:alert(1)'):
            response = self.client.get('/a/rahim/', {'to': bad}, HTTP_USER_AGENT=BROWSER)
            self.assertEqual(response['Location'], reverse('landing_page'), bad)

    def test_unknown_or_blocked_code_sets_no_cookie(self):
        response = self.client.get('/a/nobody/', HTTP_USER_AGENT=BROWSER)
        self.assertRedirects(response, reverse('landing_page'), fetch_redirect_response=False)
        self.assertNotIn(affiliates.COOKIE_NAME, response.cookies)
        affiliates.block(self.aff, 'test')
        response = self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        self.assertNotIn(affiliates.COOKIE_NAME, response.cookies)

    def test_robots_blocks_links_but_not_the_program_page(self):
        robots = self.client.get('/robots.txt').content.decode()
        self.assertIn('Disallow: /a/', robots)
        self.assertIn('Disallow: /affiliate/me/', robots)
        self.assertNotIn('Disallow: /affiliate/\n', robots)
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertIn('/affiliate/</loc>', sitemap)
        self.assertIn('/en/affiliate/</loc>', sitemap)


class AffiliateSignupTests(TestCase):
    def setUp(self):
        cache.clear()
        self.aff = make_affiliate()

    def _signup(self, phone='01712345678', subdomain='newshop'):
        return self.client.post(reverse('signup'), {
            'shop_name': 'New Shop', 'subdomain': subdomain, 'phone': phone, 'password': 'secret12',
            'password2': 'secret12', 'website': ''})

    def test_signup_through_link_gives_45_day_trial_and_belongs_to_affiliate(self):
        self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        page = self.client.get(reverse('signup')).content.decode()
        self.assertIn('৪৫ দিন ফ্রি', page)
        self.assertIn('Rahim Ahmed', page)
        response = self._signup()
        self.assertRedirects(response, reverse('dashboard'), fetch_redirect_response=False)
        shop = Shop.objects.get(slug='newshop')
        self.assertEqual(shop.affiliate, self.aff)
        self.assertEqual((timezone.localtime(shop.trial_ends_at).date() - timezone.localdate()).days, 45)

    def test_signup_without_link_is_normal_30_days(self):
        self.assertIn('৩০ দিন ফ্রি', self.client.get(reverse('signup')).content.decode())
        self._signup()
        shop = Shop.objects.get(slug='newshop')
        self.assertIsNone(shop.affiliate)
        self.assertLessEqual((timezone.localtime(shop.trial_ends_at).date() - timezone.localdate()).days, 30)

    def test_own_phone_number_is_not_a_referral(self):
        self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        self._signup(phone='+880 1811-111111')       # অ্যাফিলিয়েটের নিজের নম্বর (অন্য রূপে লেখা)
        # নম্বরটা আগে থেকেই ইউজার — তাই অ্যাকাউন্টই হয় না; অন্য নম্বরে দোকান, কিন্তু অ্যাফিলিয়েটের ফোন মিললে না
        self.assertFalse(Shop.objects.filter(slug='newshop').exists())
        shop = make_shop(phone='01722222222', slug='sameowner')
        shop.phone = '01811111111'
        self.assertTrue(affiliates.is_self_referral(self.aff, shop))

    def test_affiliate_opening_own_shop_gets_no_referral(self):
        self.client.force_login(self.aff.user)
        self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        self.client.post(reverse('setup_shop'), {'shop_name': 'Rahim Store', 'subdomain': 'rahimstore'})
        shop = Shop.objects.get(slug='rahimstore')
        self.assertIsNone(shop.affiliate)

    def test_facebook_style_setup_shop_through_link(self):
        user = User.objects.create_user(phone_number='01733333333', password='x' * 8)
        self.client.force_login(user)
        self.client.get('/a/rahim/', HTTP_USER_AGENT=BROWSER)
        self.client.post(reverse('setup_shop'), {'shop_name': 'FB Shop', 'subdomain': 'fbshop'})
        shop = Shop.objects.get(slug='fbshop')
        self.assertEqual(shop.affiliate, self.aff)
        self.assertEqual((timezone.localtime(shop.trial_ends_at).date() - timezone.localdate()).days, 45)


class AffiliateCommissionTests(TestCase):
    def setUp(self):
        self.aff = make_affiliate(payout_method='bKash', payout_account='01811111111')
        self.shop = make_shop(affiliate=self.aff)

    def test_plan_payment_earns_25_percent_held_30_days(self):
        from .payments import complete_payment
        payment = plan_payment(self.shop, '499', 'Basic')
        self.assertEqual(complete_payment(payment.invoice_number, '499', 'TRX1')[0], 'ok')
        commission = AffiliateCommission.objects.get()
        self.assertEqual((commission.amount, commission.base_amount, commission.rate), (Decimal('125'), Decimal('499'), Decimal('25')))
        self.assertEqual(commission.available_on, timezone.localdate() + datetime.timedelta(days=30))
        self.assertEqual(commission.status, AffiliateCommission.EARNED)
        # একই পেমেন্ট আবার এলে (IPN + callback) দ্বিতীয় কমিশন না
        self.assertEqual(complete_payment(payment.invoice_number, '499', 'TRX1')[0], 'already')
        self.assertEqual(AffiliateCommission.objects.count(), 1)

    def test_yearly_plan_pays_once(self):
        from .payments import complete_payment
        payment = plan_payment(self.shop, '10000', 'Premium', days=365)
        complete_payment(payment.invoice_number, '10000', 'TRX2')
        self.assertEqual(AffiliateCommission.objects.get().amount, Decimal('2500'))

    def test_no_commission_for_sms_sandbox_or_shops_without_affiliate(self):
        from .payments import complete_payment
        sms = OnlinePayment.objects.create(shop=self.shop, kind='sms', plan_name='SMS', sms_count=500, amount=Decimal('200'),
                                           invoice_number='SS-SMS-1', environment='live')
        complete_payment(sms.invoice_number, '200', 'T1')
        sandbox = plan_payment(self.shop, env='sandbox')
        complete_payment(sandbox.invoice_number, '999', 'T2')
        other = make_shop(phone='01744444444', slug='other')
        plain = plan_payment(other)
        complete_payment(plain.invoice_number, '999', 'T3')
        self.assertFalse(AffiliateCommission.objects.exists())

    def test_blocked_affiliate_earns_nothing_new(self):
        from .payments import complete_payment
        affiliates.block(self.aff, 'spam')
        payment = plan_payment(self.shop)
        complete_payment(payment.invoice_number, '999', 'T')
        self.assertFalse(AffiliateCommission.objects.exists())

    def test_commission_stops_twelve_months_after_the_first(self):
        first = plan_payment(self.shop)
        first.status = OnlinePayment.STATUS_COMPLETED
        first.save()
        commission = affiliates.on_plan_payment(first)
        AffiliateCommission.objects.filter(pk=commission.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=364))
        second = plan_payment(self.shop)
        second.status = OnlinePayment.STATUS_COMPLETED
        second.save()
        self.assertIsNotNone(affiliates.on_plan_payment(second))       # ৩৬৪ দিনে — এখনো চলে
        AffiliateCommission.objects.filter(pk=commission.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=366))
        third = plan_payment(self.shop)
        third.status = OnlinePayment.STATUS_COMPLETED
        third.save()
        self.assertIsNone(affiliates.on_plan_payment(third))            # ১২ মাস পেরিয়ে গেছে

    def test_manual_hq_payment_earns_commission(self):
        admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')
        self.client.force_login(admin)
        self.client.post(reverse('hq_shop_action', args=[self.shop.pk]),
                         {'action': 'extend', 'plan': 'Basic', 'period': 'month', 'amount': '499', 'reference': 'cash'})
        self.assertEqual(AffiliateCommission.objects.get().amount, Decimal('125'))

    def test_commission_error_never_breaks_the_payment(self):
        from .payments import complete_payment
        payment = plan_payment(self.shop)
        with mock.patch('store.affiliates.on_plan_payment', side_effect=RuntimeError('boom')):
            self.assertEqual(complete_payment(payment.invoice_number, '999', 'T')[0], 'ok')
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.subscription_plan, 'Premium')


class AffiliatePayoutTests(TestCase):
    def setUp(self):
        self.aff = make_affiliate(payout_method='bKash', payout_account='01811111111')
        self.shop = make_shop(affiliate=self.aff)
        self.today = timezone.localdate()

    def _commission(self, amount, days_ago=40, status=AffiliateCommission.EARNED):
        return AffiliateCommission.objects.create(
            affiliate=self.aff, shop=self.shop, shop_name=self.shop.name, base_amount=Decimal(amount) * 4,
            rate=Decimal('25'), amount=Decimal(amount), status=status,
            available_on=self.today - datetime.timedelta(days=days_ago - 30))

    def test_balances_split_available_and_on_hold(self):
        self._commission('250', days_ago=40)
        self._commission('300', days_ago=5)
        money = affiliates.balances(self.aff)
        self.assertEqual((money['available'], money['on_hold'], money['earned']), (Decimal('250'), Decimal('300'), Decimal('550')))

    def test_pay_needs_minimum_and_marks_commissions_paid(self):
        self._commission('250')
        with self.assertRaises(ValidationError):
            affiliates.pay(self.aff, 'TRX1')
        self.assertEqual(affiliates.due_list(), [])
        self._commission('300')
        hold = self._commission('500', days_ago=5)
        self.assertEqual(affiliates.due_list(), [(self.aff, Decimal('550'))])
        payout = affiliates.pay(self.aff, 'TRX9')
        self.assertEqual((payout.amount, payout.method, payout.account), (Decimal('550'), 'bKash', '01811111111'))
        self.assertEqual(AffiliateCommission.objects.filter(payout=payout).count(), 2)
        hold.refresh_from_db()
        self.assertEqual(hold.status, AffiliateCommission.EARNED)       # অপেক্ষার কমিশন রয়ে গেল

    def test_pay_needs_payout_number(self):
        Affiliate.objects.filter(pk=self.aff.pk).update(payout_account='')
        self._commission('600')
        with self.assertRaises(ValidationError):
            affiliates.pay(self.aff, 'TRX1')

    def test_block_cancels_unpaid(self):
        paid = self._commission('600')
        affiliates.pay(self.aff, 'TRX1')
        waiting = self._commission('100', days_ago=3)
        self.assertEqual(affiliates.block(self.aff, 'self referral'), 1)
        waiting.refresh_from_db()
        paid.refresh_from_db()
        self.assertEqual((waiting.status, paid.status), (AffiliateCommission.CANCELLED, AffiliateCommission.PAID))

    def test_next_payout_day(self):
        self.assertEqual(affiliates.next_payout_day(datetime.date(2027, 1, 3)), datetime.date(2027, 1, 7))
        self.assertEqual(affiliates.next_payout_day(datetime.date(2027, 1, 7)), datetime.date(2027, 1, 7))
        self.assertEqual(affiliates.next_payout_day(datetime.date(2027, 1, 20)), datetime.date(2027, 2, 7))
        self.assertEqual(affiliates.next_payout_day(datetime.date(2026, 12, 29)), datetime.date(2027, 1, 7))


class AffiliateJoinAndDashboardTests(TestCase):
    def setUp(self):
        cache.clear()

    def _join(self, **overrides):
        data = {'name': 'Karim Uddin', 'phone': '01855555555', 'password': 'secret12', 'password2': 'secret12',
                'code': '', 'promote_how': 'YouTube', 'payout_method': 'Nagad', 'payout_account': '01855555555',
                'payout_account_name': 'Karim', 'agree': 'on', 'website': ''}
        data.update(overrides)
        return self.client.post(reverse('affiliate_join'), data)

    def test_new_person_joins_gets_code_and_lands_on_dashboard(self):
        response = self._join(code='Karim-BD')
        self.assertRedirects(response, reverse('affiliate_dashboard') + '?welcome=1', fetch_redirect_response=False)
        member = Affiliate.objects.get()
        self.assertEqual((member.code, member.name, member.payout_method), ('karim-bd', 'Karim Uddin', 'Nagad'))
        self.assertTrue(member.user.check_password('secret12'))
        page = self.client.get(reverse('affiliate_dashboard') + '?welcome=1').content.decode()
        self.assertIn('/a/karim-bd/', page)
        self.assertIn('আপনার লিংক তৈরি', page)
        self.assertIn('এখনো কোনো দোকান আসেনি', page)

    def test_code_is_generated_from_name_when_blank(self):
        self._join()
        self.assertEqual(Affiliate.objects.get().code, 'karim-uddin')

    def test_must_agree_and_existing_phone_must_log_in(self):
        response = self._join(agree='')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Affiliate.objects.exists())
        User.objects.create_user(phone_number='01855555555', password='x' * 8)
        response = self._join()
        self.assertContains(response, 'লগইন করে তারপর যোগ দিন')
        self.assertFalse(Affiliate.objects.exists())

    def test_reserved_and_taken_codes_are_refused(self):
        make_affiliate(code='taken')
        self.assertContains(self._join(code='admin'), 'নেওয়া যাবে না')
        self.assertContains(self._join(code='taken'), 'আগেই কেউ নিয়েছে')
        self.assertContains(self._join(code='a b!'), '৩–২৪ অক্ষরের')

    def test_seller_joins_with_own_account(self):
        shop = make_shop()
        self.client.force_login(shop.user)
        page = self.client.get(reverse('affiliate_join')).content.decode()
        self.assertIn('এই অ্যাকাউন্টেই অ্যাফিলিয়েট যোগ হবে', page)
        self.assertNotIn('name="password"', page)
        self.client.post(reverse('affiliate_join'), {'name': 'Seller', 'phone': '01711111111', 'agree': 'on',
                                                     'payout_method': '', 'payout_account': '', 'website': ''})
        self.assertEqual(Affiliate.objects.get().user, shop.user)
        # দোকান আছে — লগইনের পর আগের মতো দোকানের ড্যাশবোর্ডে, আর অ্যাফিলিয়েট পাতায় দোকানের লিংক
        self.assertIn('দোকানের ড্যাশবোর্ড', self.client.get(reverse('affiliate_dashboard')).content.decode())

    def test_affiliate_without_shop_goes_to_own_page_after_login(self):
        self._join()
        self.client.logout()
        response = self.client.post(reverse('login'), {'username': '01855555555', 'password': 'secret12'})
        self.assertRedirects(response, reverse('affiliate_dashboard'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/'), reverse('affiliate_dashboard'), fetch_redirect_response=False)

    def test_login_next_returns_to_join(self):
        shop = make_shop()
        response = self.client.post(reverse('login') + '?next=/affiliate/join/',
                                    {'username': '01711111111', 'password': 'Test-pass-123', 'next': '/affiliate/join/'})
        self.assertRedirects(response, '/affiliate/join/', fetch_redirect_response=False)
        self.client.logout()
        response = self.client.post(reverse('login'), {'username': '01711111111', 'password': 'Test-pass-123',
                                                       'next': 'https://evil.com/'})
        self.assertNotIn('evil', response['Location'])
        self.assertTrue(shop)

    def test_dashboard_shows_shops_commissions_and_saves_payout(self):
        aff = make_affiliate()
        shop = make_shop(affiliate=aff, slug='rimafashion')
        AffiliateCommission.objects.create(affiliate=aff, shop=shop, shop_name=shop.name, base_amount=Decimal('999'),
                                           rate=Decimal('25'), amount=Decimal('250'), plan_name='Premium', days=30,
                                           available_on=timezone.localdate() + datetime.timedelta(days=30))
        self.client.force_login(aff.user)
        page = self.client.get(reverse('affiliate_dashboard')).content.decode()
        self.assertIn('rimafashion', page)
        self.assertIn('৳২৫০', page)
        self.assertIn('অপেক্ষায়', page)
        self.assertIn('টাকা পাঠানোর নম্বর এখনো দেননি', page)
        bad = self.client.post(reverse('affiliate_settings'), {'name': 'Rahim', 'payout_method': 'bKash', 'payout_account': '123'})
        self.assertEqual(bad.status_code, 400)
        self.client.post(reverse('affiliate_settings'), {'name': 'Rahim A', 'payout_method': 'bKash',
                                                         'payout_account': '01811111111', 'payout_account_name': 'Rahim'})
        aff.refresh_from_db()
        self.assertEqual((aff.name, aff.payout_method, aff.payout_account), ('Rahim A', 'bKash', '01811111111'))

    def test_dashboard_needs_login_and_membership(self):
        self.assertRedirects(self.client.get(reverse('affiliate_dashboard')),
                             reverse('login') + '?next=' + reverse('affiliate_dashboard'), fetch_redirect_response=False)
        shop = make_shop()
        self.client.force_login(shop.user)
        self.assertRedirects(self.client.get(reverse('affiliate_dashboard')), reverse('affiliate_join'),
                             fetch_redirect_response=False)


class AffiliateProgramPageTests(TestCase):
    def test_public_pages_in_both_languages(self):
        bn = self.client.get(reverse('affiliate_program'))
        self.assertEqual(bn.status_code, 200)
        page = bn.content.decode()
        self.assertIn('২৫%', page)
        self.assertIn('৳১২৫', page)            # Basic-এ মাসে
        self.assertIn('৳৪,১২৫', page)          # হিসাবের শুরুর মান: ৫ Basic + ১০ Premium + ২ Platinum
        self.assertIn('FAQPage', page)
        self.assertIn('hreflang="en"', page)
        en = self.client.get(reverse('affiliate_program_en')).content.decode()
        self.assertIn('25%', en)
        self.assertIn('৳4,125', en)
        self.assertIn('BDT 500', en)

    def test_llms_and_footers_mention_the_program(self):
        self.assertIn('Affiliate program', self.client.get('/llms.txt').content.decode())
        self.assertIn(reverse('affiliate_program'), self.client.get('/').content.decode())


class HQAffiliateTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')
        self.client.force_login(self.admin)
        self.aff = make_affiliate(payout_method='bKash', payout_account='01811111111')
        self.shop = make_shop(affiliate=self.aff)

    def _due(self, amount='600'):
        return AffiliateCommission.objects.create(
            affiliate=self.aff, shop=self.shop, shop_name=self.shop.name, base_amount=Decimal('2400'), rate=Decimal('25'),
            amount=Decimal(amount), available_on=timezone.localdate() - datetime.timedelta(days=1))

    def test_list_and_detail_pages(self):
        self._due()
        page = self.client.get(reverse('hq_affiliates')).content.decode()
        self.assertIn('Rahim Ahmed', page)
        self.assertIn('টাকা পাঠাতে হবে', page)
        self.assertIn('01811111111', page)
        self.assertEqual(self.client.get(reverse('hq_affiliate', args=[self.aff.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('hq_shop', args=[self.shop.pk])).status_code, 200)

    def test_pay_from_list(self):
        self._due()
        response = self.client.post(reverse('hq_affiliate_action', args=[self.aff.pk]),
                                    {'action': 'pay', 'reference': 'BK123', 'back': 'list'})
        self.assertRedirects(response, reverse('hq_affiliates'), fetch_redirect_response=False)
        payout = AffiliatePayout.objects.get()
        self.assertEqual((payout.amount, payout.reference, payout.created_by), (Decimal('600'), 'BK123', self.admin))

    def test_cancel_block_code_attach_detach(self):
        commission = self._due('100')
        url = reverse('hq_affiliate_action', args=[self.aff.pk])
        self.client.post(url, {'action': 'cancel', 'commission': commission.pk, 'reason': 'refund'})
        commission.refresh_from_db()
        self.assertEqual((commission.status, commission.cancel_reason), ('cancelled', 'refund'))
        self.client.post(url, {'action': 'code', 'code': 'rahim-bd'})
        self.aff.refresh_from_db()
        self.assertEqual(self.aff.code, 'rahim-bd')
        other = make_shop(phone='01766666666', slug='missed')
        self.client.post(url, {'action': 'attach', 'shop': 'missed.sellpunch.com'})
        other.refresh_from_db()
        self.assertEqual(other.affiliate, self.aff)
        self.client.post(url, {'action': 'detach', 'shop': other.pk})
        other.refresh_from_db()
        self.assertIsNone(other.affiliate)
        self.client.post(url, {'action': 'block', 'reason': 'spam'})
        self.aff.refresh_from_db()
        self.assertEqual(self.aff.status, Affiliate.BLOCKED)
        self.client.post(url, {'action': 'unblock'})
        self.aff.refresh_from_db()
        self.assertEqual(self.aff.status, Affiliate.ACTIVE)

    def test_non_admin_cannot_open_hq(self):
        self.client.force_login(self.aff.user)
        self.assertEqual(self.client.get(reverse('hq_affiliates')).status_code, 302)
        self.assertEqual(self.client.post(reverse('hq_affiliate_action', args=[self.aff.pk]),
                                          {'action': 'unblock'}).status_code, 302)


class HomepageAffiliateTests(TestCase):
    def test_homepage_has_affiliate_section_in_both_languages(self):
        bn = self.client.get('/').content.decode()
        self.assertIn('id="affiliate"', bn)
        self.assertIn(reverse('affiliate_join'), bn)
        self.assertIn('প্রতিটা পেমেন্টের ২৫% আপনার', bn)
        self.assertIn('৳২,৫০০', bn)                     # ১০টা Premium দোকানে মাসে
        self.assertIn('দোকান না খুলে', bn)              # প্রশ্নোত্তরে
        en = self.client.get(reverse('landing_page_en')).content.decode()
        self.assertIn('id="affiliate"', en)
        self.assertIn('earn 25% of every payment', en)
        self.assertIn('৳2,500', en)

    def test_signup_page_points_promoters_to_affiliate_join(self):
        self.assertIn(reverse('affiliate_join'), self.client.get(reverse('signup')).content.decode())
