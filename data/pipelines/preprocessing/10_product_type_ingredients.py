# 제품 유형별 성분 집계 — 2026-12-18 · 같은 날 요구사항 v1.9 반영으로 DB 적재 추가
# 출력: 전처리데이터/product_type_ingredients.csv·ingredient_co_use.csv (DB 적재용) + _분석용/ (이름 붙은 보기용 파일)
# 설계 문서: Open Beauty Facts 제품·전성분은 "DB 미적재 · 파일로만 보관 · 필요하면 분석용으로만 사용"
# 원천: 원본데이터/시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz (OBF 전체 덤프, ODbL)
# 규칙:
#   - 전성분(ingredients_text)이 있는 제품만, 바코드(code) 중복 제거
#   - 제품 유형은 원본 categories_tags로만 분류(토너·세럼·크림·클렌저). 얼굴용이 아닌 것(바디·핸드·헤어·눈·입·메이크업·선크림)은 제외
#     두 유형에 걸리면 '여러 유형'으로 검수 목록에 남기고 집계에서 뺌
#   - 성분 이름은 우리 ingredients.csv의 INCI·영문 별칭과 맞춰 ingredient_id로 통일(괄호 안 이름도 시도). 못 맞춘 이름은 집계에서 빼고 목록에 남김
#   - 값 = 그 유형 제품 중 해당 성분이 들어간 제품 비율(%) · 제품 수. 3개 제품 미만 성분은 표본이 작아 뺌
#   - 함께 쓰는 성분에는 'skincare'(스킨케어 전체) 구분을 더 넣음(2026-12-23 사용자 결정): 바디·마스크·선크림을 포함하고 헤어·메이크업·샤워 제품은 뺀 제품에서 5개 이상에 함께 든 쌍
#     카테고리가 없는 제품이 절반이라 제품 이름으로도 헤어·샤워·메이크업 제품을 골라 버리지 않고 'other'로 따로 셈(2026-12-23).
#     둘을 합쳐 5개 이상인 짝을 각각 3개 이상일 때 넣음 → 나누기 전에 있던 짝은 한쪽에는 꼭 남음
#     네 유형의 제품도 들어 있으므로 네 유형 값과 더하지 않음. 유형별 자료가 모자랄 때의 참고용
# 주의(정책 파일): 출처 표기 필수 '© Open Beauty Facts contributors (ODbL), FIT:CH 집계'.
#   같이 쓰였다는 사실은 시너지·안전성 근거가 아님 · 판정 근거로 단독 사용 금지 · 가공 파일을 외부 배포하면 ODbL 동일조건
import csv, collections, gzip, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _product_names import is_other
from _common import BASE, OUT as RESULT, LOG, today, rd, write, update_record, source_id, require

SRC = os.path.join(BASE, '원본데이터', '시장_가격', 'OpenBeautyFacts', 'en.openbeautyfacts.org.products.csv.gz')
OUT = os.path.join(RESULT, '_분석용')   # 이 파일은 분석용 하위 폴더
os.makedirs(OUT, exist_ok=True)
csv.field_size_limit(10**9)
ATTR = '© Open Beauty Facts contributors (ODbL), FIT:CH 집계'
MIN_PRODUCTS = 3
ALL, ALL_MIN = 'skincare', 5   # 수집 단계 집계(obf_build.py, 49,704쌍)와 같은 제품 범위·기준. 아래 두 식도 그대로 옮김
SKINCARE = re.compile(r'face|facial|skin|serum|moistur|cream|lotion|toner|tonic|essence|ampoule|cleans|micellar|mask|eye-contour|eye-cream|sun|spf|exfoli|peel|acne|anti-ag|wrinkle|balm|gel|soin|visage|creme|crème|huidverzorging|skincare|gesicht', re.I)
NOT_SKINCARE = re.compile(r'hair|shampoo|conditioner|makeup|make-up|mascara|lipstick|nail|perfume|parfum|fragrance|deodorant|toothpaste|mouthwash|dental|shower|bath|soap|razor|shaving|baby-wipes|hygiene-feminine|accessories|dentifrice|lip-?stick|foundation|eyeshadow|eyeliner', re.I)
OTHER, ALL_KEEP = 'other', 3   # 제품 이름으로 고르는 헤어·샤워·메이크업 등(_product_names.py)
NOT_COSMETIC = {'4002448047889', '5708048047029', '8436617752667'}   # 아래 EXCL_BARCODE 중 화장품이 아닌 소독제·세제

