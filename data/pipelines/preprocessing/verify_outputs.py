# 전처리 결과 검증 (이슈 #22) — 01~10을 돌린 뒤 실행
#   python -X utf8 verify_outputs.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>] [--write-manifest]
# 검사: 열 목록·순서(DB 설계와 같음), 빈 테이블, 필수 칸, VARCHAR 길이, 기본키 중복, 외래키(같은 결과 안),
#       수출 실적 중복(ux_market_export와 같은 기준), 수출 실적 = 관세청 14개국 원본, manifest(행 수·SHA-256) 대조
# 결과 파일은 저장소 밖에 있으므로, 같은 결과인지는 manifest.json(이 폴더, 커밋함)으로 확인한다.
import csv, hashlib, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import OUT, RAW, _TABLES, COL_LEN, table_cols

csv.field_size_limit(10**9)
MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'manifest.json')
# 결과 파일 → DB 테이블 (market_export·market_indicators는 같은 테이블을 04·08이 나눠 만듦)
FILES = {
    'countries.csv': 'countries', 'sources.csv': 'sources', 'ingredients.csv': 'ingredients',
    'regulations.csv': 'regulations', 'rules.csv': 'rules', 'papers.csv': 'papers',
    'market_export.csv': 'market_indicators', 'market_indicators.csv': 'market_indicators',
    'manufacturers.csv': 'manufacturers', 'product_type_ingredients.csv': 'product_type_ingredients',
    'ingredient_co_use.csv': 'ingredient_co_use',
}
EXPORT_METRICS = ('export_value', 'export_weight')
CUSTOMS_FILE = os.path.join(RAW, '관세청', 'customs_3304991000_2023-2026_14countries.csv')   # ML(T-07) 입력과 같은 파일

errors, notes = [], []


def read(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        r = csv.reader(f)
        head = next(r)
        return head, [dict(zip(head, row)) for row in r]


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


data = {}
for fn, table in FILES.items():
    path = os.path.join(OUT, fn)
    if not os.path.exists(path):
        errors.append(f'{fn}: 파일 없음'); continue
    head, rows = read(path)
    data[fn] = rows
    spec = _TABLES[table]
    # 1. 열 목록·순서: DB 설계와 같아야 함 (자동 번호 열은 전처리가 매기는 테이블만 있음)
    if head not in (table_cols(table), table_cols(table, with_id=True)):
        errors.append(f'{fn}: 열이 DB 설계와 다름 {head}')
    if not rows:
        errors.append(f'{fn}: 행 없음'); continue
    cols = [c for c in spec if c[0] in head]
    # 2. 필수 칸 (NOT NULL)
    for c in cols:
        if c[4]:
            n = sum(1 for r in rows if not r[c[0]].strip())
            if n: errors.append(f'{fn}: 필수 칸 {c[0]} 빈 값 {n}행')
    # 3. VARCHAR 길이
    for col, size in COL_LEN[table].items():
        if col in head:
            n = sum(1 for r in rows if len(r[col]) > size)
            if n: errors.append(f'{fn}: {col} 길이 {size} 초과 {n}행')
    # 4. 기본키 중복 (자동 번호 열은 DB가 매기므로 제외)
    pk = [c[0] for c in cols if c[2] and 'SERIAL' not in c[1]]
    if pk:
        keys = [tuple(r[k] for k in pk) for r in rows]
        if len(keys) != len(set(keys)): errors.append(f'{fn}: 기본키 {pk} 중복 {len(keys) - len(set(keys))}행')

# 5. 외래키: 결과 안에 있는 테이블끼리만 (sources·countries·ingredients)
ids = {}
for fn, key in (('sources.csv', 'source_id'), ('countries.csv', 'country_code'), ('ingredients.csv', 'ingredient_id')):
    if fn in data: ids[f'{fn[:-4]}.{key}'] = {r[key] for r in data[fn]}
for fn, rows in data.items():
    for c in _TABLES[FILES[fn]]:
        ref = c[3]
        if ref in ids and c[0] in rows[0]:
            bad = {r[c[0]] for r in rows if r[c[0]] and r[c[0]] not in ids[ref]}
            if bad: errors.append(f'{fn}: {c[0]} → {ref}에 없는 값 {len(bad)}개 (예: {sorted(bad)[:3]})')

# 6. 수출 실적·예측 중복: ux_market_export (국가, 지표, 월, 모델 버전, 기준월) — 04·08 두 파일을 합쳐서
mi = data.get('market_export.csv', []) + data.get('market_indicators.csv', [])
ex = [(r['country_code'], r['metric'], r['period'], r['model_version'] or 'actual', r['base_period'] or '-')
      for r in mi if r['metric'] in EXPORT_METRICS]
if len(ex) != len(set(ex)): errors.append(f'market_indicators: 수출 중복 {len(ex) - len(set(ex))}행 (ux_market_export 기준)')

# 7. 수출 실적 = 관세청 14개국 원본 (ML 입력과 같은 값인지)
if 'market_export.csv' in data and os.path.exists(CUSTOMS_FILE):
    _, raw = read(CUSTOMS_FILE)
    want = {(r['iso3'], r['기간']): float(r['수출금액_천달러'].replace(',', '')) for r in raw}
    got = {(r['country_code'], r['period']): float(r['value']) for r in data['market_export.csv']
           if r['metric'] == 'export_value' and not r['model_version']}
    if want != got: errors.append(f'market_export.csv: 수출액이 관세청 원본과 다름 (원본 {len(want)}행, 결과 {len(got)}행)')
    else: notes.append(f'수출 실적 {len(got)}행 = 관세청 14개국 원본(ML 입력)과 같음')

# 8. manifest: 행 수(다르면 실패)·SHA-256(다르면 알림 — 처리 날짜나 원본 파일 수정 시각이 들어가는 열이 있으면 달라질 수 있음)
now = {fn: {'rows': len(data[fn]), 'sha256': sha256(os.path.join(OUT, fn))} for fn in FILES if fn in data}
if '--write-manifest' in sys.argv:
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        json.dump(now, f, ensure_ascii=False, indent=2); f.write('\n')
    notes.append(f'manifest 저장: {MANIFEST}')
elif os.path.exists(MANIFEST):
    with open(MANIFEST, encoding='utf-8') as f:
        old = json.load(f)
    for fn, v in old.items():
        if fn not in now: continue
        if v['rows'] != now[fn]['rows']: errors.append(f'{fn}: 행 수 {now[fn]["rows"]} (manifest {v["rows"]})')
        elif v['sha256'] != now[fn]['sha256']: notes.append(f'{fn}: 행 수는 같지만 내용(SHA-256)이 manifest와 다름')

for fn, v in now.items():
    print(f'{fn:32} {v["rows"]:>7}행')
for n in notes:
    print('·', n)
if errors:
    print(f'\n실패 {len(errors)}건')
    for e in errors:
        print('✗', e)
    sys.exit(1)
print('\n검증 통과')
