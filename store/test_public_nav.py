# store/test_public_nav.py
"""পাবলিক পাতার উপরের বার আর লগইন/সাইনআপ: কম আইটেম, ফোনেও লগইন, যে পাতায় আছেন তার বোতাম লুকানো, কাজের লিংক বোতাম।"""
import re

from django.test import TestCase
from django.urls import reverse


def nav(html):
    return re.search(r'<nav class="nav">.*?</nav>|<header class="ss-nav">.*?</header>', html, re.S).group(0)


class PublicNavTests(TestCase):
    def test_landing_nav_is_short_and_has_login(self):
        html = self.client.get('/').content.decode()
        links = re.search(r'<div class="nav-links">(.*?)</div>', html, re.S).group(1)
        self.assertEqual(re.findall(r'>([^<]+)</a>', links), ['ফিচার', 'দাম', 'গাইড', 'ব্লগ', 'আয় করুন'])
        top = nav(html)
        self.assertIn('class="btn btn-sm nav-login"', top)
        self.assertIn('<span class="cta-short">ফ্রি শুরু</span>', top)
        self.assertNotIn('লাইভ ডেমো</a>', re.search(r'<div class="nav-cta">.*?</div>', top, re.S).group(0))

    def test_auth_pages_hide_their_own_button(self):
        login = nav(self.client.get(reverse('login')).content.decode())
        self.assertNotIn('class="ss-btn-ghost"', login)
        self.assertIn('class="ss-btn-brand"', login)
        signup = nav(self.client.get(reverse('signup')).content.decode())
        self.assertIn('class="ss-btn-ghost"', signup)
        self.assertNotIn('class="ss-btn-brand"', signup)

    def test_actions_are_buttons(self):
        login = self.client.get(reverse('login')).content.decode()
        self.assertIn(f'<a class="auth-pill" href="{reverse("password_forgot")}">', login)
        self.assertIn(f'<a href="{reverse("signup")}" class="auth-btn-line">', login)
        signup = self.client.get(reverse('signup')).content.decode()
        self.assertIn(f'<a href="{reverse("login")}" class="auth-btn-line">', signup)
        self.assertIn('class="auth-btn-soft"', signup)
        for page in (reverse('password_forgot'),):
            self.assertIn('class="auth-btn-line"', self.client.get(page).content.decode())

    def test_failed_login_keeps_the_number(self):
        response = self.client.post(reverse('login'), {'username': '01711112222', 'password': 'nope'})
        self.assertContains(response, 'value="01711112222"')
