"""
অ্যাফিলিয়েট প্রোগ্রামের পাতা (নিয়ম store/affiliates.py-তে):
- /a/<code>/            — অ্যাফিলিয়েটের লিংক: কুকি রেখে হোমপেজে (বা ?to=-এর পাতায়)
- /affiliate/, /en/affiliate/ — পাবলিক পাতা: কত আয়, নিয়ম, প্রশ্নোত্তর
- /affiliate/join/      — যোগ দেওয়া (নতুন মানুষ, বা আগে থেকে লগইন করা সেলার)
- /affiliate/me/        — নিজের লিংক, হিসাব, দোকান, কমিশন, পেমেন্ট, টাকা নেওয়ার নম্বর
"""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST, require_safe

from . import affiliate_content, affiliates, ratelimit, seo
from .models import Affiliate

User = get_user_model()


# ---------------------------------------------------------------------------------------------
# লিংক
# ---------------------------------------------------------------------------------------------
def _safe_target(request, value):
    value = (value or '').strip()
    if (not value.startswith('/') or value.startswith('//') or value.startswith('/a/')
            or not url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()})):
        return None
    return value


@require_safe
def go(request, code):
    """sellpunch.com/a/<code>/ — ক্লিক গোনা, ব্রাউজারে ৬০ দিন মনে রাখা, তারপর হোমপেজে।"""
    affiliate = affiliates.get_active(code)
    response = redirect(_safe_target(request, request.GET.get('to')) or 'landing_page')
    if affiliate is not None:
        affiliates.record_click(request, affiliate)
        affiliates.remember(response, request, affiliate)
    response['Cache-Control'] = 'no-store'
    response['X-Robots-Tag'] = 'noindex'
    return response


# ---------------------------------------------------------------------------------------------
# পাবলিক পাতা
# ---------------------------------------------------------------------------------------------
# আয়ের হিসাবে শুরুতে কয়টা দোকান ধরা (দেখতে যেন বাস্তব লাগে, খুব বড় না)
CALC_START = {'Basic': 5, 'Premium': 10, 'Platinum': 2}


def _money(value, lang):
    text = f'৳{int(value):,}'
    return text.translate(affiliate_content.BN_DIGITS) if lang == 'bn' else text


def _articles(lang):
    from . import blog
    from .views_blog import post_url
    posts = [blog.get(slug, lang) for slug in ('affiliate-marketing-bangladesh', 'online-income-korar-upay')]
    return [{'url': post_url(p['slug'], lang), 'icon': p['icon'], 'title': p['title'], 'summary': p['summary']}
            for p in posts if p]


def _program(request, lang):
    from . import views_marketing
    text = affiliate_content.content(lang)
    path_bn, path_en = reverse('affiliate_program'), reverse('affiliate_program_en')
    home = views_marketing._home_url(lang)
    member = affiliates.for_user(request.user)
    rows, month = [], 0
    for example in affiliates.plan_examples():
        start = CALC_START[example['plan']]
        month += start * example['month_cut']
        rows.append({'plan': example['plan'], 'price': _money(example['month'], lang), 'cut': _money(example['month_cut'], lang),
                     'twelve': _money(example['twelve'], lang), 'year_cut': _money(example['year_cut'], lang),
                     'raw_cut': example['month_cut'], 'start': start})
    return views_marketing._render(request, lang, 'store/marketing/affiliate.html', {
        'text': text, 'rows': rows, 'member': member, 'months': affiliates.COMMISSION_MONTHS,
        'articles': _articles(lang),
        'calc_month': _money(month, lang), 'calc_year': _money(month * affiliates.COMMISSION_MONTHS, lang),
        'join_url': reverse('affiliate_dashboard') if member else reverse('affiliate_join'),
    }, path_bn=path_bn, path_en=path_en, title=text['title'], description=text['description'],
        crumbs=[(text['crumb_home'], home), (text['nav'], path_en if lang == 'en' else path_bn)], faq=text['faq'])


def program(request):
    return _program(request, 'bn')


def program_en(request):
    return _program(request, 'en')


# ---------------------------------------------------------------------------------------------
# যোগ দেওয়া
# ---------------------------------------------------------------------------------------------
REQUIRED = 'এই ঘরটা পূরণ করুন।'


def _mobile(value):
    from accounts.forms import normalize_bd_mobile
    return normalize_bd_mobile(value)


