"""Read-only lookups in the reviewed product catalogue for the local ERP assistant."""
import re

import product_catalogue as catalogue


def product_answer(db, allowed, words):
    """Accept the normalized, padded words from assistant_chat.local_answer."""
    if 'products' not in allowed:
        return None

    query = re.sub(r'^(?:(?:cho toi|xem|tim|tra cuu|thong tin|quy cach|bang gia|gia de xuat|gia) )+',
                   '', words.strip())
    query = re.sub(r' (?:gia )?bao nhieu(?: tien)?$', '', query)
    browse = query in ('san pham life gift', 'danh muc san pham', 'danh muc san pham life gift')
    query = query.removeprefix('san pham ').removeprefix('ma sku ').removeprefix('sku ')
    code = re.fullmatch(r'lg ?([0-9]{6,10})', query)
    if not browse and not code and (len(query) < 4 or query.isdigit()):
        return None

    # Keep prices out of the result set for readers without catalogue price access.
    price = 'p.suggested' if catalogue.PRICES & allowed else 'NULL'
    matches = {}
    exact = set()
    for entry, sku_id, sku, name, pack, amount in db.execute(f"""
            SELECT p.entry,s.id,s.sku,s.name,s.pack,{price}
            FROM own_catalogue_packs p JOIN own_skus s ON s.id=p.sku_id
            ORDER BY p.entry,s.id"""):
        if code:
            if sku != 'LG-' + code[1]:
                continue
        elif not browse:
            name_words = ' '.join(re.findall(r'[a-z0-9]+', catalogue.folded(name)))
            if f' {query} ' not in f' {name_words} ':
                continue
            if query == name_words:
                exact.add(entry)
        matches.setdefault(entry, []).append((sku_id, sku, name, pack, amount))
        if browse and len(matches) == 3:
            break

    if not matches:
        return None
    if not browse:
        # Do not guess between two products sharing a short name.
        candidates = exact or matches
        if len(candidates) != 1:
            return None
        entry, = candidates
        matches = {entry: matches[entry]}

    lines = ['Một số quy cách trong danh mục Life Gift'] if browse else []
    links = []
    for packs in matches.values():
        for sku_id, sku, name, pack, amount in (packs[:1] if browse else packs):
            line = f'{" ".join(name.split())} · {sku} · {pack}'
            if amount is not None:
                line += f' · Giá đề xuất {catalogue.money(amount)}'
            lines.append(line)
            links.append({'title': f'Chi tiết {sku}', 'url': f'{catalogue.BASE}?sku={sku_id}'})
    links.append({'title': 'Danh mục sản phẩm Life Gift', 'url': catalogue.BASE})
    return [{'text': '\n'.join(lines), 'links': links}]