# ── 성분 사전: ingredients.csv INCI + 영문(ASCII) 별칭 ──
# 2026-12-21: '/'·'-' 앞뒤 공백('CAPRYLIC / CAPRIC TRIGLYCERIDE', 'COCO - GLUCOSIDE')과 이름 앞뒤 따옴표("'1,2-HEXANEDIOL'")
#   때문에 사전 이름과 안 맞아 집계가 덜 셌음 → 사전·전성분 양쪽 모두 같은 규칙으로 없앰
import unicodedata
def mkey(s):
    # 2026-12-21 (80d7209 최종 검토): 악센트를 뗌('Pentylène Glycol'·'Carbômer'), 대괄호는 괄호로('PARFUM [FRAGRANCE]')
    s = ''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn')
    k = re.sub(r'\s+', ' ', re.sub(r'[^A-Z0-9,/\-\.\' ]', ' ', s.upper()))
    return re.sub(r'\s*([/\-])\s*', r'\1', k).strip(" .'")   # 끝 마침표 무시(ALCOHOL DENAT.)
ING = rd(os.path.join(RESULT, 'ingredients.csv'), 'utf-8')
def pg_list(s): return [x.strip().strip('"') for x in re.findall(r'"(?:[^"\\]|\\.)*"|[^,{}]+', (s or '').strip('{}'))]
by = collections.defaultdict(set); info = {}
for r in ING:
    info[r['ingredient_id']] = (r['inci_name'], r['name_ko'])
    names = [r['inci_name']] + [a for a in pg_list(r['aliases']) if a.isascii()]
    for n in names:
        # 2026-12-21 (v43·v44 재검토): 검정콩 'Glycine Max/Soja (Black Soybean)'는 괄호를 지우면 일반 대두('GLYCINE SOJA')가 돼 다른 물질 → 이것만 등록 안 함
        #   (블랙커런트 'Ribes Nigrum (Black Currant)'처럼 괄호가 일반명인 것은 지운 이름도 같은 물질이라 그대로)
        k = '' if re.search(r'\(black soybean\)', n, re.I) else mkey(re.sub(r'\([^)]*\)', ' ', n))
        if k: by[k].add(r['ingredient_id'])
        k2 = mkey(n)
        if k2: by[k2].add(r['ingredient_id'])
# 2026-12-21 (1d0a6ea 독립 검토): 영문 구명칭(kcia_names의 ASCII 이름 — 'C13-14 Isoparaffin', 'Ceramide 3', 'C12-14 Pareth-12')과
#   흔한 표기·철자 변형을 2순위 사전으로 — INCI·별칭 사전(1순위)에 없을 때만 보고, 여기서도 성분 하나일 때만 씀
by2 = collections.defaultdict(set)
for r in ING:
    for n in pg_list(r['kcia_names']):
        if n.isascii() and mkey(n) and mkey(n) not in by: by2[mkey(n)].add(r['ingredient_id'])
ALIAS2 = {'DEIONIZED WATER': 'WATER', 'PURIFIED WATER': 'WATER', 'DEMINERALIZED WATER': 'WATER', 'DISTILLED WATER': 'WATER',
          'COCO GLUCOSIDE': 'COCO-GLUCOSIDE', 'D-PANTHENOL': 'PANTHENOL', 'XANTHAM GUM': 'XANTHAN GUM', 'POLYQUATERNIUM 7': 'POLYQUATERNIUM-7',
          'DIOSDIUM EDTA': 'DISODIUM EDTA', 'PEG-40 HYDROGENATED CASTROL OIL': 'PEG-40 HYDROGENATED CASTOR OIL',
          # 2026-12-22 (3a84531 처음부터 독립 검토): 글리세린의 영국·프랑스('GLYCERINE'·'Glycérine')·포르투갈('GLICERINA')·일본('Concentrated Glycerin') 표기
          'GLYCERINE': 'GLYCERIN', 'GLICERINA': 'GLYCERIN', 'CONCENTRATED GLYCERIN': 'GLYCERIN',
          # 2026-12-22 (13ab3c8 처음부터 독립 검토): 독일어 'GLYZERIN', 이름 순서 오기 'TOCOPHEROL ACETATE', OCR 'HCI'(HCl). VITAMIN E는 토코페롤·토코페릴아세테이트 중 하나로 못 정해 넣지 않음
          'GLYZERIN': 'GLYCERIN', 'TOCOPHEROL ACETATE': 'TOCOPHERYL ACETATE', 'LYSINE HCI': 'LYSINE HCL'}
# 2026-12-22 (13ab3c8 처음부터 독립 검토 → 사용자 결정): 'CI 42090'은 사전에서 청색1호(BRILLIANT BLUE FCF)·청색205호 두 성분에 걸려 연결 못 했음
#   제품 원문이 'CI 42090/BLUE 1'·'CI 42090 (BLUE 1)'·'BLUE 1 (CI 42090)'·'CORANTE AZUL BRILHANTE'로 함께 적어 청색1호 → 제품 집계에서만 청색1호로
CI_PICK = {'CI 42090': 'BRILLIANT BLUE FCF'}
for a, inci in CI_PICK.items():
    ids = by.get(mkey(inci)); require(ids and len(ids) == 1 and ids <= by.get(mkey(a), set()), ('CI_PICK 대상이 그 CI 후보가 아님', a, inci))
    by[mkey(a)] = set(ids)
