"""
খোঁজার কথা ধরে বানানো SEO পাতা (ডিসেম্বর ২০২৬) — মানুষ Google-এ যা লেখে: "৫০০ টাকায় ওয়েবসাইট", "ই-কমার্স ওয়েবসাইট
তৈরির খরচ", "ফ্রি ই-কমার্স ওয়েবসাইট", "রেডিমেড ই-কমার্স ওয়েবসাইট", "Shopify alternative"। ঠিকানা সরাসরি
sellpunch.com/<slug>/ (ইংরেজি /en/<slug>/), চেহারা ফিচারের পাতার মতো (store/marketing/page.html) — সাথে খরচের
তুলনার টেবিল ('compare') আর পড়ার মতো লেখা ('guide')।

নিয়ম: যা লেখা তা সত্যি হতে হবে — দাম store/payments.py, সীমা store/plans.py। বাজারের দাম (ডেভেলপার দিয়ে বানানো)
অনলাইন তালিকায় দেখা সাধারণ সীমা হিসেবে লেখা, নির্দিষ্ট কোনো কোম্পানির নাম না নিয়ে। দাম বদলালে এখানেও বদলাতে হবে
(store/tests.py-র TopicPagesTests দাম মিলিয়ে দেখে)।
"""

TOPICS = [
    # ------------------------------------------------------------------ ৫০০ টাকায় ওয়েবসাইট
    {
        'slug': 'website-500-taka', 'icon': 'bi-cash-coin', 'image': 'shop', 'image_en': 'shop-en',
        'phone': 'shop-phone', 'phone_en': 'shop-phone-en',
        'related': ['online-shop', 'pos-software', 'courier-integration', 'facebook-page-website'],
        'bn': {
            'nav': '৫০০ টাকায় ওয়েবসাইট',
            'title': '৫০০ টাকায় ই-কমার্স ওয়েবসাইট — মাসে ৪৯৯ টাকা, ৩০ দিন ফ্রি',
            'description': 'মাসে ৪৯৯ টাকায় নিজের ই-কমার্স ওয়েবসাইট: অর্ডার, ক্যাশ অন ডেলিভারি, কুরিয়ার বুকিং আর দোকানের '
                           'POS সহ। ডোমেইন-হোস্টিং আলাদা কিনতে হয় না। প্রথম ৩০ দিন ফ্রি, কার্ড লাগে না।',
            'h1': 'মাসে ৪৯৯ টাকায় <em>নিজের ই-কমার্স ওয়েবসাইট</em> — ডেভেলপার বা হোস্টিং ছাড়া',
            'lead': 'ডেভেলপার দিয়ে ই-কমার্স ওয়েবসাইট বানালে সাধারণত ১২ থেকে ৫০ হাজার টাকা লাগে, সাথে প্রতি বছর ডোমেইন-'
                    'হোস্টিংয়ের নবায়ন। SellPunch-এ দোকানের নাম আর ঠিকানা দিলেই ১ মিনিটে ওয়েবসাইট চালু: প্রথম ৩০ দিন ফ্রি, '
                    'তারপর Basic প্যাকেজ মাসে ৪৯৯ টাকা, বছরে নিলে ৫,০০০ টাকা।',
            'points': [
                ('bi-shop', 'নিজের ঠিকানায় পুরো দোকান',
                 'yourshop.sellpunch.com ঠিকানায় প্রোডাক্টের পাতা, ক্যাটাগরি, সার্চ, কার্ট আর অর্ডার ফর্ম — সব তৈরি। '
                 'ডোমেইন আর হোস্টিং আলাদা কিনতে হয় না।'),
                ('bi-box-seam', '২০০টা প্রোডাক্ট পর্যন্ত',
                 'Basic-এ ২০০টা প্রোডাক্ট, প্রতিটায় ৩টা ছবি, YouTube ভিডিও আর সাইজ/রং। বেশি লাগলে Premium-এ ১,০০০টা।'),
                ('bi-cash-coin', 'ক্যাশ অন ডেলিভারি আর অনলাইন পেমেন্ট',
                 'কাস্টমার ক্যাশ অন ডেলিভারিতে অর্ডার দেয়, চাইলে bKash, Nagad বা কার্ডে আগে টাকা দেয়। অনলাইন পেমেন্ট '
                 'চালু রাখলে প্রতি পেমেন্টে ২.৫% ফি, কাস্টমারের কাছ থেকে বাড়তি কিছু নেওয়া হয় না।'),
                ('bi-truck', 'এক ক্লিকে কুরিয়ার বুকিং',
                 'অর্ডার কনফার্ম করে Steadfast, Pathao বা RedX-এ পার্সেল বুক। ঠিকানা আবার লিখতে হয় না, ট্র্যাকিং কোড '
                 'নিজে বসে। কুরিয়ারের চার্জ আপনি কুরিয়ারকেই দেন।'),
                ('bi-upc-scan', 'দোকানের POS একই প্যাকেজে',
                 'কাউন্টারে বিক্রির POS, বারকোড প্রিন্ট আর স্টকের হিসাব — আলাদা সফটওয়্যার কিনতে হয় না। দোকান আর ওয়েবসাইটের '
                 'স্টক একটাই।'),
                ('bi-journal-text', 'বাকির খাতা আর লাভের হিসাব',
                 'কার কাছে কত বাকি, আজ কত বিক্রি আর কত লাভ — এক পাতায়। তাগাদার SMS এক চাপে।'),
                ('bi-phone', 'মোবাইল দিয়েই সব',
                 'কম্পিউটার না থাকলেও চলে। ফোনের ব্রাউজার থেকে প্রোডাক্ট তোলা, অর্ডার দেখা আর কুরিয়ারে পাঠানো যায়।'),
                ('bi-shield-check', 'সার্ভার, https আর আপডেট আমাদের দায়িত্ব',
                 'হোস্টিং, SSL, নতুন ফিচার আর নিরাপত্তার আপডেট প্যাকেজের ভেতরেই। যখন খুশি সব ডাটা Excel ফাইলে নামিয়ে '
                 'রাখতে পারেন।'),
            ],
            'compare': {
                'title': 'ডেভেলপার দিয়ে বানানো বনাম SellPunch Basic',
                'cols': ['ডেভেলপার দিয়ে বানানো ওয়েবসাইট', 'SellPunch Basic'],
                'rows': [
                    ('শুরুতে খরচ', 'সাধারণত ১২,০০০–৫০,০০০ টাকা', '০ টাকা — প্রথম ৩০ দিন ফ্রি'),
                    ('পরের খরচ', 'প্রতি বছর ডোমেইন আর হোস্টিং নবায়ন, কাজ বদলাতে ডেভেলপারের চার্জ',
                     'মাসে ৪৯৯ টাকা বা বছরে ৫,০০০ টাকা — এর ভেতরেই সব'),
                    ('চালু হতে সময়', 'সাধারণত ১ থেকে ৩ সপ্তাহ', '১ মিনিট'),
                    ('কুরিয়ার বুকিং', 'সাধারণত থাকে না, বানাতে আলাদা খরচ', 'Steadfast, Pathao, RedX — এক ক্লিকে'),
                    ('দোকানের POS আর স্টক', 'আলাদা সফটওয়্যার লাগে', 'একই প্যাকেজে, ওয়েবসাইটের সাথে একই স্টক'),
                    ('নতুন ফিচার, নিরাপত্তা আপডেট', 'ডেভেলপারকে আবার টাকা দিতে হয়', 'নিজে থেকে, বাড়তি খরচ ছাড়া'),
                    ('নিজের ডোমেইন (.com)', 'থাকে', 'Premium (মাসে ৯৯৯ টাকা) আর Platinum-এ'),
                ],
                'note': 'ডেভেলপারের দাম ২০২৬ সালে বাংলাদেশের অনলাইন তালিকায় দেখা সাধারণ ই-কমার্স প্যাকেজের দাম; কাজ আর '
                        'ডেভেলপারভেদে কম-বেশি হয়।',
            },
            'guide': [
                ('"৫০০ টাকায় ওয়েবসাইট" অফার নেওয়ার আগে ৫টা প্রশ্ন', [
                    'Facebook-এ অনেক সস্তা অফার দেখা যায়। টাকা দেওয়ার আগে এই পাঁচটা প্রশ্ন করে নিন, তাহলে পরে ঠকবেন না।',
                    '১. দাম কি একবারের, নাকি মাসের? একবারের দামে বানালে পরের বছর ডোমেইন আর হোস্টিংয়ের নবায়ন কে দেবে, কত টাকা?',
                    '২. প্রোডাক্ট কি নিজে তুলতে পারব? প্রতিবার ছবি বা দাম বদলাতে ডেভেলপারকে বললে সময় আর টাকা দুটোই যায়।',
                    '৩. অর্ডার কোথায় আসবে? শুধু ইমেইলে বা WhatsApp-এ এলে অর্ডারের হিসাব, কুরিয়ার আর ফেরতের খাতা আপনাকেই রাখতে হবে।',
                    '৪. ডোমেইন কার নামে? ডোমেইন ডেভেলপারের অ্যাকাউন্টে থাকলে পরে সরাতে ঝামেলা হয়।',
                    '৫. ডেভেলপার না থাকলে কী হবে? সাইট বন্ধ হলে বা হ্যাক হলে কে ঠিক করবে, কত দিনে?',
                    'SellPunch-এ দাম মাসের হিসাবে, সব প্যাকেজের ভেতরে: প্রোডাক্ট আপনি নিজে তোলেন, অর্ডার আসে ড্যাশবোর্ডে, '
                    'সার্ভার আর আপডেট আমাদের দায়িত্ব। সার্ভারে সমস্যা হলে ৬ ঘণ্টার মধ্যে ঠিক করার অঙ্গীকার আছে।',
                ]),
            ],
            'faq': [
                ('৫০০ টাকায় কি সত্যিই ই-কমার্স ওয়েবসাইট পাওয়া যায়?',
                 'হ্যাঁ, মাসিক প্যাকেজে। SellPunch-এর Basic প্যাকেজ মাসে ৪৯৯ টাকা: ওয়েবসাইট, ২০০টা প্রোডাক্ট, অর্ডার, '
                 'কুরিয়ার বুকিং, দোকানের POS আর বাকির খাতা। বছরে নিলে ৫,০০০ টাকা, মানে মাসে ৪১৭ টাকার মতো।'),
                ('একবার টাকা দিলে কি সারাজীবন চলবে?',
                 'না, এটা মাস বা বছরের প্যাকেজ। মেয়াদ শেষ হলে ওয়েবসাইট আরও ৭ দিন খোলা থাকে, আর আপনার সব ডাটা ৯০ দিন '
                 'রাখা হয়। এর মধ্যে প্যাকেজ নিলে সব আগের মতো চালু হয়, কিছু নতুন করে বানাতে হয় না।'),
                ('ডোমেইন আর হোস্টিং কি আলাদা কিনতে হবে?',
                 'না। yourshop.sellpunch.com ঠিকানা আর হোস্টিং প্যাকেজের ভেতরে। নিজের .com ডোমেইন চাইলে Premium বা '
                 'Platinum প্যাকেজে লাগাতে পারবেন; ডোমেইনটা আপনি যেকোনো জায়গা থেকে নিজের নামে কিনবেন।'),
                ('কোনো লুকানো খরচ আছে?',
                 'প্যাকেজের দামের বাইরে শুধু দুইটা জিনিস: SMS পাঠালে SMS কিনতে হয় (যতটা দরকার), আর ওয়েবসাইটে অনলাইন '
                 'পেমেন্ট নিলে প্রতি পেমেন্টে ২.৫% ফি। ক্যাশ অন ডেলিভারিতে কোনো ফি নেই।'),
                ('পরে বড় প্যাকেজে যাওয়া যায়?',
                 'হ্যাঁ, যেকোনো দিন। প্রোডাক্ট বেশি হলে বা নিজের ডোমেইন লাগলে Premium নিন — সব প্রোডাক্ট, অর্ডার আর '
                 'কাস্টমার যেমন আছে তেমনই থাকে।'),
            ],
        },
        'en': {
            'nav': 'Website for 500 taka',
            'title': 'Ecommerce Website for 500 Taka a Month in Bangladesh',
            'description': 'Your own ecommerce website for BDT 499 a month: orders, cash on delivery, courier booking and a '
                           'shop POS included. No domain or hosting to buy. First 30 days free, no card needed.',
            'h1': 'Your own <em>ecommerce website</em> for BDT 499 a month — no developer, no hosting',
            'lead': 'Having a developer build an ecommerce website in Bangladesh usually costs BDT 12,000 to 50,000, plus '
                    'domain and hosting renewals every year. On SellPunch you enter a shop name and address and your website '
                    'is live in a minute: free for 30 days, then the Basic plan at BDT 499 a month, or BDT 5,000 a year.',
            'points': [
                ('bi-shop', 'A complete store at your own address',
                 'Product pages, categories, search, cart and order form at yourshop.sellpunch.com, all ready. No domain or '
                 'hosting to buy.'),
                ('bi-box-seam', 'Up to 200 products',
                 'Basic holds 200 products, each with 3 photos, a YouTube video and sizes or colours. Premium holds 1,000.'),
                ('bi-cash-coin', 'Cash on delivery and online payment',
                 'Customers order cash on delivery or pay in advance with bKash, Nagad or card. Online payments carry a 2.5% '
                 'fee per payment; customers are never charged extra.'),
                ('bi-truck', 'One-click courier booking',
                 'Confirm an order and book the parcel with Steadfast, Pathao or RedX. No retyping the address; the tracking '
                 'code fills itself in. You pay the courier its own charge.'),
                ('bi-upc-scan', 'Shop POS in the same plan',
                 'A counter POS, barcode printing and stock tracking with no extra software. One stock for the shop and the '
                 'website.'),
                ('bi-journal-text', 'Due book and profit',
                 "Who owes you what, today's sales and today's profit on one page. Payment reminders by SMS in one tap."),
                ('bi-phone', 'Runs on your phone',
                 'No computer needed. Add products, check orders and send parcels from your phone browser.'),
                ('bi-shield-check', 'Servers, https and updates are on us',
                 'Hosting, SSL, new features and security updates are part of the plan. Download all your data as an Excel '
                 'file whenever you like.'),
            ],
            'compare': {
                'title': 'A developer-built website vs SellPunch Basic',
                'cols': ['Developer-built website', 'SellPunch Basic'],
                'rows': [
                    ('Upfront cost', 'Usually BDT 12,000–50,000', 'BDT 0 — first 30 days free'),
                    ('Running cost', 'Domain and hosting renewals every year, developer fees for changes',
                     'BDT 499 a month or BDT 5,000 a year, everything included'),
                    ('Time to go live', 'Usually 1 to 3 weeks', '1 minute'),
                    ('Courier booking', 'Usually missing, extra cost to build', 'Steadfast, Pathao, RedX in one click'),
                    ('Shop POS and stock', 'Separate software', 'Same plan, one stock with the website'),
                    ('New features, security updates', 'Pay the developer again', 'Automatic, no extra cost'),
                    ('Your own domain (.com)', 'Included', 'On Premium (BDT 999 a month) and Platinum'),
                ],
                'note': 'Developer prices are typical ecommerce packages seen in Bangladeshi online listings in 2026; they vary '
                        'by scope and developer.',
            },
            'guide': [
                ('5 questions before you buy a "website for 500 taka" offer', [
                    'Facebook is full of cheap website offers. Ask these five questions before you pay.',
                    '1. Is the price one-time or monthly? If it is one-time, who pays for the domain and hosting renewal next '
                    'year, and how much?',
                    '2. Can I add products myself? If every photo or price change goes through the developer, it costs time '
                    'and money.',
                    '3. Where do orders arrive? If orders only come by email or WhatsApp, you keep the order book, courier '
                    'bookings and returns yourself.',
                    "4. Whose name is the domain in? A domain held in the developer's account is hard to move later.",
                    '5. What happens if the developer disappears? Who fixes the site if it goes down or gets hacked, and how '
                    'fast?',
                    'On SellPunch the price is monthly with everything included: you add products yourself, orders land in '
                    'your dashboard, and servers and updates are our job. We commit to fixing server problems within 6 hours.',
                ]),
            ],
            'faq': [
                ('Can you really get an ecommerce website for 500 taka?',
                 "Yes, as a monthly plan. SellPunch's Basic plan is BDT 499 a month: website, 200 products, orders, courier "
                 'booking, shop POS and due book. Paid yearly it is BDT 5,000, about BDT 417 a month.'),
                ('Is it a one-time payment?',
                 'No, plans are monthly or yearly. When a plan ends your website stays open for 7 more days and all your '
                 'data is kept for 90 days. Renew within that time and everything comes back as it was.'),
                ('Do I need to buy a domain and hosting?',
                 'No. The yourshop.sellpunch.com address and hosting are included. For your own .com domain, use the Premium '
                 'or Platinum plan; you buy the domain in your own name from any registrar.'),
                ('Are there hidden costs?',
                 'Only two things outside the plan price: SMS credit if you send SMS, and a 2.5% fee on online payments taken '
                 'on your website. Cash on delivery has no fee.'),
                ('Can I upgrade later?',
                 'Yes, any day. Move to Premium for more products or your own domain — products, orders and customers stay '
                 'exactly as they are.'),
            ],
        },
    },

    # ------------------------------------------------------------------ ই-কমার্স ওয়েবসাইট তৈরির খরচ
    {
        'slug': 'ecommerce-website-price', 'icon': 'bi-calculator', 'image': 'dashboard', 'image_en': 'dashboard',
        'related': ['online-shop', 'move-to-sellpunch', 'courier-integration', 'accounting'],
        'bn': {
            'nav': 'ই-কমার্স ওয়েবসাইটের খরচ',
            'title': 'ই-কমার্স ওয়েবসাইট তৈরির খরচ ২০২৬ — বাংলাদেশে কত টাকা লাগে',
            'description': 'ডেভেলপার দিয়ে বানালে কত, ডোমেইন-হোস্টিং আর মেইনটেন্যান্সে বছরে কত, আর মাসিক প্যাকেজে কত — '
                           'বাংলাদেশে ই-কমার্স ওয়েবসাইটের পুরো খরচের হিসাব এক পাতায়।',
            'h1': 'ই-কমার্স ওয়েবসাইট বানাতে <em>আসলে কত টাকা লাগে?</em>',
            'lead': 'বানানোর দামই পুরো খরচ না। ডোমেইন, হোস্টিং, নবায়ন, মেইনটেন্যান্স, পেমেন্ট আর কুরিয়ারের কাজও হিসাবে '
                    'ধরতে হয়। নিচে দুই পথের খরচ পাশাপাশি — নিজে ঠিক করুন কোনটা আপনার জন্য।',
            'points': [
                ('bi-globe2', 'ডোমেইন',
                 '.com ডোমেইন প্রথম বছর অফারে ৫০০ টাকার মতো পাওয়া যায়, নবায়নে সাধারণত বেশি। প্রতি বছর দিতে হয়।'),
                ('bi-shield-lock', 'হোস্টিং আর SSL',
                 'ওয়েবসাইট রাখার সার্ভার আর https-এর তালা। প্রতি বছর নবায়ন, ভিজিটর বাড়লে বড় প্যাকেজ।'),
                ('bi-laptop', 'ডিজাইন আর ডেভেলপমেন্ট',
                 'বাজারে WordPress দিয়ে সাধারণত ১২–১৫ হাজার, Laravel বা কাস্টম কাজ ২০–৫০ হাজার টাকা থেকে, মাল্টি-ভেন্ডর '
                 'আরও বেশি।'),
                ('bi-life-preserver', 'মেইনটেন্যান্স',
                 'প্লাগইন-থিম আপডেট, ব্যাকআপ, সাইট বন্ধ হলে ঠিক করা। অনেক ডেভেলপার এর জন্য মাসিক চার্জ নেন।'),
                ('bi-credit-card', 'পেমেন্ট গেটওয়ে',
                 'bKash, Nagad বা কার্ডে টাকা নিতে গেটওয়ের অ্যাকাউন্ট আর ওয়েবসাইটে লাগানোর কাজ — প্রতি লেনদেনে ফি।'),
                ('bi-truck', 'কুরিয়ার আর অর্ডারের খাতা',
                 'Steadfast, Pathao বা RedX-এ পার্সেল বুক, ট্র্যাকিং, ফেরত — ওয়েবসাইটে না থাকলে হাতে করতে হয়।'),
                ('bi-chat-dots', 'SMS',
                 'অর্ডার কনফার্ম, ডেলিভারির খবর, বাকির তাগাদা — যতটা পাঠাবেন ততটা খরচ।'),
                ('bi-megaphone', 'মার্কেটিং',
                 'Facebook বুস্ট, ল্যান্ডিং পেজ, ছবি তোলা। ওয়েবসাইট যেভাবেই বানান, এই খরচ আলাদা।'),
            ],
            'compare': {
                'title': 'প্রথম বছরের খরচ: দুই পথ পাশাপাশি',
                'cols': ['ডেভেলপার দিয়ে নিজের ওয়েবসাইট', 'SellPunch (মাসিক প্যাকেজ)'],
                'rows': [
                    ('বানানো', 'সাধারণত ১২,০০০–৫০,০০০ টাকা', '০ টাকা, ১ মিনিটে চালু'),
                    ('ডোমেইন আর হোস্টিং', 'আলাদা কিনতে হয়, প্রতি বছর নবায়ন',
                     'প্যাকেজের ভেতরে (নিজের .com চাইলে ডোমেইনটা নিজে কিনবেন)'),
                    ('মেইনটেন্যান্স আর আপডেট', 'ডেভেলপারের চার্জ', 'প্যাকেজের ভেতরে'),
                    ('কুরিয়ার বুকিং, POS, বাকির খাতা', 'সাধারণত আলাদা বানাতে বা কিনতে হয়', 'প্যাকেজের ভেতরে'),
                    ('প্রথম বছরে মোট', 'বানানোর খরচ + ডোমেইন + হোস্টিং + মেইনটেন্যান্স',
                     '৫,০০০ টাকা (Basic বছরে), প্রথম ৩০ দিন ফ্রি'),
                    ('কাদের জন্য ভালো', 'একেবারে আলাদা ফিচার বা বড় মার্কেটপ্লেস লাগলে',
                     'ছোট-মাঝারি দোকান, Facebook পেজের ব্যবসা, নতুন উদ্যোক্তা'),
                ],
                'note': 'ডেভেলপারের দাম ২০২৬ সালে বাংলাদেশের অনলাইন তালিকায় দেখা সাধারণ প্যাকেজের দাম; কাজ আর ডেভেলপারভেদে '
                        'কম-বেশি হয়। SellPunch-এর দাম: Basic মাসে ৪৯৯, Premium ৯৯৯, Platinum ১,৯৯৯ টাকা।',
            },
            'guide': [
                ('কোন পথ কার জন্য', [
                    'আপনার যদি একেবারে আলাদা কিছু লাগে — যেমন অনেক বিক্রেতার মার্কেটপ্লেস, নিজস্ব অ্যাপ, বা এমন কোনো কাজ '
                    'যা কোনো তৈরি সফটওয়্যারে নেই — তাহলে ডেভেলপার দিয়ে বানানোই ঠিক। তখন বানানোর পরের বছরগুলোর খরচও আগে '
                    'থেকে হিসাব করে নিন।',
                    'বেশিরভাগ ছোট দোকান আর Facebook পেজের ব্যবসার দরকার একই জিনিস: প্রোডাক্টের পাতা, অর্ডার, ক্যাশ অন '
                    'ডেলিভারি, কুরিয়ার আর হিসাব। এগুলো তৈরি সফটওয়্যারে মাসিক ভাড়ায় নিলে শুরুতে টাকা আটকে থাকে না, আর '
                    'আপডেটের চিন্তাও থাকে না।',
                ]),
                ('খরচ কমানোর ৩টা উপায়', [
                    '১. শুরুতে বছরের প্যাকেজ নয়, মাসেরটা নিন — ব্যবসা চললে তারপর বছরেরটা, তাতে প্রায় ২ মাস বাঁচে।',
                    '২. শুরুতে নিজের .com ডোমেইন জরুরি না — দোকানের নামে সাবডোমেইন দিয়ে শুরু করে বিক্রি বাড়লে ডোমেইন লাগান।',
                    '৩. ক্যাশ অন ডেলিভারি দিয়ে শুরু করুন; অনলাইন পেমেন্ট তখনই চালু করুন যখন কাস্টমার চাইছে।',
                ]),
            ],
            'faq': [
                ('বাংলাদেশে ই-কমার্স ওয়েবসাইট বানাতে কত টাকা লাগে?',
                 'ডেভেলপার দিয়ে বানালে সাধারণত ১২ থেকে ৫০ হাজার টাকা, সাথে প্রতি বছর ডোমেইন-হোস্টিং আর মেইনটেন্যান্স। '
                 'মাসিক প্যাকেজে নিলে SellPunch-এ মাসে ৪৯৯ টাকা থেকে, প্রথম ৩০ দিন ফ্রি, ডোমেইন-হোস্টিং ভেতরে।'),
                ('WordPress বা WooCommerce দিয়ে বানালে খরচ কত?',
                 'বাজারে সাধারণত ১২–১৫ হাজার টাকা থেকে শুরু। এর সাথে হোস্টিং-ডোমেইনের নবায়ন আর প্লাগইন-থিমের আপডেট নিয়মিত '
                 'করতে হয়, না করলে সাইট ধীর হয় বা হ্যাক হওয়ার ঝুঁকি থাকে।'),
                ('প্রতি মাসে কত খরচ ধরে রাখব?',
                 'SellPunch-এ মাসে ৪৯৯ টাকা (Basic), ৯৯৯ টাকা (Premium) বা ১,৯৯৯ টাকা (Platinum)। এর বাইরে শুধু SMS আর '
                 'অনলাইন পেমেন্টের ২.৫% ফি, যদি ব্যবহার করেন।'),
                ('ফ্রিতে কি ই-কমার্স ওয়েবসাইট বানানো যায়?',
                 'চিরকালের ফ্রিতে পুরো দোকান চালানোর ব্যবস্থা খুব কম। SellPunch-এ প্রথম ৩০ দিন Premium-এর সব ফ্রি, কার্ড '
                 'লাগে না — এর মধ্যে বিক্রি শুরু করে দেখুন, তারপর প্যাকেজ নিন।'),
                ('ডোমেইন কিনতে কত লাগে?',
                 '.com ডোমেইন প্রথম বছর অফারে ৫০০ টাকার মতো পাওয়া যায়, পরের বছরগুলোতে নবায়ন সাধারণত বেশি। SellPunch-এ '
                 'শুরু করতে ডোমেইন লাগে না; নিজের ডোমেইন Premium আর Platinum-এ লাগানো যায়।'),
            ],
        },
        'en': {
            'nav': 'Ecommerce website cost',
            'title': 'Ecommerce Website Price in Bangladesh (2026): The Full Cost',
            'description': 'What a developer charges, what domain, hosting and maintenance cost each year, and what a monthly '
                           'plan costs — the full cost of an ecommerce website in Bangladesh on one page.',
            'h1': 'What does an ecommerce website <em>really cost</em> in Bangladesh?',
            'lead': 'The build price is not the whole cost. Domain, hosting, renewals, maintenance, payments and courier work '
                    'all count. Here are both routes side by side, so you can decide which suits you.',
            'points': [
                ('bi-globe2', 'Domain',
                 'A .com domain can cost around BDT 500 in its first year on offer; renewals are usually higher. You pay it '
                 'every year.'),
                ('bi-shield-lock', 'Hosting and SSL',
                 'The server your website lives on and the https padlock. Renewed yearly, bigger plans as visitors grow.'),
                ('bi-laptop', 'Design and development',
                 'In the market, WordPress builds usually start around BDT 12,000–15,000, Laravel or custom work from '
                 'BDT 20,000–50,000, multi-vendor more.'),
                ('bi-life-preserver', 'Maintenance',
                 'Plugin and theme updates, backups, fixing the site when it goes down. Many developers charge monthly for it.'),
                ('bi-credit-card', 'Payment gateway',
                 'A gateway account and the work to connect bKash, Nagad or cards — plus a fee on every payment.'),
                ('bi-truck', 'Courier and order book',
                 'Booking parcels with Steadfast, Pathao or RedX, tracking, returns — done by hand if the website lacks it.'),
                ('bi-chat-dots', 'SMS',
                 'Order confirmations, delivery updates, payment reminders — you pay for what you send.'),
                ('bi-megaphone', 'Marketing',
                 'Facebook boosts, landing pages, product photos. This cost is separate however you build the website.'),
            ],
            'compare': {
                'title': 'First-year cost: both routes side by side',
                'cols': ['Your own developer-built website', 'SellPunch (monthly plan)'],
                'rows': [
                    ('Build', 'Usually BDT 12,000–50,000', 'BDT 0, live in 1 minute'),
                    ('Domain and hosting', 'Bought separately, renewed every year',
                     'Included (buy your own .com yourself if you want one)'),
                    ('Maintenance and updates', 'Developer fees', 'Included'),
                    ('Courier booking, POS, due book', 'Usually built or bought separately', 'Included'),
                    ('First-year total', 'Build + domain + hosting + maintenance', 'BDT 5,000 (Basic, yearly), first 30 days free'),
                    ('Best for', 'Truly unique features or a large marketplace',
                     'Small and mid-size shops, Facebook page businesses, new sellers'),
                ],
                'note': 'Developer prices are typical packages seen in Bangladeshi online listings in 2026 and vary by scope '
                        'and developer. SellPunch prices: Basic BDT 499, Premium BDT 999, Platinum BDT 1,999 a month.',
            },
            'guide': [
                ('Which route suits whom', [
                    'If you need something truly different — a marketplace with many sellers, your own app, or features no '
                    'ready-made software has — a developer is the right choice. Budget for the years after the build too.',
                    'Most small shops and Facebook page businesses need the same things: product pages, orders, cash on '
                    'delivery, courier booking and accounts. Renting these as ready-made software keeps your money free at the '
                    'start and takes updates off your plate.',
                ]),
                ('3 ways to spend less', [
                    '1. Start monthly, not yearly — switch to yearly once sales come in and save about 2 months.',
                    '2. You do not need your own .com on day one — start on a subdomain in your shop name and add a domain once '
                    'sales grow.',
                    '3. Start with cash on delivery; turn on online payment when customers ask for it.',
                ]),
            ],
            'faq': [
                ('How much does an ecommerce website cost in Bangladesh?',
                 'A developer-built site usually costs BDT 12,000 to 50,000, plus yearly domain, hosting and maintenance. As a '
                 'monthly plan, SellPunch starts at BDT 499 a month, free for the first 30 days, domain and hosting included.'),
                ('How much does a WordPress or WooCommerce site cost?',
                 'Usually from around BDT 12,000–15,000 in the market. On top come hosting and domain renewals and regular '
                 'plugin and theme updates; skipping them slows the site or risks a hack.'),
                ('What should I budget every month?',
                 'On SellPunch, BDT 499 (Basic), 999 (Premium) or 1,999 (Platinum) a month. Beyond that only SMS and the 2.5% '
                 'online payment fee, if you use them.'),
                ('Can I build an ecommerce website for free?',
                 'Free-forever options for a full store are rare. SellPunch gives every Premium feature free for the first 30 '
                 'days with no card — start selling, then pick a plan.'),
                ('How much does a domain cost?',
                 'A .com can cost around BDT 500 in its first year on offer; renewals are usually higher. You do not need a '
                 'domain to start on SellPunch; your own domain works on Premium and Platinum.'),
            ],
        },
    },

    # ------------------------------------------------------------------ ফ্রি ই-কমার্স ওয়েবসাইট
    {
        'slug': 'free-ecommerce-website', 'icon': 'bi-gift', 'image': 'design-bold', 'image_en': 'design-bold-en',
        'image_w': 1200,
        'related': ['online-shop', 'facebook-page-website', 'landing-page', 'move-to-sellpunch'],
        'bn': {
            'nav': 'ফ্রি ই-কমার্স ওয়েবসাইট',
            'title': 'ফ্রি ই-কমার্স ওয়েবসাইট — ৩০ দিন সব ফিচার ফ্রি, কার্ড লাগে না',
            'description': 'ফ্রিতে ই-কমার্স ওয়েবসাইট চালু করুন: ৩০ দিন Premium-এর সব ফিচার — ১,০০০ প্রোডাক্ট, নিজের ডোমেইন, '
                           'POS, কুরিয়ার বুকিং। কার্ড লাগে না, নিজে থেকে টাকা কাটে না।',
            'h1': 'ফ্রিতে <em>ই-কমার্স ওয়েবসাইট</em> চালু করুন — ৩০ দিন, কোনো কার্ড ছাড়া',
            'lead': 'আগে বিক্রি করে দেখুন, তারপর টাকা দিন। SellPunch-এ প্রথম ৩০ দিন Premium প্যাকেজের সব ফিচার ফ্রি। ভালো '
                    'লাগলে মাসে ৪৯৯ টাকা থেকে যেকোনো প্যাকেজ নিন — কিছু নতুন করে বানাতে হয় না।',
            'points': [
                ('bi-credit-card-2-front', 'কার্ড লাগে না',
                 'সাইনআপে শুধু দোকানের নাম, ঠিকানা, মোবাইল নম্বর আর পাসওয়ার্ড। কোনো কার্ড বা bKash নম্বর চাওয়া হয় না, '
                 'তাই নিজে থেকে টাকা কাটার প্রশ্নই নেই।'),
                ('bi-stars', 'Premium-এর সব কিছু',
                 'ট্রায়ালে ১,০০০টা প্রোডাক্ট, ৩ জন স্টাফ, নিজের ডোমেইন, ওয়েবসাইট, POS, অর্ডার, কুরিয়ার বুকিং, অনলাইন '
                 'পেমেন্ট আর বাকির খাতা।'),
                ('bi-lightning-charge-fill', '১ মিনিটে ওয়েবসাইট',
                 'সাইনআপ শেষ হলেই yourshop.sellpunch.com ঠিকানায় ওয়েবসাইট খোলে। তারপর প্রোডাক্ট তুলুন, লিংক Facebook-এ দিন।'),
                ('bi-bag-check-fill', 'সত্যিকারের অর্ডার নিন',
                 'এটা শুধু দেখার ডেমো না — ট্রায়ালেই কাস্টমার অর্ডার করতে পারে, আপনি কুরিয়ারে পাঠাতে পারেন।'),
                ('bi-box-arrow-in-down', 'পুরনো প্রোডাক্ট এক ফাইলে',
                 'Shopify, WooCommerce বা Excel-এর প্রোডাক্ট ফাইল আপলোড করলে ছবি, দাম আর স্টকসহ চলে আসে।'),
                ('bi-arrow-repeat', 'ট্রায়ালের পর সব থাকে',
                 'প্যাকেজ নিলে ট্রায়ালের প্রোডাক্ট, অর্ডার, কাস্টমার সব যেমন ছিল তেমন থাকে। না নিলে ওয়েবসাইট আরও ৭ দিন '
                 'খোলা থাকে, ডাটা থাকে ৯০ দিন।'),
            ],
            'faq': [
                ('সত্যিই কি ফ্রি?',
                 'হ্যাঁ, প্রথম ৩০ দিন পুরো ফ্রি, কার্ড লাগে না। ৩০ দিন পর চালিয়ে যেতে চাইলে প্যাকেজ নিতে হয় — Basic মাসে ৪৯৯ টাকা।'),
                ('চিরকালের ফ্রি প্যাকেজ আছে?',
                 'না। আমরা ফ্রি প্যাকেজ রাখি না, যাতে সার্ভার, সাপোর্ট আর নতুন ফিচারের মান ঠিক থাকে আর কোনো দোকানের '
                 'ওয়েবসাইটে অন্যের বিজ্ঞাপন দেখাতে না হয়।'),
                ('৩০ দিন পর কী হবে?',
                 'শেষ হওয়ার ৩ দিন আগে ড্যাশবোর্ডে জানানো হয়। মেয়াদ শেষে ড্যাশবোর্ডে শুধু প্যাকেজ নেওয়া আর ডাটা নামানোর পাতা '
                 'খোলা থাকে; ওয়েবসাইট আরও ৭ দিন খোলা থাকে। প্যাকেজ নিলেই সব আগের মতো।'),
                ('ট্রায়ালে কি নিজের ডোমেইন লাগানো যায়?',
                 'হ্যাঁ, ট্রায়ালে Premium-এর সব আছে, নিজের ডোমেইনও। ট্রায়ালের পর ডোমেইন রাখতে চাইলে Premium বা Platinum নিন।'),
                ('ফ্রিতে কি অনলাইন পেমেন্ট নেওয়া যায়?',
                 'যায়। bKash, Nagad বা কার্ডের পেমেন্টে প্রতি পেমেন্টে ২.৫% ফি কাটা হয় — ট্রায়ালেও, পেইড প্যাকেজেও। '
                 'ক্যাশ অন ডেলিভারিতে কোনো ফি নেই।'),
            ],
        },
        'en': {
            'nav': 'Free ecommerce website',
            'title': 'Free Ecommerce Website in Bangladesh — 30 Days, No Card',
            'description': 'Start your ecommerce website free: 30 days with every Premium feature — 1,000 products, your own '
                           'domain, POS, courier booking. No card needed, nothing is charged automatically.',
            'h1': 'Start your <em>ecommerce website</em> free — 30 days, no card',
            'lead': 'Sell first, pay later. On SellPunch the first 30 days include every Premium feature free. If you like it, '
                    'pick any plan from BDT 499 a month — nothing to rebuild.',
            'points': [
                ('bi-credit-card-2-front', 'No card needed',
                 'Sign-up asks for a shop name, address, mobile number and password. No card or bKash number, so nothing can '
                 'be charged automatically.'),
                ('bi-stars', 'Everything in Premium',
                 'The trial includes 1,000 products, 3 staff, your own domain, website, POS, orders, courier booking, online '
                 'payments and the due book.'),
                ('bi-lightning-charge-fill', 'Website in 1 minute',
                 'As soon as you sign up your website opens at yourshop.sellpunch.com. Add products and share the link on '
                 'Facebook.'),
                ('bi-bag-check-fill', 'Take real orders',
                 'Not a look-only demo — customers can order during the trial and you can ship with a courier.'),
                ('bi-box-arrow-in-down', 'Bring your products in one file',
                 'Upload a Shopify, WooCommerce or Excel product file and products arrive with photos, prices and stock.'),
                ('bi-arrow-repeat', 'Nothing is lost after the trial',
                 'Pick a plan and your products, orders and customers stay as they were. If you do not, the website stays open '
                 '7 more days and data is kept for 90 days.'),
            ],
            'faq': [
                ('Is it really free?',
                 'Yes, the first 30 days are completely free with no card. To continue after 30 days, pick a plan — Basic is '
                 'BDT 499 a month.'),
                ('Is there a free-forever plan?',
                 "No. We don't run a free plan, so servers, support and new features stay good and no shop's website has to "
                 "show someone else's ads."),
                ('What happens after 30 days?',
                 'You get a notice 3 days before the end. After it, the dashboard only opens plans and data download; the '
                 'website stays open 7 more days. Pick a plan and everything is back.'),
                ('Can I use my own domain in the trial?',
                 'Yes, the trial has everything in Premium, your own domain included. To keep the domain after the trial, '
                 'choose Premium or Platinum.'),
                ('Can I take online payments for free?',
                 'Yes. bKash, Nagad and card payments carry a 2.5% fee per payment — in the trial and on paid plans. Cash on '
                 'delivery has no fee.'),
            ],
        },
    },

    # ------------------------------------------------------------------ রেডিমেড ই-কমার্স ওয়েবসাইট
    {
        'slug': 'readymade-ecommerce-website', 'icon': 'bi-window-stack', 'image': 'design-minimal',
        'image_en': 'design-minimal-en', 'image_w': 1200,
        'related': ['online-shop', 'landing-page', 'inventory', 'facebook-page-website'],
        'bn': {
            'nav': 'রেডিমেড ই-কমার্স ওয়েবসাইট',
            'title': 'রেডিমেড ই-কমার্স ওয়েবসাইট — আজই চালু, নিজের দোকানের নামে',
            'description': 'রেডিমেড ই-কমার্স ওয়েবসাইট কিনতে হয় না: SellPunch-এ ৪টা তৈরি ডিজাইন, নিজের লোগো-রং-ব্যানার বসিয়ে '
                           '১ মিনিটে চালু। অর্ডার, কুরিয়ার আর POS সহ। ৩০ দিন ফ্রি।',
            'h1': '<em>রেডিমেড ই-কমার্স ওয়েবসাইট</em> — কিনতে হয় না, ১ মিনিটে চালু',
            'lead': 'রেডিমেড মানে আগে থেকে বানানো ডিজাইন আর সব দরকারি পাতা। SellPunch-এ চারটা ডিজাইন তৈরি আছে — দোকানের '
                    'নাম, লোগো আর রং বসালেই ওয়েবসাইট আপনার। কোড, হোস্টিং বা ইনস্টলের ঝামেলা নেই।',
            'points': [
                ('bi-palette-fill', '৪টা তৈরি ডিজাইন',
                 'চারটা ডিজাইন আর ছয়টা রং, চাইলে নিজের ব্র্যান্ডের রং। যেকোনো দিন এক ক্লিকে ডিজাইন বদলান, প্রোডাক্ট যেমন '
                 'আছে তেমন থাকে।'),
                ('bi-image', 'লোগো, ব্যানার আর অফারের লেখা',
                 'উপরে অফারের লাইন, বড় ব্যানার, ক্যাটাগরির ছবি — সব ড্যাশবোর্ড থেকে বদলানো যায়।'),
                ('bi-grid-fill', 'সব দরকারি পাতা তৈরি',
                 'হোমপেজ, ক্যাটাগরি, প্রোডাক্টের পাতা, সার্চ, কার্ট, চেকআউট, অর্ডার ট্র্যাকিং আর নীতিমালার পাতা।'),
                ('bi-phone', 'মোবাইলে আগে',
                 'বেশিরভাগ কাস্টমার ফোন থেকে আসে, তাই প্রতিটা ডিজাইন আগে মোবাইলের জন্য বানানো, দ্রুত খোলে।'),
                ('bi-translate', 'বাংলা বা English',
                 'কাস্টমারের ওয়েবসাইট বাংলায় না ইংরেজিতে দেখাবে, এক ক্লিকে ঠিক করুন।'),
                ('bi-file-earmark-richtext', 'বিজ্ঞাপনের জন্য ল্যান্ডিং পেজ',
                 'একটা প্রোডাক্টের জন্য আলাদা বিক্রির পাতা — Facebook বিজ্ঞাপনের লিংক সরাসরি সেখানে।'),
                ('bi-search', 'Google-এর জন্য তৈরি',
                 'প্রতিটা প্রোডাক্টের আলাদা পাতা, সাইটম্যাপ আর Google-এর প্রোডাক্ট তথ্য — নিজে থেকে।'),
                ('bi-arrow-repeat', 'আপডেট নিজে থেকে',
                 'কেনা স্ক্রিপ্ট বা থিম পুরনো হয়ে যায়; এখানে নতুন ফিচার আর নিরাপত্তার আপডেট আপনার কিছু না করেই আসে।'),
            ],
            'faq': [
                ('রেডিমেড ওয়েবসাইট কিনে নেওয়া আর SellPunch-এর মধ্যে পার্থক্য কী?',
                 'কেনা স্ক্রিপ্ট বা থিম নিজের হোস্টিংয়ে বসাতে হয়, আপডেট আর নিরাপত্তা নিজের দায়িত্ব। SellPunch-এ ডিজাইন, '
                 'হোস্টিং, আপডেট, কুরিয়ার বুকিং আর POS একসাথে, মাসিক প্যাকেজে — কিছু ইনস্টল করতে হয় না।'),
                ('নিজের মতো ডিজাইন বদলানো যাবে?',
                 'রং, লোগো, ব্যানার, অফারের লেখা আর চারটা ডিজাইনের যেকোনোটা বেছে নিতে পারবেন। কোড লিখে পুরো নতুন ডিজাইন '
                 'বানানোর সুযোগ নেই — সেটা দরকার হলে ডেভেলপার দিয়ে বানানোই ভালো।'),
                ('কত দিনে চালু হয়?',
                 '১ মিনিটে। সাইনআপ শেষ হলেই আপনার ঠিকানায় ওয়েবসাইট খোলে; তারপর প্রোডাক্ট তুললেই অর্ডার নেওয়া শুরু।'),
                ('দাম কত?',
                 'প্রথম ৩০ দিন ফ্রি। তারপর Basic মাসে ৪৯৯ টাকা, Premium ৯৯৯ টাকা, Platinum ১,৯৯৯ টাকা। বছরে নিলে প্রায় '
                 '২ মাস কম লাগে।'),
                ('নিজের ডোমেইনে চালানো যাবে?',
                 'হ্যাঁ, Premium আর Platinum-এ www.yourshop.com-এর মতো নিজের ডোমেইন লাগানো যায় — DNS-এ একটা রেকর্ড দিলেই হয়।'),
            ],
        },
        'en': {
            'nav': 'Ready-made ecommerce website',
            'title': 'Ready-Made Ecommerce Website in Bangladesh — Live Today',
            'description': 'No need to buy a ready-made ecommerce website: SellPunch has 4 ready designs — add your logo, colours '
                           'and banner and go live in 1 minute, with orders, courier and POS. 30 days free.',
            'h1': 'A <em>ready-made ecommerce website</em> — nothing to buy, live in 1 minute',
            'lead': 'Ready-made means the design and every page you need are already built. SellPunch has four designs ready — '
                    'add your shop name, logo and colour and the website is yours. No code, hosting or installing.',
            'points': [
                ('bi-palette-fill', '4 ready designs',
                 'Four designs and six colours, or your own brand colour. Switch design any day in one click; products stay '
                 'as they are.'),
                ('bi-image', 'Logo, banner and offer text',
                 'An offer line at the top, a big banner, category images — all changed from the dashboard.'),
                ('bi-grid-fill', 'Every page you need',
                 'Home, categories, product pages, search, cart, checkout, order tracking and policy pages.'),
                ('bi-phone', 'Mobile first',
                 'Most customers come from phones, so every design is built for mobile first and loads fast.'),
                ('bi-translate', 'Bangla or English',
                 'Show your store in Bangla or English with one click.'),
                ('bi-file-earmark-richtext', 'Landing pages for ads',
                 'A dedicated sales page for one product — point your Facebook ad straight to it.'),
                ('bi-search', 'Built for Google',
                 'A page for every product, a sitemap and Google product data, automatically.'),
                ('bi-arrow-repeat', 'Updates arrive by themselves',
                 'A bought script or theme ages; here new features and security updates arrive without you doing anything.'),
            ],
            'faq': [
                ('How is this different from buying a ready-made website?',
                 'A bought script or theme needs your own hosting, and updates and security are your job. SellPunch bundles '
                 'design, hosting, updates, courier booking and POS in a monthly plan — nothing to install.'),
                ('Can I change the design?',
                 'You can change colours, logo, banner and offer text and pick any of the four designs. Writing code for a '
                 'completely new design is not possible — for that, a developer is the better route.'),
                ('How long does it take to go live?',
                 'One minute. Your website opens at your address as soon as you sign up; add products and start taking orders.'),
                ('How much does it cost?',
                 'First 30 days free. Then Basic BDT 499, Premium BDT 999 or Platinum BDT 1,999 a month. Paying yearly saves '
                 'about 2 months.'),
                ('Can it run on my own domain?',
                 'Yes, Premium and Platinum support your own domain like www.yourshop.com — add one DNS record.'),
            ],
        },
    },

    # ------------------------------------------------------------------ Shopify-এর বিকল্প
    {
        'slug': 'shopify-alternative', 'icon': 'bi-arrow-left-right', 'image': 'orders', 'image_en': 'orders',
        'related': ['move-to-sellpunch', 'online-shop', 'courier-integration', 'pos-software'],
        'bn': {
            'nav': 'Shopify-এর বিকল্প',
            'title': 'Shopify-এর বাংলাদেশি বিকল্প — টাকায় বিল, bKash, COD, কুরিয়ার',
            'description': 'বাংলাদেশের দোকানের জন্য Shopify-এর বিকল্প: বিল টাকায়, ক্যাশ অন ডেলিভারি, bKash/Nagad, Steadfast-'
                           'Pathao-RedX বুকিং আর বাংলা ড্যাশবোর্ড। Shopify থেকে প্রোডাক্ট এক ফাইলে আনুন।',
            'h1': 'বাংলাদেশের দোকানের জন্য <em>Shopify-এর বিকল্প</em>',
            'lead': 'বিদেশি প্ল্যাটফর্ম দুনিয়ার সব দেশের জন্য বানানো। SellPunch বানানো বাংলাদেশের জন্য: বিল টাকায়, ক্যাশ অন '
                    'ডেলিভারি আর দেশি কুরিয়ার শুরু থেকেই, ড্যাশবোর্ড পুরোটা বাংলায়।',
            'points': [
                ('bi-cash-stack', 'বিল টাকায়',
                 'প্যাকেজের দাম টাকায় — bKash, Nagad বা কার্ডে দেন। ডলার কার্ড বা ডলারের রেট নিয়ে চিন্তা নেই।'),
                ('bi-cash-coin', 'ক্যাশ অন ডেলিভারি শুরু থেকেই',
                 'বাংলাদেশে বেশিরভাগ অর্ডার ক্যাশ অন ডেলিভারিতে — এখানে এটাই সাধারণ নিয়ম; চাইলে অগ্রিম বা শুধু ডেলিভারি চার্জ আগে।'),
                ('bi-truck', 'দেশি কুরিয়ার এক ক্লিকে',
                 'Steadfast, Pathao, RedX — অ্যাপ খুঁজতে বা ডেভেলপার রাখতে হয় না। নম্বরের আগের কুরিয়ার রেকর্ডও দেখায়।'),
                ('bi-translate', 'বাংলা ড্যাশবোর্ড',
                 'মেনু, রিপোর্ট, সাহায্য — সব বাংলায়। কাস্টমারের ওয়েবসাইট বাংলা বা English।'),
                ('bi-upc-scan', 'দোকানের POS একই সফটওয়্যারে',
                 'কাউন্টারের বিক্রি, বারকোড, বাকির খাতা আর ওয়েবসাইটের অর্ডার — একই স্টক, একই হিসাব।'),
                ('bi-box-arrow-in-down', 'Shopify থেকে এক ফাইলে আসুন',
                 'Shopify-এর প্রোডাক্ট এক্সপোর্ট ফাইল আপলোড করুন — ছবি, দাম, স্টক আর সাইজ/রং দেখে নিয়ে তারপর আসে।'),
            ],
            'compare': {
                'title': 'বাংলাদেশের দোকানের দরকার: পাশাপাশি',
                'cols': ['বিদেশি প্ল্যাটফর্ম (সাধারণত)', 'SellPunch'],
                'rows': [
                    ('বিল', 'ডলারে, আন্তর্জাতিক কার্ডে', 'টাকায় — bKash, Nagad বা কার্ডে'),
                    ('ক্যাশ অন ডেলিভারি', 'চালু করতে আলাদা সেটিং বা অ্যাপ', 'শুরু থেকেই'),
                    ('Steadfast, Pathao, RedX', 'আলাদা অ্যাপ বা ডেভেলপার', 'এক ক্লিকে বুকিং'),
                    ('ড্যাশবোর্ডের ভাষা', 'বেশিরভাগ ইংরেজি', 'পুরোটা বাংলায়'),
                    ('দোকানের POS আর বাকির খাতা', 'আলাদা খরচে বা নেই', 'একই প্যাকেজে'),
                    ('সাপোর্ট', 'ইংরেজিতে, অন্য টাইমজোনে', 'বাংলায়, WhatsApp-এ'),
                ],
                'note': 'বাম পাশের কলাম বিদেশি ই-কমার্স প্ল্যাটফর্মগুলোর সাধারণ অবস্থা; প্রতিটার নিয়ম আলাদা হতে পারে।',
            },
            'faq': [
                ('Shopify থেকে SellPunch-এ আসা কি কঠিন?',
                 'না। Shopify-এর প্রোডাক্ট এক্সপোর্ট (CSV) ফাইল আপলোড করুন — আগে দেখে নিন কী আসছে, তারপর ছবি, দাম, স্টক '
                 'আর সাইজ/রং সহ সব প্রোডাক্ট চলে আসে। কাস্টমারের তালিকাও ফাইল দিয়ে আনা যায়।'),
                ('দাম কত?',
                 'প্রথম ৩০ দিন ফ্রি, কার্ড লাগে না। তারপর মাসে ৪৯৯ টাকা (Basic), ৯৯৯ টাকা (Premium) বা ১,৯৯৯ টাকা (Platinum)।'),
                ('নিজের ডোমেইন নিয়ে আসা যাবে?',
                 'হ্যাঁ, Premium আর Platinum-এ। ডোমেইনের DNS-এ একটা রেকর্ড বদলালেই আপনার ডোমেইনে SellPunch-এর দোকান খোলে।'),
                ('বিদেশে বিক্রি করা যাবে?',
                 'SellPunch বানানো বাংলাদেশের ভেতরে বিক্রির জন্য — টাকায় দাম, দেশি কুরিয়ার আর পেমেন্ট। মূলত বিদেশে বিক্রি '
                 'করলে বিদেশি প্ল্যাটফর্মই আপনার জন্য ভালো হতে পারে।'),
            ],
        },
        'en': {
            'nav': 'Shopify alternative',
            'title': 'Shopify Alternative for Bangladesh — Pay in Taka, COD, bKash',
            'description': 'A Shopify alternative built for Bangladeshi shops: billed in taka, cash on delivery, bKash/Nagad, '
                           'Steadfast-Pathao-RedX booking and a Bangla dashboard. Move from Shopify with one file.',
            'h1': 'A <em>Shopify alternative</em> built for Bangladeshi shops',
            'lead': 'Global platforms are built for every country at once. SellPunch is built for Bangladesh: billed in taka, '
                    'cash on delivery and local couriers from day one, and a dashboard fully in Bangla.',
            'points': [
                ('bi-cash-stack', 'Billed in taka',
                 'Plans are priced in taka and paid by bKash, Nagad or card. No dollar card, no exchange-rate worries.'),
                ('bi-cash-coin', 'Cash on delivery by default',
                 'Most orders in Bangladesh are cash on delivery, so it is the normal flow here; advance or delivery-charge-first '
                 'is optional.'),
                ('bi-truck', 'Local couriers in one click',
                 "Steadfast, Pathao, RedX — no apps to hunt for, no developer. It even shows a number's past courier record."),
                ('bi-translate', 'Bangla dashboard',
                 'Menus, reports and help are all in Bangla. Your customer-facing store can be Bangla or English.'),
                ('bi-upc-scan', 'Shop POS in the same software',
                 'Counter sales, barcodes, due book and website orders — one stock, one set of accounts.'),
                ('bi-box-arrow-in-down', 'Move from Shopify with one file',
                 'Upload your Shopify product export and review it first — photos, prices, stock and variants come across.'),
            ],
            'compare': {
                'title': 'What a Bangladeshi shop needs, side by side',
                'cols': ['Global platforms (typically)', 'SellPunch'],
                'rows': [
                    ('Billing', 'In US dollars, international card', 'In taka — bKash, Nagad or card'),
                    ('Cash on delivery', 'Extra setting or app', 'Built in'),
                    ('Steadfast, Pathao, RedX', 'Separate app or developer', 'One-click booking'),
                    ('Dashboard language', 'Mostly English', 'Fully Bangla'),
                    ('Shop POS and due book', 'Extra cost or missing', 'Same plan'),
                    ('Support', 'In English, other time zones', 'In Bangla, on WhatsApp'),
                ],
                'note': 'The left column describes global ecommerce platforms in general; each has its own rules.',
            },
            'faq': [
                ('Is moving from Shopify hard?',
                 'No. Upload your Shopify product export (CSV), preview what comes across, and all products arrive with photos, '
                 'prices, stock and variants. Customer lists can come by file too.'),
                ('How much does it cost?',
                 'First 30 days free, no card. Then BDT 499 (Basic), 999 (Premium) or 1,999 (Platinum) a month.'),
                ('Can I bring my own domain?',
                 'Yes, on Premium and Platinum. Change one DNS record and your domain opens your SellPunch store.'),
                ('Can I sell abroad?',
                 'SellPunch is built for selling inside Bangladesh — taka prices, local couriers and payments. If you mainly '
                 'sell abroad, a global platform may suit you better.'),
            ],
        },
    },
]
