"""লাইভে বিক্রি (store/live.py) — প্যাকেজ, কোড, "নিলাম", লাইন, সময় শেষ, অর্ডার, অনলাইন পেমেন্ট, একসাথে চাপা।"""
import json
import threading
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import live
from .models import LiveClaim, LiveItem, LiveSession, Order, Product, ProductVariant, Shop

User = get_user_model()


class LiveBase:
    slug = 'liveshop'

    def make(self, plan='Trial', **shop_fields):
        cache.clear()
        self.user = User.objects.create_user(phone_number='01722200001', password='Test-pass-123')
        self.shop = Shop.objects.create(user=self.user, name='Fashion Point', phone='01722200001', address='Savar',
                                        slug=self.slug, subscription_plan=plan, **shop_fields)
        self.seller = Client()
        self.seller.force_login(self.user)
        self.saree = Product.objects.create(shop=self.shop, name='Jamdani Saree', price=2500, cost_price=1800,
                                            stock_quantity=1)
        self.panjabi = Product.objects.create(shop=self.shop, name='Cotton Panjabi', price=1200, cost_price=800,
                                              stock_quantity=5)
        self.tee = Product.objects.create(shop=self.shop, name='Tee', price=450, cost_price=250, stock_quantity=1,
                                          has_variants=True)
        self.tee_m = ProductVariant.objects.create(product=self.tee, name='M', stock_quantity=1)
        self.tee_l = ProductVariant.objects.create(product=self.tee, name='L', stock_quantity=0)
        self.rice = Product.objects.create(shop=self.shop, name='Rice', price=80, cost_price=60, stock_quantity=50,
                                           unit='kg')
        self.session = LiveSession.objects.create(shop=self.shop, title='Friday saree live')
        live.set_items(self.session, [self.saree.id, self.panjabi.id, self.tee.id])
        self.items = {i.product_id: i for i in self.session.items.all()}

    # ---------------------------------------------------------------- সাহায্যকারী
    def url(self, name, *args):
        return reverse(name, args=[self.slug, *args])

    def customer(self):
        c = Client()
        c.get(self.url('storefront_live'))
        return c

    def post(self, c, name, data):
        return c.post(self.url(name), json.dumps(data), content_type='application/json').json()

    def take(self, c, product, key=None):
        item = self.items[product.id]
        return self.post(c, 'storefront_live_claim', {'item': item.id, 'key': key if key is not None else product.id})

    def order(self, c, claim_id, key, payment='cod', **extra):
        from .delivery import zones_for
        data = {'cart': [{'id': key, 'qty': 1}] if key is not None else [], 'live_claim': claim_id, 'name': 'Nadia', 'phone': '01812345678',
                'address': 'Banani, Dhaka', 'zone': zones_for(self.shop)[0].id, 'payment': payment} | extra
        return c.post(self.url('storefront_place_order'), json.dumps(data), content_type='application/json').json()

    def go_live(self):
        live.start(self.session)
        self.session.refresh_from_db()


