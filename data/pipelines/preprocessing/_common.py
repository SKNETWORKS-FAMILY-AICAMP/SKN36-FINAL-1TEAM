# 전처리 01~10 공통 — 경로(BASE·RAW·OUT·LOG)·오늘 날짜, CSV 읽기·쓰기, 8장 기록(전처리_기록.csv) 갱신, 검사(require)
# 2026-12-21: 파일마다 복사돼 있던 rd/read·write·기록 갱신 코드를 여기 한 곳으로
# 쓰는 법(python -I는 스크립트 폴더를 경로에 넣지 않으므로 직접 넣음):
#   import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
#   from _common import BASE, RAW, OUT, LOG, today, rd, write, update_record, source_id, MI_COLS, table_cols, check_len, long_cols, GRADE, sources, YEARS, in_years, require   (쓰는 것만)
import csv, datetime, hashlib, importlib.util, os, re, shlex, sys, unicodedata
from collections import Counter

# 2026-12-21: 01~10이 똑같이 계산하던 경로·날짜. 파일별 경로(REG·GUIDE·하위 폴더 RAW·10의 _분석용 OUT 등)는 각 파일에
# 2026-12-21 이슈 #22: 팀 저장소로 옮기면서 데이터 위치를 실행 인자·환경변수로 받음(원본·결과는 저장소 밖, ml/의 --data와 같은 방식)
#   --data-dir / FITCH_DATA_DIR : 원본데이터\·가공데이터_수집단계초안\ 이 들어 있는 폴더 (필수)
#   --out-dir  / FITCH_OUT_DIR  : 결과 폴더 (없으면 <data-dir>\전처리데이터)
# 경로는 처음 쓸 때(BASE·RAW·OUT·LOG를 가져올 때) 정한다. import만으로는 데이터 폴더를 찾거나 폴더를 만들지 않아서
# require·table_cols 같은 함수는 데이터 없이도 테스트할 수 있다(tests/).
HERE = os.path.dirname(os.path.abspath(__file__))
today = datetime.date.today().isoformat()
# 여러 파일이 같이 쓰는 폴더·파일 이름. PAPERS_DIR은 원본데이터 아래, 나머지는 결과 폴더 아래다
PAPERS_DIR, LOG_DIR, NEO4J_DIR = '논문', '_기록', 'Neo4j용'
RECORD_NAME = os.path.join(LOG_DIR, '전처리_기록.csv')
NEO4J_EVIDENCE = os.path.join(NEO4J_DIR, 'evidence_neo4j.csv')


class CheckError(Exception):
    """전처리 결과가 DB 설계·처리 규칙을 어김. assert와 달리 python -O로 실행해도 검사가 꺼지지 않는다"""


def require(ok, detail=''):
    """ok가 거짓이면 CheckError로 멈춤(전처리 안의 모든 설계·규칙 검사가 이걸 씀)"""
    if not ok:
        raise CheckError(detail)


def _arg(name, argv=None):
    argv = sys.argv if argv is None else argv
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv): return argv[i + 1]
        if a.startswith(name + '='): return a.split('=', 1)[1]
    return None


def psql_command(argv=None):
    """--psql의 접속 명령을 실행할 단어 목록으로 나눔. 없으면 psql(접속 정보는 PG* 환경변수)"""
    return shlex.split(_arg('--psql', argv) or 'psql')


_PATHS = {}
def paths():
    """{'BASE','RAW','OUT','LOG'}: 실행 인자 → 환경변수 순으로 정하고, 결과 기록 폴더(LOG)를 만든다. 한 번만 계산"""
    if _PATHS:
        return _PATHS
    base = _arg('--data-dir') or os.environ.get('FITCH_DATA_DIR')
    if not base:
        raise SystemExit('데이터 폴더를 지정하세요: --data-dir <폴더> 또는 환경변수 FITCH_DATA_DIR (원본데이터·가공데이터_수집단계초안이 들어 있는 폴더)')
    base = os.path.abspath(base)
    raw = os.path.join(base, '원본데이터')
    if not os.path.isdir(raw): raise SystemExit(f'원본데이터 폴더가 없습니다: {raw}')
    out = os.path.abspath(_arg('--out-dir') or os.environ.get('FITCH_OUT_DIR') or os.path.join(base, '전처리데이터'))
    log = os.path.join(out, LOG_DIR)
    os.makedirs(log, exist_ok=True)
    _PATHS.update(BASE=base, RAW=raw, OUT=out, LOG=log)
    return _PATHS


