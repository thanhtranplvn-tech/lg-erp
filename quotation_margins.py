"""Final pricing by the assigned director, always relative to the KT–NS snapshot."""
import attachment_store
import copy
import json
from datetime import date
from decimal import Decimal, ROUND_CEILING

import quotation_costing as costing
import quotation_pdf
from quotation_tariff import BOOK_ID
from material_catalog import dong_amount


BASE_MARGIN = costing.TARIFF_MARGIN
LABELS = {'labor_margin': 'Biên lãi gia công', 'material_markup': 'Cộng giá nguyên liệu',
          'packaging_markup': 'Cộng giá bao bì'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quotation_margin_base (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL,
            snapshot TEXT NOT NULL, filename TEXT NOT NULL, pdf BLOB NOT NULL,
            PRIMARY KEY(quotation_id,version),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_cost_estimates(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_margin_history (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL, revision INTEGER NOT NULL,
            actor TEXT NOT NULL, changes TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(quotation_id,version,revision),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_margin_base(quotation_id,version) ON DELETE CASCADE
        );
    """)


def fixed(snapshot, product):
    return product.get('fixed_labor', snapshot.get('quote_mode') == 'fee' or
                       snapshot.get('inputs', {}).get('book') == BOOK_ID)


def has_actual_cost(snapshot, product):
    return fixed(snapshot, product) and any('labor_cost_total' in tier for tier in product['tiers'])


def percentages(snapshot):
    result = {}
    for index, product in enumerate(snapshot['products'], 1):
        rates = {'labor_margin': product.get('director_margin', str(BASE_MARGIN) if fixed(snapshot, product)
                                            else product['labor_margin'])}
        for kind in ('material', 'packaging'):
            if any(line['kind'] == kind and 'markup_override' not in line and not line['supplied']
                   for tier in product['tiers'] for line in tier['lines']):
                key = kind + '_markup'
                rates[key] = product[key]
        result.update({f'{key}_{index}': Decimal(value) for key, value in rates.items()})
        # No implied target for an actual-cost lot. Preserve the price until a
        # director explicitly sets a target, including an explicit 28%.
        if has_actual_cost(snapshot, product) and not product.get('actual_target_applied'):
            result[f'labor_margin_{index}'] = None
        for tier in product['tiers']:
            if fixed(snapshot, product):
                result[f'fee_{tier["quantity"]}_{index}'] = tier.get('director_fee')
            if tier.get('khvt'):
                result[f'omit_{tier["quantity"]}_{index}'] = bool(tier.get('omit'))
        if snapshot.get('quote_mode') != 'fee':
            for tier in product['tiers']:
                target = tier.get('target_margin')
                result[f'target_{tier["quantity"]}_{index}'] = Decimal(target) if target is not None else None
    return result


def read_rates(snapshot, fields):
    result = {}
    for name, saved in percentages(snapshot).items():
        key = name.rsplit('_', 1)[0]
        if key == 'labor_margin' and not fields.get(name, '').strip() and (
                saved is None or has_actual_cost(snapshot, snapshot['products'][int(name.split('_')[-1])-1])):
            result[name] = None
            continue
        if key.startswith('fee_'):
            value = fields.get(name, '').strip()
            result[name] = dong_amount(value, 'Đơn giá gia công trước VAT') if value else None
            continue
        if key.startswith('omit_'):
            result[name] = fields.get(name) == '1'
            continue
        if key.startswith('target_'):
            result[name] = (costing.decimal(fields, name, 'Biên lãi tổng của lô', Decimal('99.99'))
                            if fields.get(name, '').strip() else None)
            continue
        maximum = Decimal('99.99') if key == 'labor_margin' else 500
        result[name] = costing.decimal(fields, name, LABELS[key], maximum)
    return result


def frozen_amounts(product, tier, labor_sell):
    lines = []
    for line in tier['lines']:
        markup = Decimal(line.get('markup_override', product[line['kind'] + '_markup']))
        used = Decimal(line.get('company_used', '0' if line['supplied'] else line['used']))
        sell = used * line['rate'] * (100 + markup) / 100
        excess = Decimal(line['balance']) * line['rate'] * (100 + markup) / 100
        lines.append((line, sell, excess))
    handling = {k:tier[k]['state'] for k in ('material_moq', 'packaging_moq') if k in tier}
    return costing.price_amounts(tier['quantity'], Decimal(product['vat']), product['rounding'], labor_sell,
                                 lines, tier.get('additional_fees', ()), tier.get('mold_fee', 0),
                                 handling, bool(handling), bool(tier['balance_fee']))


def set_total_margin(product, tier, target):
    """Solve for the sale unit price only. MOQ, pass-through charges and costs stay frozen."""
    totals = costing.tier_profit(product, tier)
    quantity = tier['quantity']
    offset = totals['revenue'] - tier['before_vat'] * quantity
    step = product['rounding']
    # Round up once to the first price step meeting the target, even for a one-dong step.
    needed = Decimal(totals['cost']) * 100 / (100 - target) - offset
    before = int((needed / (quantity * step)).to_integral_value(rounding=ROUND_CEILING)) * step
    if before <= 0:
        raise ValueError('Phí thu riêng đã vượt doanh thu mục tiêu. Kiểm tra tỷ lệ và phần mua dư.')
    after = costing.rounded(Decimal(before) * (100 + Decimal(product['vat'])) / 100)
    tier.update(target_margin=costing.describe_number(target), component_before_vat=tier['before_vat'],
                before_vat=before, after_vat=after, total=after * quantity + costing.separate_charges(tier))


def reprice(base, rates):
    costing.verify_estimate_amounts(base)
    result = copy.deepcopy(base)
    defaults = percentages(base)
    for i, product in enumerate(result['products'], 1):
        original = base['products'][i - 1]
        for tier in product['tiers']:
            if tier.get('khvt') and rates.get(f'omit_{tier["quantity"]}_{i}'):
                tier['omit'] = True
        if all(rates.get(k) == v for k, v in defaults.items() if k.endswith(f'_{i}') and not k.startswith('omit_')):
            continue
        selling = fixed(base, original)
        target = rates[f'labor_margin_{i}']
        for key in ('material_markup', 'packaging_markup'):
            if f'{key}_{i}' in rates:
                product[key] = costing.describe_number(rates[f'{key}_{i}'])
        if target is not None:
            product['director_margin'] = costing.describe_number(target)
            if has_actual_cost(base, original):
                product['actual_target_applied'] = True
        if not selling:
            product['labor_margin'] = product['director_margin']
        for tier in product['tiers']:
            qty = Decimal(tier.get('labor_quantity', str(tier['produced'])))
            base_fee = Decimal(tier['rate']) * qty
            old_sell = base_fee if selling else base_fee * 100 / (100 - Decimal(original['labor_margin']))
            # Do not substitute current stock, tariff or material prices for a reviewed version.
            check = frozen_amounts(original, tier, old_sell)
            if any(tier.get(k) != v for k, v in check.items()):
                raise ValueError('Không đối chiếu được giá gốc. Trả KHVT – Kho kiểm tra lại bảng tính.')
            if selling:
                tier['standard_rate'] = tier['rate']
                if 'labor_cost_total' not in tier and 'estimated_labor_cost' not in tier:
                    tier['estimated_labor_cost'] = costing.rounded(base_fee * (100 - BASE_MARGIN) / 100)
                fee = rates.get(f'fee_{tier["quantity"]}_{i}')
                if fee is not None:
                    if rates.get(f'target_{tier["quantity"]}_{i}') is not None:
                        raise ValueError('Chọn giá gia công riêng hoặc biên tổng mục tiêu cho cùng một cỡ lô.')
                    tier['rate'] = tier['director_fee'] = fee
                elif target is not None and 'labor_cost_total' in tier:
                    required = Decimal(tier['labor_cost_total']) * 100 / (qty * (100 - target))
                    tier['rate'] = int(required.to_integral_value(rounding=ROUND_CEILING))
                elif target is not None and target != BASE_MARGIN:
                    # A reviewed legacy quote may have frozen its cost against the tariff.
                    # New quotes use the fee KHVT submitted, including lot-specific fees.
                    basis = tier.get('tariff_rate', tier['standard_rate'])
                    tier['rate'] = costing.rounded(Decimal(basis) * (100 - BASE_MARGIN) / (100 - target))
                if tier['rate'] < 1:
                    raise ValueError('Phí gia công sau làm tròn phải từ 1 đồng.')
                labor_sell = Decimal(tier['rate']) * qty
            else:
                labor_sell = base_fee * 100 / (100 - target)
            tier['labor_sale'] = costing.rounded(labor_sell)
            tier.update(frozen_amounts(product, tier, labor_sell))
            total_target = rates.get(f'target_{tier["quantity"]}_{i}')
            if total_target is not None:
                set_total_margin(product, tier, total_target)
            if tier['total'] > costing.MAX_MONEY:
                raise ValueError('Thành tiền vượt giới hạn. Kiểm tra lại tỷ lệ.')
    if any(rates.get(key) != value for key,value in defaults.items()):
        result['director_pricing'] = True
    costing.verify_estimate_amounts(result)
    return result


def apply(db, quote, actor, fields):
    identity, version = quote['id'], quote['version']
    key = (identity, version)
    current = costing.get_estimate(db, *key)
    if quote['finance_decision'] != 'approved' or not current:
        raise ValueError('Cần bản tính đã được KT–NS kiểm tra.')
    db.execute("""INSERT OR IGNORE INTO quotation_margin_base
                  SELECT quotation_id,version,snapshot,filename,pdf FROM quotation_cost_estimates
                  WHERE quotation_id=? AND version=? AND pdf IS NOT NULL""", key)
    saved = db.execute('SELECT snapshot,filename FROM quotation_margin_base WHERE quotation_id=? AND version=?', key).fetchone()
    if not saved:
        raise ValueError('Thiếu PDF gốc của KT–NS.')
    base = json.loads(saved[0])
    old = percentages(current)
    rates = percentages(base) if fields.get('action') == 'reset_margins' else read_rates(base, fields)
    changes = []
    for name, value in rates.items():
        if old[name] != value:
            field, index = name.rsplit('_', 1)
            if field.startswith('fee_'):
                lot = costing.money(int(field.split('_')[1]))
                before = f'{costing.money(old[name])} đ' if old[name] is not None else 'tự tính'
                after = f'{costing.money(value)} đ' if value is not None else 'tự tính'
                changes.append(f'SP {index} · Đơn giá gia công lô {lot} · {before} → {after}')
                continue
            if field.startswith('omit_'):
                lot = costing.money(int(field.split('_')[1]))
                changes.append(f'SP {index} · Lô {lot} · ' + ('Không gửi khách' if value else 'Đưa vào thư'))
                continue
            label = ('Biên lãi tổng lô ' + costing.money(int(field.split('_')[1]))
                     if field.startswith('target_') else LABELS[field])
            before = 'Theo cấu phần' if old[name] is None else f'{old[name]:f}%'
            after = 'Theo cấu phần' if value is None else f'{value:f}%'
            changes.append(f'SP {index} · {label} {before} → {after}')
    if not changes:
        raise ValueError('Tỷ lệ chưa thay đổi. Bản PDF hiện tại vẫn được giữ nguyên.')
    updated = reprice(base, rates)
    if updated.get('director_pricing'):
        issued = db.execute("""SELECT date(decided_at,'+7 hours') FROM quotation_finance_reviews
                             WHERE quotation_id=? AND version=?""", key).fetchone()[0]
        pdf = quotation_pdf.render(identity, version, updated, quote['valid_until'], quote['lead_time'],
                                   issued_on=date.fromisoformat(issued))
        pdf = attachment_store.put(db, pdf)
        filename = f'BG-{identity:06d}-V{version}-R{quote["revision"]+1}-Life-Gift.pdf'
    else:
        filename = saved[1]
        pdf = db.execute('SELECT pdf FROM quotation_margin_base WHERE quotation_id=? AND version=?', key).fetchone()[0]
    db.execute('UPDATE quotation_cost_estimates SET snapshot=?, filename=?, pdf=? WHERE quotation_id=? AND version=?',
               (costing.snapshot_text(updated), filename, pdf, *key))
    db.execute('UPDATE quotation_versions SET prices=? WHERE quotation_id=? AND version=?',
               (costing.sale_summary(updated), *key))
    db.execute('INSERT INTO quotation_margin_history(quotation_id,version,revision,actor,changes) VALUES(?,?,?,?,?)',
               (*key, quote['revision'] + 1, actor, ' · '.join(changes)))
    db.execute('UPDATE workplace_tasks SET revision=revision+1 WHERE id=?', (identity,))


def losses(snapshot):
    result = []
    for product in snapshot['products']:
        for tier in product['tiers']:
            if tier.get('omit') or not fixed(snapshot, product):
                continue
            qty = Decimal(tier.get('labor_quantity', str(tier['produced'])))
            profit = costing.rounded(Decimal(tier['rate']) * qty) - costing.labor_basis(tier)
            total = costing.tier_profit(product,tier)['profit']
            if profit < 0 or total < 0:
                result.append(f'{product["name"]} · {costing.money(tier["quantity"])} {product["unit"]} · '
                              f'Lãi gia công {costing.money(profit)} đ · Lãi tổng {costing.money(total)} đ')
    return result


def check_approval(db, quote, fields, actor):
    snapshot = costing.get_estimate(db, quote['id'], quote['version'])
    if not snapshot:
        raise ValueError('Thiếu bản tính đã duyệt.')
    if fields.get('margin_form') or any(key in fields for key in percentages(snapshot)):
        if read_rates(snapshot, fields) != percentages(snapshot):
            raise ValueError('Tỷ lệ vừa chỉnh chưa áp dụng. Tính lại và xem PDF mới trước khi duyệt.')
    if snapshot.get('director_pricing') and fields.get('confirm_price') != 'yes':
        raise ValueError('Xác nhận đã kiểm tra PDF sau điều chỉnh trước khi duyệt.')
    if losses(snapshot):
        reason = fields.get('loss_reason','').strip()
        if not reason or len(reason)>600:
            raise ValueError('Có phương án lỗ. Ghi lý do duyệt ngoại lệ, tối đa 600 ký tự.')
        key = (quote['id'],quote['version'])
        db.execute("""INSERT OR IGNORE INTO quotation_margin_base
            SELECT quotation_id,version,snapshot,filename,pdf FROM quotation_cost_estimates
            WHERE quotation_id=? AND version=? AND pdf IS NOT NULL""",key)
        db.execute("""INSERT INTO quotation_margin_history(quotation_id,version,revision,actor,changes)
            VALUES(?,?,?,?,?)""",(*key,quote['revision']+1,actor,'Duyệt ngoại lệ lỗ · '+reason))
