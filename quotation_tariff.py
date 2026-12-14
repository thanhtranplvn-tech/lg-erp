"""Published selling fees before VAT, LG tariff dated 11 December 2026, section 1."""
import re
from decimal import Decimal

BOOK_ID = 'lg-20261211'
MODES = {'full': 'Giá thành phẩm', 'fee': 'Chỉ báo phí gia công'}
EXCLUSIONS = ('Đơn giá gia công trước VAT chỉ bao gồm công gia công. Chưa bao gồm nguyên liệu, tá dược, '
              'bao bì cấp 1, bao bì cấp 2, kiểm nghiệm, công bố, nghiên cứu và các chi phí phát sinh khác.')
SACHETS = (100000, 200000, 300000, 400000, 500000, 600000, 800000, 1000000)
PILLS = (150000, 300000, 600000, 900000, 1200000)


def row(kind, form, low, high, prices):
    pill = kind in ('plain', 'film', 'capsule')
    weight = str(low) if low == high else f'{low}–{high}'
    return dict(kind=kind, form=form, low=low, high=high, pack=f"{weight} {'mg/viên' if pill else 'g/gói'}",
                published=True, tiers=list(zip(PILLS if pill else SACHETS, prices, strict=True)))


PUBLISHED_BOOK = dict(filename='LG – Giá gia công 11.12.2026', sheet='Đơn giá trước VAT', actor='',
                      created_at='2026-12-11', profiles=[
    row('water', 'Gói nước', 2, 20, [670, 530, 470, 450, 430, 410, 400, 390]),
    row('water', 'Gói nước', 25, 25, [670, 550, 480, 460, 440, 430, 410, 400]),
    row('jelly', 'Gói thạch', 10, 10, [670, 540, 510, 500, 480, 470, 440, 430]),
    row('jelly', 'Gói thạch', 15, 25, [670, 540, 510, 505, 485, 475, 450, 440]),
    row('powder', 'Gói bột', 2, 12, [540, 400, 380, 360, 340, 330, 320, 310]),
    row('powder', 'Gói bột', 18, 26, [600, 430, 410, 390, 360, 350, 330, 320]),
    row('granules', 'Gói cốm', 2, 2, [740, 580, 560, 520, 500, 490, 470, 450]),
    row('granules', 'Gói cốm', 4, 4, [820, 630, 580, 540, 510, 500, 480, 460]),
    row('granules', 'Gói cốm', 6, 6, [1580, 1440, 1300, 1200, 1100, 1020, 900, 800]),
    row('granules', 'Gói cốm', 8, 8, [1980, 1730, 1480, 1350, 1280, 1210, 1070, 950]),
    row('granules', 'Gói cốm', 10, 10, [2380, 2000, 1750, 1600, 1500, 1400, 1200, 1000]),
    row('capsule', 'Viên nang cứng', 300, 600, [340, 200, 140, 120, 100]),
    row('plain', 'Viên nén', 750, 750, [280, 170, 120, 110, 100]),
    row('plain', 'Viên nén', 1000, 1000, [310, 200, 140, 130, 110]),
    row('film', 'Viên nén bao phim', 750, 750, [310, 200, 130, 120, 110]),
    row('film', 'Viên nén bao phim', 1000, 1000, [350, 230, 150, 140, 120]),
])


def published_profile(request, water_grams=''):
    if not request:
        return None
    values = request['values']
    kind = values.get('kind')
    pill = kind in ('capsule', 'tablet')
    if not pill and values.get('package') != 'sachet':
        return None
    mass = values.get('pill_mg' if pill else 'net')
    if kind == 'water':
        # Sales records volume in ml. Only a confirmed mass can select a fee.
        confirmed = re.fullmatch(r'([0-9]{1,10}(?:[.,][0-9]{1,6})?)\s*(?:g|gr|gam|gram)?',
                                 str(water_grams).strip(), re.IGNORECASE)
        if not confirmed:
            return None
        mass = confirmed[1]
    if kind == 'tablet':
        kind = values.get('coating')
    if not mass:
        return None
    weight = Decimal(str(mass).replace(',', '.'))
    return next((i for i, profile in enumerate(PUBLISHED_BOOK['profiles'])
                 if profile['kind'] == kind and profile['low'] <= weight <= profile['high']), None)
