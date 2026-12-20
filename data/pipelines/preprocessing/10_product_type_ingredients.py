# 제품 유형별 성분 집계 — 2026-12-18 사용자 요청 · 같은 날 요구사항 v1.9 반영으로 DB 적재 추가
# 출력: 전처리데이터/product_type_ingredients.csv·ingredient_co_use.csv (DB 적재용) + _분석용/ (이름 붙은 보기용 파일)
# 설계 문서: Open Beauty Facts 제품·전성분은 "DB 미적재 · 파일로만 보관 · 필요하면 분석용으로만 사용"
# 원천: 원본데이터/시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz (OBF 전체 덤프, ODbL)
# 규칙:
#   - 전성분(ingredients_text)이 있는 제품만, 바코드(code) 중복 제거
#   - 제품 유형은 원본 categories_tags로만 분류(토너·세럼·크림·클렌저). 얼굴용이 아닌 것(바디·핸드·헤어·눈·입·메이크업·선크림)은 제외
#     두 유형에 걸리면 '여러 유형'으로 검수 목록에 남기고 집계에서 뺌
#   - 성분 이름은 우리 ingredients.csv의 INCI·영문 별칭과 맞춰 ingredient_id로 통일(괄호 안 이름도 시도). 못 맞춘 이름은 집계에서 빼고 목록에 남김
#   - 값 = 그 유형 제품 중 해당 성분이 들어간 제품 비율(%) · 제품 수. 3개 제품 미만 성분은 표본이 작아 뺌
# 주의(정책 파일): 출처 표기 필수 '© Open Beauty Facts contributors (ODbL), FIT:CH 집계'.
#   같이 쓰였다는 사실은 시너지·안전성 근거가 아님 · 판정 근거로 단독 사용 금지 · 가공 파일을 외부 배포하면 ODbL 동일조건
import csv, collections, datetime, gzip, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, OUT as RESULT, LOG, today, rd, write, update_record, source_id

SRC = os.path.join(BASE, '원본데이터', '시장_가격', 'OpenBeautyFacts', 'en.openbeautyfacts.org.products.csv.gz')
OUT = os.path.join(RESULT, '_분석용')   # 이 파일은 분석용 하위 폴더
os.makedirs(OUT, exist_ok=True)
csv.field_size_limit(10**9)
ATTR = '© Open Beauty Facts contributors (ODbL), FIT:CH 집계'
MIN_PRODUCTS = 3

# ── 성분 사전: ingredients.csv INCI + 영문(ASCII) 별칭 ──
def mkey(s): return re.sub(r'\s+', ' ', re.sub(r'[^A-Z0-9,/\-\.\' ]', ' ', (s or '').upper())).strip(' .')   # 끝 마침표 무시(ALCOHOL DENAT.)
ING = rd(os.path.join(RESULT, 'ingredients.csv'), 'utf-8')
def pg_list(s): return [x.strip().strip('"') for x in re.findall(r'"(?:[^"\\]|\\.)*"|[^,{}]+', (s or '').strip('{}'))]
by = collections.defaultdict(set); info = {}
for r in ING:
    info[r['ingredient_id']] = (r['inci_name'], r['name_ko'])
    names = [r['inci_name']] + [a for a in pg_list(r['aliases']) if a.isascii()]
    for n in names:
        k = mkey(re.sub(r'\([^)]*\)', ' ', n))
        if k: by[k].add(r['ingredient_id'])
        k2 = mkey(n)
        if k2: by[k2].add(r['ingredient_id'])
def _uniq(c):
    ids = by.get(mkey(c))
    return next(iter(ids)) if ids and len(ids) == 1 else None
