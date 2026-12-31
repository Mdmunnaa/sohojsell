"""
অ্যাফিলিয়েট প্রোগ্রামের পাবলিক পাতার লেখা (/affiliate/ আর /en/affiliate/)। সংখ্যাগুলো store/affiliates.py-র নিয়ম থেকে আসে,
তাই নিয়ম বদলালে লেখাও নিজে বদলায়।
"""
from . import affiliates as aff

BN_DIGITS = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')


def _n(value, lang):
    text = f'{int(value):,}'
    return text.translate(BN_DIGITS) if lang == 'bn' else text


def _numbers(lang):
    from .plans import TRIAL_DAYS
    return {
        'rate': _n(aff.RATE, lang), 'months': _n(aff.COMMISSION_MONTHS, lang),
        'min': _n(aff.MIN_PAYOUT, lang), 'cookie': _n(aff.COOKIE_DAYS, lang), 'trial': _n(TRIAL_DAYS, lang),
        'trial_link': _n(aff.trial_days(), lang),
    }


def content(lang):
    n = _numbers(lang)
    if lang == 'en':
        return _en(n)
    return _bn(n)


def _bn(n):
    return {
        'title': f"SellPunch অ্যাফিলিয়েট প্রোগ্রাম — প্রতি পেমেন্টে {n['rate']}% কমিশন, {n['months']} মাস",
        'description': (f"ঘরে বসে, ইনভেস্টমেন্ট ছাড়া অনলাইনে আয়: SellPunch-এর লিংক শেয়ার করুন। আপনার লিংকে এসে কেউ অনলাইন দোকান খুলে প্যাকেজ কিনলে প্রথম "
                        f"{n['months']} মাস তার প্রতিটা পেমেন্টের {n['rate']}% আপনার। ৳{n['min']} জমা হলেই bKash, Nagad "
                        "বা Rocket-এ তুলে নিন। যোগ দেওয়া ফ্রি।"),
        'nav': 'অ্যাফিলিয়েট প্রোগ্রাম',
        'kicker': 'SellPunch অ্যাফিলিয়েট প্রোগ্রাম',
        'h1': f"SellPunch-এর লিংক শেয়ার করুন, প্রতিটা পেমেন্টের {n['rate']}% আপনার",
        'lead': (f"আপনার লিংকে এসে কেউ অনলাইন দোকান খুললে আর প্যাকেজ কিনলে, প্রথম {n['months']} মাস সে যতবার টাকা দেবে, "
                 f"প্রতিবার তার {n['rate']}% আপনি পাবেন। টাকা ঢুকলেই আপনার হিসাবে জমা, ৳{n['min']} হলেই bKash, Nagad "
                 "বা Rocket-এ তুলে নিন।"),
        'cta': 'ফ্রি যোগ দিন', 'cta_member': 'আমার অ্যাফিলিয়েট পাতা', 'cta_rules': 'নিয়মগুলো দেখুন',
        'notes': ['যোগ দিতে টাকা লাগে না', 'নিজের দোকান থাকা লাগে না', f"আপনার লিংকে এলে {n['trial_link']} দিন ফ্রি ট্রায়াল"],
        'calc': {
            'title': 'কত আয় হতে পারে', 'sub': 'কয়টা দোকান আনতে পারবেন বলে মনে হয়?',
            'per_month': 'প্রতি মাসে', 'per_year': f"{n['months']} মাসে মোট", 'shops': 'দোকান',
            'price_unit': '/মাস', 'minus': 'কমান', 'plus': 'বাড়ান', 'pays': 'দোকান দেয়', 'you_get': 'আপনি পান',
            'note': (f"দোকানগুলো মাসিক প্যাকেজে টানা {n['months']} মাস থাকলে। বাৎসরিক প্যাকেজ কিনলে পুরো বছরের "
                     f"{n['rate']}% একবারে পান।"),
        },
        'how_kicker': 'কীভাবে কাজ করে', 'how_title': 'তিন ধাপে শুরু',
        'steps': [
            ('যোগ দিন, নিজের লিংক নিন',
             'নাম, মোবাইল নম্বর আর পাসওয়ার্ড দিয়ে এক মিনিটে যোগ দিন। সাথে সাথে পাবেন sellpunch.com/a/আপনার-নাম লিংক, '
             'আর একটা পাতা যেখানে সব হিসাব দেখা যায়।'),
            ('লিংক শেয়ার করুন',
             'Facebook পোস্ট, YouTube ভিডিওর বিবরণ, ট্রেনিংয়ের গ্রুপ, যেখানে নতুন উদ্যোক্তারা আছেন। আপনার লিংকে এলে তারা '
             f"ফ্রি ট্রায়াল পায় {n['trial']}-এর বদলে {n['trial_link']} দিন।"),
            ('তারা প্যাকেজ কিনলে আপনার আয়',
             f"দোকানের টাকা ঢুকলেই তার {n['rate']}% আপনার হিসাবে জমা হয়। জমা ৳{n['min']} হলে নিজের পাতা থেকে "
             '"টাকা তুলুন" চাপুন, bKash, Nagad বা Rocket-এ পাঠিয়ে দেওয়া হয়।'),
        ],
        'table_kicker': 'কোন প্যাকেজে কত', 'table_title': 'প্রতিটা দোকান থেকে আপনার আয়',
        'table_cols': ['প্যাকেজ', 'দোকান দেয়', 'আপনি পান', f"{n['months']} মাসে", 'বাৎসরিক প্যাকেজে'],
        'per_month': '/মাস', 'once': 'একবারে',
        'table_note': f"বাৎসরিক প্যাকেজ কিনলে পুরো টাকার {n['rate']}% একবারে। মেয়াদ বাড়ালে বা প্যাকেজ বদলালেও প্রথম {n['months']} মাস কমিশন চলে।",
        'who_kicker': 'কারা ভালো করবেন', 'who_title': 'যাদের কাছে প্রতিদিন নতুন উদ্যোক্তা আসে',
        'who': [
            ('bi-easel2', 'ট্রেইনার ও ট্রেনিং সেন্টার',
             'ফ্রিল্যান্সিং, ই-কমার্স বা ফেসবুক মার্কেটিং শেখান? শেষ ক্লাসে শিক্ষার্থীদের নিজের দোকান খুলিয়ে দিন।'),
            ('bi-youtube', 'YouTuber ও কনটেন্ট ক্রিয়েটর',
             'অনলাইন ব্যবসা নিয়ে ভিডিও বানান? ভিডিওর বিবরণে লিংক দিন, দর্শক ওয়েবসাইট বানাতে চাইলে সেখান থেকেই শুরু করবে।'),
            ('bi-people', 'ফেসবুক গ্রুপ ও পেজের অ্যাডমিন',
             'উদ্যোক্তাদের গ্রুপ চালান? নতুন সদস্য প্রায়ই জিজ্ঞেস করে ওয়েবসাইট কোথায় বানাবে। উত্তরটা আপনার লিংক।'),
            ('bi-laptop', 'ওয়েব ডিজাইনার ও ফ্রিল্যান্সার',
             'ছোট ক্লায়েন্টের জন্য আলাদা সাইট বানিয়ে রক্ষণাবেক্ষণের ঝামেলা না নিয়ে SellPunch-এ দোকান খুলে দিন।'),
        ],
        'pitch_kicker': 'কী বলবেন', 'pitch_title': 'মানুষ যে কারণে SellPunch নেয়',
        'pitch': [
            ('bi-lightning-charge', '১ মিনিটে নিজের ওয়েবসাইট', 'কোড, হোস্টিং বা ডোমেইন কেনা ছাড়াই দোকানের ঠিকানা চালু।'),
            ('bi-credit-card', 'ট্রেড লাইসেন্স ছাড়াই অনলাইন পেমেন্ট', 'কাস্টমার bKash, Nagad বা কার্ডে টাকা দেয়, সেলারের নিজের গেটওয়ে লাগে না।'),
            ('bi-truck', 'এক ক্লিকে কুরিয়ার', 'Steadfast, Pathao আর RedX-এ অর্ডার পাঠানো যায় ড্যাশবোর্ড থেকেই।'),
            ('bi-shop', 'দোকানের POS আর বাকির খাতা', 'ওয়েবসাইট আর দোকানের বিক্রি একই স্টক থেকে, পুরোটা বাংলায়।'),
        ],
        'pitch_link': 'সব ফিচার দেখুন',
        'rules_kicker': 'নিয়ম', 'rules_title': 'পরিষ্কার নিয়ম, যাতে পরে ভুল বোঝাবুঝি না হয়',
        'rules': [
            ('কমিশন', f"দোকানের প্রতিটা প্যাকেজ পেমেন্টের {n['rate']}%, সেই দোকানের প্রথম পেমেন্টের দিন থেকে {n['months']} মাস। "
                       'মাসিক আর বাৎসরিক, দুই প্যাকেজেই।'),
            ('যাতে কমিশন নেই', 'SMS কেনা, দোকানের কাস্টমারদের অনলাইন পেমেন্ট, আর ফ্রি ট্রায়াল।'),
            ('লিংক কতদিন মনে থাকে', f"ক্লিকের পর {n['cookie']} দিন, একই ফোন বা কম্পিউটারের ব্রাউজারে। এর মধ্যে দোকান খুললে "
                                      'দোকানটা স্থায়ীভাবে আপনার নামে থাকে। কয়েকজনের লিংকে ক্লিক করলে শেষ যার লিংক, তার।'),
            ('টাকা তোলা', f"দোকানের টাকা ঢুকলেই কমিশন জমা হয়, অপেক্ষা নেই। জমা ৳{n['min']} বা বেশি হলে যেকোনো সময় "
                           "bKash, Nagad বা Rocket-এ তোলার অনুরোধ করতে পারেন; কম হলে জমা থাকে।"),
            ('রিফান্ড হলে', 'দোকান টাকা ফেরত পেলে সেই পেমেন্টের কমিশন বাতিল হয়। আগেই তুলে নিয়ে থাকলে একই টাকা পরের '
                            'কমিশন থেকে কেটে নেওয়া হয়।'),
            ('নিজের দোকান', 'নিজের দোকান নিজে রেফার করা যায় না (একই অ্যাকাউন্ট বা একই মোবাইল নম্বর)।'),
            ('বিজ্ঞাপন', 'নিজের নামে, নিজের পেজ থেকে প্রচার করুন। "SellPunch" নামে পেজ বা গ্রুপ খোলা, আর Google-এ '
                         '"SellPunch" নাম দিয়ে বিজ্ঞাপন চালানো যাবে না।'),
            ('যা নিষেধ', 'অনুমতি ছাড়া ইনবক্সে বা গ্রুপে বারবার পোস্ট (স্প্যাম), ভুয়া রিভিউ, আর মিথ্যা প্রতিশ্রুতি, যেমন '
                         '"চিরকাল ফ্রি" বা "বিক্রির গ্যারান্টি"।'),
            ('নিয়ম ভাঙলে', 'অ্যাকাউন্ট বন্ধ হবে, আর যে কমিশন এখনো পাঠানো হয়নি তা বাতিল হবে। নিয়ম কখনো বদলালে আগে জানানো হবে, '
                            'আর আগে জমা হওয়া কমিশন আগের নিয়মেই থাকবে।'),
        ],
        'faq': [
            ('যোগ দিতে কি টাকা লাগে?', 'না, পুরোটা ফ্রি। নিজের দোকান থাকাও লাগে না, শুধু নাম, মোবাইল নম্বর আর পাসওয়ার্ড।'),
            ('এটা কি সত্যিকারের আয়, নাকি কোনো স্কিম?',
             'সত্যিকারের: টাকা আসে দোকানগুলোর দেওয়া প্যাকেজের দাম থেকে, আপনার বা অন্য সদস্যের পকেট থেকে না। SellPunch চালায় '
             'Edumi, ট্রেড লাইসেন্সধারী প্রতিষ্ঠান (লাইসেন্সের তথ্য "আমাদের সম্পর্কে" পাতায়)। আয় হয় শুধু তখনই, যখন আপনার কথায় কেউ '
             'দোকান খুলে প্যাকেজ কেনে; লাভের কোনো গ্যারান্টি নেই, আর যোগ দিতে কোনো টাকাও লাগে না।'),
            ('ছাত্র, গৃহিণী বা চাকরিজীবী হয়েও কি করা যায়? মোবাইল দিয়ে?',
             'হ্যাঁ। যে কেউ ঘরে বসে, নিজের সময়ে করতে পারেন — অ্যাফিলিয়েট পাতা পুরোটা মোবাইলে চলে: লিংক কপি, Facebook আর '
             'WhatsApp-এ শেয়ার, আয় দেখা আর টাকা তোলা।'),
            ('টাকা কখন আর কীভাবে পাব?',
             f"দোকান প্যাকেজের টাকা দিলেই কমিশন আপনার হিসাবে জমা হয়। জমা ৳{n['min']} বা বেশি হলে নিজের পাতা থেকে "
             '"টাকা তুলুন" চাপুন; আপনার দেওয়া bKash, Nagad বা Rocket নম্বরে পাঠানো হয়, লেনদেন নম্বর আপনার পাতায় দেখবেন।'),
            ('কেউ লিংকে ক্লিক করে কয়েক দিন পরে দোকান খুললে কি আমার হিসাবে আসবে?',
             f"হ্যাঁ, {n['cookie']} দিনের মধ্যে একই ফোন বা কম্পিউটারের ব্রাউজার থেকে খুললে। অন্য ফোন থেকে খুললে আসবে না, তাই "
             'বলবেন লিংকে চেপেই দোকান খুলতে। ট্র্যাক না হলে সাপোর্টে জানান, যাচাই করে আপনার হিসাবে যোগ করে দেওয়া হবে।'),
            ('কেউ লিংকে না চেপে নিজে সাইনআপ করলে কী হবে?',
             'তাকে আপনার রেফারেল কোড দিন — যোগ দেওয়ার সময় যে নাম বেছেছেন সেটাই কোড, যেমন munna। সাইনআপের পাতায় '
             '"রেফারেল কোড আছে?" চেপে শুধু কোডটা লিখলেই হবে, পুরো লিংক নয়। তাহলেও দোকানটা আপনার হিসাবে যোগ হবে।'),
            (f"{n['months']} মাস পরে কী হয়?",
             f"সেই দোকানের নতুন পেমেন্টে কমিশন বন্ধ হয়। নতুন দোকান আনলে তাদের প্রত্যেকের জন্য আবার {n['months']} মাস।"),
            ('আমার নিজের দোকান থাকলেও কি যোগ দিতে পারব?', 'হ্যাঁ। একই অ্যাকাউন্ট দিয়ে যোগ দিন, শুধু নিজের দোকানের পেমেন্টে কমিশন নেই।'),
            ('কয়টা দোকান আনা যাবে?', 'কোনো সীমা নেই।'),
            ('Facebook-এ বিজ্ঞাপন দিয়ে প্রচার করা যাবে?',
             'নিজের পেজ থেকে নিজের নামে বিজ্ঞাপন চালাতে পারেন। শুধু "SellPunch" নামে পেজ খোলা, বা Google-এ SellPunch নাম '
             'দিয়ে বিজ্ঞাপন চালানো যাবে না।'),
            ('কে কে আমার লিংকে এলো, কোথায় দেখব?',
             'আপনার অ্যাফিলিয়েট পাতায়: লিংকে কয়টা ক্লিক, কোন দোকান খুলেছে, কোনটা পেইড, কোন কমিশন কবে তোলা যাবে, আর কবে কত টাকা পাঠানো হয়েছে।'),
        ],
        'final_title': 'আজই যোগ দিন, প্রথম লিংকটা শেয়ার করুন',
        'final_text': f"যোগ দেওয়া ফ্রি, এক মিনিট লাগে। আপনার লিংকে আসা প্রতিটা দোকানের প্রথম {n['months']} মাসের পেমেন্টের {n['rate']}% আপনার।",
        'crumb_home': 'হোম',
    }