for a, inci in ALIAS2.items():
    ids = by.get(mkey(inci)); require(ids and len(ids) == 1, ('ALIAS2 대상 INCI가 사전에 하나가 아님', inci))
    require(mkey(a) not in by, ('ALIAS2 이름이 이미 1순위 사전에 있음', a)); by2[mkey(a)] |= ids
# 2026-12-21 (047cb02 재검토): OCR 줄바꿈 하이픈('POLYACRYLA - MIDE', 'DIGLY - CERIN')은 쉼표가 적은 글에서 ' - ' 구분자로 먼저 잘려 버림
#   → 나누기 전에 이어 붙임. 조건: 붙인 낱말이 사전 성분명 낱말이고, 앞뒤 조각이 둘 다 사전 낱말인 경우는 아님('WATER - GLYCERIN'은 그대로)
VOCAB = {w for k in list(by) + list(by2) for w in re.findall(r'[A-Z0-9]+', k)}
def dehyphen(t):
    def j(m):
        a, b = m.group(1), m.group(2)
        return a if (a + b).upper() in VOCAB and not (a.upper() in VOCAB and b.upper() in VOCAB) else m.group(0)   # b는 앞보기라 그대로 뒤에 남음
    # 2026-12-21 (2ff02b7 재검토): 뒤 낱말은 앞보기로 — 'GLYCERIN - DIGLY - CERIN'에서 앞 짝이 'DIGLY'를 먹어 'DIGLY - CERIN'을 못 보던 것
    return re.sub(r'(?<![-\w])([A-Za-z]+) - (?=([A-Za-z]+)\b)', j, t)   # 'GLUCOSIDE-PAR - FUM'처럼 앞 조각이 하이픈에 붙어 있으면 안 붙임
# 2026-12-21 (80d7209 최종 검토): 공백·기호만 다른 표기('12-HEXANEDIOL'·'1.2-Hexanediol'·'POLYSORBATE-80'·'SALICYLICACID'·'Nia cinamide'·'CI77491')
#   → 영숫자만 남긴 키로 3순위. 그 키가 성분 하나만 가리킬 때만, 5자 이상일 때만
def akey(s): return re.sub(r'[^A-Z0-9]', '', mkey(s))
by3 = collections.defaultdict(set)
for k, ids in list(by.items()) + list(by2.items()):
    if len(akey(k)) >= 5: by3[akey(k)] |= ids
def _uniq(c, sec=True):   # sec=False: 2·3순위 사전 안 씀(괄호 속 짧은 식물명 'Carica papaya'가 KCIA 'Carica Papaya'(열매)와 맞던 것)
    ids = by.get(mkey(c)) or (by2.get(mkey(c)) if sec else None) or (by3.get(akey(c)) if sec and len(akey(c)) >= 5 else None)
    return next(iter(ids)) if ids and len(ids) == 1 else None
# 2026-12-20: 전수 점검에서 잘못 연결 약 20회 → 아래 규칙으로 좁힘
#   ① 여러 성분이 마침표로 붙은 긴 글자('AVENE THERMAL SPRING WATER (AVENE AQUA). GLYCERIN. …')는 첫 마침표 앞만 보고,
#      60자 넘는 글자의 괄호 속은 짧은 이름(40자 이하·쉼표 없음)만 씀
#   ② '/'로 쪼개기: 이름 자체에 '/'가 있는 성분(COPOLYMER·CROSSPOLYMER, 'COCO-CAPRYLATE/CAPRATE'처럼 한 단어 '-ATE' 조각)은 쪼개지 않음.
#      첫 조각이 여러 단어인데 아무 성분과도 안 맞으면(이름 중간이 잘린 것) 쪼개지 않음.
#      조각이 서로 다른 성분이면('ETHYLHEXYLGLYCERIN / PHENOXYETHANOL') 맞는 성분을 모두 셈(전에는 첫 조각만)
def _head(t):   # 괄호 밖 첫 '. ' 앞까지('(F.I.L. …)'·'(St. Paul's Wort)' 안 마침표는 무시)
    d = 0
    for i, ch in enumerate(t):
        d += ch == '('; d -= ch == ')' and d > 0
        if ch == '.' and d == 0 and re.match(r'\.\s+["\'\u201c\u201d]?\w', t[i:]): return t[:i]   # '. "Organic …'(따옴표로 시작하는 뒷글)도
    return t
