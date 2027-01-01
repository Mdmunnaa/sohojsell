"""একাধিক কন্টেইনারে চালানোর প্রস্তুতি — cloudflare/wrangler.jsonc আর ক্যাশের নিয়ম ঠিক আছে কিনা।"""
import re
from pathlib import Path

from django.conf import settings
from django.core.cache import caches
from django.test import SimpleTestCase, TestCase

ROOT = Path(settings.BASE_DIR)


def _jsonc_number(text, key):
    found = re.search(rf'"{key}"\s*:\s*"?(\d+)"?', text)
    return int(found.group(1)) if found else None


class WranglerLimitsTests(SimpleTestCase):
    def test_max_instances_covers_old_and_new_sets(self):
        """Secret বদলালে/deploy-এ পুরনো + নতুন দুই সেট কন্টেইনার একসাথে থাকে — max_instances তার কম হলে নতুনগুলো চালুই হবে না।"""
        config = (ROOT / 'cloudflare' / 'wrangler.jsonc').read_text(encoding='utf-8')
        helpers = (ROOT / 'cloudflare' / 'src' / 'instances.ts').read_text(encoding='utf-8')
        max_instances = _jsonc_number(config, 'max_instances')
        wanted = _jsonc_number(config, 'APP_INSTANCES')
        cap = int(re.search(r'MAX_APP_INSTANCES\s*=\s*(\d+)', helpers).group(1))
        self.assertIsNotNone(wanted)
        self.assertLessEqual(wanted, cap)
        self.assertGreaterEqual(max_instances, 2 * cap)

    def test_startup_uses_locked_migrate(self):
        script = (ROOT / 'deploy' / 'container-start.sh').read_text(encoding='utf-8')
        self.assertIn('manage.py migrate_once', script)
        self.assertNotIn('manage.py migrate --no-input', script)


class SharedCacheTests(TestCase):
    def test_shared_cache_is_in_the_database(self):
        """যা সব কন্টেইনারে একসাথে মুছতে হয় তা 'shared'-এ — ডাটাবেসে, প্রসেসের মেমরিতে না।"""
        self.assertIn('DatabaseCache', settings.CACHES['shared']['BACKEND'])
        caches['shared'].set('probe', 5, 30)
        self.assertEqual(caches['shared'].get('probe'), 5)

    def test_domain_answer_is_forgotten_in_shared_cache(self):
        from store import domains
        caches['shared'].set(domains.ASK_CACHE + 'rahim.com', True, 600)
        domains._forget_ask('rahim.com')
        self.assertIsNone(caches['shared'].get(domains.ASK_CACHE + 'rahim.com'))


class ServerTimingTests(TestCase):
    def test_every_response_says_how_long_it_took(self):
        response = self.client.get('/')
        timing = response['Server-Timing']
        self.assertRegex(timing, r'^app;dur=\d+, db;dur=\d+;desc="\d+ queries"$')
