"""
খোঁজার কথা ধরে বানানো SEO পাতা (ডিসেম্বর ২০২৬) — মানুষ Google-এ যা লেখে: "৫০০ টাকায় ওয়েবসাইট", "রেডিমেড ই-কমার্স
ওয়েবসাইট"। খরচ, ফ্রি আর Shopify-এর বিকল্প নিয়ে আগে থেকেই ব্লগের লেখা আছে আর Google সেগুলো দেখাচ্ছে — একই খোঁজার
জন্য দুই পাতা বানালে দুটোই দুর্বল হয়, তাই সেগুলোর পাতা এখানে নেই (store/urls.py-তে ব্লগে ৩০১)। নতুন পাতা যোগের আগে
store/blog.py-র POSTS দেখে নিন। ঠিকানা সরাসরি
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

    # ------------------------------------------------------------------ ট্রেড লাইসেন্স ছাড়া পেমেন্ট গেটওয়ে
    # সত্যতা: টাকা আসে প্ল্যাটফর্মের PayStation অ্যাকাউন্টে, ফি STOREFRONT_PAYMENT_FEE_PERCENT (২.৫), তোলা ৭ দিন পর আর
    # কমপক্ষে ৳৫,০০০ (store/shop_payments.py), সব প্যাকেজে (store/payments.py: online_payment_available)। বাইরের তথ্য
    # (bKash, shurjoPay-এর আবেদনে ট্রেড লাইসেন্স; PayStation বাংলাদেশ ব্যাংকের PSO) ডিসেম্বর ২০২৬-এ তাদের প্রকাশিত পাতা থেকে।
    {
        'slug': 'payment-gateway-without-trade-license', 'icon': 'bi-credit-card-2-front', 'image': 'payout',
        'image_en': 'payout', 'phone': 'pay-phone', 'phone_en': 'pay-phone-en',
        'related': ['online-shop', 'courier-integration', 'facebook-page-website', 'landing-page'],
        'bn': {
            'nav': 'ট্রেড লাইসেন্স ছাড়া পেমেন্ট গেটওয়ে',
            'title': 'ট্রেড লাইসেন্স ছাড়া পেমেন্ট গেটওয়ে — ওয়েবসাইটে bKash, Nagad, কার্ড',
            'description': 'ট্রেড লাইসেন্স বা নিজের মার্চেন্ট অ্যাকাউন্ট ছাড়াই দোকানের ওয়েবসাইটে bKash, Nagad, Rocket আর '
                           'কার্ডে টাকা নিন। প্রতি পেমেন্টে ২.৫% ফি, টাকা আসে আপনার bKash, Nagad বা ব্যাংকে।',
            'h1': '<em>ট্রেড লাইসেন্স ছাড়াই</em> ওয়েবসাইটে bKash, Nagad আর কার্ডে টাকা নিন',
            'lead': 'নিজের নামে পেমেন্ট গেটওয়ে বা bKash মার্চেন্ট অ্যাকাউন্ট নিতে সাধারণত ট্রেড লাইসেন্স, ব্যাংক অ্যাকাউন্ট আর '
                    'কাগজপত্র লাগে — নতুন ব্যবসায় যা অনেকের থাকে না। SellPunch-এ দোকান খুললে আপনার ওয়েবসাইটের চেকআউটেই '
                    'কাস্টমার bKash, Nagad, Rocket বা কার্ডে টাকা দিতে পারে। টাকা আসে SellPunch-এর গেটওয়ে PayStation দিয়ে '
                    '(বাংলাদেশ ব্যাংকের লাইসেন্সপ্রাপ্ত), ফি কেটে পাঠানো হয় আপনার bKash, Nagad, Rocket বা ব্যাংকে।',
            'points': [
                ('bi-patch-check-fill', 'নিজের ট্রেড লাইসেন্স বা মার্চেন্ট অ্যাকাউন্ট লাগে না',
                 'গেটওয়ের চুক্তি, কাগজপত্র আর ওয়েবসাইটে বসানোর কাজ SellPunch-এর। আপনি শুধু বলে দেন টাকা কোন bKash, '
                 'Nagad, Rocket নম্বর বা ব্যাংক অ্যাকাউন্টে পাবেন।'),
                ('bi-credit-card-2-front', 'bKash, Nagad, Rocket আর কার্ড',
                 'কাস্টমার চেকআউট থেকে পেমেন্টের পাতায় গিয়ে নিজের সুবিধামতো দেয় — মোবাইল ব্যাংকিং বা কার্ড। '
                 'টাকা সফল হলে অর্ডার নিজে থেকে আপনার ড্যাশবোর্ডে আসে।'),
                ('bi-shield-exclamation', 'ডেলিভারি চার্জ আগে নিয়ে ভুয়া অর্ডার কমান',
                 'চারটা নিয়মের একটা বাছুন: শুধু ক্যাশ অন ডেলিভারি, কাস্টমার বেছে নেবে, ডেলিভারি চার্জ আগে আর বাকিটা '
                 'ডেলিভারিতে, অথবা পুরো টাকা আগে।'),
                ('bi-cash-coin', '২.৫% ফি, কাস্টমারের কাছে বাড়তি এক টাকাও না',
                 'প্রতি সফল পেমেন্ট থেকে ২.৫% কাটে, গেটওয়ের চার্জ এর মধ্যেই। চালু করতে আলাদা খরচ নেই, আর ক্যাশ অন '
                 'ডেলিভারিতে কোনো ফি নেই।'),
                ('bi-wallet2', '৭ দিন পর নিজের অ্যাকাউন্টে',
                 'প্রতিটা পেমেন্ট ৭ দিন পর তোলা যায়। ৳৫,০০০ জমলে তোলার অনুরোধ দিন — যাচাই করে পাঠানো হয়, পাঠালে SMS '
                 'আর TrxID পাবেন।'),
                ('bi-receipt', 'প্রতিটা টাকার হিসাব এক পাতায়',
                 '"অনলাইনের টাকা" পাতায় প্রতিটা পেমেন্ট: অর্ডার নম্বর, কীভাবে দিল, ফি কত, আপনার কত, আর কবে তোলা যাবে।'),
                ('bi-shield-check', 'ভুয়া "পেমেন্ট সফল" দেখিয়ে লাভ নেই',
                 'প্রতিটা পেমেন্ট আমাদের সার্ভার PayStation-এর সাথে মিলিয়ে তবেই অর্ডারে যোগ করে। একই পেমেন্ট দুবার কাটে না।'),
                ('bi-arrow-repeat', 'কাস্টমার মাঝপথে চলে গেলেও টাকা আসে',
                 'অর্ডারের পাতা থেকে পেমেন্টের লিংক কপি করে Messenger বা WhatsApp-এ পাঠান। কাস্টমার পরে দিলেও অর্ডার নিজে '
                 'কনফার্ম হয়, আর কুরিয়ার শুধু বাকি টাকাটা তোলে।'),
            ],
            'steps': [
                ('দোকান খুলুন', 'দোকানের নাম আর পছন্দের ঠিকানা দিয়ে ১ মিনিটে ওয়েবসাইট চালু করুন, প্রোডাক্ট তুলুন।'),
                ('পেমেন্ট চালু করুন', 'ওয়েবসাইট → পেমেন্ট ট্যাবে সুইচ চালু করুন, টাকা নেওয়ার নিয়ম বাছুন, আর টাকা কোন '
                 'নম্বরে বা অ্যাকাউন্টে যাবে লিখুন।'),
                ('টাকা তুলুন', 'অর্ডারের টাকা ৭ দিন পর তোলা যায়। ৳৫,০০০ জমলে "অনলাইনের টাকা" পাতা থেকে অনুরোধ দিন।'),
            ],
            'compare': {
                'title': 'নিজের নামে গেটওয়ে বনাম SellPunch-এর ওয়েবসাইটে অনলাইন পেমেন্ট',
                'cols': ['নিজের নামে গেটওয়ে বা bKash মার্চেন্ট', 'SellPunch-এর ওয়েবসাইটে'],
                'rows': [
                    ('ট্রেড লাইসেন্স', 'সাধারণত লাগে — bKash-এর অনলাইন ব্যবসার আবেদন আর shurjoPay-এর মতো গেটওয়ে চায়',
                     'লাগে না'),
                    ('কাগজপত্র আর অনুমোদন', 'আবেদন, NID, ব্যাংক অ্যাকাউন্ট আর ব্যবসার তথ্য যাচাইয়ের পর চালু',
                     'পেমেন্ট ট্যাবে একটা সুইচ — সাথে সাথে চালু'),
                    ('ওয়েবসাইটে বসানো', 'ডেভেলপার বা প্লাগইন দিয়ে নিজে করতে হয়', 'চেকআউটে আগে থেকেই বসানো'),
                    ('কাস্টমার যেভাবে দেয়', 'গেটওয়ে যা যা দেয়', 'bKash, Nagad, Rocket বা কার্ড'),
                    ('খরচ', 'গেটওয়ের নিজের চার্জ, প্রতিষ্ঠানভেদে আলাদা', 'প্রতি পেমেন্টে ২.৫%, গেটওয়ের চার্জসহ'),
                    ('টাকা কোথায় যায়', 'নিজের ব্যবসার ব্যাংক বা মার্চেন্ট অ্যাকাউন্টে',
                     'নিজের bKash, Nagad, Rocket বা ব্যাংকে — ৭ দিন পর, ৳৫,০০০ জমলে'),
                    ('অর্ডারের সাথে মেলানো', 'আলাদা করে মেলাতে হয়',
                     'টাকা এলেই অর্ডার কনফার্ম, কুরিয়ারে শুধু বাকি টাকা যায়'),
                ],
                'note': 'নিজের গেটওয়ের শর্ত আর চার্জ প্রতিষ্ঠানভেদে আলাদা; এখানে ২০২৬ সালে তাদের প্রকাশিত আবেদনের শর্ত দেখে '
                        'লেখা। আবেদনের আগে তাদের ওয়েবসাইটে সর্বশেষ নিয়ম মিলিয়ে নিন।',
            },
            'guide': [
                ('ট্রেড লাইসেন্স না থাকলে মানুষ সাধারণত যা করে', [
                    'অনেকে কাস্টমারকে ব্যক্তিগত bKash নম্বর দিয়ে Send Money করতে বলেন, তারপর TrxID মিলিয়ে অর্ডার কনফার্ম '
                    'করেন। শুরুতে চলে, কিন্তু অর্ডার বাড়লে প্রতিটা টাকা হাতে মেলাতে হয়, ভুল TrxID বা বানানো স্ক্রিনশট ধরা '
                    'কঠিন হয়, আর কার্ডে টাকা দিতে চাওয়া কাস্টমার ফিরে যায়।',
                    'bKash নিজেই বলে, ট্রেড লাইসেন্স না থাকলে ব্যবসার জন্য "Personal Retail Account" খোলা যায়। তাতেও টাকা '
                    'মেলানো আর অর্ডারের সাথে যোগ করার কাজটা আপনার।',
                    'নিজের নামে গেটওয়ে নিতে চাইলে সাধারণত ট্রেড লাইসেন্স, NID, ব্যাংক অ্যাকাউন্ট আর ওয়েবসাইট বা পেজের তথ্য '
                    'দিয়ে আবেদন করতে হয়, অনুমোদনের পর ওয়েবসাইটে কোড বা প্লাগইন বসাতে হয়।',
                    'SellPunch-এ এর কোনোটাই লাগে না: দোকানের ওয়েবসাইটেই অনলাইন পেমেন্ট তৈরি থাকে, কাস্টমার নিজে টাকা দেয়, '
                    'আর টাকা এলে অর্ডার নিজে থেকে কনফার্ম হয়।',
                ]),
                ('গেটওয়ে বাছার আগে দেখুন: বাংলাদেশ ব্যাংকের লাইসেন্স আছে কিনা', [
                    'বাংলাদেশ ব্যাংক লাইসেন্স ছাড়া চলা অনলাইন পেমেন্ট প্ল্যাটফর্মে লেনদেন না করতে সতর্ক করেছে, আর এমন '
                    'প্ল্যাটফর্মে ই-কমার্সের টাকা আটকে যাওয়ার ঘটনাও ঘটেছে। কোনো গেটওয়ে নেওয়ার আগে দেখে নিন সেটা বাংলাদেশ '
                    'ব্যাংকের লাইসেন্সপ্রাপ্ত PSO বা PSP কিনা।',
                    'SellPunch-এ কাস্টমারের টাকা আসে PayStation দিয়ে — Service Hub Limited-এর এই গেটওয়ে বাংলাদেশ ব্যাংকের '
                    'লাইসেন্সপ্রাপ্ত Payment System Operator (PSO)।',
                ]),
                ('ট্রেড লাইসেন্স কি তাহলে একেবারেই লাগবে না?', [
                    'SellPunch-এ দোকান খোলা আর ওয়েবসাইটে অনলাইন পেমেন্ট নেওয়ার জন্য আপনার ট্রেড লাইসেন্স লাগে না। তবে ব্যবসা '
                    'নিয়মিত হলে আইন অনুযায়ী ট্রেড লাইসেন্স করে নেওয়া ভালো — ব্যবসার নামে ব্যাংক অ্যাকাউন্ট খুলতে আর ব্যাংক '
                    'লোন পেতেও এটা লাগে। ট্রেড লাইসেন্স দেয় আপনার এলাকার সিটি কর্পোরেশন, পৌরসভা বা ইউনিয়ন পরিষদ।',
                    'ই-কমার্স আর Facebook-এ ব্যবসার জন্য সরকারের DBID (ডিজিটাল বিজনেস আইডেন্টিটি) নিয়েও জেনে রাখুন — '
                    'বিস্তারিত অনলাইন ব্যবসা শুরুর গাইডে।',
                ]),
            ],
            'faq': [
                ('ট্রেড লাইসেন্স ছাড়া কি ওয়েবসাইটে অনলাইন পেমেন্ট নেওয়া যায়?',
                 'হ্যাঁ, SellPunch-এর দোকানে। আপনার নিজের ট্রেড লাইসেন্স, মার্চেন্ট অ্যাকাউন্ট বা গেটওয়ে লাগে না — কাস্টমারের '
                 'টাকা আসে SellPunch-এর PayStation গেটওয়ে দিয়ে, ফি কেটে আপনার bKash, Nagad, Rocket বা ব্যাংকে পাঠানো হয়।'),
                ('অনলাইন পেমেন্টে কত ফি?',
                 'প্রতি সফল পেমেন্টে ২.৫%, গেটওয়ের চার্জ এর মধ্যেই ধরা। কাস্টমার পণ্যের দামের বাইরে কিছু দেয় না, আর ক্যাশ '
                 'অন ডেলিভারিতে কোনো ফি নেই।'),
                ('টাকা কবে আর কীভাবে পাব?',
                 'প্রতিটা পেমেন্ট ৭ দিন পর তোলা যায়, আর কমপক্ষে ৳৫,০০০ জমলে তোলার অনুরোধ দেওয়া যায়। যাচাইয়ের পর আপনার '
                 'দেওয়া bKash, Nagad, Rocket বা ব্যাংক অ্যাকাউন্টে পাঠানো হয়, পাঠালে SMS যায়।'),
                ('কোন প্যাকেজে অনলাইন পেমেন্ট আছে?',
                 'সব প্যাকেজে, ৩০ দিনের ফ্রি ট্রায়ালেও। ওয়েবসাইট → পেমেন্ট ট্যাবে সুইচ চালু করে নিয়ম বাছলেই চেকআউটে দেখায়।'),
                ('ব্যক্তিগত bKash নম্বরে Send Money নিলে সমস্যা কী?',
                 'চলে, কিন্তু প্রতিটা টাকা হাতে মেলাতে হয়, ভুয়া স্ক্রিনশট ধরা কঠিন, আর কার্ডে দিতে চাওয়া কাস্টমার পারে না। '
                 'SellPunch-এ টাকা আর অর্ডার নিজে থেকে মেলে।'),
                ('PayStation কি নিরাপদ?',
                 'PayStation বাংলাদেশ ব্যাংকের লাইসেন্সপ্রাপ্ত পেমেন্ট গেটওয়ে (Payment System Operator)। আমাদের সার্ভার '
                 'প্রতিটা পেমেন্ট PayStation-এর সাথে মিলিয়ে তবেই অর্ডারে যোগ করে।'),
            ],
        },
        'en': {
            'nav': 'Payment gateway without trade license',
            'title': 'Payment Gateway Without Trade License in Bangladesh — bKash, Card',
            'description': 'Take bKash, Nagad, Rocket and card payments on your shop website without a trade license or your '
                           'own merchant account. 2.5% fee per payment, paid out to your bKash, Nagad or bank.',
            'h1': 'Take bKash, Nagad and card payments <em>without a trade license</em>',
            'lead': 'Getting your own payment gateway or bKash merchant account in Bangladesh usually needs a trade license, a '
                    'bank account and paperwork — which many new businesses do not have yet. On SellPunch, customers pay by '
                    'bKash, Nagad, Rocket or card right at your website checkout. The money comes through SellPunch\'s gateway, '
                    'PayStation (licensed by Bangladesh Bank), and is sent to your bKash, Nagad, Rocket or bank account after the fee.',
            'points': [
                ('bi-patch-check-fill', 'No trade license or merchant account of your own',
                 'The gateway contract, paperwork and checkout setup are on SellPunch. You only tell us which bKash, Nagad, '
                 'Rocket number or bank account should receive your money.'),
                ('bi-credit-card-2-front', 'bKash, Nagad, Rocket and cards',
                 'Customers go from checkout to the payment page and pay the way they like — mobile banking or card. Once paid, '
                 'the order lands in your dashboard by itself.'),
                ('bi-shield-exclamation', 'Cut fake orders with an advance delivery charge',
                 'Pick one of four rules: cash on delivery only, customer chooses, delivery charge now and the rest on delivery, '
                 'or the full amount in advance.'),
                ('bi-cash-coin', '2.5% fee, nothing extra for the customer',
                 'Each successful payment carries a 2.5% fee that includes the gateway charge. No setup cost, and no fee on '
                 'cash on delivery.'),
                ('bi-wallet2', 'In your own account after 7 days',
                 'Each payment can be withdrawn 7 days later. Request a payout once BDT 5,000 is available — it is checked and '
                 'sent, and you get an SMS with the transaction ID.'),
                ('bi-receipt', 'Every taka on one page',
                 'The online payments page lists each payment: order number, how the customer paid, the fee, your share and '
                 'when it can be withdrawn.'),
                ('bi-shield-check', 'Fake "payment successful" screens do not work',
                 'Our server checks every payment with PayStation before adding it to an order, and the same payment is never '
                 'taken twice.'),
                ('bi-arrow-repeat', 'Paid even if the customer left halfway',
                 'Copy the payment link from the order page and send it on Messenger or WhatsApp. When the customer pays, the '
                 'order confirms itself and the courier only collects what is left.'),
            ],
            'steps': [
                ('Open your shop', 'Enter a shop name and the address you want; your website is live in a minute. Add products.'),
                ('Turn on payments', 'In Website → Payment, switch online payments on, pick a rule and enter where the money '
                 'should go.'),
                ('Withdraw', 'Order payments can be withdrawn after 7 days. Once BDT 5,000 is available, request a payout.'),
            ],
            'compare': {
                'title': 'Your own gateway vs online payments on a SellPunch website',
                'cols': ['Your own gateway or bKash merchant', 'On a SellPunch website'],
                'rows': [
                    ('Trade license', "Usually required — bKash's online business application and gateways such as shurjoPay "
                     'ask for one', 'Not needed'),
                    ('Paperwork and approval', 'Application, NID, bank account and business details checked first',
                     'One switch in the Payment tab — live at once'),
                    ('Adding it to your website', 'Done by you with a developer or plugin', 'Already built into checkout'),
                    ('How customers pay', 'Whatever the gateway offers', 'bKash, Nagad, Rocket or card'),
                    ('Cost', "The gateway's own charges, which vary", '2.5% per payment, gateway charge included'),
                    ('Where the money goes', 'Your business bank or merchant account',
                     'Your own bKash, Nagad, Rocket or bank — after 7 days, once BDT 5,000 is available'),
                    ('Matching money to orders', 'Done separately', 'Order confirms when paid; the courier collects only the rest'),
                ],
                'note': "Each gateway's terms and charges differ; this table reflects the application requirements they published "
                        'in 2026. Check the latest rules on their websites before applying.',
            },
            'guide': [
                ('What people usually do without a trade license', [
                    'Many sellers give customers a personal bKash number to Send Money to, then match the transaction ID by hand '
                    'before confirming the order. It works at first, but as orders grow every payment has to be checked manually, '
                    'wrong transaction IDs and edited screenshots are hard to catch, and customers who want to pay by card walk away.',
                    'bKash itself says that without a trade license you can open a Personal Retail Account for business. You '
                    'still match the money to orders yourself.',
                    'Your own gateway usually means applying with a trade license, NID, bank account and your website or page '
                    'details, then adding code or a plugin to your website once approved.',
                    'On SellPunch none of that is needed: online payment is built into your shop website, customers pay on their '
                    'own, and the order confirms itself when the money arrives.',
                ]),
                ('Before choosing a gateway: check for a Bangladesh Bank licence', [
                    'Bangladesh Bank has warned the public against online payment platforms operating without its licence, and '
                    'ecommerce money has been stuck on such platforms before. Before you use any gateway, check that it is a '
                    'Bangladesh Bank licensed PSO or PSP.',
                    "SellPunch takes customer payments through PayStation — Service Hub Limited's gateway, a Payment System "
                    'Operator (PSO) licensed by Bangladesh Bank.',
                ]),
                ('So is a trade license never needed?', [
                    'You do not need a trade license to open a SellPunch shop or take online payments on its website. But once '
                    'the business is regular, getting a trade license under the law is wise — you also need one to open a bank '
                    'account in the business name or get a bank loan. Trade licenses are issued by your city corporation, '
                    'municipality or union parishad.',
                    'For ecommerce and Facebook businesses, also look at the government DBID (Digital Business Identity) — '
                    'see our guide to starting an online business.',
                ]),
            ],
            'faq': [
                ('Can I take online payments on my website without a trade license?',
                 'Yes, on a SellPunch shop. You need no trade license, merchant account or gateway of your own — customer '
                 "payments come through SellPunch's PayStation gateway and are sent to your bKash, Nagad, Rocket or bank "
                 'account after the fee.'),
                ('What is the fee for online payments?',
                 '2.5% per successful payment, including the gateway charge. Customers pay nothing on top of the price, and '
                 'cash on delivery has no fee.'),
                ('When and how do I get the money?',
                 'Each payment can be withdrawn 7 days later, and you can request a payout once at least BDT 5,000 is '
                 'available. After a check it is sent to your bKash, Nagad, Rocket or bank account, with an SMS.'),
                ('Which plans include online payments?',
                 'Every plan, including the 30-day free trial. Turn it on in Website → Payment and pick a rule; it shows at '
                 'checkout straight away.'),
                ('What is wrong with taking Send Money to a personal bKash number?',
                 'It works, but every payment has to be matched by hand, fake screenshots are hard to catch, and customers who '
                 'want to pay by card cannot. On SellPunch, payments and orders match themselves.'),
                ('Is PayStation safe?',
                 'PayStation is a payment gateway licensed by Bangladesh Bank as a Payment System Operator. Our server checks '
                 'every payment with PayStation before adding it to an order.'),
            ],
        },
    },
]