def find(name, seg_min=8):
    name = name.replace('[', '(').replace(']', ')')   # 'PARFUM [FRAGRANCE]'
    # 2026-12-22 (13ab3c8 처음부터 독립 검토): OCR이 'CI'를 'CL'로 읽은 색소 번호('CL 77891'·'CL 16035'), 학명 오기 'HELIANTHUS ANNUS'
    name = re.sub(r'\b[Cc][Ll](?= ?\d{5}\b)', 'CI', name)   # 원문은 대개 'Cl 77891'(소문자 l)
    name = re.sub(r'(?i)\bHELIANTHUS ANNUS\b', 'HELIANTHUS ANNUUS', name)
    hit = _find(name)
    # 2026-12-21 (1d0a6ea 독립 검토): OCR 줄바꿈 하이픈('Pen - tylene Glycol', 'Cer - amide NP') — 그대로 못 찾으면 ' - '를 지워 다시
    if not hit and re.search(r'[A-Za-z] - [A-Za-z]', name): hit = _find(re.sub(r'(?<=[A-Za-z]) - (?=[A-Za-z])', '', name))
    # 쉼표 없이 공백으로만 나열한 전성분('Aqua (Water, Eau) Hexanediol Glycerin …'): 앞에서부터 가장 긴 낱말 묶음이 성분 하나와 맞게
    #   끝까지 남김없이 나뉠 때만 인정(하나라도 안 맞으면 버림 — 엉뚱한 조각 연결 방지)
    if not hit and len(name.split()) >= seg_min: hit = _segment(name)   # 성분 하나 이름은 8낱말 넘는 일이 드묾
    #   (재검토 v14) 쉼표가 거의 없는 전성분(마침표·' - ' 등으로 나눈 것)은 조각이 짧아도 공백 나열일 수 있어 3낱말부터(seg_min=3)
    return hit
# 2026-12-22 (4360e76 5차 재검토): 가장 긴 일치를 먼저 잡을 때 틀리는 두 경우
#   (a) OCR로 같은 낱말이 두 번 찍힌 것('(shea butter butter')의 뒤 낱말이 그 낱말 하나짜리 성분(BUTTER = 유제품 버터)으로 잡힘
#       → 고른 일치가 '바로 앞 낱말과 같은 한 낱말'이면 성분으로 세지 않고 건너뜀('Silica Silica Silylate'처럼 뒤가 더 긴 이름이면 긴 이름이 먼저 잡혀 그대로)
#   (b) 흔히 따로 쓰이는 두 성분 이름을 붙인 복합 원료명('Allantoin Panthenol')이 공백 나열에서 한 성분으로 잡힘
#       → 사전만으로는 가를 수 없음: 낱말마다 사전 성분인 여러 낱말 이름이 46개인데 대부분은 한 성분(ZINC PCA·LANOLIN ALCOHOL·INDIGO CARMINE 등).
#         두 낱말 모두 흔한 단독 성분인 복합 원료만 아래 목록으로 나눔
SEG_SPLIT = {'ALLANTOIN PANTHENOL': ('ALLANTOIN', 'PANTHENOL'), 'ALLANTOIN BIOTIN': ('ALLANTOIN', 'BIOTIN')}
def _segment(name):
    toks = re.findall(r'\([^)]*\)|[^\s()]+', name)
    ids, i = set(), 0
    while i < len(toks):
        for j in range(min(len(toks), i + 8), i, -1):
            c = ' '.join(t for t in toks[i:j] if not t.startswith('('))
            if not c or toks[j - 1].startswith('(') and j - 1 == i: continue
            k = _uniq(c)
            if k and len(mkey(c)) >= 4:
                if j - i == 1 and i and toks[i].lower() == toks[i - 1].lower(): i = j; break   # (a)
                parts = SEG_SPLIT.get(info[k][0])
                ids |= {_uniq(x) for x in parts} if parts else {k}   # (b)
                i = j
                while i < len(toks) and toks[i].startswith('('): i += 1   # 바로 뒤 괄호 병기('(Water, Eau)')는 같은 성분
                break
        else: return set()
    return ids if len(ids) >= 2 else set()
def _find(name):
    # '69594631 - INGREDIENTS : AQUA / WATER' 앞 글자 — 처음 나온 'ingredients …:'까지만, 'ingredients'와 ':' 사이 30자 이내
    #   (전에는 가장 뒤의 'INGREDIENTS AND PACKAGING … CNK:'까지 지워 앞 성분을 잃었음, 047cb02 재검토)
    name = re.sub(r'(?i)^.*?\bingr[eé]dients?\b[^:]{0,30}:\s*', '', name)
    head = _head(name).strip()
    long_ = head != name or len(name) > 60
    parens = re.findall(r'\(([^)]*)\)', head)
    if long_: parens = [x for x in parens if len(x) <= 40 and ',' not in x]
    for n_, c in enumerate([head, re.sub(r'\([^)]*\)', ' ', head)] + parens):
        i = _uniq(c, sec=n_ < 2)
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

from _matching import split_ing, product_types   # 전성분 나누기·제품 유형 판정 (tests/에서 테스트)

