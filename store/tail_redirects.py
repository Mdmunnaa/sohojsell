"""
ঠিক পাতার ঠিকানার পরে বাড়তি কিছু থাকলে (যেমন /en/blog/ecommerce-website-price-bangladesh/-1) সেই পাতায় 301।

কেন (৩১ ডিসেম্বর ২০২৬): অন্য একটা সাইট (brighthivedigital.com-এর ব্লগ) আমাদের লেখার লিংক দিতে গিয়ে শেষে "-1" জুড়ে
দিয়েছে — Google সেটা ধরে Search Console-এ "Not found (404)" দেখাল। ওদের লিংক আমরা বদলাতে পারি না, কিন্তু 301 দিলে
লিংকটা আসল লেখায় পৌঁছায় আর তার জোর (backlink) আমাদের লেখাই পায়। শুধু ব্লগ, গাইড আর "যা যা আছে"/"কাদের জন্য"
পাতায়, আর শুধু তখন যখন আগের অংশটা সত্যিই আছে এমন পাতা — নইলে 404-ই থাকে (ভুয়া ঠিকানা অসীম পাতা হয়ে যায় না)।
"""
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse


def _exists(kind, slug):
    from . import blog, guides, marketing
    if kind in ('blog', 'blog_en'):
        return blog.get(slug, 'en' if kind == 'blog_en' else 'bn') is not None
    if kind == 'guide':
        return guides.get_guide(slug) is not None
    if kind in ('feature', 'feature_en'):
        return marketing.get('feature', slug) is not None
    if kind in ('industry', 'industry_en'):
        return marketing.get('industry', slug) is not None
    return False


URL_NAMES = {
    'blog': 'blog_post', 'blog_en': 'blog_post_en', 'guide': 'guide_detail',
    'feature': 'mk_feature', 'feature_en': 'mk_feature_en', 'industry': 'mk_industry', 'industry_en': 'mk_industry_en',
}


def tail_redirect(request, slug, rest, kind):
    if kind not in URL_NAMES or not _exists(kind, slug):
        raise Http404
    return redirect(reverse(URL_NAMES[kind], args=[slug]), permanent=True)
