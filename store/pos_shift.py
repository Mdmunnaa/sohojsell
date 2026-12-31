# store/pos_shift.py
"""
ক্যাশিয়ারের শিফট (PosShift)।

- শিফট শুরু: ড্রয়ারে এখন কত খুচরা (opening_cash)। একজন ক্যাশিয়ারের একসাথে একটাই খোলা শিফট।
- শিফটের টাকা = এই ক্যাশিয়ার শিফট চলাকালে যা নিয়েছেন/দিয়েছেন (SalePayment.received_by: বিক্রি, বাকি আদায়, ফেরত)
  + ড্রয়ারে রাখা − ড্রয়ার থেকে নেওয়া (PosCashMove)। এক্সচেঞ্জের লেনদেন হাতে টাকা আনে না, তাই বাদ।
- শিফট শেষ: ক্যাশিয়ার নোট গুনে লেখেন → থাকার কথা কত, কম/বেশি কত — সেই মুহূর্তের হিসাব জমা থাকে।
  বন্ধের পরে অফলাইনের বিক্রি জমা হলে (আগের সময়ের) রিপোর্টে আলাদা করে দেখায়।
- স্টাফ গোনার আগে "থাকার কথা" দেখেন না (blind count) — মালিক সব দেখেন।
"""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import Order, PosCashMove, PosShift, SalePayment, SaleReturn
from .pos import NOT_COUNTED, ZERO, POSError, money

DENOMINATIONS = [1000, 500, 200, 100, 50, 20, 10, 5, 2, 1]
MAX_CASH = Decimal('99999999')


def current(shop, user):
    """এই ক্যাশিয়ারের খোলা শিফট (না থাকলে None)।"""
    if not getattr(user, 'is_authenticated', False):
        return None
    return PosShift.objects.filter(shop=shop, cashier=user, closed_at__isnull=True).first()


def _amount(value, what):
    amount = money(value)
    if amount < 0:
        raise POSError(f'{what} ঋণাত্মক হতে পারে না।')
    if amount > MAX_CASH:
        raise POSError(f'{what} অনেক বড় — ঠিকমতো লিখুন।')
    return amount


def open_shift(shop, user, opening_cash, note=''):
    """ফেরত: (shift, created)। আগেই খোলা থাকলে সেটাই (দুবার চাপলে দুটো শিফট হয় না)।"""
    amount = _amount(opening_cash, 'শুরুর টাকা')
    existing = current(shop, user)
    if existing:
        return existing, False
    try:
        with transaction.atomic():
            shift = PosShift.objects.create(shop=shop, cashier=user, opening_cash=amount,
                                            opening_note=str(note or '').strip()[:200])
    except IntegrityError:
        existing = current(shop, user)
        if existing:
            return existing, False
        raise
    return shift, True


def _locked(shop, user, shift_id, is_owner):
    try:
        shift_id = int(shift_id)
    except (TypeError, ValueError):
        raise POSError('শিফটটা পাওয়া যায়নি।')
    shift = PosShift.objects.select_for_update().filter(shop=shop, pk=shift_id).first()
    if shift is None or (not is_owner and shift.cashier_id != getattr(user, 'pk', None)):
        raise POSError('শিফটটা পাওয়া যায়নি।')
    return shift


def add_cash_move(shop, user, shift_id, kind, amount, reason='', *, is_owner=False):
    """শিফটের মাঝে ড্রয়ারে টাকা রাখা (in) বা নেওয়া (out)।"""
    if kind not in (PosCashMove.IN, PosCashMove.OUT):
        raise POSError('টাকা রাখা না নেওয়া — বেছে নিন।')
    amount = _amount(amount, 'টাকার অঙ্ক')
    if amount <= 0:
        raise POSError('কত টাকা লিখুন।')
    reason = str(reason or '').strip()[:200]
    if kind == PosCashMove.OUT and not reason:
        raise POSError('কেন নেওয়া হলো লিখুন, যেমন: চা-নাস্তা, মালিককে দেওয়া।')
    with transaction.atomic():
        shift = _locked(shop, user, shift_id, is_owner)
        if not shift.is_open:
            raise POSError('এই শিফট বন্ধ হয়ে গেছে।')
        return PosCashMove.objects.create(shift=shift, kind=kind, amount=amount, reason=reason,
                                          created_by=user if getattr(user, 'is_authenticated', False) else None)