class LivePlanAndSetupTests(LiveBase, TestCase):
    def test_basic_plan_has_no_live(self):
        self.make(plan='Basic', valid_until=timezone.localdate() + timedelta(days=20))
        page = self.seller.get(reverse('live_list'))
        self.assertContains(page, 'Premium আর Platinum প্যাকেজে আছে')
        self.assertRedirects(self.seller.get(reverse('live_new')), reverse('live_list'))
        data = self.seller.post(reverse('live_action', args=[self.session.id]), {'action': 'start'}).json()
        self.assertFalse(data['ok'])
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, LiveSession.DRAFT)
        # কাস্টমারের পাতা দোকানের হোমে যায়, "নিলাম" কাজ করে না
        LiveSession.objects.filter(pk=self.session.pk).update(status=LiveSession.LIVE)
        self.assertRedirects(Client().get(self.url('storefront_live')), self.url('storefront_home'),
                             fetch_redirect_response=False)
        self.assertFalse(self.take(Client(), self.saree)['ok'])

    def test_premium_and_trial_have_live(self):
        self.make(plan='Premium', valid_until=timezone.localdate() + timedelta(days=20))
        self.assertTrue(live.plans.has_live(self.shop))
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Trial')
        self.shop.refresh_from_db()
        self.assertTrue(live.plans.has_live(self.shop))
        Shop.objects.filter(pk=self.shop.pk).update(subscription_plan='Platinum')
        self.shop.refresh_from_db()
        self.assertTrue(live.plans.has_live(self.shop))

    def test_create_live_gives_codes_in_picked_order(self):
        self.make()
        response = self.seller.post(reverse('live_new'), {
            'title': 'Eid live', 'hold': '15', 'payment_rule': '',
            'products': f'{self.panjabi.id},{self.saree.id},{self.rice.id}'})
        session = LiveSession.objects.exclude(pk=self.session.pk).get()
        self.assertRedirects(response, reverse('live_control', args=[session.id]), fetch_redirect_response=False)
        codes = dict(session.items.values_list('product_id', 'code'))
        self.assertEqual(codes, {self.panjabi.id: 1, self.saree.id: 2})           # কেজির পণ্য বাদ
        self.assertEqual(session.hold_minutes, 15)
        # বদলানো: আগের কোড একই থাকে, নতুনটা পরের নম্বর
        self.seller.post(reverse('live_edit', args=[session.id]), {
            'title': 'Eid live', 'hold': '10', 'products': f'{self.saree.id},{self.tee.id}'})
        codes = dict(session.items.values_list('product_id', 'code'))
        self.assertEqual(codes, {self.saree.id: 2, self.tee.id: 3})
        # বদলানোর পাতায় আগের পণ্য আর কোড JS-এ ঠিকঠাক (HTML-এ escape হয়ে স্ক্রিপ্ট ভাঙে না)
        html = self.seller.get(reverse('live_edit', args=[session.id])).content.decode()
        self.assertIn(f'codes = {{"{self.saree.id}": 2, "{self.tee.id}": 3}}', html)
        self.assertIn(f'const selected = [{self.saree.id}, {self.tee.id}]', html)

    def test_empty_or_bad_live_is_not_saved(self):
        self.make()
        page = self.seller.post(reverse('live_new'), {'title': 'X live', 'products': str(self.rice.id)})
        self.assertContains(page, 'পিসে বিক্রি হয় এমন পণ্য বাছুন')
        self.assertEqual(LiveSession.objects.count(), 1)
        page = self.seller.post(reverse('live_new'), {'title': 'X live', 'products': ''})
        self.assertContains(page, 'অন্তত একটা পণ্য বাছুন')

    def test_item_with_claims_cannot_be_removed(self):
        self.make()
        self.go_live()
        self.assertTrue(self.take(self.customer(), self.saree)['ok'])
        page = self.seller.post(reverse('live_edit', args=[self.session.id]), {
            'title': 'Friday saree live', 'products': f'{self.panjabi.id}'})
        self.assertContains(page, 'বাদ দেওয়া যাবে না')
        self.assertEqual(self.session.items.count(), 3)

    def test_seller_pages_and_actions(self):
        self.make()
        for name, args in (('live_list', []), ('live_new', []), ('live_edit', [self.session.id]),
                           ('live_control', [self.session.id]), ('live_state', [self.session.id])):
            self.assertEqual(self.seller.get(reverse(name, args=args)).status_code, 200, name)
        action = reverse('live_action', args=[self.session.id])
        self.assertTrue(self.seller.post(action, {'action': 'start'}).json()['ok'])
        data = self.seller.post(action, {'action': 'show', 'item': self.items[self.panjabi.id].id}).json()
        self.assertEqual(data['state']['current'], self.items[self.panjabi.id].id)
        public = Client().get(self.url('storefront_live_state')).json()
        self.assertEqual(public['session']['current'], self.items[self.panjabi.id].id)
        self.assertFalse(self.seller.post(action, {'action': 'delete'}).json()['ok'])      # চলমান লাইভ মোছা যায় না
        self.assertTrue(self.seller.post(action, {'action': 'end'}).json()['ok'])
        self.assertTrue(self.seller.post(action, {'action': 'delete'}).json()['ok'])
        self.assertFalse(LiveSession.objects.filter(pk=self.session.pk).exists())

    def test_one_live_at_a_time(self):
        self.make()
        other = LiveSession.objects.create(shop=self.shop, title='Second')
        live.set_items(other, [self.panjabi.id])
        self.go_live()
        live.start(other)
        self.session.refresh_from_db()
        self.assertEqual((self.session.status, LiveSession.objects.get(pk=other.pk).status),
                         (LiveSession.ENDED, LiveSession.LIVE))

    def test_other_shop_cannot_touch_live(self):
        self.make()
        intruder = User.objects.create_user(phone_number='01733300001', password='Test-pass-123')
        Shop.objects.create(user=intruder, name='Other', phone='01733300001', address='Dhaka', slug='othershop')
        c = Client()
        c.force_login(intruder)
        self.assertEqual(c.get(reverse('live_control', args=[self.session.id])).status_code, 404)
        self.assertEqual(c.post(reverse('live_action', args=[self.session.id]), {'action': 'start'}).status_code, 404)

    def test_staff_without_order_permission_is_blocked(self):
        from .models import StaffProfile
        self.make()
        staff = User.objects.create_user(phone_number='01744400001', password='Test-pass-123')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_manage_orders=False)
        c = Client()
        c.force_login(staff)
        self.assertNotEqual(c.get(reverse('live_list')).status_code, 200)