# 2026-12-21 (처음부터 독립 검토): 태그만 'toner'·'tonic'이고 실제로는 헤어 제품인 2개 → 사람 확인으로 제외(바코드: 사유)
#   태그·이름 제외어로는 못 거름(이름에 hair가 없음). 한 번도 안 나오면 끝에서 멈춤(원본이 바뀌어 조용히 건너뛰지 않게)
EXCL_BARCODE = {
    '5033102850858': "Bright White Crème Toner Icy White — 전성분 AMMONIA·LAURETH-3·SODIUM LAURETH SULFATE, 모발 탈색 뒤 쓰는 헤어 토너",
    '8680690700408': "Urban Care Biotin & Caffeine — 비오틴·카페인 탈모용 헤어 토닉(태그 'tonic')",
    # 2026-12-21 (1d0a6ea 독립 검토): 크림 태그만 있고 이름·태그로는 못 거르는 것
    '5017634247843': "Bioré 'Anti-boutons' — 전성분 SODIUM LAURETH SULFATE·COCAMIDOPROPYL BETAINE, 세안제(태그는 크림)",
    '8904256000109': "Nivea Cocoa nourish — 바디로션(태그 en:moisturizer 하나뿐)",
    '8901030971921': "Vaseline Intensive Care Cocoa Glow Lotion — 바디로션(태그 moisturizer)",
    # 2026-12-21 (047cb02 재검토): 브랜드로만 알 수 있는 바디·범용 보습제(크림 태그 'moisturizers'만 있음)
    '0019100109940': "Jergens Original Scent Dry Skin Moisturizer — 바디·핸드 로션",
    '0052800482685': "Lubriderm Intense Skin Repair — 바디 로션",
    '5059018145291': "Avon Skin So Soft — 바디 오일(아이소프로필팔미테이트·알코올)",
    '0309047751273': "Minerin Crème — 바셀린·미네랄오일 범용 보습제",
    '9315937063273': "cutan skin moisturizer — 병원용 손·몸 보습제(400ml)",
    # 2026-12-21 (80d7209 최종 검토): 화장품이 아닌 세정제·세제, 바디 태닝
    '4002448047889': "Desinfektion Reiniger — 소독 세정제(젖산·계면활성제·소독제)",
    '5708048047029': "WC REINIGER — 변기 세정제(태그만 face·cleansers)",
    '8436617752667': "Pastilhas para a máquina de loiça — 식기세척기 세제(효소·산소계 표백제)",
    '5060022308176': "St.Tropez one night only — 바디 일회성 셀프 태닝(Mica·산화철)",
}
# 2026-12-21 (80d7209 최종 검토): 태그로 정한 유형이 틀린 것 → 사람이 확인한 유형(바코드: (유형, 사유))
TYPE_FIX = {'4084200772901': ('cleanser', "L'Oréal Hautklar — 전성분 COCO-BETAINE·SODIUM LAURETH SULFATE(2·4번째), 세안제(태그는 크림)")}
fix_seen = set()
excl_seen = set(); n_baby = 0
rows_seen, kinds, all_products = set(), collections.defaultdict(list), []
review_multi, n_with_ing, n_total = [], 0, 0
with gzip.open(SRC, 'rt', encoding='utf-8', errors='replace', newline='') as f:
    for r in csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE):
        n_total += 1
        code = (r.get('code') or '').strip(); text = (r.get('ingredients_text') or '').strip()
        if not code or not text or code in rows_seen: continue
        rows_seen.add(code); n_with_ing += 1
        cats = r.get('categories_tags') or ''
        if code not in NOT_COSMETIC and SKINCARE.search(','.join((cats, r.get('main_category') or '', r.get('product_name') or ''))) and not NOT_SKINCARE.search(cats):
            all_products.append((code, text, (r.get('brands_tags') or r.get('brands_en') or '').split(',')[0].split(':')[-1], r.get('product_name') or ''))
        tags = [t.split(':', 1)[-1].lower() for t in (r.get('categories_tags') or '').split(',') if t]
        hit = product_types(tags, ' | '.join(x for x in (r.get('product_name'), r.get('generic_name')) if x))   # generic_name('Soin mains & ongles', 'Baby moisturiser')도
        if not hit: continue
        if code in EXCL_BARCODE: excl_seen.add(code); continue
        if code in TYPE_FIX: fix_seen.add(code); hit = [TYPE_FIX[code][0]]
        # 2026-12-21 (80d7209 최종 검토): 아기용 브랜드(babylove·babydream 등) — 이름·태그에 baby가 없어도 제외(규칙상 아기용 제외)
        if re.search(r'baby', (r.get('brands_tags') or '') + ' ' + (r.get('brands') or ''), re.I): n_baby += 1; continue
        if len(hit) > 1:
            review_multi.append({'barcode': code, '제품명': (r.get('product_name') or '')[:80], '유형 후보': '/'.join(hit), '사유': '여러 유형 → 집계 제외'}); continue
        kinds[hit[0]].append((code, text, (r.get('countries_tags') or ''), (r.get('brands_tags') or r.get('brands_en') or '').split(',')[0].split(':')[-1], (r.get('product_name') or '')[:80]))

