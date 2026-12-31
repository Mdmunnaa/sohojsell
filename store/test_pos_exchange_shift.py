# store/test_pos_exchange_shift.py
"""POS: এক ধাপে বদল (এক্সচেঞ্জ) আর ক্যাশিয়ারের শিফট।"""
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Order, PosShift, Product, SalePayment, SaleReturn, StaffProfile
from .tests import ShopTestMixin

User = get_user_model()


class POSBase(ShopTestMixin, TestCase):
    def setUp(self):
        self.user, self.shop = self.make_shop()
        self.shirt = Product.objects.create(shop=self.shop, name='শার্ট', price=Decimal('450'), cost_price=300,
                                            stock_quantity=10)
        self.pant = Product.objects.create(shop=self.shop, name='প্যান্ট', price=Decimal('1200'), cost_price=800,
                                           stock_quantity=5)
        self.cap = Product.objects.create(shop=self.shop, name='ক্যাপ', price=Decimal('200'), cost_price=100,
                                          stock_quantity=5)

    def post(self, name, body, *args):
        return self.client.post(reverse(name, args=args), data=json.dumps(body), content_type='application/json')

    def sell(self, **payload):
        payload.setdefault('payments', [{'method': 'cash', 'amount': 0, 'full': True}])
        data = self.post('pos_checkout', payload).json()
        self.assertTrue(data['success'], data)
        return data['sale']

    def item_id(self, sale, product):
        return Order.objects.get(pk=sale['id']).items.get(product=product).id

    def exchange(self, sale, back, sale_payload, **extra):
        body = {'return_items': back, 'sale': sale_payload, **extra}
        return self.post('pos_exchange', body, sale['id'])