# 2026-12-20 사용자 승인("둘 다 고쳐 줘"): 전수 점검에서 잘못 연결 약 20회 → 아래 규칙으로 좁힘
#   ① 여러 성분이 마침표로 붙은 긴 글자('AVENE THERMAL SPRING WATER (AVENE AQUA). GLYCERIN. …')는 첫 마침표 앞만 보고,
#      60자 넘는 글자의 괄호 속은 짧은 이름(40자 이하·쉼표 없음)만 씀
#   ② '/'로 쪼개기: 이름 자체에 '/'가 있는 성분(COPOLYMER·CROSSPOLYMER, 'COCO-CAPRYLATE/CAPRATE'처럼 한 단어 '-ATE' 조각)은 쪼개지 않음.
#      첫 조각이 여러 단어인데 아무 성분과도 안 맞으면(이름 중간이 잘린 것) 쪼개지 않음.
#      조각이 서로 다른 성분이면('ETHYLHEXYLGLYCERIN / PHENOXYETHANOL') 맞는 성분을 모두 셈(전에는 첫 조각만)
def _head(t):   # 괄호 밖 첫 '. ' 앞까지('(F.I.L. …)'·'(St. Paul's Wort)' 안 마침표는 무시)
    d = 0
    for i, ch in enumerate(t):
        d += ch == '('; d -= ch == ')' and d > 0
        if ch == '.' and d == 0 and re.match(r'\.\s+\w', t[i:]): return t[:i]
    return t
def find(name):
    name = re.sub(r'(?i)^.*\bingr[eé]dients?\b[^:]*:\s*', '', name)   # '69594631 - INGREDIENTS : AQUA / WATER' 앞 글자
    head = _head(name).strip()
    long_ = head != name or len(name) > 60
    parens = re.findall(r'\(([^)]*)\)', head)
    if long_: parens = [x for x in parens if len(x) <= 40 and ',' not in x]
    for c in [head, re.sub(r'\([^)]*\)', ' ', head)] + parens:
        i = _uniq(c)
        if i: return {i}
    if '/' not in head: return set()
    parts = [x.strip() for x in head.split('/') if x.strip()]
    if re.search(r'POLYMER', head, re.I):   # 'Dimethicone Crosspolymer/crospolímero de dimeticona'처럼 첫 조각 자체가 폴리머 이름일 때만
        i = _uniq(parts[0]) if re.search(r'POLYMER', parts[0], re.I) else None
        return {i} if i else set()
    if any(' ' not in x and x.upper().endswith('ATE') and not _uniq(x) for x in parts[1:]): return set()
    hits = {x: _uniq(x) for x in parts}
    if not hits[parts[0]] and ' ' in parts[0] and not re.fullmatch(r'CI\s*\d{5}', parts[0], re.I):
        # 첫 조각이 안 맞는 여러 단어면 이름 중간이 잘린 것일 수 있음 → 첫 단어(속명 등)가 같은 조각만 인정('ROSA GALLICA EXTRACT / ROSA GALLICA FLOWER EXTRACT')
        w = parts[0].split()[0].upper()
        return {i for x, i in hits.items() if i and x.split()[0].upper() == w}
    return {i for i in hits.values() if i}

def split_ing(text):
    t = re.sub(r'(?i)^\s*(ingredients?|inci|composition)\s*[:：]\s*', '', text or '')
    t = re.sub(r'(?i)\bmay contain\b.*$', '', t)            # '+/- 함유 가능' 색소 목록은 실제 배합 아님
    out, depth, cur = [], 0, ''
    for i, ch in enumerate(t):
        if ch in '([': depth += 1
        elif ch in ')]': depth = max(0, depth - 1)
        if ch in ',;•' and depth == 0 and not (ch == ',' and cur[-1:].isdigit() and i + 1 < len(t) and t[i + 1].isdigit()):
            out.append(cur); cur = ''   # 1,2-HEXANEDIOL 같은 숫자 사이 쉼표는 이름의 일부
        else: cur += ch
    out.append(cur)
    res = []
    for x in out:
        x = re.sub(r'\d+([.,]\d+)?\s*%', ' ', x)            # 함량 표시 제거
        x = re.sub(r'[\*†‡°_]+', ' ', x).strip(' .\t\r\n-')
        if x: res.append(x)
    return res