def __getattr__(name):
    """`from _common import OUT`처럼 경로를 가져갈 때만 paths()를 부름(모듈 안에서는 paths()를 직접 씀)"""
    if name in ('BASE', 'RAW', 'OUT', 'LOG'):
        return paths()[name]
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


# 2026-12-21: 열 길이 제한을 파일마다 숫자로 적지 않고 DB 설계 명세의 VARCHAR(n)에서 읽음
#   → 설계가 바뀌면(예: 2026-12-20 name_ko·inci_name·raw_name·product_scope를 TEXT로) 전처리 검사도 저절로 따라감
_spec = importlib.util.spec_from_file_location('schema_spec', os.path.join(HERE, '..', 'db_design', 'schema_spec.py'))   # 같은 저장소 data/pipelines/db_design/
_schema = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_schema)
EVIDENCE_RELATIONS, EVIDENCE_NUMBER_KINDS, EVIDENCE_LABELS = _schema.EVIDENCE_RELATIONS, _schema.EVIDENCE_NUMBER_KINDS, _schema.EVIDENCE_LABELS
EVIDENCE_RANKS = _schema.EVIDENCE_RANKS
SOURCE_VALUES = _schema.SOURCE_VALUES
DB_COLS = {t[0]: [c[0] for c in t[4]] for t in _schema.T}   # {테이블: [DB에 넣는 열]}
def _csv_spec(table, cols):
    """결과 CSV의 열 명세 = DB 설계 열 + CSV에만 있는 열(CSV_ONLY)"""
    after, extra = _schema.CSV_ONLY.get(table, (None, []))
    return [x for c in cols for x in ([c, *extra] if c[0] == after else [c])]
_TABLES = {t[0]: _csv_spec(t[0], t[4]) for t in _schema.T}   # {테이블: [(열, 타입, …)]} — 결과 CSV 기준
COL_LEN = {t[0]: {c[0]: int(m.group(1)) for c in t[4] for m in [re.fullmatch(r'VARCHAR\((\d+)\)', c[1])] if m} for t in _schema.T}   # {테이블: {열: 길이}}
def table_cols(table, with_id=False):
    """결과 CSV 열 목록 = DB 설계 열 순서 그대로(CSV에만 있는 열 포함). 자동 번호(SERIAL) 열은 DB가 매기므로 뺌(with_id=True면 넣음: sources는 02가 번호를 매김)
    2026-12-21: 파일마다 따로 적던 COLS를 설계에서 읽음"""
    return [c[0] for c in _TABLES[table] if with_id or 'SERIAL' not in c[1]]
def long_cols(table, row):
    """설계 길이를 넘는 열: [(열, 설계 길이, 실제 길이)] — 행에 있는 열만 봄"""
    return [(c, n, len(row[c])) for c, n in COL_LEN[table].items() if c in row and len(str(row[c] or '')) > n]
def check_len(table, row):
    """설계 길이를 넘으면 멈춤(넘으면 안 되는 테이블용)"""
    bad = long_cols(table, row); require(not bad, (table, bad, row))
REG_KEY = ('jurisdiction_code', 'list_type', 'ref_no', 'raw_name')   # DB의 중복 방지 기준(schema_spec)과 같은 네 열
def reg_id(row):
    """규제 번호: REG-관할-12자리. 네 열이 같으면 다시 만들어도 같은 번호(PostgreSQL ↔ Neo4j 연결용)
    성분 연결·한도·조건·source_id는 고치거나 밀릴 수 있어 재료에서 뺌. 원문 이름·항목 번호가 바뀌면 번호도 바뀜"""
    require(row['jurisdiction_code'] and row['raw_name'].strip(), ('규제 번호를 만들 값이 비었음', row))
    parts = [re.sub(r'\s+', ' ', unicodedata.normalize('NFC', row[c])).strip() for c in REG_KEY]
    return f"REG-{row['jurisdiction_code']}-{hashlib.sha256(chr(31).join(parts).encode('utf-8')).hexdigest()[:12]}"