class LiveClaimTests(LiveBase, TestCase):
    def setUp(self):
        self.make()
        self.go_live()

    def test_hold_then_sold_out_then_wait_then_promoted_with_sms(self):
        a, b = self.customer(), self.customer()
        first = self.take(a, self.saree)
        self.assertTrue(first['ok'])
        self.assertEqual(first['mine'][0]['status'], 'held')
        self.assertTrue(0 < first['mine'][0]['expires_in'] <= 600)
        again = self.take(a, self.saree)                                     # একই ফোনে আবার চাপা = একই পিস
        self.assertEqual(again['claim'], first['claim'])
        second = self.take(b, self.saree)
        self.assertFalse(second['ok'])
        self.assertTrue(second['can_wait'])
        queued = self.post(b, 'storefront_live_wait', {'item': self.items[self.saree.id].id, 'key': self.saree.id,
                                                       'name': 'Rina', 'phone': '01811112222'})
        self.assertEqual((queued['ok'], queued['status'], queued['position']), (True, 'waiting', 1))
        state = Client().get(self.url('storefront_live_state')).json()['session']
        saree = next(i for i in state['items'] if i['code'] == self.items[self.saree.id].code)
        self.assertEqual((saree['free'], saree['waiting']), (0, 1))
        with mock.patch('store.sms.send_auto') as send, self.captureOnCommitCallbacks(execute=True):
            left = self.post(a, 'storefront_live_leave', {'claim': first['claim']})
        self.assertTrue(left['ok'])
        row = LiveClaim.objects.get(pk=queued['claim'])
        self.assertEqual((row.status, row.offered), (LiveClaim.HELD, True))
        send.assert_called_once()
        self.assertEqual(send.call_args.args[1], '01811112222')
        self.assertIn(f'?o={row.secret}', send.call_args.args[2])
        self.assertIn('/live/', send.call_args.args[2])

    def test_sms_link_adopts_claim_in_another_browser(self):
        b = self.customer()
        self.take(self.customer(), self.saree)
        queued = self.post(b, 'storefront_live_wait', {'item': self.items[self.saree.id].id, 'key': self.saree.id,
                                                       'name': 'Rina', 'phone': '01811112222'})
        row = LiveClaim.objects.get(pk=queued['claim'])
        phone_browser = Client()
        response = phone_browser.get(self.url('storefront_live') + f'?o={row.secret}')
        self.assertRedirects(response, self.url('storefront_live'), fetch_redirect_response=False)
        self.assertEqual(phone_browser.cookies[live.COOKIE].value, row.token)

    def test_waiters_go_first_and_same_phone_once(self):
        a, b, c = self.customer(), self.customer(), self.customer()
        held = self.take(a, self.saree)
        wait = {'item': self.items[self.saree.id].id, 'key': self.saree.id, 'name': 'Rina', 'phone': '01811112222'}
        self.assertTrue(self.post(b, 'storefront_live_wait', wait)['ok'])
        self.assertFalse(self.post(c, 'storefront_live_wait', wait)['ok'])           # একই নম্বর আরেক ব্রাউজারে
        LiveClaim.objects.filter(pk=held['claim']).update(expires_at=timezone.now() - timedelta(seconds=1))
        late = self.take(c, self.saree)                                           # লাইনের মানুষ আগে পান
        self.assertFalse(late['ok'])
        self.assertEqual(LiveClaim.objects.get(token=b.cookies[live.COOKIE].value).status, LiveClaim.HELD)

    def test_hold_expires_and_sweep_hands_piece_to_line(self):
        a, b = self.customer(), self.customer()
        held = self.take(a, self.saree)
        self.post(b, 'storefront_live_wait', {'item': self.items[self.saree.id].id, 'key': self.saree.id,
                                              'name': 'Rina', 'phone': '01811112222'})
        with mock.patch('store.sms.send_auto') as send, self.captureOnCommitCallbacks(execute=True):
            changed = live.sweep(self.shop, now=timezone.now() + timedelta(minutes=11))
        self.assertGreaterEqual(changed, 2)
        self.assertEqual(LiveClaim.objects.get(pk=held['claim']).status, LiveClaim.EXPIRED)
        self.assertEqual(LiveClaim.objects.get(token=b.cookies[live.COOKIE].value).status, LiveClaim.HELD)
        send.assert_called_once()
        mine = a.get(self.url('storefront_live_state') + '?m=1').json()['mine']
        self.assertEqual(mine[0]['status'], 'expired')

    def test_cron_endpoint_sweeps_with_secret_only(self):
        held = self.take(self.customer(), self.saree)
        LiveClaim.objects.filter(pk=held['claim']).update(expires_at=timezone.now() - timedelta(seconds=1))
        with override_settings(CRON_SECRET='s3cret'):
            self.assertEqual(Client().post(reverse('cron_live')).status_code, 404)
            response = Client().post(reverse('cron_live'), HTTP_X_CRON_SECRET='s3cret')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['shops'], 1)
        self.assertEqual(LiveClaim.objects.get(pk=held['claim']).status, LiveClaim.EXPIRED)

    def test_waiters_expire_an_hour_after_the_live_ends(self):
        self.take(self.customer(), self.saree)
        b = self.customer()
        self.post(b, 'storefront_live_wait', {'item': self.items[self.saree.id].id, 'key': self.saree.id,
                                              'name': 'Rina', 'phone': '01811112222'})
        LiveSession.objects.filter(pk=self.session.pk).update(status=LiveSession.ENDED,
                                                              ended_at=timezone.now() - timedelta(hours=2))
        live.sweep(self.shop)
        self.assertEqual(LiveClaim.objects.get(token=b.cookies[live.COOKIE].value).status, LiveClaim.EXPIRED)

    def test_max_holds_per_browser(self):
        Product.objects.filter(pk=self.saree.pk).update(stock_quantity=5)
        ProductVariant.objects.filter(pk=self.tee_m.pk).update(stock_quantity=5)
        extra = Product.objects.create(shop=self.shop, name='Shawl', price=900, cost_price=500, stock_quantity=3)
        live.set_items(self.session, [self.saree.id, self.panjabi.id, self.tee.id, extra.id])
        self.items = {i.product_id: i for i in self.session.items.all()}
        a = self.customer()
        self.assertTrue(self.take(a, self.saree)['ok'])
        self.assertTrue(self.take(a, self.panjabi)['ok'])
        self.assertTrue(self.take(a, self.tee, key=-self.tee_m.id)['ok'])
        self.assertFalse(self.take(a, extra)['ok'])

    def test_variants_need_a_choice(self):
        a = self.customer()
        self.assertFalse(self.take(a, self.tee, key=self.tee.id)['ok'])
        self.assertTrue(self.take(a, self.tee, key=-self.tee_m.id)['ok'])
        gone = self.take(self.customer(), self.tee, key=-self.tee_l.id)
        self.assertEqual((gone['ok'], gone['can_wait']), (False, True))
        self.assertFalse(self.take(a, self.tee, key=-999999)['ok'])

    def test_not_live_means_no_claims(self):
        live.end(self.session)
        data = self.take(self.customer(), self.saree)
        self.assertFalse(data['ok'])

    def test_customer_page_renders(self):
        self.take(self.customer(), self.saree)
        page = Client().get(self.url('storefront_live'))
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn('Friday saree live', html)
        self.assertIn('noindex', html)
        # লাইভ না থাকলে খালি পাতা
        live.end(self.session)
        LiveSession.objects.filter(pk=self.session.pk).update(ended_at=timezone.now() - timedelta(hours=2))
        cache.clear()
        self.assertEqual(Client().get(self.url('storefront_live_state')).json()['session'], None)
        self.assertEqual(Client().get(self.url('storefront_live')).status_code, 200)


