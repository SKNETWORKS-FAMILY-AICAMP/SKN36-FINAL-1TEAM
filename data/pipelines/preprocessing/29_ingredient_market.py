# ingredient_market.csv 생성 = 나라별 TikTok Shop 상위 상품의 제목에 적힌 성분 집계 (이슈 #69, 12/15 멘토링 '그 성분이 잘 팔리는지')
#   원본: FastMoss 2026-11 스킨케어 상위 상품(나라별 50개) 중 세럼·토너·크림·클렌저 카테고리
#   - 제목에 적힌 성분만 센다. 전성분이 아니며, 성분 때문에 팔렸다는 뜻이 아니다
#   - 상품명·상점명·판매량은 결과에 넣지 않는다(FastMoss는 가공 지표만). 상품이 3개 미만이면 비중도 비운다(한 상품의 값이 드러남)
#   - 번호는 원본 CSV의 행 번호(첫 상품이 0). 제목을 읽고 정한 것이라 원본이 바뀌면 멈춘다
import collections
import hashlib
import os
import re

from _common import (
    FASTMOSS_PRODUCTS,
    FASTMOSS_TYPES,
    check_len,
    paths,
    rd,
    require,
    source_id,
    table_cols,
    today,
    update_record,
    write,
)

TABLE = 'ingredient_market'
SHA256 = '80897e5fe5450cd9d826f3fabf537f7927b852e7f3ac4750990006c8921ba78f'
MIN_PRODUCTS = 3      # 이보다 적으면 비중을 비움(한 상품의 값이 드러남)
ENOUGH_PRODUCTS = 5   # 이보다 적으면 참고로만 씀
MAX_SHOP_SHARE = 0.5  # 한 상점의 상품이 이 비율을 넘으면 '참고(한 상점 치우침)'
TOO_FEW = '자료 부족'
DROP = {
    '다른 제품': (15, 35, 97, 112, 136, 217, 312, 370, 375, 409, 462, 480, 483, 630, 667, 688, 696),
    '바디·제모용': (216, 218, 219, 238, 241, 247, 447, 460, 553, 628),
    '경품·견본': (406, 471, 487, 502, 503, 505, 507, 512, 516, 538, 571),
}
# 같은 나라에 같은 상품이 여러 번 올라온 묶음: 상품 한 개로 세고 판매량은 더함
SAME = ((350, 360, 388), (402, 449), (461, 470), (522, 534), (662, 678), (676, 682))
# 표시 이름: (제목에서 찾는 표현, 성분 사전의 INCI). 제목만으로 물질 하나를 정할 수 없으면 INCI를 비움
TERMS = {
    '나이아신아마이드': (r'niacinamid|nicotinamid|ナイアシンアミド|ไนอะ?า?ซินาไมด์', 'NIACINAMIDE'),
    '콜라겐': (r'collag|kollagen|colágeno|colageno|コラーゲン|คอลลาเจน', ''),
    '히알루론산': (r'hyaluron|hialur|ialuron|hyalruon|hyalucera|ヒアルロン|ไฮยา|\bHA\b', 'HYALURONIC ACID'),
    'PDRN': (r'PDRN', ''),
    'EGF': (r'\bEGF\b', ''),
    'NAD+': (r'\bNAD\b', 'NICOTINAMIDE ADENINE DINUCLEOTIDE'),
    '엑소좀': (r'exosom|esosom|エクソソーム', ''),
    '펩타이드': (r'peptid|péptid|ペプチド', ''),
    '병풀(시카)': (r'\bcica(?!tri)|centella|madeca|\bTECA\b|ツボクサ', ''),
    '판테놀': (r'panthenol|panthénol|pantenol|パンテノール', 'PANTHENOL'),
    '세라마이드': (r'ceramid|céramide|セラミド|hyalucera|cerahydro', ''),
    '레티놀': (r'retinol(?! thực vật)|rétinol|retinolo|レチノール', 'RETINOL'),
    '레티날': (r'\bretinal\b', 'RETINAL'),
    '비타민 C': (r'vitamin[ae]? ?C\b|ascorbic|ビタミンC|ビタミンＣ|ピュアブイシー|\bvita C\b', ''),
    '트라넥사믹애씨드': (r'tranexam|tranexám|\bTXA\b', 'TRANEXAMIC ACID'),
    '알파-알부틴': (r'alpha[- ]arbutin', 'ALPHA-ARBUTIN'),
    '코직애씨드': (r'kojic|kojisäure|kójico|kojique|cojico', 'KOJIC ACID'),
    '강황': (r'turmeric|kurkuma|cúrcuma|curcuma|ขมิ้น|kem nghệ', ''),
    '인삼': (r'ginseng|โสม|\bsâm\b', ''),
    '아젤라익애씨드': (r'azela(?:ic|ico)\b|azélaïque', 'AZELAIC ACID'),
    '글라이콜릭애씨드': (r'glycolic|glikolik|glicólico|glicolico|glycolique|glykol|ไกลโคลิก', 'GLYCOLIC ACID'),
    '살리실릭애씨드': (r'salicylic|salicylique|salic[ií]lico', 'SALICYLIC ACID'),
    'BHA': (r'\bBHA\b', ''),   # 다른 성분을 BHA라고 적기도 해 번호를 비움. 살리실릭애씨드도 적혀 있으면 세지 않음(found)
    'AHA': (r'\bAHA\b', ''),
    'PHA': (r'\bPHA\b', ''),
    '하이포클로로스애씨드': (r'hypochlor', 'HYPOCHLOROUS ACID'),
    '흰서양송로(화이트 트러플)': (r'white truffle|trufa blanca|truffe blanche|weißen? trüffel|tartufo bianco', ''),
    '칼슘': (r'calcium|calcio', ''),
    '프로바이오덤·유산균': (r'probioderm|プロバイオダーム', ''),
    '글루타티온': (r'glutathion', 'GLUTATHIONE'),
    '베타글루칸': (r'beta-glucan|β-グルカン', 'BETA-GLUCAN'),
    '바쿠치올': (r'bakuchiol|retinol thực vật', 'BAKUCHIOL'),
    '달팽이점액': (r'\bsnail|lumaca', ''),
    '티트리': (r'tea tree|árbol de té|arbre à thé', ''),
    '태반(플라센타)': (r'placenta|プラセンタ', ''),
    '인체 줄기세포 배양액': (r'ヒト幹細胞', ''),
    '알란토인': (r'allantoin', 'ALLANTOIN'),
    '스쿠알란': (r'squalan', 'SQUALANE'),
}
RX = {name: re.compile(rx, re.I) for name, (rx, _) in TERMS.items()}