# ── 제품 유형 분류 (categories_tags만 사용) ──
TYPE_RX = {
    'toner': r'(^|-)(toners?|face-toners?|facial-toners?|tonics?|face-tonics?|lotion-tonique|face-lotions?|tonico)($|-)',
    'serum': r'(^|-| )(serums?|face serums?|face-serums?|facial-serums?|sueros faciales)($|-)',
    'cream': r'(facial-creams?|face-creams?|day-creams?|night-creams?|day-and-night-creams|anti-wrinkles?-creams?|moisturi[sz]ers?|face moisturizers|moisturizing-creams?|cremas faciales)',
    'cleanser': r'(^|-| )(cleansers?|face cleansers|facial cleansers|face-cleansers?|facial-cleansers?|face-wash|face wash|facial-wash|cleansing-waters?|micellar-waters?|cleansing-milks?|limpeza-facial)($|-)',
}
EXCL = r'(body|hand|hair|shampoo|eye|lip|mouth|oral|tooth|intimate|baby|makeup|make-up|foundation|bb-cream|cc-cream|sun|spf|deodorant|foot|nail|shav|beard|scalp)'
rows_seen, kinds = set(), collections.defaultdict(list)
review_multi, n_with_ing, n_total = [], 0, 0
with gzip.open(SRC, 'rt', encoding='utf-8', errors='replace', newline='') as f:
    for r in csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE):
        n_total += 1
        code = (r.get('code') or '').strip(); text = (r.get('ingredients_text') or '').strip()
        if not code or not text or code in rows_seen: continue
        rows_seen.add(code); n_with_ing += 1
        tags = [t.split(':', 1)[-1].lower() for t in (r.get('categories_tags') or '').split(',') if t]
        if any(re.search(EXCL, t) for t in tags): continue
        hit = sorted({k for k, rx in TYPE_RX.items() for t in tags if re.search(rx, t)})
        if not hit: continue
        if len(hit) > 1:
            review_multi.append({'barcode': code, '제품명': (r.get('product_name') or '')[:80], '유형 후보': '/'.join(hit), '사유': '여러 유형 → 집계 제외'}); continue
        kinds[hit[0]].append((code, text, (r.get('countries_tags') or '')))

# ── 집계 ──
agg, unmatched = [], collections.Counter()
prod_ids = collections.defaultdict(list)
summary = []
for typ in ('toner', 'serum', 'cream', 'cleanser'):
    prods = kinds[typ]; cnt = collections.Counter(); tot_names = matched_names = 0
    for code, text, _ in prods:
        ids = set()
        for n in split_ing(text):
            tot_names += 1
            i = find(n)
            if i: ids |= i; matched_names += 1
            else: unmatched[(typ, n.upper()[:100])] += 1
        cnt.update(ids); prod_ids[typ].append(ids)
    N = len(prods)
    summary.append((typ, N, tot_names, matched_names))
    rank = 0
    for i, c in sorted(cnt.items(), key=lambda x: (-x[1], info[x[0]][0])):
        if c < MIN_PRODUCTS: continue
        rank += 1
        agg.append({'product_type': typ, 'rank': rank, 'ingredient_id': i, 'inci_name': info[i][0], 'name_ko': info[i][1],
                    'product_count': c, 'type_product_total': N, 'share_pct': f'{c / N * 100:.1f}', 'attribution': ATTR})

import itertools
SRC_ID = source_id('Open Beauty Facts')
db_pti = [{'product_type': a['product_type'], 'ingredient_id': a['ingredient_id'], 'product_count': a['product_count'],
           'type_product_total': a['type_product_total'], 'share_pct': a['share_pct'], 'source_id': SRC_ID} for a in agg]
db_co = []
for typ in ('toner', 'serum', 'cream', 'cleanser'):
    N = len(kinds[typ]); pc = collections.Counter()
    for ids in prod_ids[typ]: pc.update(itertools.combinations(sorted(ids), 2))
    for (a_, b_), c in sorted(pc.items(), key=lambda x: (-x[1], x[0])):
        if c < MIN_PRODUCTS: continue
        db_co.append({'ingredient_a': a_, 'ingredient_b': b_, 'product_type': typ, 'product_count': c, 'share_pct': f'{c / N * 100:.1f}', 'source_id': SRC_ID})
for r in db_co: assert r['ingredient_a'] < r['ingredient_b'] and 0 <= float(r['share_pct']) <= 100
assert len({(r['ingredient_a'], r['ingredient_b'], r['product_type']) for r in db_co}) == len(db_co)

