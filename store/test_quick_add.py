# store/test_quick_add.py
"""প্রোডাক্ট যোগের সহজ ক্রম: ছবি → নাম, দাম, কয়টা আছে → (সাইজ/রং) → "আরও অপশন"; সেভের পর "দোকানে উঠে গেছে"।"""
from django.test import TestCase
from django.urls import reverse

from .models import Product
from .tests import ShopTestMixin


class QuickAddTests(ShopTestMixin, TestCase):
    def setUp(self):
        self.user, self.shop = self.make_shop()

    def post(self, **data):
        payload = {'name': 'পোলো শার্ট', 'price': '650', 'stock_quantity': '5', 'unit': 'pcs', 'low_stock_at': '2',
                   'is_active': 'on'}
        payload.update(data)
        return self.client.post(reverse('add_product'), payload)

    def test_order_of_the_page(self):
        page = self.client.get(reverse('add_product')).content.decode()
        photo, name, more = page.index('id="id_image"'), page.index('id="id_name"'), page.index('id="pfMore"')
        self.assertLess(photo, name)
        self.assertLess(name, more)
        self.assertLess(more, page.index('id="id_barcode"'))         # বারকোড ভাঁজের ভেতরে
        self.assertNotIn('id="pfMore" open', page)
        self.assertNotIn('id="pfSizes" open', page)
        product = Product.objects.create(shop=self.shop, name='x', price=10, stock_quantity=1)
        edit = self.client.get(reverse('edit_product', args=[product.pk])).content.decode()
        self.assertIn('id="pfMore" open', edit)                    # এডিটে সব খোলা

    def test_stock_must_be_given_for_a_new_product(self):
        response = self.post(stock_quantity='')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'কয়টা আছে লিখুন')
        self.assertFalse(Product.objects.exists())
        # সাইজ/রং থাকলে স্টক সেখান থেকে
        response = self.post(stock_quantity='', **{'variant_id[]': [''], 'variant_name[]': ['M'],
                                                    'variant_price[]': [''], 'variant_stock[]': ['3']})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get().stock_quantity, 3)

    def test_after_saving_the_seller_sees_it_live(self):
        response = self.post()
        self.assertRedirects(response, reverse('product_list'), fetch_redirect_response=False)
        product = Product.objects.get()
        page = self.client.get(reverse('product_list'))
        self.assertContains(page, 'আপনার প্রথম প্রোডাক্ট দোকানে উঠে গেছে!')
        self.assertContains(page, f'/product/{product.pk}/')
        self.assertContains(page, 'facebook.com/sharer/sharer.php?u=')
        self.assertNotContains(self.client.get(reverse('product_list')), 'দোকানে উঠে গেছে')   # একবারই
        self.post(name='দ্বিতীয়')
        second = self.client.get(reverse('product_list'))
        self.assertContains(second, 'দোকানে উঠে গেছে')
        self.assertNotContains(second, 'প্রথম প্রোডাক্ট')
        self.post(name='বন্ধ', is_active='')
        self.assertContains(self.client.get(reverse('product_list')), 'বিক্রির জন্য বন্ধ রাখা আছে')

    def test_save_and_add_another_stays_on_the_form(self):
        response = self.post(next='another')
        self.assertRedirects(response, reverse('add_product'), fetch_redirect_response=False)
        self.assertNotContains(self.client.get(reverse('product_list')), 'দোকানে উঠে গেছে')