def found(title):
    names = {name for name, rx in RX.items() if rx.search(title)}
    # 'Salicylic Acid (BHA)'처럼 물질 이름이 있으면 BHA는 같은 성분을 다시 적은 것
    return names - {'BHA'} if '살리실릭애씨드' in names else names


def read_names(products):
    """{행 번호: 제목에 적힌 성분}. 대상 카테고리만. 집계와 검수 파일이 같이 써서 제목을 한 번만 읽는다"""
    return {i: found(r['title']) for i, r in enumerate(products) if r['l3'].strip() in FASTMOSS_TYPES}


def select(products, names, drop=DROP, same=SAME):
    """세는 상품 목록: [{country, shop, units, names}]. 겹쳐 올라온 상품은 하나로 합침"""
    out_rows = {i for rows in drop.values() for i in rows}
    use = {}
    for i, title_names in names.items():
        if i in out_rows:
            continue
        r = products[i]
        use[i] = {'country': r['country'], 'shop': r['shop_name'],
                  'units': float(r['period_units_sold']), 'names': title_names}
    for rows in same:
        rows = [i for i in rows if i in use]
        require(len({use[i]['country'] for i in rows}) <= 1, ('같은 상품 묶음의 나라가 다름', rows))
        for i in rows[1:]:
            other = use.pop(i)
            use[rows[0]]['units'] += other['units']
            # 검수 파일도 names를 쓰므로 원래 집합을 바꾸지 않고 새로 만든다
            use[rows[0]]['names'] = use[rows[0]]['names'] | other['names']
    return list(use.values())