def summary(shift, now=None):
    """শিফটের হিসাব (খোলা থাকলে এখন পর্যন্ত)। expected_cash = শুরুর টাকা + নগদ লেনদেন + রাখা − নেওয়া।"""
    end = shift.closed_at or now or timezone.now()
    window = {'created_at__gte': shift.opened_at, 'created_at__lte': end}
    payments = (SalePayment.objects.filter(shop_id=shift.shop_id, received_by_id=shift.cashier_id, **window)
                .exclude(method=SalePayment.EXCHANGE))
    orders = Order.objects.filter(shop_id=shift.shop_id, source='pos', served_by_id=shift.cashier_id, **window)
    returns = SaleReturn.objects.filter(shop_id=shift.shop_id, created_by_id=shift.cashier_id, **window)
    if shift.cashier_id is None:
        payments, orders, returns = payments.none(), orders.none(), returns.none()

    labels = dict(SalePayment.METHOD_CHOICES)
    by_method = {}
    for row in payments.values('method', 'kind').annotate(total=Sum('amount')):
        bucket = by_method.setdefault(row['method'], {'key': row['method'], 'label': labels.get(row['method'], row['method']),
                                                      'sale': ZERO, 'due': ZERO, 'refund': ZERO, 'net': ZERO})
        bucket[row['kind']] = bucket.get(row['kind'], ZERO) + row['total']
        bucket['net'] += row['total']
    order_of = {key: index for index, (key, _label) in enumerate(SalePayment.METHOD_CHOICES)}
    methods = sorted(by_method.values(), key=lambda m: order_of.get(m['key'], 99))

    kept = orders.exclude(status__in=NOT_COUNTED).aggregate(count=Count('id'), total=Sum('total_amount'))
    ret = returns.aggregate(count=Count('id'), value=Sum('value'),
                            exchanges=Count('id', filter=Q(exchange_order__isnull=False)))
    moves = list(shift.cash_moves.select_related('created_by').all())
    cash_in = sum((m.amount for m in moves if m.kind == PosCashMove.IN), ZERO)
    cash_out = sum((m.amount for m in moves if m.kind == PosCashMove.OUT), ZERO)
    cash = by_method.get(SalePayment.CASH, {})
    cash_net = cash.get('net', ZERO)
    expected = shift.opening_cash + cash_net + cash_in - cash_out
    return {
        'start': shift.opened_at, 'end': end,
        'bills': kept['count'] or 0,
        'sales_total': kept['total'] or ZERO,
        'methods': methods,
        'received': sum((m['net'] for m in methods), ZERO),
        'cash_sale': cash.get('sale', ZERO), 'cash_due': cash.get('due', ZERO),
        'cash_refund': -cash.get('refund', ZERO),
        'cash_net': cash_net,
        'returns': ret['count'] or 0, 'returned_value': ret['value'] or ZERO,
        'exchanges': ret['exchanges'] or 0,
        'moves': moves, 'cash_in': cash_in, 'cash_out': cash_out,
        'expected_cash': expected,
        # বন্ধের পরে জমা হওয়া (অফলাইনের) নগদ — জমা থাকা হিসাবের সাথে এখনকার হিসাবের পার্থক্য
        'late_cash': (expected - shift.expected_cash) if shift.closed_at and shift.expected_cash is not None else ZERO,
    }


def _count_total(detail):
    """{'1000': 2, '500': 1} → (মোট, পরিষ্কার করা dict)।"""
    if not isinstance(detail, dict):
        return None, {}
    total, clean = ZERO, {}
    for note in DENOMINATIONS:
        raw = detail.get(str(note), detail.get(note))
        if raw in (None, '', 0, '0'):
            continue
        try:
            count = int(str(raw).strip())
        except (TypeError, ValueError):
            raise POSError(f'৳{note}-এর নোট কয়টা — পূর্ণ সংখ্যা লিখুন।')
        if count < 0 or count > 100000:
            raise POSError(f'৳{note}-এর নোট কয়টা — ঠিকমতো লিখুন।')
        if count:
            clean[str(note)] = count
            total += Decimal(note) * count
    return (total if clean else None), clean


def close_shift(shop, user, shift_id, counted_cash=None, count_detail=None, note='', *, is_owner=False):
    """
    শিফট শেষ। counted_cash না দিলে নোট গোনা (count_detail) যোগ করে। ফেরত: (shift, summary)।
    """
    from_notes, clean = _count_total(count_detail)
    if counted_cash in (None, ''):
        if from_notes is None:
            raise POSError('ড্রয়ারে গুনে কত টাকা পেলেন লিখুন।')
        counted = from_notes
    else:
        counted = _amount(counted_cash, 'গোনা টাকা')
    now = timezone.now()
    with transaction.atomic():
        shift = _locked(shop, user, shift_id, is_owner)
        if not shift.is_open:
            raise POSError('এই শিফট আগেই বন্ধ হয়েছে।')
        result = summary(shift, now)
        shift.expected_cash = result['expected_cash']
        shift.counted_cash = counted
        shift.difference = counted - result['expected_cash']
        shift.count_detail = clean
        shift.close_note = str(note or '').strip()[:300]
        shift.closed_at = now
        shift.closed_by = user if getattr(user, 'is_authenticated', False) else None
        shift.save(update_fields=['expected_cash', 'counted_cash', 'difference', 'count_detail', 'close_note',
                                  'closed_at', 'closed_by'])
    return shift, result


def shifts_on(shop, day):
    """যেদিন শুরু হয়েছে সেদিনের শিফট (দিনশেষের হিসাবে)।"""
    return (PosShift.objects.filter(shop=shop, opened_at__date=day).select_related('cashier')
            .order_by('opened_at'))
