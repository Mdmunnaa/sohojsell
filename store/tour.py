# store/tour.py
"""
হোমপেজের অ্যানিমেটেড প্রোডাক্ট ট্যুর (store/templates/store/partials/landing_tour.html)-এর লেখা — বাংলা আর ইংরেজি।
ছয়টা ধাপ: সাইনআপ → প্রোডাক্ট → অর্ডার → কুরিয়ার → POS → হিসাব। ছবি বা ভিডিও নেই — HTML দিয়ে বানানো ছোট ড্যাশবোর্ড,
তার ওপর কার্সর নিজে চলে (store/static/js/tour.js)। ট্যুরে যা দেখায় তা সত্যিই SellPunch-এ আছে — নতুন কিছু দেখাতে
হলে আগে ফিচারটা থাকা চাই। নাম, নম্বর আর দোকান সবই বানানো; ফোন নম্বর অর্ধেক ঢাকা।
"""

BN_DIGITS = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')

STEPS = {
    'bn': [
        ('১ মিনিটে ওয়েবসাইট', 'দোকানের নাম আর ঠিকানা দিন, yourshop.{domain} সাথে সাথে চালু।', 'bi-globe2'),
        ('প্রোডাক্ট তুলুন', 'ছবি, নাম, দাম আর স্টক দিয়ে সেভ করলেই প্রোডাক্ট ওয়েবসাইটে।', 'bi-box-seam'),
        ('অর্ডার আসে', 'কাস্টমার ওয়েবসাইটে অর্ডার দিলেই ড্যাশবোর্ডে আসে। নম্বরটার আগের কুরিয়ার রেকর্ডও দেখায়।',
         'bi-bag-check-fill'),
        ('এক ক্লিকে কুরিয়ার', 'কনফার্ম করে Steadfast, Pathao বা RedX বাছুন। ঠিকানা আবার লিখতে হয় না, ট্র্যাকিং কোড নিজে বসে।',
         'bi-truck'),
        ('দোকানে POS', 'কাউন্টারে প্রোডাক্টে চাপ দিন বা বারকোড স্ক্যান করুন। বিল হয় সাথে সাথে, স্টক ওয়েবসাইটের সাথে একটাই।',
         'bi-upc-scan'),
        ('লাভের হিসাব', 'আজ কত বিক্রি, কত লাভ, কার কাছে কত বাকি — এক পাতায়। তাগাদার SMS এক চাপে।', 'bi-bar-chart-fill'),
    ],
    'en': [
        ('Website in 1 minute', 'Enter your shop name and address, and yourshop.{domain} is live right away.', 'bi-globe2'),
        ('Add a product', 'Photo, name, price and stock. Save, and it is on your website.', 'bi-box-seam'),
        ('Orders come in', 'A website order lands on your dashboard, with the number\'s past courier record next to it.',
         'bi-bag-check-fill'),
        ('One-click courier', 'Confirm, then pick Steadfast, Pathao or RedX. No retyping the address; the tracking code '
                              'fills itself in.', 'bi-truck'),
        ('POS at the counter', 'Tap a product or scan its barcode and the bill is ready. One stock for the shop and '
                               'the website.', 'bi-upc-scan'),
        ('Profit at a glance', 'Today\'s sales, profit and who owes you what, on one page. Payment reminders by SMS in '
                               'one tap.', 'bi-bar-chart-fill'),
    ],
}