def usage_status(products, top_shop_products):
    """상품 수와 상점 쏠림만 본다. 한 상품에 판매량이 몰렸는지는 보지 않는다"""
    if products < MIN_PRODUCTS:
        return TOO_FEW
    if top_shop_products > products * MAX_SHOP_SHARE:
        return '참고(한 상점 치우침)'
    if products < ENOUGH_PRODUCTS:
        return f'참고({MIN_PRODUCTS}~{ENOUGH_PRODUCTS - 1}개)'
    return '사용 가능'


def aggregate(items, ids, period, sid):
    """나라 × 성분별 상품 수, 상점 수, 판매량 비중, 상태"""
    rows = []
    for c in sorted({x['country'] for x in items}):
        here = [x for x in items if x['country'] == c]
        total = sum(x['units'] for x in here)
        require(total > 0, ('판매량이 없음', c))
        for name in TERMS:
            hit = [x for x in here if name in x['names']]
            if not hit:
                continue
            shops = collections.Counter(x['shop'] for x in hit)
            status = usage_status(len(hit), max(shops.values()))
            share = '' if status == TOO_FEW else f"{sum(x['units'] for x in hit) / total * 100:.2f}"
            rows.append({'country_code': c, 'ingredient_name': name, 'ingredient_id': ids.get(name, ''),
                         'product_count': len(hit), 'product_total': len(here), 'shop_count': len(shops),
                         'units_share_pct': share, 'status': status, 'period': period, 'source_id': sid})
    return rows


def main():
    RAW, OUT, LOG = (paths()[k] for k in ('RAW', 'OUT', 'LOG'))
    path = os.path.join(RAW, 'fastmoss_tiktok', FASTMOSS_PRODUCTS)
    with open(path, 'rb') as f:
        require(hashlib.sha256(f.read()).hexdigest() == SHA256, f'{FASTMOSS_PRODUCTS}이 바뀜 — 제외·중복 행 번호를 다시 정해야 함')
    products = rd(path)
    by_inci = collections.defaultdict(list)
    for r in rd(os.path.join(OUT, 'ingredients.csv')):
        by_inci[r['inci_name']].append(r['ingredient_id'])
    ids = {}
    for name, (_, inci) in TERMS.items():
        if inci:
            require(len(by_inci[inci]) == 1, ('성분 사전에서 하나로 정해지지 않음', name, inci))
            ids[name] = by_inci[inci][0]
    months = {r['month'] for r in products}
    require(len(months) == 1, ('기간이 여럿', months))
    names = read_names(products)
    items = select(products, names)
    rows = aggregate(items, ids, months.pop(), source_id('FastMoss'))
    for r in rows:
        check_len(TABLE, r)
    write(os.path.join(OUT, f'{TABLE}.csv'), rows, table_cols(TABLE))
    # 검수용(내부): 상품 제목이 있어 공유·커밋하지 않음
    why = {i: k for k, v in DROP.items() for i in v}
    review = [{'행': i, '국가': products[i]['country'], '뺀 이유': why.get(i, ''),
               '찾은 성분': ' · '.join(n for n in TERMS if n in title_names), '제목': products[i]['title']}
              for i, title_names in names.items()]
    write(os.path.join(LOG, 'ingredient_market_검수_상품제목.csv'), review, list(review[0]), bom=True)
    status = collections.Counter(r['status'] for r in rows)
    no_id = sum(not r['ingredient_id'] for r in rows)
    named = sum(bool(x['names']) for x in items)
    update_record(TABLE, {'테이블': TABLE, '원본 파일': f'원본데이터/fastmoss_tiktok/{FASTMOSS_PRODUCTS}', '원본 행 수': len(products), '결과 행 수': len(rows),
                          '제외 행 수와 사유': f'다른 카테고리 {len(products) - len(review)} · ' + ' · '.join(f'{k} {len(v)}' for k, v in DROP.items()) + f' · 같은 상품 {sum(len(s) - 1 for s in SAME)}',
                          '매칭률': f'성분이 적힌 상품 {named}/{len(items)}', '결측(미확인) 수': f'성분 번호 없음 {no_id} · 비중 없음 {status[TOO_FEW]}',
                          '사람 검수 필요 수': f'{len(review)} (AI가 제목을 읽고 정리)', '처리 일시': today})
    print(f'{TABLE}.csv {len(rows)}행 · 상품 {len(items)}개 중 성분 표기 {named}개', dict(status))


if __name__ == '__main__':
    main()
