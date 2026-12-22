"""
ব্লগ: /blog/ আর /blog/<slug>/ (বাংলা), /en/blog/ আর /en/blog/<slug>/ (ইংরেজি — যে লেখার ইংরেজি আছে)।
লেখা store/blog_content/*.md, ইঞ্জিন store/blog.py। চেহারা SEO পাতার মতো (store/marketing/base.html), লেখার অংশ গাইডের মতো।
"""
import json
from datetime import date

from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from . import blog, marketing, seo
from .views_marketing import UI, _cards, _home_url, _index_url, _min_price

TEXT = {
    'bn': {'blog': 'ব্লগ', 'index_title': 'SellPunch ব্লগ — অনলাইন ব্যবসা, ই-কমার্স ওয়েবসাইট আর দোকানের হিসাব',
           'index_description': 'ই-কমার্স ওয়েবসাইটের খরচ, অনলাইন ব্যবসা শুরুর নিয়ম, POS-এর দাম, কুরিয়ার বুকিং আর ভুয়া অর্ডার কমানো — ছোট ব্যবসার জন্য সহজ বাংলায়।',
           'index_h1': 'অনলাইন ব্যবসার <em>কাজের কথা</em>, সহজ বাংলায়',
           'index_lead': 'খরচের হিসাব, শুরু করার ধাপ, কুরিয়ার আর ভুয়া অর্ডার — যা জানলে টাকা আর সময় বাঁচে।',
           'read': 'মিনিটে পড়া', 'updated': 'হালনাগাদ', 'toc': 'এই লেখায় যা আছে', 'more': 'আরও পড়ুন',
           'all': 'সব লেখা', 'read_more': 'পড়ুন', 'features': 'SellPunch-এ যা কাজে লাগবে'},
    'en': {'blog': 'Blog', 'index_title': 'SellPunch Blog — Online Business, Ecommerce Websites and Shop Accounts',
           'index_description': 'What an ecommerce website costs in Bangladesh, POS software prices and switching from '
                                'Shopify — plain answers for small businesses in Bangladesh.',
           'index_h1': 'Plain answers for <em>online sellers</em> in Bangladesh',
           'index_lead': 'Costs, choices and how-tos that save small businesses money and time.',
           'read': 'min read', 'updated': 'Updated', 'toc': 'In this article', 'more': 'Read next',
           'all': 'All articles', 'read_more': 'Read', 'features': 'What helps on SellPunch'},
}


def _ld(graph):
    return json.dumps({'@context': 'https://schema.org', '@graph': graph}, ensure_ascii=False)


def index_url(lang):
    return reverse('blog_index_en' if lang == 'en' else 'blog_index')


def post_url(slug, lang):
    return reverse('blog_post_en' if lang == 'en' else 'blog_post', args=[slug])


def _context(request, lang, *, path_bn, path_en, title, description, crumbs, graph):
    base = seo.main_site_url(request)
    canonical = base + (path_en if lang == 'en' else path_bn)
    graph = [{'@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': i, 'name': name, 'item': base + url}
        for i, (name, url) in enumerate(crumbs, start=1)]}] + graph
    other = (path_bn if lang == 'en' else path_en) or ''
    return {
        'lang': lang, 'ui': UI[lang], 'bt': TEXT[lang], 'title': title, 'description': description, 'crumbs': crumbs,
        'mk_seo': {'canonical': canonical, 'url_bn': base + path_bn if path_bn else '',
                   'url_en': base + path_en if path_en and path_bn else '', 'base': base, 'other_url': other,
                   'ld': _ld(graph)},
        'home_url': _home_url(lang), 'index_url': _index_url(lang), 'min_price': _min_price(),
        'feature_links': _cards(marketing.features(), 'feature', lang),
        'industry_links': _cards(marketing.INDUSTRIES, 'industry', lang),
        'topic_links': _cards(marketing.TOPICS, 'topic', lang),
        'blog_index_url': index_url(lang),
    }


def _with_urls(posts, lang):
    return [dict(p, url=post_url(p['slug'], lang)) for p in posts]


def _index(request, lang):
    t = TEXT[lang]
    path = index_url(lang)
    posts = _with_urls(blog.all_posts(lang), lang)
    base = seo.main_site_url(request)
    graph = [{'@type': 'Blog', '@id': base + path + '#blog', 'url': base + path, 'name': t['index_title'],
              'description': t['index_description'], 'inLanguage': lang, 'isPartOf': {'@id': base + '/#website'},
              'publisher': {'@id': base + '/#org'},
              'blogPost': [{'@type': 'BlogPosting', 'headline': p['title'], 'url': base + p['url'],
                            'datePublished': p['date'], 'dateModified': p['updated']} for p in posts]}]
    context = _context(request, lang, path_bn=index_url('bn'), path_en=index_url('en'), title=t['index_title'],
                       description=t['index_description'], crumbs=[(UI[lang]['home'], _home_url(lang)), (t['blog'], path)],
                       graph=graph)
    context['posts'] = posts
    return render(request, 'store/blog/index.html', context)


def _post(request, slug, lang):
    post = blog.get(slug, lang)
    if post is None:
        raise Http404
    t = TEXT[lang]
    path = post_url(slug, lang)
    base = seo.main_site_url(request)
    url = base + path
    graph = [{
        '@type': 'BlogPosting', '@id': url + '#article', 'headline': post['title'], 'url': url, 'inLanguage': lang,
        'description': post['summary'], 'datePublished': post['date'], 'dateModified': post['updated'],
        'mainEntityOfPage': url, 'author': {'@id': base + '/#org'}, 'publisher': {'@id': base + '/#org'},
        'about': {'@id': base + '/#software'}, 'isPartOf': {'@id': base + '/#website'},
    }]
    faq = blog.faq(post)
    if faq:
        graph.append({'@type': 'FAQPage', 'mainEntity': [
            {'@type': 'Question', 'name': q, 'acceptedAnswer': {'@type': 'Answer', 'text': a}} for q, a in faq]})
    has_bn = blog.has_lang(slug, 'bn')
    has_en = blog.has_lang(slug, 'en')
    context = _context(request, lang, path_bn=post_url(slug, 'bn') if has_bn else '',
                       path_en=post_url(slug, 'en') if has_en else '', title=post['seo_title'],
                       description=post['summary'],
                       crumbs=[(UI[lang]['home'], _home_url(lang)), (t['blog'], index_url(lang)), (post['title'], path)],
                       graph=graph)
    pages = [marketing.get('feature', s) for s in post.get('features', [])]
    topics = [marketing.get('topic', s) for s in post.get('features', [])]      # ৫০০ টাকায় ওয়েবসাইট ইত্যাদি
    others = _with_urls([p for p in blog.all_posts(lang) if p['slug'] != slug], lang)
    context.update({
        'post': post, 'content_html': blog.render_html(post), 'post_toc': blog.toc(post),
        'updated_date': date.fromisoformat(post['updated']),
        'feature_cards': _cards([p for p in topics if p], 'topic', lang) + _cards([p for p in pages if p], 'feature', lang),
        'related_posts': others[:3],
    })
    return render(request, 'store/blog/detail.html', context)


def blog_index(request):
    return _index(request, 'bn')


def blog_index_en(request):
    return _index(request, 'en')


def blog_post(request, slug):
    return _post(request, slug, 'bn')


def blog_post_en(request, slug):
    return _post(request, slug, 'en')