# ছোট ড্যাশবোর্ডের ভেতরের লেখা (টাইপ হওয়া লেখাও — data-text)
UI = {
    'bn': {
        'kicker': 'প্রোডাক্ট ট্যুর', 'h2': 'সাইনআপ থেকে প্রথম বিক্রি পর্যন্ত, এক নজরে',
        'lead': 'ছয়টা ধাপে দেখুন রোজকার কাজটা কেমন। যেকোনো ধাপে চাপ দিলে সেটা আবার দেখাবে।',
        'try': 'নিজে চালিয়ে দেখতে চান?', 'pause': 'ট্যুর থামান', 'play': 'ট্যুর চালান', 'demo': 'লাইভ ডেমো খুলুন', 'start': '{days} দিন ফ্রি শুরু করুন',
        'nav': ['ড্যাশবোর্ড', 'অর্ডার', 'প্রোডাক্ট', 'POS', 'কুরিয়ার', 'রিপোর্ট'],
        'su_title': 'নিজের দোকান খুলুন', 'su_name': 'দোকানের নাম', 'su_sub': 'ওয়েবসাইটের ঠিকানা', 'su_phone': 'মোবাইল নম্বর',
        'su_btn': 'দোকান খুলুন', 'shop_name': 'রহিম ফ্যাশন', 'shop_sub': 'rahimfashion', 'shop_phone': '০১৭১২-৩৪৫৬৭৮',
        'su_live': 'ওয়েবসাইট চালু হয়েছে', 'banner': 'নতুন কালেকশন', 'banner_sub': 'ঢাকায় ডেলিভারি ৬০ টাকা',
        'search': 'খুঁজুন',
        'pa_title': 'নতুন প্রোডাক্ট', 'pa_photo': 'ছবি দিন', 'pa_name': 'প্রোডাক্টের নাম', 'pa_price': 'দাম (৳)',
        'pa_stock': 'স্টক', 'pa_save': 'সেভ করুন', 'p_name': 'সুতি পাঞ্জাবি', 'p_price': '১,২৫০', 'p_stock': '২০',
        'pa_web': 'ওয়েবসাইটে যেমন দেখাবে', 'order_btn': 'অর্ডার করুন', 'pa_toast': 'সেভ হয়েছে, ওয়েবসাইটে দেখাচ্ছে',
        'or_title': 'সব অর্ডার', 'or_new': 'নতুন ২', 'or_new2': 'নতুন ৩',
        'c1': 'করিম হাসান', 'c1_phone': '০১৮১৫-***৩১০', 'c1_area': 'মিরপুর ১০', 'c1_amount': '১,৩১০',
        'c2': 'সাবিনা আক্তার', 'c2_item': 'টি-শার্ট ×২', 'c2_amount': '৯৬০', 'c3': 'তানভীর আহমেদ', 'c3_item': 'জিন্স প্যান্ট ×১',
        'c3_amount': '১,১৬০', 'item1': 'সুতি পাঞ্জাবি ×১', 'from_web': 'ওয়েবসাইট', 'risk': 'কুরিয়ারে ৯৫% সফল', 'risk_tip': 'এই নম্বরের আগের ২০টা পার্সেলের ১৯টা পৌঁছেছে',
        'st_new': 'নতুন', 'st_conf': 'কনফার্ম', 'st_courier': 'কুরিয়ারে', 'st_done': 'ডেলিভারি হয়েছে',
        'confirm': 'কনফার্ম', 'or_toast': 'ওয়েবসাইট থেকে নতুন অর্ডার, ৳১,৩১০', 'sms_toast': 'করিমকে অর্ডারের SMS গেছে',
        'pick': 'কুরিয়ার বাছুন', 'booking': 'বুক হচ্ছে…', 'booked': 'Steadfast-এ বুক', 'track': 'ট্র্যাকিং',
        'cr_toast': 'পার্সেল বুক হয়েছে, ট্র্যাকিং কোড অর্ডারে বসেছে',
        'pos_search': 'বারকোড স্ক্যান করুন বা নাম লিখুন', 'pos_bill': 'বিল', 'pos_total': 'মোট', 'pos_cash': 'নগদ নিন',
        'tee': 'টি-শার্ট', 'tee_price': '৪৫০', 'jeans': 'জিন্স প্যান্ট', 'jeans_price': '১,১০০', 'cap': 'টুপি',
        'cap_price': '২৫০', 'pos_toast': 'বিক্রি হয়েছে, রসিদ প্রিন্ট হচ্ছে',
        'rp_title': 'আজকের হিসাব', 'rp_sale': 'আজকের বিক্রি', 'rp_profit': 'আজকের লাভ', 'rp_orders': 'নতুন অর্ডার',
        'rp_unit': 'টা', 'rp_week': 'এই সপ্তাহের বিক্রি', 'days': ['শুক্র', 'শনি', 'রবি', 'সোম', 'মঙ্গল', 'বুধ', 'আজ'],
        'due': 'বাকির খাতা', 'due_text': '৪ জনের কাছে ৳৬,৮০০ বাকি', 'due_btn': 'তাগাদা SMS',
        'rp_toast': '৪ জনকে তাগাদার SMS গেছে',
    },
    'en': {
        'kicker': 'Product tour', 'h2': 'From sign-up to your first sale, at a glance',
        'lead': 'Six steps of a normal day with SellPunch. Click any step to watch it again.',
        'try': 'Want to try it yourself?', 'pause': 'Pause the tour', 'play': 'Play the tour', 'demo': 'Open the live demo', 'start': 'Try it free for {days} days',
        'nav': ['Dashboard', 'Orders', 'Products', 'POS', 'Courier', 'Reports'],
        'su_title': 'Open your shop', 'su_name': 'Shop name', 'su_sub': 'Website address', 'su_phone': 'Mobile number',
        'su_btn': 'Open my shop', 'shop_name': 'Rahim Fashion', 'shop_sub': 'rahimfashion', 'shop_phone': '01712-345678',
        'su_live': 'Your website is live', 'banner': 'New collection', 'banner_sub': 'Delivery in Dhaka ৳60',
        'search': 'Search',
        'pa_title': 'New product', 'pa_photo': 'Add photo', 'pa_name': 'Product name', 'pa_price': 'Price (৳)',
        'pa_stock': 'Stock', 'pa_save': 'Save', 'p_name': 'Cotton panjabi', 'p_price': '1,250', 'p_stock': '20',
        'pa_web': 'How it looks on your website', 'order_btn': 'Order now', 'pa_toast': 'Saved and showing on your website',
        'or_title': 'All orders', 'or_new': '2 new', 'or_new2': '3 new',
        'c1': 'Karim Hasan', 'c1_phone': '01815-***310', 'c1_area': 'Mirpur 10', 'c1_amount': '1,310',
        'c2': 'Sabina Akter', 'c2_item': 'T-shirt ×2', 'c2_amount': '960', 'c3': 'Tanvir Ahmed', 'c3_item': 'Jeans ×1',
        'c3_amount': '1,160', 'item1': 'Cotton panjabi ×1', 'from_web': 'Website', 'risk': '95% delivered', 'risk_tip': '19 of this number\'s last 20 parcels were delivered',
        'st_new': 'New', 'st_conf': 'Confirmed', 'st_courier': 'With courier', 'st_done': 'Delivered',
        'confirm': 'Confirm', 'or_toast': 'New website order, ৳1,310', 'sms_toast': 'Order SMS sent to Karim',
        'pick': 'Pick a courier', 'booking': 'Booking…', 'booked': 'Booked on Steadfast', 'track': 'Tracking',
        'cr_toast': 'Parcel booked, tracking code saved on the order',
        'pos_search': 'Scan a barcode or type a name', 'pos_bill': 'Bill', 'pos_total': 'Total', 'pos_cash': 'Take cash',
        'tee': 'T-shirt', 'tee_price': '450', 'jeans': 'Jeans', 'jeans_price': '1,100', 'cap': 'Cap',
        'cap_price': '250', 'pos_toast': 'Sold, printing the receipt',
        'rp_title': 'Today', 'rp_sale': 'Sales today', 'rp_profit': 'Profit today', 'rp_orders': 'New orders',
        'rp_unit': '', 'rp_week': 'Sales this week', 'days': ['Fri', 'Sat', 'Sun', 'Mon', 'Tue', 'Wed', 'Today'],
        'due': 'Due book', 'due_text': '4 customers owe you ৳6,800', 'due_btn': 'SMS reminder',
        'rp_toast': 'Reminder SMS sent to 4 customers',
    },
}

# সপ্তাহের বিক্রির কলামের উচ্চতা (%) — শেষটা "আজ"
WEEK = [46, 62, 38, 70, 55, 82, 96]


def text(lang, domain, days):
    lang = 'en' if lang == 'en' else 'bn'
    ui = dict(UI[lang])
    ui['start'] = ui['start'].format(days=days if lang == 'en' else str(days).translate(BN_DIGITS))
    steps = []
    for i, (title, body, icon) in enumerate(STEPS[lang]):
        n = str(i + 1)
        steps.append({'n': n if lang == 'en' else n.translate(BN_DIGITS), 'title': title,
                      'body': body.format(domain=domain), 'icon': icon})
    ui['steps'] = steps
    ui['week'] = [{'h': h, 'day': day} for h, day in zip(WEEK, ui['days'])]
    ui['nav_items'] = list(zip(['dash', 'orders', 'products', 'pos', 'courier', 'reports'], ui['nav'],
                               ['bi-speedometer2', 'bi-bag', 'bi-box-seam', 'bi-upc-scan', 'bi-truck',
                                'bi-bar-chart-fill']))
    ui['lang'] = lang
    return ui
