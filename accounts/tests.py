from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store.models import Shop

User = get_user_model()


def signup_data(**overrides):
    data = {'shop_name': 'Munna Fashion', 'subdomain': 'munnafashion', 'phone': '01712345678',
            'email': 'munna@example.com', 'password': 'secret12', 'password2': 'secret12', 'website': ''}
    data.update(overrides)
    return data


class OnePageSignupTests(TestCase):
    def setUp(self):
        cache.clear()   # সাইনআপের রেট-লিমিট গণনা টেস্টের মধ্যে যেন না জমে

    def test_signup_creates_user_shop_and_trial_in_one_step(self):
        response = self.client.post(reverse('signup'), signup_data())
        self.assertRedirects(response, reverse('contact_verify'), fetch_redirect_response=False)   # আগে নম্বর যাচাই
        user = User.objects.get(phone_number='01712345678')
        shop = Shop.objects.get(user=user)
        self.assertEqual(shop.slug, 'munnafashion')
        self.assertEqual(shop.name, 'Munna Fashion')
        self.assertEqual(shop.subscription_plan, 'Trial')        # ৩০ দিন Premium-এর সব সুবিধা
        self.assertGreater(shop.trial_ends_at, timezone.now() + timedelta(days=29))
        self.assertEqual(shop.owner_email, 'munna@example.com')
        self.assertTrue(shop.contact_verify_required)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('contact_verify'), fetch_redirect_response=False)
        Shop.objects.filter(pk=shop.pk).update(contact_verify_required=False)      # কোড মিললে
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_bengali_shop_name_with_own_subdomain(self):
        self.client.post(reverse('signup'), signup_data(shop_name='রহিম ফ্যাশন হাউস', subdomain='Rahim-Fashion'))
        self.assertEqual(Shop.objects.get().slug, 'rahim-fashion')

    def test_phone_formats_are_normalized(self):
        self.client.post(reverse('signup'), signup_data(phone='+880 1712-345678'))
        self.assertTrue(User.objects.filter(phone_number='01712345678').exists())

    def test_invalid_and_reserved_and_taken_subdomains_rejected(self):
        for bad in ['ab', '-shop', 'shop-', 'my shop', 'admin', 'www', 'দোকান']:
            response = self.client.post(reverse('signup'), signup_data(subdomain=bad))
            self.assertEqual(response.status_code, 200, bad)
            self.assertTrue(response.context['form'].errors.get('subdomain'), bad)
        self.client.post(reverse('signup'), signup_data())
        self.client.logout()
        response = self.client.post(reverse('signup'), signup_data(phone='01812345678'))
        self.assertIn('munnafashion2', response.context['form'].errors['subdomain'][0])
        self.assertEqual(Shop.objects.count(), 1)

    def test_duplicate_phone_and_password_mismatch(self):
        User.objects.create_user(phone_number='01712345678', password='x123456')
        response = self.client.post(reverse('signup'), signup_data())
        self.assertIn('phone', response.context['form'].errors)
        response = self.client.post(reverse('signup'), signup_data(phone='01912345678', password2='other123'))
        self.assertIn('password2', response.context['form'].errors)
        self.assertFalse(Shop.objects.exists())

    def test_honeypot_blocks_bots(self):
        self.client.post(reverse('signup'), signup_data(website='http://spam'))
        self.assertFalse(User.objects.exists())

    def test_check_subdomain_endpoint(self):
        Shop.objects.create(user=User.objects.create_user(phone_number='01700000001', password='x123456'),
                            name='Taken', slug='taken')
        ok = self.client.get(reverse('check_subdomain'), {'s': 'freshname'}).json()
        self.assertTrue(ok['ok'])
        taken = self.client.get(reverse('check_subdomain'), {'s': 'taken'}).json()
        self.assertFalse(taken['ok'])
        self.assertEqual(taken['suggestion'], 'taken2')


class LoginTests(TestCase):
    def test_phone_login_accepts_country_code(self):
        User.objects.create_user(phone_number='01798765432', password='Strong-pass-1')
        response = self.client.post(reverse('login'), {'username': '+8801798765432', 'password': 'Strong-pass-1'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)


class SignupLandsOnDashboardTests(TestCase):
    """নতুন সেলার সাইনআপ করলেই ড্যাশবোর্ডে — উত্তর পথে হারালেও (নেট/সার্ভার এক মুহূর্ত কেটে গেলে) আবার চাপলে ড্যাশবোর্ডে।"""

    def setUp(self):
        cache.clear()

    def test_signup_logs_in_and_opens_the_dashboard(self):
        response = self.client.post(reverse('signup'), signup_data(), follow=True)
        self.assertEqual(response.redirect_chain[0], (reverse('contact_verify'), 302))   # আগে নম্বর যাচাই
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'store/contact_verify.html')
        self.assertIn('স্বাগতম! Munna Fashion-এর অ্যাকাউন্ট তৈরি হয়েছে', [str(m) for m in response.context['messages']][0])
        # লগইন থাকা অবস্থায় হোমপেজ, সাইনআপ বা লগইন পাতা খুললেও ড্যাশবোর্ডে
        for url in ('/', reverse('signup'), reverse('login')):
            self.assertRedirects(self.client.get(url), reverse('dashboard'), fetch_redirect_response=False)

    def test_same_form_sent_again_after_a_lost_reply_opens_the_dashboard(self):
        self.client.post(reverse('signup'), signup_data())
        self.client.logout()                                   # উত্তর হারিয়েছে: ব্রাউজারে লগইনের কুকি পৌঁছায়নি
        response = self.client.post(reverse('signup'), signup_data(phone='+8801712345678', subdomain='MunnaFashion'))
        self.assertRedirects(response, reverse('dashboard'), fetch_redirect_response=False)
        self.assertEqual(Shop.objects.count(), 1)              # দ্বিতীয় দোকান তৈরি হয়নি

    def test_lost_reply_rescue_needs_the_same_password_subdomain_and_a_fresh_account(self):
        self.client.post(reverse('signup'), signup_data())
        self.client.logout()
        for data in (signup_data(password='wrong-pass1', password2='wrong-pass1'), signup_data(subdomain='otherfashion')):
            response = self.client.post(reverse('signup'), data)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'এই নম্বরে আগে থেকেই একটা অ্যাকাউন্ট আছে')
        User.objects.filter(phone_number='01712345678').update(date_joined=timezone.now() - timedelta(hours=2))
        response = self.client.post(reverse('signup'), signup_data())
        self.assertContains(response, 'এই নম্বরে আগে থেকেই একটা অ্যাকাউন্ট আছে')   # পুরনো অ্যাকাউন্ট → লগইন পাতা