# 2026-12-21 (2ff02b7 재검토 → 사용자 결정): 같은 브랜드·같은 전성분 제품(향만 다른 염소젖 비누 3종 등)은 한 유형에서 한 번만 셈
#   (따로 세면 한 제품군만으로 '제품 3개 이상' 기준을 넘음). 브랜드가 비면 같은 제품인지 알 수 없어 그대로 셈.
#   전성분은 대소문자·기호·공백을 무시하고 비교. 먼저 나온 바코드를 남기고 나머지는 검수 목록에
def _brand(b): return re.sub(r'[^a-z0-9]', '', (b or '').split(',')[0].lower())
def _textkey(t): return re.sub(r'[^A-Z0-9]', '', t.upper())
review_dup = []
# 2026-12-21 (80d7209 4차 재검토): 같은 제품인데 전성분 OCR·브랜드 태그가 조금 달라 자동으로 못 합친 바코드(사람이 원본 확인) — 바코드 → 남길 바코드
#   남길 바코드는 OCR이 깨끗하고 전성분이 더 완전한 쪽(향만 다른 처방은 향까지 적힌 상위 집합 — Swiss Toniq·Garnier 같은 기준)
#   2026-12-22 (6fb5a39 6차 재검토 → 사용자 결정 '추천대로'): Garnier도 향 6개까지 적힌 이탈리아판 433273(OCR 깨끗)을 남김(전에는 기본판 536837)
SAME_PRODUCT = {'3600542433266': '3600542433273',   # Garnier 비타민C 세럼 — 433266은 기본판과 전성분·순서 같고 OCR이 깨짐('SODIUM GLYCERIN'·'HYALURONATE')
                '3600542536837': '3600542433273',   # Garnier 기본판: 이탈리아판보다 향 성분 6개(LINALYL ACETATE·PINENE·CARVONE·레몬·오렌지 껍질 오일 등)만 없고 31성분 순서까지 같음
                '0769915152272': '0769915152203',   # NIOD CAIS3(같은 제품명, 'EAU'·펩타이드 표기만 다르고 남긴 쪽이 DEXTRAN까지 적힌 더 완전한 목록)
                '0772618061000': '0772618075007',   # Cetaphil Gentle Skin Cleanser 옛 처방(OCR 'CEREAL ALCOHOL'·'COCONUT ISETHIONATE') — 새 처방 3499320015431은 다른 전성분이라 따로
                '7891010882983': '7891010255725',   # Neutrogena Hydro Boost Water Gel(매칭 성분 18개 같음, 한쪽은 영·포 병기)
                '3401395376706': '3401396991779', '3701129805008': '3401396991779', '3401573670053': '3401396991779',   # Bioderma Sensibio(=Créaline) H2O — 같은 처방 번호 [BI 446], 성분 10개 같고 순서·OCR만 다름(Créaline TS H2O도 같은 [BI 446])
                # 2026-12-22 (사용자 결정 '같은 브랜드의 같은 제품명 계열에서 향(에센셜 오일·향료)만 다른 처방은 한 번만 셈', 염소젖 비누 3개와 같은 원칙)
                #   Swiss Toniq 세럼 With/Without Essential Oil — 원문 대조: 차이가 에센셜 오일뿐(+OCR 'Sodium, Stearoyl Lactylate')이라 'With'(상위 집합)를 남김
                '7640183490651': '7640183490101',   # Double Stem Cell Repair 11-in-1: With에 CITRUS AURANTIUM AMARA FLOWER OIL만 더 있음
                '7640183490620': '7640183490118',   # Hydration Pro: With에 BERGAMOT PEEL·BOSWELLIA CARTERII·CYMBOPOGON CITRATUS LEAF OIL만 더 있음
                '7640183490637': '7640183490330'}   # Advanced Repair 11-in-1: With에 BITTER ORANGE FLOWER OIL만 더 있음(Without은 'Sodium, Stearoyl Lactylate' OCR)
#   Time Response 11-in-1(7640183490613/0583)은 에센셜 오일 외에 PLUMERIA ALBA FLOWER EXTRACT(꽃 추출물)도 달라 기준에 안 맞아 따로 셈(2026-12-22 사용자 결정 '따로 세기')
#   Cellular Night Repair Miracle(7640183491009)은 원본에 'With' 짝이 없음
#   Nivea creme FR 3414090801329 / MX 7501054500193도 향 알레르겐 외에 SODIUM ANISATE가 달라 Time Response와 같은 기준으로 따로 셈
OCR_TOO = {'3600542433266', '7640183490637'}   # 향 차이에 OCR 깨짐도 겹친 것
FRAGRANCE_ONLY = {'3600542433266', '3600542536837', '7640183490651', '7640183490620', '7640183490637'}
#   같은 제품명이지만 전성분이 다른 것(처방 변경: Kiehl's Ultra Facial Cream 2종, Neutrogena Hydro Boost Aqua Gel 2종, Cetaphil 브라질판·
#   Gentle Skin Cleanser 새 처방, CeraVe 2종)은 따로 셈
same_seen = set()
for typ in list(kinds):
    seen_key, keep = {}, []
    codes = {p_[0] for p_ in kinds[typ]}
    for p_ in kinds[typ]:
        if p_[0] in SAME_PRODUCT and SAME_PRODUCT[p_[0]] in codes:
            same_seen.add(p_[0])
            review_dup.append({'product_type': typ, 'barcode': p_[0], '제품명': p_[4], '같은 제품으로 본 바코드': SAME_PRODUCT[p_[0]], '사유': ('사람 확인: 같은 브랜드·같은 제품명 계열, 향(에센셜 오일·향료)만 다른 처방' + (' + 전성분 OCR 깨짐' if p_[0] in OCR_TOO else '') + ' → 한 번만 셈') if p_[0] in FRAGRANCE_ONLY else '사람 확인: 같은 제품(전성분 OCR만 다름) → 한 번만 셈'})
            continue
        k = (_brand(p_[3]), _textkey(p_[1]))
        if k[0] and k in seen_key:
            review_dup.append({'product_type': typ, 'barcode': p_[0], '제품명': p_[4], '같은 제품으로 본 바코드': seen_key[k], '사유': '같은 브랜드·같은 전성분 → 한 번만 셈'})
            continue
        seen_key.setdefault(k, p_[0]); keep.append(p_)
    kinds[typ] = keep