class PayoutFields(forms.Form):
    payout_method = forms.ChoiceField(choices=[('', 'বেছে নিন')] + Affiliate.PAYOUT_METHOD_CHOICES, required=False)
    payout_account = forms.CharField(max_length=20, required=False)
    payout_account_name = forms.CharField(max_length=120, required=False)

    def clean_payout_account(self):
        value = (self.cleaned_data.get('payout_account') or '').strip()
        if not value:
            return ''
        number = _mobile(value)
        if not number:
            raise ValidationError('bKash/Nagad/Rocket-এর ১১ সংখ্যার মোবাইল নম্বর দিন (যেমন 01712345678)।')
        return number

    def clean_payout_account_name(self):
        return ' '.join((self.cleaned_data.get('payout_account_name') or '').split())

    def clean(self):
        data = super().clean()
        if data.get('payout_account') and not data.get('payout_method'):
            self.add_error('payout_method', 'কোন মাধ্যমে টাকা নেবেন, বেছে নিন।')
        if data.get('payout_method') and not data.get('payout_account') and 'payout_account' not in self.errors:
            self.add_error('payout_account', 'যে নম্বরে টাকা যাবে, সেটা দিন।')
        return data


class JoinForm(PayoutFields):
    name = forms.CharField(max_length=100)
    phone = forms.CharField(max_length=20)
    password = forms.CharField(min_length=6, strip=False, required=False)
    password2 = forms.CharField(strip=False, required=False)
    code = forms.CharField(max_length=40, required=False)
    promote_how = forms.CharField(max_length=300, required=False)
    agree = forms.BooleanField(error_messages={'required': 'নিয়মগুলো পড়ে টিক দিন।'})
    website = forms.CharField(required=False)       # বটের ফাঁদ

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user if getattr(user, 'is_authenticated', False) else None
        for name, field in self.fields.items():
            if name != 'agree':
                field.error_messages['required'] = REQUIRED
        self.fields['password'].error_messages['min_length'] = 'পাসওয়ার্ড কমপক্ষে ৬ অক্ষরের হতে হবে।'

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        if len(name) < 2:
            raise ValidationError('আপনার নাম লিখুন।')
        return name

    def clean_phone(self):
        phone = _mobile(self.cleaned_data['phone'])
        if not phone:
            raise ValidationError('সঠিক মোবাইল নম্বর দিন (যেমন 01712345678)।')
        if self.user is None and User.objects.filter(phone_number=phone).exists():
            raise ValidationError('এই নম্বরে আগে থেকেই SellPunch অ্যাকাউন্ট আছে। লগইন করে তারপর যোগ দিন।')
        return phone

    def clean_code(self):
        value = self.cleaned_data.get('code')
        return affiliates.validate_code(value) if (value or '').strip() else ''

    def clean_promote_how(self):
        return ' '.join((self.cleaned_data.get('promote_how') or '').split())

    def clean(self):
        data = super().clean()
        if data.get('website'):
            raise ValidationError('ফর্মটা জমা দেওয়া যায়নি। পাতাটা রিফ্রেশ করে আবার চেষ্টা করুন।')
        if self.user is None:
            password, password2 = data.get('password'), data.get('password2')
            if not password and 'password' not in self.errors:
                self.add_error('password', REQUIRED)
            elif password and password != password2:
                self.add_error('password2', 'দুটো পাসওয়ার্ড মেলেনি।')
        return data


class SettingsForm(PayoutFields):
    name = forms.CharField(max_length=100, error_messages={'required': REQUIRED})
    promote_how = forms.CharField(max_length=300, required=False)

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        if len(name) < 2:
            raise ValidationError('আপনার নাম লিখুন।')
        return name

    def clean_promote_how(self):
        return ' '.join((self.cleaned_data.get('promote_how') or '').split())


def _initial_for(user):
    if not getattr(user, 'is_authenticated', False):
        return {}
    shop = getattr(user, 'shop', None) if hasattr(user, 'shop') else None
    phone = _mobile(user.phone_number) or (_mobile(shop.phone) if shop else '') or ''
    return {'name': user.name or (shop.name if shop else ''), 'phone': phone,
            'payout_account': phone, 'payout_account_name': user.name or ''}