class ExchangeTests(POSBase):
    def test_pay_the_difference(self):
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 2}])                 # ৯০০ নগদ
        response = self.exchange(sale, [{'item_id': self.item_id(sale, self.shirt), 'qty': 1}], {
            'ref': 'x-1', 'items': [{'id': self.pant.id, 'qty': 1}],
            'payments': [{'method': 'cash', 'amount': 1000, 'full': True}]})
        data = response.json()
        self.assertTrue(data['success'], data)
        self.assertEqual((data['credit'], data['refunded'], data['sale']['total'], data['sale']['change']),
                         (450, 0, 1200, 250))                                   # ১২০০ − ৪৫০ = ৭৫০, ১০০০ দিলে ২৫০ ফেরত
        new = Order.objects.get(pk=data['sale']['id'])
        old = Order.objects.get(pk=sale['id'])
        self.assertEqual((new.advance_paid, new.payment_method, new.due_amount), (Decimal('1200'), 'Mixed', 0))
        self.assertEqual((old.total_amount, old.advance_paid, old.status), (Decimal('450'), Decimal('450'), 'Delivered'))
        self.assertEqual(sorted(new.payments.values_list('method', 'amount')),
                         [('cash', Decimal('750.00')), ('exchange', Decimal('450.00'))])
        self.assertEqual(list(old.payments.filter(kind=SalePayment.REFUND).values_list('method', 'amount')),
                         [('exchange', Decimal('-450.00'))])
        ret = SaleReturn.objects.get(order=old)
        self.assertEqual((ret.exchange_order, ret.exchange_credit, ret.refund), (new, Decimal('450'), Decimal('0')))
        self.shirt.refresh_from_db(); self.pant.refresh_from_db()
        self.assertEqual((self.shirt.stock_quantity, self.pant.stock_quantity), (9, 4))
        self.assertIn(f'#ORD-{old.id}', new.note)
        self.assertIn(f'#ORD-{new.id}', old.note)

        # রসিদ দুটোতেই বদলের কথা
        self.assertContains(self.client.get(reverse('pos_receipt', args=[new.id])), f'বদল: #ORD-{old.id} থেকে ফেরত')
        self.assertContains(self.client.get(reverse('pos_receipt', args=[old.id])), f'নতুন বিলে গেছে (#ORD-{new.id})')

        # দিনশেষ: ড্রয়ারে ৯০০ + ৭৫০, এক্সচেঞ্জ টাকার টেবিলে নেই, বাকি মাইনাস না
        from .pos import day_summary
        summary = day_summary(self.shop, timezone.localdate())
        self.assertEqual(summary['cash_in_drawer'], Decimal('1650'))
        self.assertEqual(summary['net'], Decimal('1650'))
        self.assertEqual((summary['due_given'], summary['refunded']), (0, 0))
        self.assertEqual((summary['exchange_count'], summary['exchange_credit']), (1, Decimal('450')))
        self.assertNotIn('exchange', [m['key'] for m in summary['methods']])
        from .reports import payment_methods
        self.assertEqual([r['label'] for r in payment_methods(self.shop, timezone.localdate(), timezone.localdate())['rows']],
                         ['নগদ'])

        # একই ref আবার এলে নতুন কিছু হয় না
        again = self.exchange(sale, [{'item_id': self.item_id(sale, self.shirt), 'qty': 1}], {
            'ref': 'x-1', 'items': [{'id': self.pant.id, 'qty': 1}]}).json()
        self.assertTrue(again['success'], again)
        self.assertFalse(again['created'])
        self.assertEqual(again['sale']['id'], new.id)
        self.assertEqual(SaleReturn.objects.count(), 1)

        # তালিকায় ট্যাগ
        listing = {s['id']: s for s in self.client.get(reverse('pos_sales')).json()['sales']}
        self.assertTrue(listing[old.id]['exchanged'])
        self.assertTrue(listing[new.id]['exchange_bill'])

    def test_customer_gets_the_extra_back(self):
        sale = self.sell(items=[{'id': self.pant.id, 'qty': 1}],
                         payments=[{'method': 'bkash', 'amount': 1200, 'reference': 'T1'}])
        data = self.exchange(sale, [{'item_id': self.item_id(sale, self.pant), 'qty': 1}],
                             {'ref': 'x-2', 'items': [{'id': self.cap.id, 'qty': 2}]},
                             refund_method='cash').json()
        self.assertTrue(data['success'], data)
        self.assertEqual((data['credit'], data['refunded']), (400, 800))
        old = Order.objects.get(pk=sale['id'])
        self.assertEqual(old.status, 'Returned')
        self.assertEqual(sorted(old.payments.filter(kind=SalePayment.REFUND).values_list('method', 'amount')),
                         [('cash', Decimal('-800.00')), ('exchange', Decimal('-400.00'))])
        ret = old.returns.get()
        self.assertEqual((ret.refund, ret.refund_method, ret.exchange_credit), (Decimal('800'), 'cash', Decimal('400')))
        new = Order.objects.get(pk=data['sale']['id'])
        self.assertEqual((new.total_amount, new.advance_paid, new.payment_method), (Decimal('400'), Decimal('400'), 'Paid'))
        from .pos import day_summary
        summary = day_summary(self.shop, timezone.localdate())
        self.assertEqual(summary['cash_in_drawer'], Decimal('-800'))
        self.assertEqual(summary['refunded'], Decimal('800'))

    def test_old_bill_due_is_reduced_first_and_customer_carries_over(self):
        sale = self.sell(items=[{'id': self.pant.id, 'qty': 1}], allow_due=True,
                         customer={'phone': '01812345678', 'name': 'রহিম'},
                         payments=[{'method': 'cash', 'amount': 500}])              # ৭০০ বাকি
        data = self.exchange(sale, [{'item_id': self.item_id(sale, self.pant), 'qty': 1}],
                             {'ref': 'x-3', 'items': [{'id': self.shirt.id, 'qty': 1}]}).json()
        self.assertTrue(data['success'], data)
        self.assertEqual(data['credit'], 450)                                    # কাস্টমার দিয়েছিলেন ৫০০, নতুন বিল ৪৫০
        self.assertEqual(data['refunded'], 50)
        new = Order.objects.get(pk=data['sale']['id'])
        self.assertEqual(new.customer.phone, '01812345678')                        # আগের কাস্টমারের নামেই
        old = Order.objects.get(pk=sale['id'])
        self.assertEqual((old.status, old.advance_paid), ('Returned', 0))

    def test_failure_changes_nothing(self):
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 1}])
        bad = self.exchange(sale, [{'item_id': self.item_id(sale, self.shirt), 'qty': 1}],
                            {'ref': 'x-4', 'items': [{'id': self.cap.id, 'qty': 99}]})
        self.assertEqual(bad.status_code, 400)
        self.assertIn('স্টকে আছে মাত্র', bad.json()['error'])
        self.assertFalse(SaleReturn.objects.exists())
        self.shirt.refresh_from_db()
        self.assertEqual(self.shirt.stock_quantity, 9)
        self.assertEqual(Order.objects.get(pk=sale['id']).total_amount, Decimal('450'))
        empty = self.exchange(sale, [{'item_id': self.item_id(sale, self.shirt), 'qty': 1}], {'ref': 'x-5', 'items': []})
        self.assertIn('বদলে কী দিচ্ছেন', empty.json()['error'])
        short = self.exchange(sale, [{'item_id': self.item_id(sale, self.shirt), 'qty': 1}],
                              {'ref': 'x-6', 'items': [{'id': self.pant.id, 'qty': 1}],
                               'payments': [{'method': 'cash', 'amount': 100}]})
        self.assertIn('নেওয়া বাকি', short.json()['error'])

    def test_staff_without_return_permission_is_blocked(self):
        sale = self.sell(items=[{'id': self.shirt.id, 'qty': 1}])
        staff = User.objects.create_user(phone_number='01733333333', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        self.client.force_login(staff)
        response = self.exchange(sale, [{'item_id': self.item_id(sale, self.shirt), 'qty': 1}],
                                 {'ref': 'x-7', 'items': [{'id': self.cap.id, 'qty': 1}]})
        self.assertEqual(response.status_code, 403)

    def test_exchange_method_cannot_be_chosen_at_checkout(self):
        response = self.post('pos_checkout', {'items': [{'id': self.cap.id, 'qty': 1}],
                                              'payments': [{'method': 'exchange', 'amount': 200}]})
        self.assertEqual(response.status_code, 400)


class ShiftTests(POSBase):
    def test_full_shift_counts_cash(self):
        opened = self.post('pos_shift_open', {'opening_cash': 500, 'note': 'সকাল'}).json()
        self.assertTrue(opened['success'], opened)
        again = self.post('pos_shift_open', {'opening_cash': 900}).json()
        self.assertFalse(again['created'])                                      # দুবার চাপলে একটাই
        self.assertEqual(PosShift.objects.count(), 1)

        self.sell(items=[{'id': self.shirt.id, 'qty': 2}])                       # নগদ ৯০০
        self.sell(items=[{'id': self.cap.id, 'qty': 1}], payments=[{'method': 'bkash', 'amount': 200}])
        due = self.sell(items=[{'id': self.pant.id, 'qty': 1}], allow_due=True,
                        customer={'phone': '01812345678', 'name': 'করিম'}, payments=[{'method': 'cash', 'amount': 200}])
        self.post('pos_collect_due', {'phone': '01812345678', 'amount': 300, 'method': 'cash'})
        moved = self.post('pos_shift_move', {'kind': 'out', 'amount': 50, 'reason': 'চা'}).json()
        self.assertTrue(moved['success'], moved)
        self.assertEqual(moved['shift']['expected_cash'], 500 + 900 + 200 + 300 - 50)
        bad = self.post('pos_shift_move', {'kind': 'out', 'amount': 20}).json()
        self.assertIn('কেন নেওয়া', bad['error'])

        state = self.client.get(reverse('pos_shift')).json()['shift']
        self.assertEqual((state['bills'], state['sales_total'], state['blind']), (3, 2300, False))

        closed = self.post('pos_shift_close', {'count': {'1000': 1, '500': 1, '100': 3, '20': 1}, 'note': ''}).json()
        self.assertTrue(closed['success'], closed)
        shift = PosShift.objects.get()
        self.assertEqual((shift.expected_cash, shift.counted_cash, shift.difference),
                         (Decimal('1850'), Decimal('1820'), Decimal('-30')))
        self.assertEqual(shift.count_detail, {'1000': 1, '500': 1, '100': 3, '20': 1})
        self.assertIsNone(self.client.get(reverse('pos_shift')).json()['shift'])
        report = self.client.get(reverse('pos_shift_report', args=[shift.id]))
        self.assertContains(report, 'কম ৳30')
        self.assertContains(report, '৳1000 × 1')
        self.assertContains(self.client.get(reverse('pos_shifts')), 'কম ৳৩০')
        self.assertContains(self.client.get(reverse('pos_day_close')), 'কম ৳30')
        twice = self.post('pos_shift_close', {'shift_id': shift.id, 'counted_cash': 1})
        self.assertIn('আগেই বন্ধ', twice.json()['error'])

    def test_required_shift_blocks_money_until_started(self):
        self.shop.pos_shift_required = True
        self.shop.save()
        blocked = self.post('pos_checkout', {'items': [{'id': self.cap.id, 'qty': 1}],
                                             'payments': [{'method': 'cash', 'amount': 0, 'full': True}]})
        self.assertEqual(blocked.status_code, 400)
        self.assertIn('আগে শিফট শুরু করুন', blocked.json()['error'])
        # অফলাইনের বিক্রি আগেই হয়ে গেছে — আটকায় না
        offline = self.post('pos_checkout', {'ref': 'off-1', 'items': [{'id': self.cap.id, 'qty': 1}],
                                             'payments': [{'method': 'cash', 'amount': 0, 'full': True}],
                                             'offline': {'at': timezone.now().isoformat(), 'number': 'A1-1'}})
        self.assertTrue(offline.json()['success'], offline.json())
        page = self.client.get(reverse('pos')).content.decode()
        self.assertIn('"shiftRequired": true', page)
        self.assertIn('"shift": null', page)
        self.post('pos_shift_open', {'opening_cash': 0})
        self.sell(items=[{'id': self.cap.id, 'qty': 1}])

    def test_staff_count_is_blind_and_owner_sees_everything(self):
        staff = User.objects.create_user(phone_number='01733333333', password='Staff-pass-1')
        StaffProfile.objects.create(user=staff, shop=self.shop, can_use_pos=True)
        owner_client = self.client
        from django.test import Client
        staff_client = Client()
        staff_client.force_login(staff)
        opened = staff_client.post(reverse('pos_shift_open'), data=json.dumps({'opening_cash': 100}),
                                   content_type='application/json').json()
        self.assertTrue(opened['shift']['blind'])
        self.assertNotIn('expected_cash', opened['shift'])
        shift = PosShift.objects.get(cashier=staff)
        # মালিক তালিকায় সবারটা দেখেন, স্টাফ শুধু নিজেরটা
        self.assertContains(owner_client.get(reverse('pos_shifts')), 'রিপোর্ট')
        owner_shift = PosShift.objects.create(shop=self.shop, cashier=self.user, opening_cash=0)
        self.assertEqual(staff_client.get(reverse('pos_shift_report', args=[owner_shift.id])).status_code, 404)
        staff_report = staff_client.get(reverse('pos_shift_report', args=[shift.id])).content.decode()
        self.assertIn('ক্যাশের হিসাব দোকানের মালিক দেখবেন', staff_report)
        # ভুলে খোলা শিফট মালিক রিপোর্ট পাতা থেকে বন্ধ করেন
        response = owner_client.post(reverse('pos_shift_report', args=[shift.id]), {'counted_cash': '100'})
        self.assertRedirects(response, reverse('pos_shift_report', args=[shift.id]), fetch_redirect_response=False)
        shift.refresh_from_db()
        self.assertEqual((shift.difference, shift.closed_by), (Decimal('0'), self.user))
        # অন্য দোকানের শিফট দেখা যায় না
        other_user, other_shop = self.make_shop(phone='01799999999')
        self.assertEqual(self.client.get(reverse('pos_shift_report', args=[shift.id])).status_code, 404)

    def test_offline_sale_synced_after_close_is_flagged(self):
        from datetime import timedelta
        from . import pos_shift
        self.post('pos_shift_open', {'opening_cash': 0})
        shift = PosShift.objects.get()
        PosShift.objects.filter(pk=shift.pk).update(opened_at=timezone.now() - timedelta(hours=2))
        self.post('pos_shift_close', {'counted_cash': 0})
        shift.refresh_from_db()
        self.post('pos_checkout', {'ref': 'late-1', 'items': [{'id': self.cap.id, 'qty': 1}],
                                   'payments': [{'method': 'cash', 'amount': 0, 'full': True}],
                                   'offline': {'at': (timezone.now() - timedelta(hours=1)).isoformat(),
                                               'number': 'B1-1', 'cashier': self.user.id}})
        result = pos_shift.summary(shift)
        self.assertEqual(result['late_cash'], Decimal('200'))
        self.assertContains(self.client.get(reverse('pos_shift_report', args=[shift.id])), 'অফলাইন বিক্রি জমা হয়েছে')

    def test_pos_page_and_settings(self):
        page = self.client.get(reverse('pos')).content.decode()
        for needle in ('id="btn-shift"', 'id="m-shift"', 'id="btn-ret-x"', 'id="x-bar"', '"exchangeBase"',
                       'id="c-cols"'):
            self.assertIn(needle, page)
        response = self.client.post(reverse('settings') + '?tab=pos', {
            'section': 'pos', 'pos_vat_percent': '0', 'pos_vat_mode': 'exclusive', 'pos_bin': '',
            'pos_receipt_width': '80', 'pos_receipt_note': '', 'pos_shift_required': 'on'})
        self.assertIn(response.status_code, (200, 302))
        self.shop.refresh_from_db()
        self.assertTrue(self.shop.pos_shift_required)