require(fix_seen == set(TYPE_FIX), ('유형 고칠 바코드가 원본에서 유형 판정되지 않음', set(TYPE_FIX) - fix_seen))
require(same_seen == set(SAME_PRODUCT), ('같은 제품 바코드가 같은 유형에 없음', set(SAME_PRODUCT) - same_seen))
require(excl_seen == set(EXCL_BARCODE), ('제외할 바코드가 원본에서 유형 판정되지 않음', set(EXCL_BARCODE) - excl_seen))

def drop_lot(text):
    """(전성분 글, 공백으로 이은 이름을 나눠 볼 최소 낱말 수). 쉼표가 거의 없으면 끝의 로트 번호를 떼고 3낱말부터 나눔"""
    if text.count(',') >= 2: return text, 8
    return re.sub(r'\s+\d+[A-Za-z]+\d*\s*$', '', text), 3


# ── 집계 ──
agg, unmatched = [], collections.Counter()
prod_ids = collections.defaultdict(list)
summary = []
review_zero = []
for typ in ('toner', 'serum', 'cream', 'cleanser'):
    prods = kinds[typ]; cnt = collections.Counter(); tot_names = matched_names = 0
    keep_p = []
    for p_ in prods:
        code, text = p_[0], p_[1]
        ids = set()
        text, seg_min = drop_lot(text)
        # 2026-12-21 (v28 재검토): 쉼표 없이 공백으로만 이은 전성분 끝의 로트 번호('… PROPYL GALLATE 1463v0')가 공백 나누기를 망침 → 떼고 봄
        for n in split_ing(dehyphen(text)):
            tot_names += 1
            i = find(n, seg_min)
            if i: ids |= i; matched_names += 1
            else: unmatched[(typ, n.upper()[:100])] += 1
        # 2026-12-21 (80d7209 최종 검토): 성분을 하나도 못 맞춘 제품(광고·사용법 글, OCR 깨짐, 사전에 없는 언어 전성분)은 분모에서 뺌 — 검수 목록에
        if not ids:
            review_zero.append({'product_type': typ, 'barcode': code, '제품명': p_[4], '전성분 앞부분': text[:120], '사유': '사전 성분 0개 → 분모 제외'}); continue
        keep_p.append(p_); cnt.update(ids); prod_ids[typ].append(ids)
    kinds[typ] = prods = keep_p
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
# 스킨케어 전체: 이름 연결 규칙과 '같은 제품은 한 번만' 기준은 위와 같음
found = {}
def ids_of(text):
    (text, seg_min), ids = drop_lot(text), set()
    for n in split_ing(dehyphen(text)):
        if (n, seg_min) not in found: found[n, seg_min] = find(n, seg_min) or set()
        ids |= found[n, seg_min]
    return ids
typed = {p[0] for v in kinds.values() for p in v}   # 네 유형으로 정해진 제품은 이름과 상관없이 스킨케어
all_seen, all_codes, n_all, pcs = set(), {p[0] for p in all_products}, collections.Counter(), {ALL: collections.Counter(), OTHER: collections.Counter()}
for code, text, brand, name in all_products:
    k = (_brand(brand), _textkey(text))
    if SAME_PRODUCT.get(code) in all_codes or (k[0] and k in all_seen): continue
    all_seen.add(k)
    ids = ids_of(text)
    if not ids: continue
    kind = OTHER if code not in typed and is_other(name) else ALL
    n_all[kind] += 1; pcs[kind].update(itertools.combinations(sorted(ids), 2))
both = pcs[ALL] + pcs[OTHER]
for kind, pc in pcs.items():
    for (a_, b_), c in sorted(pc.items(), key=lambda x: (-x[1], x[0])):
        if c >= ALL_KEEP and both[a_, b_] >= ALL_MIN:
            db_co.append({'ingredient_a': a_, 'ingredient_b': b_, 'product_type': kind, 'product_count': c, 'share_pct': f'{c / n_all[kind] * 100:.2f}', 'source_id': SRC_ID})
