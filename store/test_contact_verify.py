"""সাইনআপের পর মোবাইল যাচাই, ইমেইল নিশ্চিত করা, রেফারেল কোড আর Amazon SES (store/contact_verify.py, store/ses_backend.py)।"""
import datetime
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import contact_verify, sms
from .models import Affiliate, ContactVerifyCode, HQAuditLog, Shop

User = get_user_model()
OK_SMS = mock.patch('store.sms.gateway_send', return_value=(True, 'sent'))


def signup(client, **extra):
    data = {'shop_name': 'Munna Fashion', 'subdomain': 'munnafashion', 'phone': '01712345678',
            'email': 'Munna@Example.com', 'password': 'secret12', 'password2': 'secret12', 'website': ''}
    data.update(extra)
    return client.post(reverse('signup'), data)


def last_code(gateway):
    """SMS-এ যে কোড গেছে (gateway_send-এর mock থেকে)।"""
    return re.search(r'(\d{6})', gateway.call_args[0][1]).group(1)


@override_settings(EMAIL_BACKGROUND=False, SMS_BACKGROUND=False, ADMIN_ALERT_EMAIL='admin@sellpunch.com')
class SignupVerifyTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_signup_sends_code_welcome_and_founder_emails_and_locks_dashboard(self):
        with OK_SMS as gateway:
            response = signup(self.client)
        self.assertRedirects(response, reverse('contact_verify'), fetch_redirect_response=False)
        shop = Shop.objects.get(slug='munnafashion')
        self.assertTrue(shop.contact_verify_required)
        self.assertEqual(shop.owner_email, 'munna@example.com')
        gateway.assert_called_once()
        self.assertEqual(gateway.call_args[0][0], ['01712345678'])
        self.assertEqual(sms.segments(gateway.call_args[0][1]), 1)             # কোডের SMS এক ভাগে
        record = ContactVerifyCode.objects.get(channel='phone')
        self.assertTrue(record.sent)
        self.assertNotIn(last_code(gateway), record.code_hash)                  # কোড নিজে রাখা হয় না
        subjects = sorted(m.subject for m in mail.outbox)
        self.assertEqual(subjects, ['Munna Fashion — SellPunch-এ স্বাগতম', 'নতুন দোকান: Munna Fashion'])
        welcome = next(m for m in mail.outbox if 'স্বাগতম' in m.subject)
        self.assertEqual(welcome.to, ['munna@example.com'])
        self.assertIn('/verify/email/', welcome.body)
        self.assertIn('ইমেইল নিশ্চিত করুন', welcome.alternatives[0][0])
        founder = next(m for m in mail.outbox if 'নতুন দোকান' in m.subject)
        self.assertEqual(founder.to, ['admin@sellpunch.com'])
        self.assertIn('01712345678', founder.body)
        self.assertIn('munna@example.com', founder.body)
        # যাচাই না হলে ড্যাশবোর্ডের পাতা বন্ধ; হোমপেজ/গাইড খোলা
        for url in (reverse('dashboard'), reverse('product_list'), '/pos/'):
            self.assertRedirects(self.client.get(url), reverse('contact_verify'), fetch_redirect_response=False)
        ajax = self.client.get(reverse('product_list'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(ajax.status_code, 403)
        self.assertEqual(self.client.get('/guide/').status_code, 200)

    def test_right_code_opens_dashboard_wrong_code_counts(self):
        with OK_SMS as gateway:
            signup(self.client)
        code = last_code(gateway)
        page = self.client.get(reverse('contact_verify')).content.decode()
        self.assertIn('01712-345678', page)
        response = self.client.post(reverse('contact_verify'), {'action': 'code', 'code': '000000' if code != '000000' else '111111'}, follow=True)
        self.assertContains(response, 'কোডটা মেলেনি')
        self.assertEqual(ContactVerifyCode.objects.get(channel='phone').attempts, 1)
        bn_code = code.translate(str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯'))       # বাংলা অঙ্কে লিখলেও চলে
        response = self.client.post(reverse('contact_verify'), {'action': 'code', 'code': bn_code})
        self.assertRedirects(response, reverse('dashboard'), fetch_redirect_response=False)
        shop = Shop.objects.get(slug='munnafashion')
        self.assertFalse(shop.contact_verify_required)
        self.assertEqual(shop.verified_phone, '01712345678')
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_five_wrong_codes_cancel_the_code(self):
        with OK_SMS as gateway:
            signup(self.client)
        code = last_code(gateway)
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            self.client.post(reverse('contact_verify'), {'action': 'code', 'code': wrong})
        response = self.client.post(reverse('contact_verify'), {'action': 'code', 'code': code}, follow=True)
        self.assertContains(response, 'মেয়াদ শেষ')
        self.assertTrue(Shop.objects.get(slug='munnafashion').contact_verify_required)

    def test_resend_limits(self):
        with OK_SMS as gateway:
            signup(self.client)
            response = self.client.post(reverse('contact_verify'), {'action': 'resend_phone'}, follow=True)
            self.assertContains(response, 'সেকেন্ড পর আবার')
            self.assertEqual(gateway.call_count, 1)
            ContactVerifyCode.objects.update(created_at=timezone.now() - datetime.timedelta(minutes=2))
            self.client.post(reverse('contact_verify'), {'action': 'resend_phone'})
            self.assertEqual(gateway.call_count, 2)
            ContactVerifyCode.objects.update(created_at=timezone.now() - datetime.timedelta(minutes=2))
            self.client.post(reverse('contact_verify'), {'action': 'resend_phone'})
            ContactVerifyCode.objects.update(created_at=timezone.now() - datetime.timedelta(minutes=2))
            response = self.client.post(reverse('contact_verify'), {'action': 'resend_phone'}, follow=True)
        self.assertContains(response, 'গত এক ঘণ্টায় ৩ বার')
        self.assertEqual(gateway.call_count, 3)

    def test_wrong_number_can_be_fixed_and_becomes_the_login(self):
        User.objects.create_user(phone_number='01811111111', password='x' * 8)
        with OK_SMS as gateway:
            signup(self.client)
            response = self.client.post(reverse('contact_verify'), {'action': 'change_phone', 'phone': '01811111111'},
                                        follow=True)
            self.assertContains(response, 'আগে থেকেই একটা SellPunch অ্যাকাউন্ট আছে')
            response = self.client.post(reverse('contact_verify'), {'action': 'change_phone', 'phone': '+880 1912-345678'},
                                        follow=True)
            self.assertContains(response, '01912-345678 নম্বরে কোড পাঠানো হয়েছে')
            self.assertEqual(gateway.call_args[0][0], ['01912345678'])
            code = last_code(gateway)
        user = User.objects.get(phone_number='01712345678')            # কোড মেলার আগে লগইনের নম্বর বদলায় না
        self.client.post(reverse('contact_verify'), {'action': 'code', 'code': code})
        user.refresh_from_db()
        shop = Shop.objects.get(user=user)
        self.assertEqual((user.phone_number, shop.phone, shop.verified_phone), ('01912345678',) * 3)
        self.assertFalse(shop.contact_verify_required)
        self.assertTrue(HQAuditLog.objects.filter(action='contact_verify', shop=shop).exists())
        self.client.logout()
        self.assertTrue(self.client.login(phone_number='01912345678', password='secret12'))

    def test_email_link_confirms_without_login_and_dies_after_change(self):
        with OK_SMS:
            signup(self.client)
        welcome = next(m for m in mail.outbox if 'স্বাগতম' in m.subject)
        link = re.search(r'(https?://\S+/verify/email/\S+/)', welcome.body).group(1)
        path = '/' + link.split('://', 1)[1].split('/', 1)[1]
        self.client.logout()
        response = self.client.get(path)
        self.assertContains(response, 'ইমেইল নিশ্চিত হয়েছে')
        shop = Shop.objects.get(slug='munnafashion')
        self.assertEqual(shop.verified_email, 'munna@example.com')
        self.assertTrue(contact_verify.email_verified(shop))
        self.assertEqual(self.client.get(path).status_code, 200)        # আবার চাপলেও ঠিক আছে
        self.assertEqual(self.client.get('/verify/email/bad-token/').status_code, 400)
        # ইমেইল বদলালে আগের লিংক আর চলে না, নতুন ঠিকানায় নতুন লিংক যায়
        Shop.objects.filter(pk=shop.pk).update(verified_email='', email_verified_at=None)
        self.client.force_login(shop.user)
        mail.outbox.clear()
        self.client.post(reverse('contact_verify'), {'action': 'change_email', 'email': 'new@example.com'})
        self.assertEqual(Shop.objects.get(pk=shop.pk).owner_email, 'new@example.com')
        self.assertEqual(mail.outbox[0].to, ['new@example.com'])
        self.client.logout()
        self.assertEqual(self.client.get(path).status_code, 400)

    def test_old_shops_demo_staff_and_superuser_are_not_locked(self):
        user = User.objects.create_user(phone_number='01722222222', password='x' * 8)
        Shop.objects.create(user=user, name='Old Shop', slug='oldshop', phone='01722222222')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')
        self.client.force_login(admin)
        self.assertNotEqual(self.client.get(reverse('master_dashboard')).status_code, 302)

    def test_hq_can_mark_verified_after_a_phone_call(self):
        with OK_SMS:
            signup(self.client)
        shop = Shop.objects.get(slug='munnafashion')
        admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')
        self.client.force_login(admin)
        page = self.client.get(reverse('hq_shop', args=[shop.pk])).content.decode()
        self.assertIn('যাচাই হয়েছে ধরুন', page)
        self.assertIn('munna@example.com', page)
        self.client.post(reverse('hq_mark_verified', args=[shop.pk]))
        shop.refresh_from_db()
        self.assertFalse(shop.contact_verify_required)
        self.assertTrue(HQAuditLog.objects.filter(action='contact_verify', shop=shop).exists())
        self.client.logout()
        self.client.force_login(shop.user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        seller = shop.user
        self.client.force_login(seller)
        self.assertEqual(self.client.post(reverse('hq_mark_verified', args=[shop.pk])).status_code, 302)

    def test_facebook_user_gives_number_on_the_verify_page(self):
        user = User.objects.create_user(phone_number='fb_12345', password='x' * 8)
        self.client.force_login(user)
        with OK_SMS as gateway:
            response = self.client.post(reverse('setup_shop'), {'shop_name': 'FB Shop', 'subdomain': 'fbshop'})
            self.assertRedirects(response, reverse('contact_verify'), fetch_redirect_response=False)
            gateway.assert_not_called()                                  # নম্বর নেই, তাই কোডও না
            self.assertContains(self.client.get(reverse('contact_verify')), 'Facebook দিয়ে এসেছেন')
            self.client.post(reverse('contact_verify'), {'action': 'change_phone', 'phone': '01733333333'})
            code = last_code(gateway)
        self.client.post(reverse('contact_verify'), {'action': 'code', 'code': code})
        user.refresh_from_db()
        self.assertEqual(user.phone_number, '01733333333')
        self.assertEqual(Shop.objects.get(user=user).phone, '01733333333')

    def test_signup_needs_a_valid_email(self):
        response = signup(self.client, email='')
        self.assertIn('email', response.context['form'].errors)
        response = signup(self.client, email='not-an-email')
        self.assertIn('সঠিক ইমেইল', str(response.context['form'].errors['email']))
        self.assertFalse(Shop.objects.exists())


@override_settings(EMAIL_BACKGROUND=False, SMS_BACKGROUND=False, ADMIN_ALERT_EMAIL='admin@sellpunch.com')
class ReferralCodeTests(TestCase):
    def setUp(self):
        cache.clear()
        aff_user = User.objects.create_user(phone_number='01811111111', password='x' * 8)
        self.aff = Affiliate.objects.create(user=aff_user, code='rahim', name='Rahim Ahmed', phone='01811111111')

    def test_typed_code_gives_45_days_and_the_affiliate(self):
        with OK_SMS:
            signup(self.client, referral_code=' Rahim ')
        shop = Shop.objects.get(slug='munnafashion')
        self.assertEqual(shop.affiliate, self.aff)
        self.assertEqual((timezone.localtime(shop.trial_ends_at).date() - timezone.localdate()).days, 45)
        founder = next(m for m in mail.outbox if 'নতুন দোকান' in m.subject)
        self.assertIn('Rahim Ahmed (rahim) — কোড লিখে', founder.body)

    def test_wrong_code_stops_signup_with_a_message(self):
        response = signup(self.client, referral_code='nobody')
        self.assertIn('রেফারেল কোডটা মেলেনি', str(response.context['form'].errors['referral_code']))
        self.assertFalse(Shop.objects.exists())

    def test_link_prefills_code_and_live_check(self):
        self.client.get('/a/rahim/', HTTP_USER_AGENT='Mozilla/5.0 (Linux; Android 14) Chrome/131.0 Mobile')
        page = self.client.get(reverse('signup')).content.decode()
        self.assertIn('value="rahim"', page)
        ok = self.client.get(reverse('check_referral'), {'c': 'RAHIM'}).json()
        self.assertTrue(ok['ok'])
        self.assertIn('৪৫ দিন', ok['message'])
        self.assertFalse(self.client.get(reverse('check_referral'), {'c': 'nobody'}).json()['ok'])
        self.assertTrue(self.client.get(reverse('check_referral'), {'c': ''}).json()['empty'])

    def test_banner_ref_is_not_taken_as_a_code(self):
        page = self.client.get(reverse('signup') + '?ref=someshop').content.decode()
        self.assertNotIn('value="someshop"', page)

    def test_own_code_is_not_a_referral(self):
        Affiliate.objects.filter(pk=self.aff.pk).update(phone='01822222222')
        with OK_SMS:
            signup(self.client, phone='+880 1822-222222', referral_code='rahim')     # অ্যাফিলিয়েটের নিজের নম্বর
        shop = Shop.objects.get(slug='munnafashion')
        self.assertIsNone(shop.affiliate)
        self.assertLessEqual((timezone.localtime(shop.trial_ends_at).date() - timezone.localdate()).days, 30)


class SESBackendTests(TestCase):
    @override_settings(AWS_SES_REGION='ap-southeast-1', AWS_SES_ACCESS_KEY_ID='AKIDTEST', AWS_SES_SECRET_ACCESS_KEY='x')
    def test_sends_raw_email_through_sesv2(self):
        from django.core.mail import EmailMultiAlternatives
        from .ses_backend import SESEmailBackend
        client = mock.Mock()
        with mock.patch('boto3.client', return_value=client) as make:
            message = EmailMultiAlternatives('বিষয়', 'লেখা', 'SellPunch <info@sellpunch.com>', ['a@example.com'],
                                             connection=SESEmailBackend())
            message.attach_alternative('<b>লেখা</b>', 'text/html')
            self.assertEqual(message.send(), 1)
        self.assertEqual(make.call_args[0][0], 'sesv2')
        self.assertEqual(make.call_args[1]['region_name'], 'ap-southeast-1')
        sent = client.send_email.call_args[1]
        self.assertEqual(sent['FromEmailAddress'], 'SellPunch <info@sellpunch.com>')
        self.assertEqual(sent['Destination']['ToAddresses'], ['a@example.com'])
        self.assertIn(b'text/html', sent['Content']['Raw']['Data'])

    def test_failure_is_quiet_when_asked(self):
        from .ses_backend import SESEmailBackend
        from django.core.mail import EmailMessage
        backend = SESEmailBackend(fail_silently=True)
        with mock.patch.object(backend, '_get_client', side_effect=RuntimeError('no network')):
            self.assertEqual(backend.send_messages([EmailMessage('s', 'b', 'f@x.com', ['a@example.com'])]), 0)


class HQTestEmailTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone_number='01900000000', password='Admin-pass-1')

    @override_settings(ADMIN_ALERT_EMAIL='admin@sellpunch.com')
    def test_button_sends_to_admin_and_shows_ses_status(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse('master_settings')).content.decode()
        self.assertIn('ইমেইল (Amazon SES)', page)
        self.assertIn('টেস্ট ইমেইল পাঠান', page)
        response = self.client.post(reverse('hq_test_email'), follow=True)
        self.assertEqual(mail.outbox[0].to, ['admin@sellpunch.com'])
        self.assertEqual(mail.outbox[0].subject, 'SellPunch টেস্ট ইমেইল')
        self.assertContains(response, 'শুধু সার্ভারের লগে')          # টেস্টে SES-এর চাবি নেই
        self.assertEqual(self.client.get(reverse('hq_test_email')).status_code, 405)

    def test_only_superuser(self):
        seller = User.objects.create_user(phone_number='01711111111', password='x' * 8)
        self.client.force_login(seller)
        self.client.post(reverse('hq_test_email'))
        self.assertEqual(len(mail.outbox), 0)