class LiveOrderTests(LiveBase, TestCase):
    def setUp(self):
        self.make()
        self.go_live()

    def test_cod_order_from_hold(self):
        a = self.customer()
        held = self.take(a, self.saree)
        data = self.order(a, held['claim'], self.saree.id)
        self.assertTrue(data['success'], data)
        self.assertNotIn('pay', data)
        order = Order.objects.get()
        self.assertEqual(order.live_id, self.session.id)
        self.assertIn('লাইভ: Friday saree live', order.note)
        self.assertEqual(LiveClaim.objects.get(pk=held['claim']).status, LiveClaim.ORDERED)
        self.saree.refresh_from_db()
        self.assertEqual(self.saree.stock_quantity, 0)
        mine = a.get(self.url('storefront_live_state') + '?m=1').json()['mine']
        self.assertEqual(mine[0]['status'], 'ordered')
        self.assertIn(f'/shop/{self.slug}/t/', mine[0]['track'])
        # সেলারের দিক: অর্ডারের তালিকায় লাইভ দিয়ে ছাঁকা, সহকারীর স্ক্রিনে মোট
        page = self.seller.get(reverse('order_list') + f'?live={self.session.id}')
        self.assertContains(page, 'লাইভ: Friday saree live')
        self.assertEqual(list(page.context['orders'].object_list), [order])
        state = self.seller.get(reverse('live_state', args=[self.session.id])).json()
        self.assertEqual((state['orders'], state['amount']), (1, float(order.total_amount)))
        # দ্বিতীয়বার একই আটকানো দিয়ে অর্ডার হয় না
        self.assertFalse(self.order(a, held['claim'], self.saree.id)['success'])

    def test_several_held_pieces_in_one_order_pay_delivery_once(self):
        a = self.customer()
        one, two = self.take(a, self.saree), self.take(a, self.panjabi)
        data = self.order(a, [one['claim'], two['claim']], None,
                          cart=[{'id': self.saree.id, 'qty': 1}, {'id': self.panjabi.id, 'qty': 1}])
        self.assertTrue(data['success'], data)
        order = Order.objects.get()
        self.assertEqual(order.total_amount, Decimal('3700') + order.delivery_charge)
        self.assertIn('কোড 1, 2', order.note)
        self.assertEqual(set(LiveClaim.objects.values_list('status', flat=True)), {LiveClaim.ORDERED})
        # আটকানো নয় এমন জিনিস সাথে জুড়ে দেওয়া যায় না
        three = self.take(a, self.tee, key=-self.tee_m.id)
        data = self.order(a, [three['claim']], None,
                          cart=[{'id': -self.tee_m.id, 'qty': 1}, {'id': self.panjabi.id, 'qty': 1}])
        self.assertFalse(data['success'])

    def test_hold_blocks_regular_checkout(self):
        from .delivery import zones_for
        held = self.take(self.customer(), self.saree)
        regular = {'cart': [{'id': self.saree.id, 'qty': 1}], 'name': 'Karim', 'phone': '01899998888',
                   'address': 'Savar, Dhaka', 'zone': zones_for(self.shop)[0].id, 'payment': 'cod'}
        data = Client().post(self.url('storefront_place_order'), json.dumps(regular),
                             content_type='application/json').json()
        self.assertFalse(data['success'])
        self.assertIn('আটকানো', data['error'])
        LiveClaim.objects.filter(pk=held['claim']).update(expires_at=timezone.now() - timedelta(seconds=1))
        data = Client().post(self.url('storefront_place_order'), json.dumps(regular),
                             content_type='application/json').json()
        self.assertTrue(data['success'], data)

    def test_expired_foreign_or_changed_claim_is_rejected(self):
        a, b = self.customer(), self.customer()
        held = self.take(a, self.panjabi)
        self.assertFalse(self.order(b, held['claim'], self.panjabi.id)['success'])          # অন্যের আটকানো
        data = self.order(a, held['claim'], self.panjabi.id, cart=[{'id': self.panjabi.id, 'qty': 2}])
        self.assertFalse(data['success'])                                                    # পরিমাণ বদলানো
        self.assertFalse(self.order(a, held['claim'], self.saree.id)['success'])            # অন্য পণ্য
        LiveClaim.objects.filter(pk=held['claim']).update(expires_at=timezone.now() - timedelta(seconds=1))
        data = self.order(a, held['claim'], self.panjabi.id)
        self.assertFalse(data['success'])
        self.assertIn('সময় শেষ', data['error'])
        self.assertFalse(Order.objects.exists())

    def test_order_after_live_ends_within_the_hour(self):
        a = self.customer()
        held = self.take(a, self.panjabi)
        live.end(self.session)
        self.assertTrue(self.order(a, held['claim'], self.panjabi.id)['success'])

    def test_english_shop_messages(self):
        Shop.objects.filter(pk=self.shop.pk).update(storefront_language='en')
        a = self.customer()
        html = a.get(self.url('storefront_live')).content.decode()
        self.assertIn('lang="en"', html)
        held = self.take(a, self.saree)
        gone = self.take(self.customer(), self.saree)
        self.assertEqual(gone['error'], 'This item is no longer available.')
        LiveClaim.objects.filter(pk=held['claim']).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.order(a, held['claim'], self.saree.id)['error'],
                         'Time is up and the item is no longer held for you. Try again on the live page.')


