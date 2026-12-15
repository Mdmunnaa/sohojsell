"""
কোন দোকানের ওয়েবসাইট থেকে নতুন সেলার এলো: সাইনআপ বা হোমপেজের লিংকে ?ref=<দোকানের সাবডোমেইন> থাকলে
(১–১২ ডিসেম্বর ২০২৬-এ ফ্রি প্যাকেজের দোকানের নিচের "SellPunch দিয়ে বানানো" ব্যানারে এমন লিংক ছিল)। সেটা সেশনে মনে রাখা হয়, দোকান তৈরি হলে Shop.referred_by-তে বসে।
Master HQ-র দোকানের পাতায় দেখায় — পরে রেফারেল পুরস্কার দিতে চাইলে এই হিসাবটাই লাগবে।
"""
import re

SESSION_KEY = 'signup_ref'
REF_RE = re.compile(r'^[a-z0-9-]{1,63}$')


def remember(request):
    """?ref=<সাবডোমেইন> থাকলে সেশনে রাখা (সাইনআপ বা হোমপেজে এলে)।"""
    ref = (request.GET.get('ref') or '').strip().lower()
    if ref and REF_RE.match(ref) and hasattr(request, 'session'):
        request.session[SESSION_KEY] = ref


def link_for(shop, base='https://sellpunch.com'):
    """দোকানের ওয়েবসাইটের ব্যানারের সাইনআপ লিংক।"""
    from django.urls import reverse
    return f"{base.rstrip('/')}{reverse('signup')}?ref={shop.slug}"


def apply(request, shop):
    """নতুন দোকান তৈরির পর: সেশনে রেফারেল থাকলে Shop.referred_by বসানো (নিজের দোকান হলে না)।"""
    ref = request.session.pop(SESSION_KEY, None) if hasattr(request, 'session') else None
    if not ref or ref == shop.slug:
        return None
    from .models import Shop
    source = Shop.objects.filter(slug=ref, is_demo=False).exclude(pk=shop.pk).first()
    if source is None:
        return None
    Shop.objects.filter(pk=shop.pk, referred_by__isnull=True).update(referred_by=source)
    return source
