# ============================================================
# SellPunch — মেয়াদ শেষে ড্যাশবোর্ড লক (store/plans.py-র নিয়ম)
# ============================================================
"""
ট্রায়াল বা পেইড মেয়াদ শেষের পরদিন থেকে:
- মালিক ড্যাশবোর্ডের যেকোনো পাতা খুললে "প্যাকেজ ও বিল"-এ যান (?locked=1)। খোলা থাকে শুধু বিল দেওয়া, সব ডাটা নামানো
  আর অনলাইন পেমেন্টের জমা টাকা তোলা (টাকাটা কাস্টমারের, সেলারের পাওনা)।
- স্টাফ কিছুই খুলতে পারে না — "দোকানের প্যাকেজের মেয়াদ শেষ" পাতা দেখে। মালিক বিল দিলে আগের মতো ঢুকতে পারে।
- কাস্টমারের ওয়েবসাইট এই নিয়মে পড়ে না (সেটা আরও ৭ দিন চালু, plans.storefront_is_open)।
লগইন, পাবলিক পাতা (হোমপেজ, গাইড, ব্লগ, নীতিমালা) আর Master HQ লকের বাইরে।
"""
from django.shortcuts import redirect, render
from django.urls import reverse

from .middleware import SHOP_ONLY_PREFIXES

# লক থাকলে এগুলোই বন্ধ হয় — দোকানের ড্যাশবোর্ডের সব পাতা
LOCKED_PREFIXES = SHOP_ONLY_PREFIXES + ('/dashboard/', '/facebook/', '/setup-shop/')
# ড্যাশবোর্ডের ভেতরে হলেও মালিকের জন্য খোলা
OWNER_OPEN = (
    '/billing/', '/settings/data/export/', '/settlement/', '/website/settlement/',
    '/pos/sw.js', '/pos/manifest.webmanifest',          # অ্যাপের service worker আর manifest — কারো তথ্য নেই
    '/facebook/webhook/',                               # Meta-র সার্ভার ডাকে (লগইন ছাড়া), তবু নিশ্চিত থাকা
)
STAFF_OPEN = ('/pos/sw.js', '/pos/manifest.webmanifest', '/facebook/webhook/')


class SubscriptionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        blocked = self._blocked(request)
        if blocked is not None:
            return blocked
        return self.get_response(request)

    @staticmethod
    def _blocked(request):
        # দোকানের সাবডোমেইনে কাস্টমারের ওয়েবসাইট; সেখানে সেলারের মেয়াদ দেখার কিছু নেই
        if getattr(request, 'storefront_shop_id', None):
            return None
        user = getattr(request, 'user', None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return None
        path = request.path
        if not path.startswith(LOCKED_PREFIXES):
            return None
        from .plans import is_locked
        shop = getattr(user, 'shop', None) if hasattr(user, 'shop') else None
        if shop is not None:
            if not is_locked(shop) or path.startswith(OWNER_OPEN):
                return None
            return redirect(f"{reverse('billing')}?locked=1")
        staff = getattr(user, 'staff_profile', None) if hasattr(user, 'staff_profile') else None
        if staff is not None and is_locked(staff.shop) and not path.startswith(STAFF_OPEN):
            return render(request, 'store/staff_paused.html', {'shop': staff.shop}, status=403)
        return None
