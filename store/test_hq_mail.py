# store/test_hq_mail.py
"""Master HQ থেকে সেলারদের ইমেইল (store/hq_mail.py)।"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import hq_mail
from .models import EmailCampaign, EmailCampaignRecipient, EmailOptOut, Product, Shop

User = get_user_model()


@override_settings(EMAIL_BACKGROUND=False, SITE_URL='https://sellpunch.com', ADMIN_ALERT_EMAIL='admin@sellpunch.com')
@mock.patch.object(hq_mail, 'PER_SECOND', 10 ** 6)
class HQMailTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone_number='01999990000', password='Admin-pass-1')
        self.client.force_login(self.admin)
        self.shops = []
        for i, (email, plan) in enumerate([('rahim@gmail.com', 'Trial'), ('karim@gmail.com', 'Premium'),
                                           ('', 'Trial'), ('RAHIM@gmail.com', 'Trial')]):
            user = User.objects.create_user(phone_number=f'0171111111{i}', password='Test-pass-123', name=f'মালিক {i}')
            shop = Shop.objects.create(user=user, name=f'দোকান {i}', slug=f'shop{i}', phone=f'0171111111{i}',
                                       address='Dhaka', owner_email=email, subscription_plan=plan,
                                       valid_until=timezone.localdate() + timedelta(days=20))
            self.shops.append(shop)
        Product.objects.create(shop=self.shops[1], name='শার্ট', price=100, stock_quantity=1)

    def compose(self, **data):
        payload = {'audience': 'all', 'kind': 'update', 'from_email': hq_mail.from_choices()[0][0],
                   'subject': '{shop}-এর জন্য নতুন খবর', 'preview_text': 'ছোট লেখা', 'heading': 'নতুন সুবিধা',
                   'body': 'আসসালামু আলাইকুম {name},\n\n- এক\n- দুই\n\n**জরুরি** দেখুন https://sellpunch.com/guide/',
                   'button_text': 'ড্যাশবোর্ড', 'button_url': '/dashboard/', 'action': 'send'}
        payload.update(data)
        return self.client.post(reverse('hq_email_new'), payload)

    def test_send_to_everyone_with_an_email(self):
        response = self.compose()
        campaign = EmailCampaign.objects.get()
        self.assertRedirects(response, reverse('hq_email', args=[campaign.pk]), fetch_redirect_response=False)
        # ইমেইল নেই এমন দোকান বাদ, একই ঠিকানা (বড়-ছোট হাতের অক্ষর) একবার
        self.assertEqual((campaign.status, campaign.total, campaign.sent, campaign.failed), ('done', 2, 2, 0))
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['karim@gmail.com', 'rahim@gmail.com'])
        message = next(m for m in mail.outbox if m.to == ['rahim@gmail.com'])
        self.assertEqual(message.subject, 'দোকান 0-এর জন্য নতুন খবর')
        self.assertEqual(message.from_email, 'SellPunch <info@sellpunch.com>')
        self.assertEqual(message.reply_to, ['info@sellpunch.com'])
        html = message.alternatives[0][0]
        self.assertIn('আসসালামু আলাইকুম মালিক 0,', html)
        self.assertIn('<li style="margin:0 0 6px;">এক</li>', html)
        self.assertIn('<b style="color:#1f1a19;">জরুরি</b>', html)
        self.assertIn('href="https://sellpunch.com/guide/"', html)
        self.assertIn('href="https://sellpunch.com/dashboard/"', html)
        self.assertIn('ছোট লেখা', html)
        self.assertIn('/email/unsubscribe/', html)
        self.assertIn('/email/unsubscribe/', message.body)
        self.assertNotIn('**', message.body)
        self.assertTrue(message.extra_headers['List-Unsubscribe'].startswith('<https://sellpunch.com/email/unsubscribe/'))
        self.assertEqual(message.extra_headers['List-Unsubscribe-Post'], 'List-Unsubscribe=One-Click')
        page = self.client.get(reverse('hq_email', args=[campaign.pk]))
        self.assertContains(page, 'rahim@gmail.com')
        self.assertContains(self.client.get(reverse('hq_emails')), '{shop}-এর জন্য নতুন খবর')

    def test_segments_and_counts(self):
        counts = {key: (n, with_email) for key, _label, n, with_email in hq_mail.audience_counts()}
        self.assertEqual(counts['all'], (4, 3))
        self.assertEqual(counts['paid'], (1, 1))
        self.assertEqual(counts['no_products'], (3, 2))
        self.assertEqual([e for e, _n, _s in hq_mail.resolve('trial')], ['rahim@gmail.com'])
        self.assertEqual([e for e, _n, _s in hq_mail.resolve('shop', self.shops[1])], ['karim@gmail.com'])
        with self.assertRaises(hq_mail.MailError):
            hq_mail.resolve('shop', self.shops[2])                         # ইমেইল নেই
        people = hq_mail.resolve('custom', custom='karim@gmail.com, new@x.com\nnew@x.com')
        self.assertEqual([(e, s.pk if s else None) for e, _n, s in people],
                         [('karim@gmail.com', self.shops[1].pk), ('new@x.com', None)])
        with self.assertRaisesMessage(hq_mail.MailError, 'ঠিক নেই'):
            hq_mail.resolve('custom', custom='bad-address')

    def test_single_shop_from_shop_page_and_service_notice(self):
        detail = self.client.get(reverse('hq_shop', args=[self.shops[1].pk]))
        self.assertContains(detail, reverse('hq_email_new') + f'?shop={self.shops[1].pk}')
        page = self.client.get(reverse('hq_email_new') + f'?shop={self.shops[1].pk}')
        self.assertContains(page, 'value="shop" checked')
        self.compose(audience='shop', shop=str(self.shops[1].pk), kind='service',
                     from_email=hq_mail.from_choices()[1][0])
        message = mail.outbox[0]
        self.assertEqual(message.to, ['karim@gmail.com'])
        self.assertEqual(message.reply_to, ['support@sellpunch.com'])
        self.assertNotIn('List-Unsubscribe', message.extra_headers)
        self.assertNotIn('/email/unsubscribe/', message.alternatives[0][0])
        self.assertIn('জরুরি বিষয় বলে', message.body)

    def test_unsubscribe_and_back(self):
        url = hq_mail.unsubscribe_url('Rahim@gmail.com', None)
        path = url.replace('https://sellpunch.com', '')
        self.client.logout()
        self.assertContains(self.client.get(path), 'rahim@gmail.com')
        self.assertContains(self.client.post(path, {'action': 'unsubscribe'}), 'আর পাঠানো হবে না')
        self.assertTrue(EmailOptOut.objects.filter(email='rahim@gmail.com').exists())
        # Gmail-এর এক চাপে বন্ধ (CSRF ছাড়া)
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        one_click = strict.post(hq_mail.unsubscribe_url('karim@gmail.com').replace('https://sellpunch.com', ''),
                                {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(one_click.status_code, 200)
        self.assertTrue(EmailOptOut.objects.filter(email='karim@gmail.com').exists())
        self.assertEqual(self.client.get('/email/unsubscribe/garbage/').status_code, 404)

        self.client.force_login(self.admin)
        self.compose()
        campaign = EmailCampaign.objects.get(kind='update')
        self.assertEqual((campaign.sent, campaign.skipped), (0, 2))       # খবর/অফার বন্ধ করা ঠিকানায় যায় না
        self.compose(kind='service', subject='বিল')
        self.assertEqual(EmailCampaign.objects.get(kind='service').sent, 2)  # জরুরি নোটিশ যায়

        self.client.post(path, {'action': 'resubscribe'})
        self.assertFalse(EmailOptOut.objects.filter(email='rahim@gmail.com').exists())

    def test_failures_retry_stop_and_resume(self):
        real = hq_mail.build
        with mock.patch.object(hq_mail, 'build', side_effect=lambda c, e, n='', s=None:
                               (_ for _ in ()).throw(RuntimeError('Address blacklisted')) if e == 'karim@gmail.com'
                               else real(c, e, n, s)):
            self.compose()
        campaign = EmailCampaign.objects.get()
        self.assertEqual((campaign.sent, campaign.failed, campaign.status), (1, 1, 'done'))
        failed = campaign.recipients.get(status='failed')
        self.assertIn('blacklisted', failed.error)
        self.assertContains(self.client.get(reverse('hq_email', args=[campaign.pk]) + '?status=failed'), 'blacklisted')
        self.client.post(reverse('hq_email', args=[campaign.pk]), {'action': 'retry'})
        campaign.refresh_from_db()
        self.assertEqual((campaign.sent, campaign.failed, campaign.status), (2, 0, 'done'))

        # মাঝপথে সার্ভার বন্ধ হলে cron আবার চালায়
        stalled = EmailCampaign.objects.create(subject='আটকে', body='x', from_email='SellPunch <info@sellpunch.com>',
                                               status='sending', total=1,
                                               touched_at=timezone.now() - timedelta(minutes=5))
        EmailCampaignRecipient.objects.create(campaign=stalled, email='late@x.com')
        self.assertEqual(hq_mail.resume_stalled(), [stalled.pk])
        stalled.refresh_from_db()
        self.assertEqual((stalled.status, stalled.sent), ('done', 1))

        # থামালে বাকিরা যায় না
        stopped = EmailCampaign.objects.create(subject='থামানো', body='x', from_email='SellPunch <info@sellpunch.com>',
                                               status='sending', total=1)
        EmailCampaignRecipient.objects.create(campaign=stopped, email='never@x.com')
        self.client.post(reverse('hq_email', args=[stopped.pk]), {'action': 'stop'})
        stopped.refresh_from_db()
        self.assertEqual(stopped.status, 'stopped')
        self.assertEqual(hq_mail.process(stopped.pk), 0)
        self.assertFalse(any(m.to == ['never@x.com'] for m in mail.outbox))

    def test_preview_test_and_validation(self):
        data = {'audience': 'trial', 'kind': 'update', 'subject': 'হ্যালো {name}', 'body': 'লেখা', 'shop': '', 'custom': ''}
        preview = self.client.post(reverse('hq_email_preview'), data).json()
        self.assertEqual((preview['count'], preview['sample'], preview['subject']), (1, ['rahim@gmail.com'], 'হ্যালো মালিক 0'))
        self.assertIn('লেখা</p>', preview['html'])
        bad = self.client.post(reverse('hq_email_preview'), {**data, 'audience': 'shop', 'shop': str(self.shops[2].pk)}).json()
        self.assertIn('ইমেইল ঠিকানা নেই', bad['error'])

        response = self.compose(action='test')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mail.outbox[-1].to, ['admin@sellpunch.com'])
        self.assertTrue(mail.outbox[-1].subject.startswith('[টেস্ট] '))
        self.assertFalse(EmailCampaign.objects.exists())

        response = self.compose(subject='', button_url='javascript:alert(1)')
        self.assertContains(response, 'বিষয় লিখুন')
        self.assertContains(response, 'বোতামের লিংক')
        self.assertFalse(EmailCampaign.objects.exists())
        # HTML লেখা হুবহু দেখায়, চলে না
        self.assertIn('&lt;script&gt;', str(hq_mail.body_html('<script>alert(1)</script>')))

    def test_only_superuser(self):
        user = User.objects.get(phone_number='01711111110')
        self.client.force_login(user)
        self.assertNotEqual(self.client.get(reverse('hq_emails')).status_code, 200)
        self.assertNotEqual(self.client.post(reverse('hq_email_preview'), {}).status_code, 200)

    def test_owner_without_email_is_asked(self):
        owner = self.shops[2].user
        self.client.force_login(owner)
        self.assertContains(self.client.get(reverse('dashboard')), 'আপনার ইমেইল ঠিকানা দিন')
        self.client.force_login(self.shops[0].user)
        self.assertNotContains(self.client.get(reverse('dashboard')), 'আপনার ইমেইল ঠিকানা দিন')
        robots = self.client.get('/robots.txt').content.decode()
        self.assertIn('Disallow: /email/', robots)