@override_settings(PAYSTATION_TEST_SHOPS=['liveshop'])
@mock.patch('store.payments.VERIFY_RETRY_WAIT', 0)
class LiveOnlinePaymentTests(LiveBase, TestCase):
    def setUp(self):
        self.make(payment_rule='online_only', payout_method='bKash', payout_account='01711111111')
        self.go_live()

    def _pay_order(self, customer):
        held = self.take(customer, self.saree)
        with mock.patch('store.paystation.initiate_payment',
                        return_value={'ok': True, 'payment_url': 'https://sandbox.paystation.com.bd/pay/abc'}):
            data = self.order(customer, held['claim'], self.saree.id, payment='full')
        self.assertTrue(data['success'], data)
        self.assertTrue(data['pay'])
        return held['claim']

    def test_unpaid_order_is_cancelled_after_pay_minutes_and_piece_goes_to_line(self):
        claim_id = self._pay_order(self.customer())
        self.assertEqual(LiveClaim.objects.get(pk=claim_id).status, LiveClaim.PAYING)
        b = self.customer()
        wait = self.post(b, 'storefront_live_wait', {'item': self.items[self.saree.id].id, 'key': self.saree.id,
                                                     'name': 'Rina', 'phone': '01811112222'})
        self.assertEqual(wait['status'], 'waiting')
        live.sweep(self.shop, now=timezone.now() + timedelta(minutes=5), check_payments=True)     # এখনো সময় আছে
        self.assertEqual(LiveClaim.objects.get(pk=claim_id).status, LiveClaim.PAYING)
        pending = {'status': 'pending', 'amount': Decimal('2560'), 'trx_id': '', 'payment_method': ''}
        with mock.patch('store.paystation.verify_transaction', return_value=pending), \
                mock.patch('store.sms.send_auto'), self.captureOnCommitCallbacks(execute=True):
            live.sweep(self.shop, now=timezone.now() + timedelta(minutes=16), check_payments=True)
        self.assertEqual(LiveClaim.objects.get(pk=claim_id).status, LiveClaim.EXPIRED)
        order = Order.objects.get()
        self.assertEqual(order.status, 'Cancelled')
        self.saree.refresh_from_db()
        self.assertEqual(self.saree.stock_quantity, 1)                     # স্টক ফেরত
        self.assertEqual(LiveClaim.objects.get(pk=wait['claim']).status, LiveClaim.HELD)

    def test_gateway_down_keeps_order(self):
        claim_id = self._pay_order(self.customer())
        with mock.patch('store.paystation.verify_transaction', return_value=None):
            live.sweep(self.shop, now=timezone.now() + timedelta(minutes=16), check_payments=True)
        self.assertEqual(LiveClaim.objects.get(pk=claim_id).status, LiveClaim.PAYING)
        self.assertEqual(Order.objects.get().status, 'Pending')

    def test_paid_order_is_kept(self):
        claim_id = self._pay_order(self.customer())
        payment = Order.objects.get().customer_payments.get()
        paid = {'status': 'success', 'amount': payment.amount, 'trx_id': 'TRX1', 'payment_method': 'bKash'}
        with mock.patch('store.paystation.verify_transaction', return_value=paid):
            live.sweep(self.shop, now=timezone.now() + timedelta(minutes=16), check_payments=True)
        self.assertEqual(LiveClaim.objects.get(pk=claim_id).status, LiveClaim.ORDERED)
        self.assertNotEqual(Order.objects.get().status, 'Cancelled')

    def test_live_can_use_its_own_payment_rule(self):
        LiveSession.objects.filter(pk=self.session.pk).update(payment_rule='cod')
        a = self.customer()
        held = self.take(a, self.saree)
        self.assertFalse(self.order(a, held['claim'], self.saree.id, payment='full')['success'])
        data = self.order(a, held['claim'], self.saree.id, payment='cod')
        self.assertTrue(data['success'], data)
        self.assertNotIn('pay', data)


