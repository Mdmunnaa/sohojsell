"""
প্রোডাক্টের ছবি আর ভিডিও (মুন্নার অনুরোধ, ডিসেম্বর ২০২৬):

- সব মিলিয়ে ৩টা ছবি: মূল ছবি Product.image-এ, আরও ২টা ProductImage-এ (position ১ আর ২)।
- মূল ছবি সরিয়ে দিলে বা না থাকলে পরের ছবিটা মূল ছবি হয়ে যায় — লিস্ট, কার্ট, POS আর Facebook প্রিভিউ মূল ছবিই দেখায়।
- YouTube ভিডিওর লিংক (youtube.com/watch, youtu.be, shorts, embed, live) — প্রোডাক্টের পাতায় ছবির পরে স্লাইডে দেখায়;
  চাপলে তবেই YouTube লোড হয়, তাই পাতা ধীর হয় না।
"""
import re
from urllib.parse import parse_qs, urlparse

MAX_IMAGES = 3
EXTRA_SLOTS = (2, 3)            # ফর্মের ঘর: image_2, image_3 → ProductImage.position ১, ২

_ID_RE = re.compile(r'^[A-Za-z0-9_-]{11}$')
_HOSTS = ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtube-nocookie.com',
          'www.youtube-nocookie.com')


def youtube_id(url):
    """YouTube লিংক থেকে ১১ অক্ষরের ভিডিও আইডি; না মিললে None।"""
    url = (url or '').strip()
    if not url:
        return None
    if '://' not in url:
        url = 'https://' + url
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or '').lower()
    parts = [p for p in parsed.path.split('/') if p]
    candidate = None
    if host in ('youtu.be', 'www.youtu.be'):
        candidate = parts[0] if parts else None
    elif host in _HOSTS:
        if parts[:1] == ['watch']:
            candidate = (parse_qs(parsed.query).get('v') or [None])[0]
        elif len(parts) >= 2 and parts[0] in ('shorts', 'embed', 'live', 'v'):
            candidate = parts[1]
    return candidate if candidate and _ID_RE.match(candidate) else None


def clean_video_url(url):
    """ফর্মে দেওয়া লিংক → একই রকম watch লিংক; ফাঁকা হলে ''; YouTube না হলে ValueError।"""
    url = (url or '').strip()
    if not url:
        return ''
    vid = youtube_id(url)
    if vid is None:
        raise ValueError('শুধু YouTube ভিডিওর লিংক দিন — যেমন https://youtu.be/… বা youtube.com/watch?v=…')
    if '/shorts/' in url:
        return f'https://www.youtube.com/shorts/{vid}'
    return f'https://www.youtube.com/watch?v={vid}'


def extra_by_slot(product):
    """{২: ProductImage, ৩: ProductImage} — ফর্মের ঘর অনুযায়ী।"""
    if product is None or product.pk is None:
        return {}
    rows = list(product.extra_images.all()[:len(EXTRA_SLOTS)])
    return {slot: row for slot, row in zip(EXTRA_SLOTS, rows)}


def image_slots(product):
    """প্রোডাক্ট ফর্মের তিনটা ছবির ঘর: [{'n', 'field', 'url'}]।"""
    extras = extra_by_slot(product)
    slots = [{'n': 1, 'field': 'image', 'url': product.thumb_url if product is not None and product.image else ''}]
    for slot in EXTRA_SLOTS:
        row = extras.get(slot)
        slots.append({'n': slot, 'field': f'image_{slot}', 'url': row.thumb_url if row else ''})
    return slots


def save_extra_images(product, files, post):
    """
    ফর্ম সেভের পর বাড়তি ছবি: নতুন ফাইল এলে ঘরের ছবি বদলায়, "সরান" চাপা থাকলে মুছে দেয়।
    files — যাচাই করা ছবি {২: ফাইল, ৩: ফাইল}; post — request.POST ("image_2-clear" ইত্যাদির জন্য)।
    শেষে মূল ছবি না থাকলে প্রথম বাড়তি ছবিটা মূল ছবি হয়।
    """
    from .models import ProductImage
    extras = extra_by_slot(product)
    for slot in EXTRA_SLOTS:
        upload = files.get(slot)
        row = extras.get(slot)
        position = slot - 1
        if upload:
            if row is None:
                ProductImage.objects.create(product=product, image=upload, position=position)
            else:
                row.image = upload
                row.position = position
                row.save()
        elif row is not None and post.get(f'image_{slot}-clear'):
            row.delete()
    promote_first_extra(product)


def promote_first_extra(product):
    """মূল ছবি নেই কিন্তু বাড়তি ছবি আছে → প্রথমটা (আগেই ছোট করা) মূল ছবিতে, বাকিগুলোর ক্রম ঠিক।"""
    if product.image:
        return
    first = product.extra_images.first()
    if first is None:
        return
    from .models import Product
    Product.objects.filter(pk=product.pk).update(image=first.image.name, thumbnail=first.thumbnail.name or None,
                                                 image_width=first.width, image_height=first.height)
    product.refresh_from_db(fields=['image', 'thumbnail', 'image_width', 'image_height'])
    first.delete()
    for position, row in enumerate(product.extra_images.all(), start=1):
        if row.position != position:
            type(row).objects.filter(pk=row.pk).update(position=position)


def gallery(product, extras=None):
    """প্রোডাক্টের পাতার ছবিগুলো, মূলটা আগে: [{'url', 'thumb', 'w', 'h'}]।"""
    items = []
    if product.image:
        items.append({'url': product.image.url, 'thumb': product.thumb_url, 'w': product.image_width,
                      'h': product.image_height})
    rows = list(product.extra_images.all()) if extras is None else extras
    for row in rows[:MAX_IMAGES - len(items)]:
        if row.image:
            items.append({'url': row.image.url, 'thumb': row.thumb_url, 'w': row.width, 'h': row.height})
    return items


def image_urls(product, request=None):
    """সব ছবির পূর্ণ লিংক (Google-এর প্রোডাক্ট ডাটা, Excel/CSV নামানো)।"""
    urls = [item['url'] for item in gallery(product)]
    if request is not None:
        urls = [request.build_absolute_uri(url) for url in urls]
    return urls