# 2026-12-21: 04(수출 실적)·08(그 밖)이 같은 테이블을 나눠 만듦
MI_COLS = table_cols('market_indicators')
# 이용 범위표의 등급 기호 → sources.grade·rules.grade 값(02·06이 같이 씀, 2026-12-21)
GRADE = {'🟢': 'green', '🟡': 'yellow', '🔴': 'red'}
# 2026-12-21: 프로젝트 분석 기간(08 시장 지표). 수출 실적과 논문은 아래에 따로 있다
YEARS = (2023, 2026)
# 수출 실적(04 기초화장품·25 클렌저) 기간. 매달 새 값이 나와 2026-12-29에 2027년까지로 늘림
CUSTOMS_YEARS = (2023, 2027)
# 논문 기간은 DB의 papers.year 제한과 같아야 해서 DB 설계에서 읽는다(2026-12-29에 2027년까지로 늘림)
PAPER_YEARS = _schema.PAPER_YEARS
# ingredients.effect_basis에 적는 값(13이 쓰고 22·검증이 읽음)
PAPER_BASIS, FEW_PAPERS, REFER = '논문 문장 자동 추출', '논문 적음', '_참고'
def in_years(v, years=YEARS):
    """'2024'·'2024-03'·'2024-03-01'·2024의 앞 네 자리 연도가 기간 안인지. 논문은 PAPER_YEARS, 수출 실적은 CUSTOMS_YEARS를 준다"""
    return str(years[0]) <= str(v)[:4] <= str(years[1])
# 관세청 수출 자료를 받은 기간(양 끝 달 포함, 04 기초화장품·25 클렌저가 같이 씀). 새 달을 받으면 끝 달을 고친다.
# 입력에서 구하면 한 달이 모든 나라에서 빠져도 알 수 없어 따로 적는다
# 새로 받은 자료로 확인용 표를 만들 때는 refresh_export_tables.py가 그 자료의 끝 달을 환경변수로 준다
CUSTOMS_LAST_VARIABLE = 'FITCH_CUSTOMS_LAST'
CUSTOMS_PERIOD = ('2023-01', os.environ.get(CUSTOMS_LAST_VARIABLE) or '2026-11')
EXPORT_HS = '3304991000'   # 기초화장품. 수출 실적(04)과 수출 예측(T-07)이 쓰는 HS 코드
CLEANSER_HS = '3401300000'   # 클렌저. '피부세척용' 전체라 몸을 씻는 제품도 들어 있다(25)
CUSTOMS_DIR = '관세청'   # 원본데이터 아래 폴더. 출처표에서도 이 이름으로 찾는다
TARGET_COUNTRIES, ALL_COUNTRIES = '14countries', 'all'   # 대상 14개국 파일 · 전체 국가 통합본
# 처음 모은 파일의 이름. 수출 예측(T-07)도 이 이름으로 읽어, 2027년 값이 들어가도 이름은 그대로 둔다
CUSTOMS_FILE_YEARS = '2023-2026'


def customs_file(hs, part):
    """관세청 자료 파일 이름(02·04·25·검증이 같이 씀). part: TARGET_COUNTRIES · ALL_COUNTRIES"""
    return customs_year_file(hs, f'{CUSTOMS_FILE_YEARS}_{part}')


def customs_year_file(hs, year):
    """관세청 자료의 연도별 파일 이름"""
    return f'customs_{hs}_{year}.csv'


def last_month_text(last):
    """출처 메모에 적는 관세청 자료의 끝 달. 한 해가 다 차지 않았으면 연 합계 주의를 붙인다"""
    year, month = last.split('-')
    text = f'마지막 달 {last}'
    return text if month == '12' else f'{text} · {year}년은 {int(month)}개월치라 연 합계를 다른 해와 비교 금지'


def month_list(first, last):
    """첫 달부터 끝 달까지(양 끝 포함) 'YYYY-MM' 목록"""
    start, end = (int(v[:4]) * 12 + int(v[5:]) - 1 for v in (first, last))
    return [f'{n // 12}-{n % 12 + 1:02d}' for n in range(start, end + 1)]


def check_months(found, targets, period, hint=''):
    """수집 대상 기간의 모든 달이 나라마다 한 번씩 있는지. 아니면 어느 달·나라인지 알리고 멈춘다
    found: 값이 있는 (국가 코드, 'YYYY-MM') 목록. 값이 빈 달은 넣지 않는다
    hint: 빠진 이유를 찾을 곳. 빠진 달을 알리는 문구 뒤에 붙인다"""
    want = month_list(*period)
    count = Counter(found)
    months = {m for _, m in count}
    lost = [m for m in want if m not in months]
    require(not lost, f'모든 국가에서 빠진 달: {lost}{hint}')
    outside = sorted(months - set(want))
    require(not outside, f'수집 대상 기간({period[0]}~{period[1]}) 밖의 달, CUSTOMS_PERIOD 확인: {outside}')
    gaps = [(c, m) for c in sorted(targets) for m in want if (c, m) not in count]
    require(not gaps, f'일부 국가에서 빠진 (국가, 월): {gaps}{hint}')
    twice = sorted(k for k, n in count.items() if n > 1)
    require(not twice, f'겹친 (국가, 월): {twice}')


