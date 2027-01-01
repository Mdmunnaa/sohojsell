"""
নিজের ডোমেইন, AWS Lightsail-এর Caddy দিয়ে (store/domains.py-এর "proxy" পথ, deploy/edge/, cloudflare/src/edge.ts)।
Cloudflare for SaaS না পেলে এই পথেই চলবে — তাই আগে থেকে পুরোটা পরীক্ষা করে রাখা।
"""
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests
from django.core.cache import cache, caches
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import domains
from .models import Shop
from .tests import ShopTestMixin

ROOT = Path(__file__).resolve().parent.parent
KEY = 'k' * 64
EDGE_IP = '203.0.113.7'



def _clear_caches():
    """ডোমেইনের উত্তর 'shared' ক্যাশে (ডাটাবেসে) থাকে, বাকিগুলো মেমরিতে — দুটোই খালি।"""
    cache.clear()
    caches['shared'].clear()

class FakeNet:
    """DNS (store.domains._ips) আর https (requests.get) — দুটোরই ছোট নকল।"""

    def __init__(self):
        self.dns = {'shops.sellpunch.com': {EDGE_IP}}
        self.edge_up = True
        self.edge_body = 'sellpunch-edge ok'
        self.sites = {}             # ডোমেইন → 'ok' | 'ssl' | 'nomark' | 'down'
        self.fetched = []

    def ips(self, host):
        return set(self.dns.get(host, set()))

    def get(self, url, **kwargs):
        self.fetched.append(url)
        host = re.match(r'https://([^/]+)/', url).group(1)
        if host == 'shops.sellpunch.com':
            if not self.edge_up:
                raise requests.ConnectionError('edge down')
            return SimpleNamespace(status_code=200, headers={}, text=self.edge_body)
        state = self.sites.get(host, 'down')
        if state == 'ssl':
            raise requests.exceptions.SSLError('certificate verify failed')
        if state == 'slow':                     # Caddy তখনো Let's Encrypt থেকে সার্টিফিকেট আনছে
            raise requests.exceptions.ConnectTimeout('timed out')
        if state == 'down':
            raise requests.ConnectionError('refused')
        headers = {} if state == 'nomark' else {domains.EDGE_MARK_HEADER: '1'}
        return SimpleNamespace(status_code=302, headers=headers)


@override_settings(STORE_BASE_DOMAIN='sellpunch.com', ALLOWED_HOSTS=['*'], DOMAIN_PROXY_SECRET=KEY,
                   CUSTOM_DOMAIN_IP=EDGE_IP, CLOUDFLARE_API_TOKEN='', CLOUDFLARE_ZONE_ID='', CUSTOM_DOMAIN_MODE='')