def join(request):
    member = affiliates.for_user(request.user)
    if member is not None:
        return redirect('affiliate_dashboard')
    if request.user.is_authenticated and request.user.is_superuser:
        messages.info(request, 'Master HQ-র অ্যাকাউন্ট অ্যাফিলিয়েট হতে পারে না — অ্যাফিলিয়েটদের তালিকা এখানে।')
        return redirect('hq_affiliates')
    user = request.user if request.user.is_authenticated else None
    form = JoinForm(request.POST or None, user=user, initial=_initial_for(request.user))
    if request.method == 'POST':
        if ratelimit.too_many('affiliate_join', ratelimit.client_ip(request), 10, 3600):
            messages.error(request, 'অনেকবার চেষ্টা হয়েছে। এক ঘণ্টা পর আবার চেষ্টা করুন।')
            return render(request, 'store/affiliate/join.html', _join_context(form), status=429)
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    person = user
                    if person is None:
                        person = User.objects.create_user(phone_number=data['phone'], password=data['password'],
                                                          name=data['name'])
                    elif not person.name:
                        User.objects.filter(pk=person.pk).update(name=data['name'])
                    member = Affiliate.objects.create(
                        user=person, code=data['code'] or affiliates.suggest_code(data['name']), name=data['name'],
                        phone=data['phone'], promote_how=data['promote_how'], payout_method=data['payout_method'],
                        payout_account=data['payout_account'], payout_account_name=data['payout_account_name'])
            except IntegrityError:
                form.add_error(None, 'এই নম্বর বা লিংকের নাম এইমাত্র অন্য কেউ নিয়েছে, আবার চেষ্টা করুন।')
            else:
                if user is None:
                    login(request, person, backend='django.contrib.auth.backends.ModelBackend')
                messages.success(request, 'স্বাগতম! আপনার অ্যাফিলিয়েট লিংক তৈরি। নিচ থেকে কপি করে শেয়ার করুন।')
                return redirect(reverse('affiliate_dashboard') + '?welcome=1')
    return render(request, 'store/affiliate/join.html', _join_context(form))


def _join_context(form):
    return {'form': form, 'examples': affiliates.plan_examples(), 'rate': int(affiliates.RATE),
            'months': affiliates.COMMISSION_MONTHS, 'trial_link': affiliates.trial_days(),
            'trial_base': affiliates.trial_days() - affiliates.EXTRA_TRIAL_DAYS, 'trial_extra': affiliates.EXTRA_TRIAL_DAYS,
            'min_payout': int(affiliates.MIN_PAYOUT)}


# ---------------------------------------------------------------------------------------------
# অ্যাফিলিয়েটের নিজের পাতা
# ---------------------------------------------------------------------------------------------
# লিংক বানানোর জায়গা: কোন পাতায় পাঠাবেন
LINK_TARGETS = (
    ('/', 'হোমপেজ (বাংলা)'),
    ('/en/', 'হোমপেজ (ইংরেজি)'),
    ('/accounts/signup/', 'সরাসরি দোকান খোলার পাতা'),
    ('/blog/online-business-shuru/', 'লেখা: অনলাইন ব্যবসা শুরু করবেন যেভাবে'),
    ('/blog/online-business-idea/', 'লেখা: অনলাইন ব্যবসার আইডিয়া'),
    ('/for/new-business/', 'নতুন ব্যবসার জন্য SellPunch'),
)


def _member_or_redirect(request):
    if not request.user.is_authenticated:
        return None, redirect(f"{reverse('login')}?next={reverse('affiliate_dashboard')}")
    member = affiliates.for_user(request.user)
    if member is None:
        return None, redirect('affiliate_join')
    return member, None


def _posts(link, examples, code=''):
    """অ্যাফিলিয়েটের জন্য তৈরি পোস্ট — কপি করে Facebook/WhatsApp-এ দেওয়া যায়। শেষে কোডটাও (লিংকে না চাপলে)।"""
    from .templatetags.bangla import bn
    basic = bn(examples[0]['month'])
    days = bn(affiliates.trial_days())
    tail = f"\nলিংকে না চেপে নিজে খুললে সাইনআপে রেফারেল কোড দিন: {code}" if code else ''
    posts = [
        ('ছোট পোস্ট',
         f"নিজের অনলাইন দোকানের ওয়েবসাইট বানাতে চান? SellPunch-এ ১ মিনিটে ওয়েবসাইট চালু হয়, অর্ডার, কুরিয়ার বুকিং আর "
         f"হিসাব এক জায়গায়। আমার লিংক থেকে খুললে {days} দিন ফ্রি:\n{link}"),
        ('ট্রেড লাইসেন্স নেই যাদের',
         "ট্রেড লাইসেন্স নেই বলে ওয়েবসাইটে অনলাইন পেমেন্ট নিতে পারছেন না? SellPunch-এর দোকানে কাস্টমার bKash, Nagad বা "
         "কার্ডে টাকা দিতে পারে, আপনার নিজের গেটওয়ে লাগে না। সাথে ক্যাশ অন ডেলিভারি, Steadfast/Pathao/RedX বুকিং। "
         f"{days} দিন ফ্রি, তারপর মাসে {basic} টাকা থেকে:\n{link}"),
        ('ফেসবুক সেলারদের জন্য',
         "ইনবক্সে অর্ডার নিয়ে খাতায় লেখা আর কত? SellPunch-এ নিজের ওয়েবসাইট, যেখানে কাস্টমার নিজেই অর্ডার করে, স্টক নিজে "
         "কমে, এক ক্লিকে কুরিয়ারে যায়। দোকানের POS আর বাকির খাতাও আছে, পুরোটা বাংলায়। আমার লিংকে "
         f"{days} দিন ফ্রি ট্রায়াল:\n{link}"),
    ]
    return [(title, text + tail) for title, text in posts]