def _en(n):
    return {
        'title': f"SellPunch Affiliate Program — {n['rate']}% of Every Payment for {n['months']} Months",
        'description': (f"Earn online from Bangladesh with no investment: share your SellPunch link. When someone opens an online store through it and buys a plan, you get "
                        f"{n['rate']}% of every payment they make for their first {n['months']} months. Withdraw to bKash, "
                        f"Nagad or Rocket from BDT {n['min']}. Free to join."),
        'nav': 'Affiliate program',
        'kicker': 'SellPunch affiliate program',
        'h1': f"Share your SellPunch link, earn {n['rate']}% of every payment",
        'lead': (f"When someone comes through your link, opens an online store and buys a plan, you get {n['rate']}% of every "
                 f"payment they make for their first {n['months']} months. It lands in your balance the moment they pay; "
                 f"withdraw to bKash, Nagad or Rocket from BDT {n['min']}."),
        'cta': 'Join free', 'cta_member': 'My affiliate page', 'cta_rules': 'Read the rules',
        'notes': ['Free to join', 'No store of your own needed', f"Your link gives a {n['trial_link']}-day free trial"],
        'calc': {
            'title': 'What you could earn', 'sub': 'How many stores do you think you can bring?',
            'per_month': 'Every month', 'per_year': f"Over {n['months']} months", 'shops': 'stores',
            'price_unit': '/month', 'minus': 'Fewer', 'plus': 'More', 'pays': 'store pays', 'you_get': 'you get',
            'note': (f"If the stores stay on a monthly plan for {n['months']} months. A yearly plan pays {n['rate']}% of the "
                     'full year at once.'),
        },
        'how_kicker': 'How it works', 'how_title': 'Three steps',
        'steps': [
            ('Join and get your link',
             'Sign up with your name, mobile number and a password. You get sellpunch.com/a/your-name straight away, and a '
             'page that shows every number.'),
            ('Share it',
             'Facebook posts, YouTube descriptions, training groups — wherever new entrepreneurs are. People who come '
             f"through your link get a {n['trial_link']}-day free trial instead of {n['trial']}."),
            ('They buy a plan, you earn',
             f"{n['rate']}% of each payment goes to your balance the moment the store pays. Once it reaches BDT {n['min']}, "
             'press "Withdraw" on your page and it is sent to your bKash, Nagad or Rocket.'),
        ],
        'table_kicker': 'Per plan', 'table_title': 'What each store earns you',
        'table_cols': ['Plan', 'Store pays', 'You get', f"Over {n['months']} months", 'Yearly plan'],
        'per_month': '/month', 'once': 'at once',
        'table_note': (f"A yearly plan pays {n['rate']}% of the full amount at once. Renewals and plan changes earn "
                       f"commission too during the first {n['months']} months."),
        'who_kicker': 'Who does well', 'who_title': 'People new entrepreneurs already ask for advice',
        'who': [
            ('bi-easel2', 'Trainers and training centres',
             'Teach freelancing, ecommerce or Facebook marketing? Have students open their own store in the last class.'),
            ('bi-youtube', 'YouTubers and creators',
             'Make videos about online business? Put your link in the description for viewers who want a website.'),
            ('bi-people', 'Facebook group and page admins',
             'Run an entrepreneurs group? New members keep asking where to build a website. Your link is the answer.'),
            ('bi-laptop', 'Web designers and freelancers',
             'Set small clients up on SellPunch instead of building and maintaining a custom site for each.'),
        ],
        'pitch_kicker': 'What to tell people', 'pitch_title': 'Why people pick SellPunch',
        'pitch': [
            ('bi-lightning-charge', 'Own website in 1 minute', 'No code, hosting or domain to buy.'),
            ('bi-credit-card', 'Online payments without a trade licence', 'Customers pay by bKash, Nagad or card; no gateway of their own needed.'),
            ('bi-truck', 'One-click courier', 'Book Steadfast, Pathao and RedX from the dashboard.'),
            ('bi-shop', 'Shop POS and due book', 'Website and counter sales from one stock, all in Bangla.'),
        ],
        'pitch_link': 'See all features',
        'rules_kicker': 'Rules', 'rules_title': 'Clear rules, so there are no surprises later',
        'rules': [
            ('Commission', f"{n['rate']}% of every plan payment a store makes, for {n['months']} months from that store's "
                           'first payment. Monthly and yearly plans both count.'),
            ('No commission on', 'SMS purchases, payments a store\'s own customers make, and the free trial.'),
            ('How long a click counts', f"{n['cookie']} days, in the same phone or computer browser. A store opened in that "
                                         'time stays yours permanently. If someone clicks several affiliates\' links, the last one counts.'),
            ('Withdrawals', f"Commission is added the moment the store pays, with no waiting period. Once your balance is "
                            f"BDT {n['min']} or more you can request a withdrawal to bKash, Nagad or Rocket at any time; "
                            'smaller amounts stay in your balance.'),
            ('Refunds', 'If a store is refunded, that payment\'s commission is cancelled. If it was already withdrawn, the '
                        'same amount is deducted from your next commission.'),
            ('Your own store', 'You cannot refer your own store (same account or same mobile number).'),
            ('Advertising', 'Promote under your own name and page. Do not open pages or groups named "SellPunch", and do '
                            'not bid on "SellPunch" in Google ads.'),
            ('Not allowed', 'Spam (unsolicited inbox or group posts), fake reviews, and false promises such as "free forever" '
                            'or "guaranteed sales".'),
            ('Breaking the rules', 'The account is closed and unpaid commission is cancelled. If the rules ever change you '
                                   'will be told first, and commission already earned stays under the old rules.'),
        ],
        'faq': [
            ('Does it cost anything to join?', 'No. You do not need a store either — just a name, mobile number and password.'),
            ('Is this real income or some kind of scheme?',
             'Real: the money comes from the plan fees stores pay, never from your pocket or other members\' money. SellPunch is '
             'run by Edumi, a business with a trade licence (details on the About page). You earn only when someone opens a '
             'store on your word and buys a plan; there is no guaranteed profit, and joining costs nothing.'),
            ('Can students, homemakers or people with a job do this? From a phone?',
             'Yes. Anyone can do it from home, on their own time — the affiliate page works fully on a phone: copy your link, '
             'share to Facebook and WhatsApp, see your earnings and withdraw.'),
            ('When and how do I get paid?',
             'Commission goes into your balance as soon as the store pays for its plan. Once it is BDT '
             f"{n['min']} or more, press \"Withdraw\" on your page; it is sent to your bKash, Nagad or Rocket number and "
             'the transaction ID shows on your page.'),
            ('Someone clicked my link and opened a store days later. Does it count?',
             f"Yes, within {n['cookie']} days in the same phone or computer browser. Not from a different phone — so ask "
             'people to open the store from your link. If it was missed, contact support and it will be checked and added.'),
            ('What if someone signs up without clicking my link?',
             'Give them your referral code — it is the name you picked when you joined, for example munna. On the sign-up '
             'page they tap "Have a referral code?" and type just the code, not the whole link. The store still counts for you.'),
            (f"What happens after {n['months']} months?",
             f"New payments from that store stop earning commission. Every new store you bring gets its own {n['months']} months."),
            ('I have my own SellPunch store. Can I join?', 'Yes, with the same account. Only your own store does not earn commission.'),
            ('Is there a limit on stores?', 'No limit.'),
            ('Can I run Facebook ads?',
             'Yes, from your own page under your own name. Just do not open a page called "SellPunch" or bid on the SellPunch name in Google ads.'),
            ('Where do I see who came through my link?',
             'On your affiliate page: clicks, stores opened, which are paying, when each commission can be withdrawn, and every payout.'),
        ],
        'final_title': 'Join today and share your first link',
        'final_text': f"Free, takes a minute. {n['rate']}% of the first {n['months']} months of payments from every store you bring.",
        'crumb_home': 'Home',
    }