# 제품 유형 4개와 FastMoss 분류 → 제품 유형(08 판매 비중·17 가격대·29 성분 집계·검증이 같이 씀). 08의 결과 행 순서가 이 순서를 따름
FASTMOSS_TYPES = {'Toners': 'toner', 'Serums & Essences': 'serum', 'Moisturizers & Mists': 'cream', 'Facial Cleansers': 'cleanser'}
FASTMOSS_PRODUCTS = 'fastmoss_2026-11_skincare_products.csv'   # 원본데이터/fastmoss_tiktok/ (08·17·29가 같이 읽음)
# 위 파일의 SHA-256. 17·29는 상품을 원본 행 번호로 적어 두어 파일이 바뀌면 멈춤
FASTMOSS_PRODUCTS_SHA256 = '80897e5fe5450cd9d826f3fabf537f7927b852e7f3ac4750990006c8921ba78f'
PRODUCT_TYPES = ('serum', 'toner', 'cream', 'cleanser')
# FastMoss 상품으로 만든 값의 상태 기준(17 가격대·29 성분 집계가 같이 씀)
MIN_PRODUCTS = 3      # 상품이 이보다 적으면 값을 비움(한 상품의 값이 드러남)
ENOUGH_PRODUCTS = 5   # 이보다 적으면 참고로만 씀
MAX_SHOP_SHARE = 0.5  # 한 상점의 상품이 이 비율을 넘으면 '상점 치우침'
REC_COLS = ['테이블', '원본 파일', '원본 행 수', '결과 행 수', '제외 행 수와 사유', '매칭률', '결측(미확인) 수', '사람 검수 필요 수', '처리 일시']


NEW_RAW_VARIABLE = 'FITCH_NEW_RAW'
def newest(path):
    """새로 받은 원본이 있으면 그 파일의 위치. 환경변수 FITCH_NEW_RAW의 폴더 안에 원본데이터와 같은 경로로 둔다
    refresh_export_tables.py만 쓴다. 환경변수가 없으면 path 그대로"""
    folder = os.environ.get(NEW_RAW_VARIABLE)
    if not folder:
        return path
    full, raw = os.path.abspath(path), paths()['RAW'] + os.sep
    new = os.path.join(folder, full[len(raw):])
    return new if os.path.normcase(full).startswith(os.path.normcase(raw)) and os.path.isfile(new) else path


def rd(path, enc='utf-8-sig'):
    """CSV를 dict 목록으로 읽기"""
    with open(newest(path), encoding=enc, newline='') as f:
        return list(csv.DictReader(f))


def write(path, data, cols, bom=False, **kw):
    """dict 목록을 CSV로 쓰기(bom=True면 엑셀용 BOM). kw는 csv.DictWriter로(예: extrasaction='ignore')"""
    with open(path, 'w', encoding='utf-8-sig' if bom else 'utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, **kw); w.writeheader(); w.writerows(data)


_SOURCES = []
def sources():
    """sources.csv(02가 만듦) 행 목록 — 한 번만 읽어 둠(2026-12-21)"""
    if not _SOURCES: _SOURCES.extend(rd(os.path.join(paths()['OUT'], 'sources.csv'), 'utf-8'))
    return _SOURCES
def source_id(name=None, file=None):
    """sources.csv(02가 만듦)에서 출처 번호 찾기: 이름 앞부분(name) 또는 file_path 일부(file). 딱 하나가 아니면 멈춤
    2026-12-21: 02가 추가 순서대로 번호를 매겨 중간이 늘거나 빠지면 밀리므로 숫자 대신 이걸로"""
    hit = [int(s['source_id']) for s in sources() if (name and s['name'].startswith(name)) or (file and file in s['file_path'])]
    require(len(hit) == 1, ('출처 찾기', name, file, hit))
    return hit[0]


def update_record(table, rec):
    """8장 기록: 전처리_기록.csv에서 같은 테이블 행을 빼고 새 행을 끝에 붙여 다시 씀(테이블별 1행)"""
    path = os.path.join(paths()['OUT'], RECORD_NAME)
    rows = [r for r in rd(path) if r['테이블'] != table] if os.path.exists(path) else []
    write(path, rows + [rec], REC_COLS, bom=True)