class LiveConcurrencyTests(LiveBase, TransactionTestCase):
    """একই সেকেন্ডে অনেকে "নিলাম" চাপলেও পিসের বেশি কেউ পান না (রো লক)।"""

    def test_many_people_press_at_once(self):
        self.make()
        Product.objects.filter(pk=self.saree.pk).update(stock_quantity=2)
        self.go_live()
        item_id = self.items[self.saree.id].id
        results, barrier = [], threading.Barrier(8)

        def press(n):
            try:
                barrier.wait(timeout=10)
                session = LiveSession.objects.select_related('shop').get(pk=self.session.pk)
                try:
                    live.claim(session, item_id, self.saree.id, f'token-{n:02d}-xxxxxxxxxxxx')
                    results.append('ok')
                except live.LiveError:
                    results.append('no')
            finally:
                connection.close()

        threads = [threading.Thread(target=press, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(sorted(results), ['no'] * 6 + ['ok'] * 2)
        self.assertEqual(LiveClaim.objects.filter(status=LiveClaim.HELD).count(), 2)


class LiveSeoTests(TestCase):
    """গাইড, ফিচারের পাতা, হোমপেজ, sitemap আর llms.txt-এ লাইভে বিক্রি।"""

    def test_guide_feature_page_homepage_sitemap_and_llms(self):
        guide = self.client.get(reverse('guide_detail', args=['live-selling']))
        self.assertEqual(guide.status_code, 200)
        html = guide.content.decode()
        for shot in ('live-edit', 'live-control', 'live-public-mobile', 'live-order-mobile'):
            self.assertIn(f'guides/{shot}', html)                       # ছবিগুলো আছে (না থাকলে লাইন বাদ যায়)
        self.assertIn('FAQPage', html)
        self.assertIn(reverse('guide_detail', args=['live-selling']), self.client.get(reverse('guide_index')).content.decode())
        for name in ('mk_feature', 'mk_feature_en'):
            page = self.client.get(reverse(name, args=['live-selling']))
            self.assertEqual(page.status_code, 200, name)
            self.assertIn('landing/live-control', page.content.decode())
            self.assertRegex(page.content.decode(), r'class="mk-price">[^<]*<b>(৯৯৯|999)</b>')      # Premium-এর দাম, Basic-এর না
        home = self.client.get('/').content.decode()
        self.assertIn('href="/features/live-selling/"', home)
        self.assertIn('href="/guide/live-selling/"', home)
        self.assertIn('href="/en/features/live-selling/"', self.client.get(reverse('landing_page_en')).content.decode())
        self.assertIn('href="/features/live-selling/"', self.client.get('/for/clothing/').content.decode())
        sitemap = self.client.get('/sitemap.xml').content.decode()
        for path in ('/features/live-selling/', '/en/features/live-selling/', '/guide/live-selling/'):
            self.assertIn(f'<loc>http://testserver{path}</loc>', sitemap)
        llms = self.client.get('/llms.txt').content.decode()
        self.assertIn('## Live selling', llms)
        self.assertIn('not in Basic', llms)

    def test_dashboard_ai_help_points_to_the_guide(self):
        from . import guides
        self.assertEqual(guides.guide_for_page('/live-sale/3/')['slug'], 'live-selling')