n_co_all, n_co_other = (sum(r['product_type'] == t for r in db_co) for t in (ALL, OTHER))
for r in db_co: require(r['ingredient_a'] < r['ingredient_b'] and 0 <= float(r['share_pct']) <= 100)
require(len({(r['ingredient_a'], r['ingredient_b'], r['product_type']) for r in db_co}) == len(db_co))

write(os.path.join(OUT, 'product_type_ingredients.csv'), agg, list(agg[0]), bom=False)
write(os.path.join(RESULT, 'product_type_ingredients.csv'), db_pti, list(db_pti[0]), bom=False)   # DB 적재용
write(os.path.join(RESULT, 'ingredient_co_use.csv'), db_co, list(db_co[0]), bom=False)                # DB 적재용
write(os.path.join(LOG, 'product_type_ingredients_검수_여러유형.csv'), review_multi, ['barcode', '제품명', '유형 후보', '사유'], bom=True)
write(os.path.join(LOG, 'product_type_ingredients_검수_같은전성분.csv'), review_dup, ['product_type', 'barcode', '제품명', '같은 제품으로 본 바코드', '사유'], bom=True)
write(os.path.join(LOG, 'product_type_ingredients_검수_성분0개.csv'), review_zero, ['product_type', 'barcode', '제품명', '전성분 앞부분', '사유'], bom=True)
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
제외: 얼굴용 아닌 제품(바디·핸드·헤어·눈·입·메이크업·선크림 등), 두 유형 이상에 걸린 제품, 같은 브랜드·같은 전성분 제품과 사람이 확인한 같은 제품 바코드(OCR만 다르거나 같은 제품명 계열에서 향만 다른 처방)의 중복(한 번만 셈), 사전 성분을 하나도 못 맞춘 제품(분모 제외 — 광고 글·다른 언어·띄어쓰기만 있는 OCR 전성분 등, _기록 검수_성분0개), 제품 {MIN_PRODUCTS}개 미만 성분, 사전에 없는 성분명
""" + '\n'.join(f'{t}: 제품 {n} · 성분명 {tn} 중 매칭 {mn} ({mn / tn * 100 if tn else 0:.1f}%)' for t, n, tn, mn in summary) + '\n')

# 8장 기록(분석용 파일도 같은 형식으로 남김)
update_record('product_type_ingredients·ingredient_co_use', {'테이블': 'product_type_ingredients·ingredient_co_use',
    '원본 파일': '원본데이터/시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz',
    '원본 행 수': f'{n_total} (전성분 있음 {n_with_ing})',
    '결과 행 수': f"제품 유형별 {len(agg)} · 함께 쓰는 성분 {len(db_co)} (스킨케어 전체 {n_co_all}쌍 · 제품 {n_all[ALL]} / 헤어·샤워 등 {n_co_other}쌍 · 제품 {n_all[OTHER]} / " + ' · '.join(f'{t} 제품 {n}' for t, n, _, _ in summary) + ')',
    '제외 행 수와 사유': f'얼굴용 아님·4개 유형 아님 · 여러 유형 {len(review_multi)} · 사람 확인 제외(헤어·바디·세제·태닝 등) {len(excl_seen)} · 아기용 브랜드 {n_baby} · 사람 확인 유형 고침 {len(fix_seen)} · 같은 제품(같은 브랜드·같은 전성분, 사람 확인 바코드) {len(review_dup)} · 성분 0개(분모 제외) {len(review_zero)} · 제품 {MIN_PRODUCTS}개 미만 성분',
    '매칭률': ' · '.join(f'{t} {mn / tn * 100 if tn else 0:.1f}%' for t, n, tn, mn in summary) + ' (성분명 기준)',
    '결측(미확인) 수': f'매칭 실패 성분명 {len(unmatched)}종',
    '사람 검수 필요 수': f'여러 유형 {len(review_multi)} · 같은 전성분(한 번만 셈) {len(review_dup)} · 성분 0개(분모 제외) {len(review_zero)}',
    '처리 일시': today})
print('원본', n_total, '전성분 있음', n_with_ing, '여러 유형', len(review_multi), '같은 브랜드·같은 전성분', len(review_dup))
for t, n, tn, mn in summary: print(f'{t}: 제품 {n} · 성분명 {tn} 매칭 {mn} ({mn / tn * 100 if tn else 0:.1f}%)')
print('결과 행', len(agg), '· 함께 쓰는 성분 쌍', len(db_co), f'(스킨케어 전체 {n_co_all}쌍 · 제품 {n_all[ALL]} / 헤어·샤워 등 {n_co_other}쌍 · 제품 {n_all[OTHER]})', '· source_id', SRC_ID)
for t in ('toner', 'serum', 'cream', 'cleanser'):
    print(t, [(a['inci_name'][:22], a['share_pct']) for a in agg if a['product_type'] == t][:10])