def dashboard(request):
    member, response = _member_or_redirect(request)
    if response is not None:
        return response
    base = seo.main_site_url(request)
    link = affiliates.link(member, base)
    examples = affiliates.plan_examples()
    commissions = member.commissions.select_related('payout').order_by('-created_at')[:100]
    settings_form = SettingsForm(initial={
        'name': member.name, 'promote_how': member.promote_how, 'payout_method': member.payout_method,
        'payout_account': member.payout_account, 'payout_account_name': member.payout_account_name})
    return render(request, 'store/affiliate/dashboard.html', _dashboard_context(request, member, link, examples,
                                                                              commissions, settings_form))


def _dashboard_context(request, member, link, examples, commissions, settings_form):
    from django.utils import timezone
    base = seo.main_site_url(request)
    money = affiliates.balances(member)
    return {
        'member': member, 'link': link, 'link_display': link.split('://', 1)[-1],
        'targets': [(affiliates.link(member, base, path), label) for path, label in LINK_TARGETS],
        'money': money, 'stats': affiliates.stats(member),
        'shops': affiliates.shop_rows(member), 'commissions': commissions,
        'payouts': member.payouts.order_by('-requested_at')[:50], 'examples': examples,
        'pending': affiliates.pending_withdrawal(member), 'can_withdraw': affiliates.can_withdraw(member, money),
        'min_payout': affiliates.MIN_PAYOUT, 'rate': int(affiliates.RATE), 'months': affiliates.COMMISSION_MONTHS,
        'trial_link': affiliates.trial_days(), 'today': timezone.localdate(),
        'posts': _posts(link, examples, member.code), 'settings_form': settings_form,
        'welcome': request.GET.get('welcome') == '1',
        'has_shop': hasattr(request.user, 'shop'),
    }


@require_POST
def withdraw(request):
    """"টাকা তুলুন" — তোলার যোগ্য সব কমিশন একটা অনুরোধে, Master HQ পাঠিয়ে দেয়।"""
    member, response = _member_or_redirect(request)
    if response is not None:
        return response
    try:
        payout = affiliates.request_withdrawal(member)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        from .templatetags.bangla import taka
        messages.success(request, f'{taka(payout.amount)} তোলার অনুরোধ পাঠানো হয়েছে। {payout.method} {payout.account} '
                                  'নম্বরে পাঠানো হলে লেনদেন নম্বর এখানে দেখবেন।')
    return redirect(reverse('affiliate_dashboard') + '#money')


@require_POST
def save_settings(request):
    member, response = _member_or_redirect(request)
    if response is not None:
        return response
    form = SettingsForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        for field in ('name', 'promote_how', 'payout_method', 'payout_account', 'payout_account_name'):
            setattr(member, field, data[field])
        member.save(update_fields=['name', 'promote_how', 'payout_method', 'payout_account', 'payout_account_name'])
        messages.success(request, 'সেভ হয়েছে।')
        return redirect(reverse('affiliate_dashboard') + '#settings')
    messages.error(request, 'কিছু ঘর ঠিক নেই, নিচে দেখুন।')
    base = seo.main_site_url(request)
    link = affiliates.link(member, base)
    examples = affiliates.plan_examples()
    context = _dashboard_context(request, member, link, examples,
                                 member.commissions.select_related('payout').order_by('-created_at')[:100], form)
    context['open_settings'] = True
    return render(request, 'store/affiliate/dashboard.html', context, status=400)