class CustomDomainProxyTests(ShopTestMixin, TestCase):

    def setUp(self):
        _clear_caches()
        self.net = FakeNet()
        for target, fake in (('store.domains._ips', self.net.ips), ('requests.get', self.net.get),
                             ('store.domains.time.sleep', lambda s: None)):
            patcher = mock.patch(target, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user, self.shop = self.make_shop(slug='rahim', subscription_plan='Premium',
                                              valid_until=timezone.localdate() + timedelta(days=20))

    def _save(self, domain):
        return self.client.post(reverse('website_settings'), {'section': 'domain', 'custom_domain': domain},
                                follow=True).content.decode()

    def _verify(self):
        return self.client.post(reverse('website_settings'), {'section': 'domain', 'action': 'verify'},
                                follow=True).content.decode()

    def _ask(self, domain, key=KEY):
        return self.client.get(reverse('domain_ask'), {'key': key, 'domain': domain}, HTTP_HOST='sellpunch.com')

    def _status(self):
        self.shop.refresh_from_db()
        return self.shop.custom_domain_status

    def test_mode_selection(self):
        self.assertEqual(domains.mode(), 'proxy')
        self.assertTrue(domains.automatic())
        with self.settings(CLOUDFLARE_API_TOKEN='t', CLOUDFLARE_ZONE_ID='z'):
            self.assertEqual(domains.mode(), 'proxy')                    # দুটো থাকলে Lightsail
            with self.settings(CUSTOM_DOMAIN_MODE='cloudflare'):
                self.assertEqual(domains.mode(), 'cloudflare')
        with self.settings(DOMAIN_PROXY_SECRET='short'):
            self.assertEqual(domains.mode(), 'manual')                   # ছোট চাবি চলে না
        with self.settings(CUSTOM_DOMAIN_MODE='cloudflare'):
            self.assertEqual(domains.mode(), 'proxy')                    # টোকেন ছাড়া cloudflare বলা যায় না

    def test_ask_only_for_shop_domains(self):
        Shop.objects.filter(pk=self.shop.pk).update(custom_domain='www.rahimfashion.com')
        self.assertEqual(self._ask('www.rahimfashion.com').status_code, 200)
        self.assertEqual(self._ask('rahimfashion.com').status_code, 200)            # www ছাড়া রূপটাও
        self.assertEqual(self._ask('WWW.RahimFashion.com.').status_code, 200)
        self.assertEqual(self._ask('www.rahimfashion.com')['Cache-Control'], 'no-store')
        for domain in ('www.other.com', 'rahim.sellpunch.com', 'shops.sellpunch.com', '203.0.113.7', 'localhost', ''):
            self.assertEqual(self._ask(domain).status_code, 404, domain)
        for key in ('', 'wrong', KEY[:-1]):
            self.assertEqual(self._ask('www.rahimfashion.com', key=key).status_code, 404)
        with self.settings(DOMAIN_PROXY_SECRET=''):
            self.assertEqual(self._ask('www.rahimfashion.com', key='').status_code, 404)
        # প্যাকেজে নিজের ডোমেইন না থাকলে সার্টিফিকেটও না
        _clear_caches()
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Basic')
        self.assertEqual(self._ask('www.rahimfashion.com').status_code, 404)

    def test_saving_forgets_an_earlier_no(self):
        self.assertEqual(self._ask('www.newshop.com').status_code, 404)          # সেলার DNS আগে দিয়ে ঢুকেছিলেন
        self._save('www.newshop.com')
        self.assertEqual(self._ask('www.newshop.com').status_code, 200)          # সেভ করতেই "না" ভুলে যায়

    def test_save_verify_and_go_live(self):
        page = self._save('www.rahimfashion.com')
        self.assertEqual(self._status(), 'pending')
        for text in ['<code>CNAME</code>', '<code>shops.sellpunch.com</code>', f'<code>{EDGE_IP}</code>', 'ঐচ্ছিক',
                     'আলাদা Redirect লাগবে না', 'পার্কিং পেজের রেকর্ড']:
            self.assertIn(text, page)
        self.assertNotIn('Redirect / Forwarding', page)
        # DNS এখনো আসেনি — https-এ ঢোকার চেষ্টাই হয় না
        page = self._verify()
        self.assertIn('এখনো আমাদের দিকে আসছে না', page)
        self.assertEqual(self.net.fetched, [])
        # DNS এসেছে, সার্টিফিকেট এখনো না
        self.net.dns['www.rahimfashion.com'] = {EDGE_IP}
        self.net.sites['www.rahimfashion.com'] = 'ssl'
        page = self._verify()
        self.assertIn('DNS মিলেছে', page)
        self.assertIn('SSL এখনো তৈরি হয়নি', page)
        self.assertEqual(self._status(), 'dns_ok')
        self.assertIn('আবার &quot;যাচাই করুন&quot; চাপুন', page)
        self.net.sites['www.rahimfashion.com'] = 'slow'
        self.assertIn('SSL এখনো তৈরি হয়নি', self._verify())
        self.assertEqual(self._status(), 'dns_ok')
        # পুরো পথ কাজ করছে (Worker-এর X-SP-Edge: 1) → চালু
        self.net.sites['www.rahimfashion.com'] = 'ok'
        page = self._verify()
        self.assertIn('www.rahimfashion.com চালু আছে', page)
        self.assertEqual(self._status(), 'live')
        self.assertEqual(self.net.fetched[-1], 'https://www.rahimfashion.com/healthz/')
        self.assertEqual(self.shop.storefront_url, 'https://www.rahimfashion.com/')
        self.assertFalse(domains.pending_for_master().exists())                  # HQ-তে হাতে কিছু না
        # Caddy থেকে আসা রিকোয়েস্ট Django-তে আগের মতোই দোকান খোলে (Worker ঠিকানা বদলে পাঠায়)
        self.assertEqual(self.client.get('/', HTTP_HOST='www.rahimfashion.com').status_code, 200)
        self.assertEqual(self.client.get('/', HTTP_HOST='rahimfashion.com')['Location'], 'https://www.rahimfashion.com/')

    def test_verify_explains_problems(self):
        self._save('www.rahimfashion.com')
        self.net.dns['www.rahimfashion.com'] = {EDGE_IP}
        self.net.sites['www.rahimfashion.com'] = 'nomark'                        # Caddy আছে, Worker চাবি মেলায়নি
        self.assertIn('আমাদের সার্ভারের দিকে সমস্যা', self._verify())
        self.assertEqual(self._status(), 'dns_ok')
        self.net.dns['www.rahimfashion.com'] = {EDGE_IP, '2001:db8::1'}         # পুরনো AAAA
        page = self._verify()
        self.assertIn('AAAA', page)
        self.assertEqual(self._status(), 'pending')
        self.net.dns['www.rahimfashion.com'] = {'104.21.1.1'}                     # Cloudflare-এর কমলা মেঘ চালু
        self.assertIn('এখনো আমাদের দিকে আসছে না', self._verify())

    def test_save_goes_live_at_once_when_dns_is_ready(self):
        self.net.dns['www.rahimfashion.com'] = {EDGE_IP}
        self.net.sites['www.rahimfashion.com'] = 'ok'
        self.assertIn('www.rahimfashion.com চালু আছে', self._save('www.rahimfashion.com'))
        self.assertEqual(self._status(), 'live')

    def test_bare_domain_gets_an_a_record(self):
        page = self._save('rahimfashion.com')
        rows = domains.dns_records('rahimfashion.com')
        self.assertEqual([(r['type'], r['name'], r['value'], r['required']) for r in rows],
                         [('A', '@', EDGE_IP, True), ('CNAME', 'www', 'shops.sellpunch.com', False)])
        self.assertIn('এই রেকর্ডগুলো', page)
        self.assertNotIn('CNAME দিতে দেয় না', page)
        self.net.dns['rahimfashion.com'] = {EDGE_IP}
        self.net.sites['rahimfashion.com'] = 'ok'
        self._verify()
        self.assertEqual(self._status(), 'live')
        # CUSTOM_DOMAIN_IP না দিলে shops.sellpunch.com থেকে খুঁজে নেয়
        with self.settings(CUSTOM_DOMAIN_IP=''):
            _clear_caches()
            self.assertEqual(domains.edge_ip(), EDGE_IP)
            self.net.dns['shops.sellpunch.com'] = {'2001:db8::7', '198.51.100.9'}
            _clear_caches()
            self.assertEqual(domains.edge_ip(), '198.51.100.9')

    def test_daily_check(self):
        self._save('www.rahimfashion.com')
        with mock.patch('store.sms.notify') as notify:
            # Lightsail বন্ধ — কিছুই বদলায় না, কাউকে SMS না
            self.net.edge_up = False
            self.assertIn('error', domains.refresh_all())
            self.net.edge_up = True
            self.net.edge_body = 'OK'                      # DNS এখনো অন্য সার্ভারে (পুরনো Render-এর /healthz)
            self.assertIn('error', domains.refresh_all())
            self.net.edge_body = 'sellpunch-edge ok'
            # DNS আর https ঠিক — চালু + SMS
            self.net.dns['www.rahimfashion.com'] = {EDGE_IP}
            self.net.sites['www.rahimfashion.com'] = 'ok'
            self.assertEqual(domains.refresh_all()['live'], 1)
            self.assertIn('www.rahimfashion.com চালু হয়ে গেছে', notify.call_args[0][1])
            # চালু থাকলে শুধু DNS দেখা — https-এর গোলমালে নামে না
            self.net.sites['www.rahimfashion.com'] = 'down'
            fetched = len(self.net.fetched)
            self.assertEqual(domains.refresh_all()['down'], 0)
            self.assertEqual(self.net.fetched[fetched:], ['https://shops.sellpunch.com/healthz'])
            self.assertEqual(self._status(), 'live')
            # DNS সরে গেছে (দুবার দেখে) — সাবডোমেইনে ফেরা + SMS
            del self.net.dns['www.rahimfashion.com']
            self.assertEqual(domains.refresh_all()['down'], 1)
            self.assertIn('rahim.sellpunch.com', notify.call_args[0][1])
            self.assertEqual(self._status(), 'pending')
            self.assertEqual(notify.call_count, 2)
        # সময় ফুরালে বাকিগুলো কাল
        self.assertTrue(domains.refresh_all(budget=-1).get('more'))

    def test_manual_and_cloudflare_tabs_unchanged(self):
        with self.settings(DOMAIN_PROXY_SECRET=''):
            self.assertEqual(domains.mode(), 'manual')
            self.assertEqual(domains.dns_records('www.rahimfashion.com'),
                             [{'type': 'CNAME', 'name': 'www', 'value': 'shops.sellpunch.com', 'required': True}])
            self.assertEqual(domains.dns_records('rahimfashion.com'),
                             [{'type': 'CNAME', 'name': '@', 'value': 'shops.sellpunch.com', 'required': True}])
            page = self._save('www.rahimfashion.com')
            self.assertIn('Redirect / Forwarding', page)
            self.assertNotIn(EDGE_IP, page)


class EdgeKitTests(TestCase):
    """deploy/edge (Caddy), cloudflare/src/edge.ts (Worker) আর Django — তিন জায়গার নাম আর ঠিকানা এক থাকতে হবে।"""

    def setUp(self):
        self.caddyfile = (ROOT / 'deploy/edge/Caddyfile').read_text()
        self.setup = (ROOT / 'deploy/edge/setup.sh').read_text()
        self.worker = (ROOT / 'cloudflare/src/edge.ts').read_text()
        self.index = (ROOT / 'cloudflare/src/index.ts').read_text()

    def test_setup_script_carries_the_same_caddyfile(self):
        embedded = re.search(r"<<'CADDYFILE'\n(.*?)\nCADDYFILE\n", self.setup, re.S).group(1)
        self.assertEqual(embedded + '\n', self.caddyfile)

    def test_names_match(self):
        self.assertIn(f"ask https://{{$SP_APP_HOST}}{reverse('domain_ask')}?key={{$SP_PROXY_KEY}}", self.caddyfile)
        for header, const in (('X-SP-Host', 'EDGE_HOST_HEADER'), ('X-SP-Client-IP', 'EDGE_IP_HEADER'),
                              ('X-SP-Proxy-Key', 'EDGE_KEY_HEADER')):
            self.assertIn(f'header_up {header} ', self.caddyfile)
            self.assertIn(f"export const {const} = '{header}';", self.worker)
        self.assertIn(f"export const EDGE_MARK_HEADER = '{domains.EDGE_MARK_HEADER}';", self.worker)
        self.assertIn('readEdge(headers, vars.DOMAIN_PROXY_SECRET)', self.index)
        for name in ('SP_PROXY_KEY', 'SP_APP_HOST', 'SP_EDGE_HOST', 'SP_ACME_EMAIL'):
            self.assertIn('{$%s}' % name, self.caddyfile)
            self.assertIn(f'{name}=${name}', self.setup)               # env ফাইলে লেখা হয়
        self.assertIn('respond "sellpunch-edge ok" 200', self.caddyfile)   # domains.edge_up এটা দেখে
        self.assertIn('/healthz', self.caddyfile)

    def test_setup_script_is_valid_bash(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash নেই')
        result = subprocess.run([bash, '-n', str(ROOT / 'deploy/edge/setup.sh')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((ROOT / 'deploy/edge/setup.sh').stat().st_mode & 0o111)
