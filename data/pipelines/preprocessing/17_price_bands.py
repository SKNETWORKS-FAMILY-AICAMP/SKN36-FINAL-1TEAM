# price_bands.csv 생성 = 국가별 제품 가격대 (F-13 가격 전략 근거, 14개국 × 제품 유형 4개)
# 규칙:
#   ① 상품 가격 = 판매액 ÷ 판매량(그달 실제로 팔린 평균 가격, 현지 통화). 원본의 표시 가격 칸은 국가마다 단위가 달라(유로 1/100, IDR·VND 천 단위) 쓰지 않음
#   ② 카테고리만으로는 치약·향수·세트·경품이 섞여 있어 상품 제목을 모두 읽고 분류함(AI가 읽음, 사람 검수 전). 번호는 원본 CSV의 행 번호(첫 상품이 0)
#      원본이 바뀌면 번호가 다른 상품을 가리키므로 SHA-256이 다르면 멈춤
#      원래 분류와 관계없이 얼굴 전체에 바르는 단품 세럼·토너·크림·클렌저면 넣음(세트·여드름·마스크·각질 분류에 올라온 단품 포함)
#      옵션이 섞여 본품 가격을 알 수 없는 상품(평균이 최저 옵션 가격이거나 개수가 다른 옵션)과
#      여드름 치료용 연고·크림·세럼은 뺌(두 묶음 모두 팀 확인 필요)
#   ③ 상품이 3개 미만이면 가격을 비움(0으로 채우지 않음). 3~4개이거나 한 상점이 절반을 넘으면 '참고'
#   ④ 전체 상위 50개에는 토너·클렌저 단품이 적어, 유형별 판매 순위로 받은 상품을 더함
#      (리뷰용 상품 찾기, 같은 2026-11 자료)
#      이 상품의 분류는 결과 폴더의 가격대/새상품_판단.csv에 적음
#      (상품 ID가 있어 저장소에 올리지 않음). 판단이 없는 상품이 있으면 멈춤
#      가격 이상값은 칸 가운데값의 10배 초과·1/20 미만만 뺌
#      표시 최고 가격과는 비교하지 않음(①처럼 표시 가격을 믿을 수 없음)
#      JSON에 기간이 없어, 원본에도 있는 상품의 판매량·판매액이
#      원본과 다르면 다른 달 자료로 보고 멈춤
#   ⑤ FastMoss는 가공 지표만 쓸 수 있음 → 결과에 상품명·상점명·상품 ID를 넣지 않음
import collections, glob, hashlib, json, os, re, statistics
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import (
    ENOUGH_PRODUCTS,
    FASTMOSS_PRODUCTS,
    FASTMOSS_PRODUCTS_SHA256,
    FASTMOSS_TYPES,
    MAX_SHOP_SHARE,
    MIN_PRODUCTS,
    PRODUCT_TYPES,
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

TABLE = 'price_bands'
FILE = FASTMOSS_PRODUCTS
PERIOD = '2026-11'
# 유형별 판매 순위를 받은 폴더(모두 PERIOD 자료)
# 다른 달은 새 폴더에 받고 PERIOD와 함께 바꿈
FOUND_DIRS = ('상품찾기', '상품찾기_리뷰용')
JUDGMENTS = os.path.join('가격대', '새상품_판단.csv')   # 결과 폴더 안의 위치
# 유형별 순위로 더한 상품은 이보다 적게 팔렸으면 뺌
# (한두 건의 할인·묶음 주문이 가격을 정하지 않게)
MIN_UNITS = 10
# 가격이 칸 가운데값의 10배를 넘거나 1/20보다 낮으면 멈추고 제목·행사 여부를 다시 읽음
MAX_RATIO, MIN_RATIO = 10, 1 / 20
LOW_SALES = f'판매 적음({MIN_UNITS}개 미만)'
# 카테고리와 실제 제품 유형이 다른 상품(스프레이 세럼, 마사지 크림·세트 칸의 얼굴 크림 등). 유형을 정한 뒤 DROP·SAME을 똑같이 적용함
# 624는 여드름 분류지만 결 정돈·수분용으로 얼굴 전체에 바르는 앰플이라 넣음(특정 부위 치료용이 아님)
# 294는 얼굴·목에 바르는 달팽이 점액 젤. 리뷰(18번)와 같이 세럼으로 봄
MOVE = {
    'serum': (0, 4, 52, 75, 116, 294, 317, 358, 430, 442, 587, 599, 624),
    'cream': (177, 204, 242, 243, 270, 295, 304, 333, 335, 343, 389, 390, 475, 493, 499,
              550, 558, 563, 578, 595, 610, 672, 673, 674, 685, 687),
}
DROP = {
    '세트·묶음': (14, 22, 46, 57, 58, 74, 93, 110, 130, 146, 168, 196, 210, 223, 224, 238, 258, 276, 303, 313, 318, 321,
              336, 356, 399, 417, 448, 486, 590, 598, 630, 650),
    '토너 패드': (24, 45, 125, 179, 197, 290, 379, 514, 548, 642),
    '눈가·스틱밤': (9, 12, 17, 40, 61, 70, 193, 309, 315, 373, 396, 504, 604, 606),
    '바디·제모용': (216, 218, 219, 241, 247, 447, 460, 628),
    '비누': (235, 403, 456, 478, 551, 564),
    # 230은 20ml·80ml를 함께 팔지만 대표 상품이 20ml 여행용이고 평균 가격도 202(20ml)와 비슷함
    '미니·견본': (181, 202, 230, 455, 479, 502, 516, 571, 580, 695),
    # 제목이 경품·증정용이거나 1바트처럼 값을 받지 않은 것과 같은 가격만 뺌. 쿠폰·행사로 할인된 가격은 실제 판매 가격이라 남김
    '경품·이벤트 가격': (406, 471, 487, 503, 505, 507, 512, 538, 553, 560, 583, 588),
    '선크림': (240,),   # 제목에 톤업 크림과 SPF 50+ 선크림이 함께 적힌 상품(리뷰 분석에서도 뺌)
    '미스트': (319, 322, 330, 519),
    '연고·국소·각질 제품': (87, 227, 275, 462, 483, 577, 670, 696),
    # 7g부터 30g 3개까지 섞여 있고 평균 가격이 최저 옵션 가격과 같아 본품 가격을 알 수 없음
    # 662·678은 같은 클렌저를 두 번 올린 것. 30g·60g이 섞여 있고
    # 평균 가격이 최저 표시 가격보다도 낮음(표시 가격은 단위가 불확실함)
    '옵션 섞임(팀 확인 필요)': (242, 243, 662, 678),
    '여드름 치료용(팀 확인 필요)': (475, 499, 558, 587, 610, 674),
    '다른 제품': (15, 31, 35, 97, 112, 136, 217, 312, 370, 375, 409, 480, 545, 667, 688),
}
# 같은 나라에 같은 상품이 여러 번 올라온 묶음: 많이 팔린 한 개만 씀 (305·306, 320·332는 상품 이미지에서 포장과 용량이 같음을 확인)
SAME = ((305, 306), (320, 332), (350, 358, 360, 388), (402, 449), (461, 470), (522, 534), (676, 682))


def classify(products, move=MOVE, drop=DROP, same=SAME):
    """상품마다 (제품 유형, 뺀 이유). 이유가 비어 있으면 가격대에 씀"""
    types = [FASTMOSS_TYPES.get(r['l3'], '') for r in products]
    for t, rows in move.items():
        for i in rows: types[i] = t
    why = ['' if t else '대상 카테고리 아님' for t in types]
    for reason, rows in drop.items():
        for i in rows:
            require(not why[i], ('이미 뺀 행을 다시 뺌', i, why[i], reason))
            why[i] = reason
    for rows in same:
        require(len({(products[i]['country'], types[i], why[i]) for i in rows}) == 1, ('같은 상품 묶음의 국가·유형이 다르거나 이미 뺀 행이 있음', rows))
        keep = max(rows, key=lambda i: float(products[i]['period_units_sold']))
        for i in rows:
            if i != keep: why[i] = '같은 상품 중복'
    return list(zip(types, why))


def check_same_sales(item, raw):
    """원본에도 있는 상품의 그달 판매량·판매액이 원본과 다르면 멈춤(다른 달 자료가 섞인 것)"""
    columns = ('period_units_sold', 'period_gmv')
    same = all(float(item[c] or 0) == float(raw[c]) for c in columns)
    message = f'원본({PERIOD})과 판매량·판매액이 다름 — 다른 달 자료인지 확인할 것'
    require(same, (message, item['product_id']))


def check_file_month(path):
    """파일 이름에 달(2026-03 등)이 있으면 PERIOD와 같아야 함
    (같은 이름의 수집 폴더에 다른 달 파일이 함께 있음)"""
    name = os.path.basename(path)
    months = re.findall(r'(?<!\d)\d{4}-\d{2}(?!\d)', name)
    require(set(months) <= {PERIOD}, ('다른 달 파일이 섞임', name))


def load_found(folder, known):
    """유형별 판매 순위로 받은 상품을 원본과 같은 열로 읽음
    원본에 있는 상품과 그달 판매가 없는 상품은 뺌
    known = {상품 ID: 원본 행}"""
    files_all = []
    for name in FOUND_DIRS:
        files = sorted(glob.glob(os.path.join(folder, name, '*.json')))
        require(files, f'유형별 순위로 받은 상품이 없음 — fastmoss_tiktok/{name} 폴더를 확인할 것')
        files_all += files
    found, sales = {}, {}
    for path in files_all:
        check_file_month(path)
        country = os.path.basename(path).split('_')[0]
        with open(path, encoding='utf-8') as f:
            items = json.load(f)
        for x in items:
            pid = x['product_id']
            changed = ('같은 상품의 값이 파일마다 다름', pid)
            if pid in known:
                check_same_sales(x, known[pid])
                continue
            # 판매가 없는 상품을 건너뛰기 전에 비교해야 한 파일에서만 0인 경우도 잡음
            sold = (x['period_units_sold'] or 0, x['period_gmv'] or 0)
            require(sales.setdefault(pid, sold) == sold, changed)
            if not x['period_units_sold']:
                continue
            row = {
                'month': PERIOD, 'country': country, 'l3': x['category']['l3']['name'].strip(),
                'shop_name': x['shop']['shop_name'], 'currency': x['currency_code'],
                'period_units_sold': x['period_units_sold'], 'period_gmv': x['period_gmv'],
                'product_id': pid,
            }
            require(found.get(pid, row) == row, changed)
            found[pid] = row
    return list(found.values())


def judge(found, judgments):
    """더한 상품마다 (제품 유형, 뺀 이유). 제목을 읽고 정한 판단 파일을 따름"""
    judged = {r['product_id']: r for r in judgments}
    require(len(judged) == len(judgments), '판단 파일에 같은 상품이 두 번 있음')
    missing = [r['product_id'] for r in found if r['product_id'] not in judged]
    message = f'판단이 없는 상품 {len(missing)}개. 제목을 읽고 {JUDGMENTS}에 적을 것'
    require(not missing, (message, missing[:5]))
    out = []
    for r in found:
        j = judged[r['product_id']]
        fits = j['country'] == r['country'] and j['product_type'] in PRODUCT_TYPES
        require(fits, ('판단의 국가나 유형이 맞지 않음', r['product_id']))
        low = LOW_SALES if float(r['period_units_sold']) < MIN_UNITS else ''
        out.append((j['product_type'], j['drop_reason'] or low))
    return out


def check_prices(products, labels):
    """칸 가운데값과 너무 다른 가격이 남아 있으면 멈춤(행사 가격이나 잘못 집계된 값)"""
    cells = collections.defaultdict(list)
    for r, (t, why) in zip(products, labels, strict=True):
        if not why:
            price = float(r['period_gmv']) / float(r['period_units_sold'])
            cells[r['country'], t].append((price, r.get('product_id')))
    for cell, items in cells.items():
        mid = statistics.median(p for p, _ in items)
        odd = [(i, round(p, 2)) for p, i in items if not mid * MIN_RATIO <= p <= mid * MAX_RATIO]
        require(not odd, ('가격을 다시 읽을 것', cell, round(mid, 2), odd))


def band(prices, shops):
    """가격 목록과 상점 목록 → 가운데 절반의 범위(25%·50%·75%), 상품·상점 수, 상태"""
    top = max(collections.Counter(shops).values(), default=0)
    out = {'price_low': '', 'price_mid': '', 'price_high': '', 'product_count': len(prices), 'shop_count': len(set(shops)), 'top_shop_products': top}
    if len(prices) < MIN_PRODUCTS:
        return {**out, 'status': '자료 부족'}
    low, mid, high = statistics.quantiles(prices, n=4, method='inclusive')
    out.update(price_low=f'{low:.2f}', price_mid=f'{mid:.2f}', price_high=f'{high:.2f}')
    if top > len(prices) * MAX_SHOP_SHARE:   # 시장 가격대가 아니라 그 상점 가격에 가까움
        return {**out, 'status': '참고(상점 치우침)'}
    return {**out, 'status': '참고(상품 적음)' if len(prices) < ENOUGH_PRODUCTS else '사용 가능'}


def build(products, labels, countries, sid):
    require(set(r['country'] for r in products) <= countries, ('대상 국가가 아닌 행', set(r['country'] for r in products) - countries))
    require({r['month'] for r in products} == {PERIOD}, ('기간이 다른 행', {r['month'] for r in products}))
    money = collections.defaultdict(set)
    groups = collections.defaultdict(list)
    for r, (t, why) in zip(products, labels):
        money[r['country']].add(r['currency'])
        if why: continue
        sold, gmv = float(r['period_units_sold']), float(r['period_gmv'])
        require(sold > 0 and gmv > 0, ('판매량·판매액이 0 이하', r['country'], t))
        groups[r['country'], t].append((gmv / sold, r['shop_name']))
    require(all(len(v) == 1 for v in money.values()), ('한 국가에 통화가 둘 이상', {k: v for k, v in money.items() if len(v) > 1}))
    rows = []
    for c in sorted(money):
        for t in PRODUCT_TYPES:
            g = groups[c, t]
            rows.append({'country_code': c, 'product_type': t, 'currency': next(iter(money[c])),
                         **band([p for p, _ in g], [s for _, s in g]), 'period': PERIOD, 'source_id': sid})
            check_len(TABLE, rows[-1])
    return rows


def main():
    p = paths()
    raw_dir = os.path.join(p['RAW'], 'fastmoss_tiktok')
    src = os.path.join(raw_dir, FILE)
    with open(src, 'rb') as f:
        require(hashlib.sha256(f.read()).hexdigest() == FASTMOSS_PRODUCTS_SHA256, f'{FILE}이 분류할 때와 다름 — 상품 분류(MOVE·DROP·SAME)를 다시 확인할 것')
    products = rd(src)
    labels = classify(products)
    judged = os.path.join(p['OUT'], JUDGMENTS)
    require(os.path.exists(judged), f'{judged}이 없음 — 기존 결과 폴더에서 복사할 것')
    found = load_found(raw_dir, {r['product_id']: r for r in products})
    n_raw = len(products)
    products, labels = products + found, labels + judge(found, rd(judged))
    check_prices(products, labels)
    country_rows = rd(os.path.join(p['OUT'], 'countries.csv'))
    countries = {r['country_code'] for r in country_rows}
    markets = {r['country_code'] for r in country_rows if r['is_market_target'] == 'true'}
    rows = build(products, labels, countries, source_id('FastMoss'))
    require({r['country_code'] for r in rows} == markets, ('가격대가 없는 국가', markets - {r['country_code'] for r in rows}))
    write(os.path.join(p['OUT'], f'{TABLE}.csv'), rows, table_cols(TABLE))
    # 분류 근거(내부 확인용): 상품명 없이 원본 행 번호만 남김
    write(os.path.join(p['LOG'], 'price_bands_검수_상품분류.csv'),
          [{'원본행': i if i < n_raw else f'추가 {i - n_raw}', '국가': r['country'],
            '원본분류': r['l3'], '제품유형': t, '뺀이유': why}
           for i, (r, (t, why)) in enumerate(zip(products, labels)) if why != '대상 카테고리 아님'],
          ['원본행', '국가', '원본분류', '제품유형', '뺀이유'], bom=True)
    dropped = collections.Counter(why for _, why in labels if why)
    n = collections.Counter(r['status'] for r in rows)
    used = len(products) - sum(dropped.values())
    update_record(TABLE, {
        '테이블': TABLE,
        '원본 파일': (f'원본데이터/fastmoss_tiktok/{FILE} ({n_raw})'
                  f' + 유형별 순위 상품찾기 ({len(found)})'),
        '원본 행 수': len(products),
        '결과 행 수': len(rows),
        '제외 행 수와 사유': f"{sum(dropped.values())} ({' · '.join(f'{k} {v}' for k, v in dropped.most_common())})",
        '매칭률': f"국가 {len({r['country_code'] for r in rows})}/{len(markets)} · 가격 계산에 쓴 상품 {used}",
        '결측(미확인) 수': f"가격 빈칸 {n['자료 부족']} (상품 {MIN_PRODUCTS}개 미만)",
        '사람 검수 필요 수': f"{sum(why != '대상 카테고리 아님' for _, why in labels)} (AI가 제목을 읽고 정한 상품 분류)",
        '처리 일시': today,
    })
    print(f'{TABLE}.csv {len(rows)}행 · 상품 {used} · ' + ' · '.join(f'{k} {v}' for k, v in n.most_common()))


if __name__ == '__main__':
    main()