write(os.path.join(OUT, 'product_type_ingredients.csv'), agg, list(agg[0]), bom=False)
write(os.path.join(RESULT, 'product_type_ingredients.csv'), db_pti, list(db_pti[0]), bom=False)   # DB 적재용
write(os.path.join(RESULT, 'ingredient_co_use.csv'), db_co, list(db_co[0]), bom=False)                # DB 적재용
write(os.path.join(LOG, 'product_type_ingredients_검수_여러유형.csv'), review_multi, ['barcode', '제품명', '유형 후보', '사유'], bom=True)
write(os.path.join(LOG, 'product_type_ingredients_매칭실패.csv'),
      [{'product_type': t, '원본 성분명': n, '제품 수': c} for (t, n), c in unmatched.most_common()], ['product_type', '원본 성분명', '제품 수'], bom=True)
with open(os.path.join(OUT, 'README_product_type_ingredients.txt'), 'w', encoding='utf-8') as f:
    f.write(f"""제품 유형별 성분 집계 (분석용 · DB 미적재) — {today}
원천: Open Beauty Facts 전체 덤프 (원본데이터/시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz)
출처 표기(필수): {ATTR}
라이선스: ODbL 1.0 — 이 가공 파일을 외부에 배포(GitHub 공개 등)하면 이 파일도 ODbL로 공개해야 함
주의: 같은 제품에 같이 쓰였다는 사실은 시너지·안전성의 근거가 아님. 규제·조합 판정 근거로 단독 사용 금지.
      OBF는 사용자가 올린 자료라 국가·브랜드가 고르게 뽑힌 표본이 아님(참고용 경향).
열: product_type(toner/serum/cream/cleanser) · rank · ingredient_id/inci_name/name_ko(ingredients.csv 기준) ·
    product_count(그 성분이 든 제품 수) · type_product_total(그 유형 제품 수) · share_pct(=product_count/type_product_total×100)
제외: 얼굴용 아닌 제품(바디·핸드·헤어·눈·입·메이크업·선크림 등), 두 유형 이상에 걸린 제품, 제품 {MIN_PRODUCTS}개 미만 성분, 사전에 없는 성분명
""" + '\n'.join(f'{t}: 제품 {n} · 성분명 {tn} 중 매칭 {mn} ({mn / tn * 100 if tn else 0:.1f}%)' for t, n, tn, mn in summary) + '\n')

# 8장 기록(분석용 파일도 같은 형식으로 남김)
update_record('product_type_ingredients·ingredient_co_use', {'테이블': 'product_type_ingredients·ingredient_co_use',
    '원본 파일': '원본데이터/시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz',
    '원본 행 수': f'{n_total} (전성분 있음 {n_with_ing})',
    '결과 행 수': f"제품 유형별 {len(agg)} · 함께 쓰는 성분 {len(db_co)} (" + ' · '.join(f'{t} 제품 {n}' for t, n, _, _ in summary) + ')',
    '제외 행 수와 사유': f'얼굴용 아님·4개 유형 아님 · 여러 유형 {len(review_multi)} · 제품 {MIN_PRODUCTS}개 미만 성분',
    '매칭률': ' · '.join(f'{t} {mn / tn * 100 if tn else 0:.1f}%' for t, n, tn, mn in summary) + ' (성분명 기준)',
    '결측(미확인) 수': f'매칭 실패 성분명 {len(unmatched)}종',
    '사람 검수 필요 수': f'여러 유형 {len(review_multi)}',
    '처리 일시': today})
print('원본', n_total, '전성분 있음', n_with_ing, '여러 유형', len(review_multi))
for t, n, tn, mn in summary: print(f'{t}: 제품 {n} · 성분명 {tn} 매칭 {mn} ({mn / tn * 100 if tn else 0:.1f}%)')
print('결과 행', len(agg), '· 함께 쓰는 성분 쌍', len(db_co), '· source_id', SRC_ID)
for t in ('toner', 'serum', 'cream', 'cleanser'):
    print(t, [(a['inci_name'][:22], a['share_pct']) for a in agg if a['product_type'] == t][:10])
