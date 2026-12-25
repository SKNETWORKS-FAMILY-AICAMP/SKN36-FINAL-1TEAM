"""FastMoss 리뷰 정제 → sLLM 분류 입력 (주제 분류는 하지 않는다)

  python -X utf8 18_reviews.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

원본(<데이터 폴더>/코드/리뷰수집_팀원용/결과/담당1~5)은 읽기만 한다. 결과는 <결과 폴더>/리뷰/에 쓴다.
리뷰가 더 모이면 같은 명령을 다시 실행한다. 이미 있는 정답표본(사람이 채우는 파일)은 덮어쓰지 않는다.
"""
import collections
import datetime
import glob
import hashlib
import json
import os
import random
import re
import sys
import unicodedata
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write

START, END = '2024-01-01', '2026-12-22'   # UTC. 종료일을 고정해 나중에 받은 자료가 들어와도 기간이 바뀌지 않게
LOW_RATING = 3                           # 이 점수 이하를 낮은 별점으로 본다
MIN_TEXTS, MIN_PRODUCTS = 30, 3           # 이보다 적으면 데이터 부족
SOURCE = 'FastMoss 틱톡샵 리뷰'             # 집계 표의 source 열
# 정답 표본 200건의 나라별 수(2026-12-23 결정). 담당 4~5번 나라는 본 수집 뒤 따로 뽑는다
QUOTA = {'THA': 45, 'VNM': 40, 'GBR': 40, 'IDN': 30, 'USA': 20, 'SGP': 10, 'DEU': 8, 'FRA': 5, 'ITA': 2}
SEED = 42
# 분석에서 빼는 상품 {상품 ID: 이유}. 원본과 대상상품.csv에는 그대로 있고, 뺀 리뷰는 reviews_excluded.csv에 남긴다
EXCLUDED_PRODUCTS = {
    '1733715098127468497': '얼굴용이 아닌 것으로 보임(손·발·팔꿈치용 요소 크림, 상품명과 리뷰로 판단). 2026-12-23 결정',
    '1734078641751229816': '선크림(SPF 50+ PA+++). 2026-12-23 결정',
    '1731821247753978932': '몸에 쓰는 각질 제거 토너로 보임(팔꿈치·발·겨드랑이에 쓴 후기가 많음, 상품명과 리뷰로 판단). 2026-12-23 결정',
    '1729475675198823032': '얼굴용 클렌저가 아니라 몸·목욕용 오일로 보임(1,000ml, 상품명과 리뷰로 판단). 2026-12-25 결정',
    '1729521050642782317': '토너가 아니라 화장 고정 스프레이. 2026-12-25 결정',
}
# 상품은 남기고 이 글만 분석에서 뺀다 {(리뷰 ID, 상품 ID): 이유}. 뺀 글은 reviews_excluded.csv에 남긴다
EXCLUDED_REVIEWS = {
    ('7603014608097527555', '1729712907749661271'): '세럼 상품에서 피부 보정 크림 옵션을 산 글. 2026-12-25 결정',
    ('7604331520505267990', '1729712907749661271'): '세럼 상품에서 피부 보정 크림 옵션을 산 글. 2026-12-25 결정',
    ('7514258779732215574', '1729502437640149372'): '토너 상품에서 선크림 옵션을 산 글. 2026-12-25 결정',
}
# 제품 유형을 바로잡은 상품 {상품 ID: 제품 유형}. 대상상품.csv는 받을 때 적은 값이라 그대로 둔다
TYPE_FIXES = {
    '1729764099402733765': '세럼',   # 달팽이 점액 98% 젤. 같은 제품(1729466737868967806)이 세럼이라 맞춘다. 2026-12-25 결정
    '1738112310694414139': '세럼',   # 상품명과 가격대 표가 세럼이라 맞춘다. 2026-12-25 결정
}
TOPICS = ['보습', '끈적임·유분', '흡수', '발림·제형', '향', '자극·트러블', '미백·잡티', '주름·탄력',
          '여드름·모공', '세정력', '가격·용량', '용기', '피부결·부드러움', '효과 체감',
          '배송·포장·판매자']

# 틱톡샵 입력 양식 제목. 제목만 지우고 뒤에 쓴 글은 남긴다(Absorption: 처럼 뜻이 있는 제목은 그대로 둠)
HEAD_DROP = ['Manfaat produk', 'Bahan', 'Product benefit', 'Ingredient', 'Lợi ích của sản phẩm', 'Thành phần',
             'ประโยชน์ของสินค้า', 'ส่วนประกอบ', 'ကုန်ပစ္စည်း အကျိုးကျေးဇူး', 'ပါဝင်ပစ္စည်း',
             'Beneficio del producto', 'Ingrediente']
HEAD_SKIN = ['Jenis kulit', 'Skin type', 'Loại da', 'สภาพผิว', 'အသားအရေ အမျိုးအစား', 'Tipo de piel', '肌のタイプ']
SKIN_ONLY_MIN = 12
GARBLED_SHARE = 0.6   # 글자 중 자판을 누른 것이 이 비율 이상이면 의미 없음
SCRIPT_SHARE = 0.3   # 글자 중 그 문자가 이 비율 이상이면 그 언어로 본다
CLEAN_WORDS = 3   # 자판을 누른 글이 섞여도 제대로 된 말이 이만큼 있으면 살린다
SKIN_MAX = 25   # 피부 타입 칸이 이보다 길면 사용 소감이 섞인 것으로 보고 본문에도 남긴다
# 피부 타입 칸에서 이 낱말들만 있으면 피부 타입으로 보고 본문에서 뺀다. '좋아졌다' 같은 다른 말이 있으면 본문에 남긴다
RE_SKIN_WORD = re.compile(
    r'\b(?:oily|dry|normal|natural|sensitive|sensitif|combination|combi|mix(?:ed)?|acne|prone|mature|reddish|redness|skins?|skintone|tone|type|types|all|any|kind|'
    r'light|fair|brown|morena|sawo|formula|and|to|for|the|i|have|of|very|vv|think|pore|'
    r'semua|semuwa|semya|jenis\w*|kulit|kering|berminyak|berjerawat|kombinasi|kusam|dan|dn|flek|mudah|juga|apapun|alltype|'
    r'para|todos?|tipos?|de|piel|cutis|seca|grasa|mixta|'
    r'phù|hợp|phu|hop|với|cho|mọi|moi|loại|loai|tất|cả|da|dạ|dầu|mụn|khô|nhờn|nhạy|cảm|hỗn|thiên|thường|bình|trung|đầu|đen|nhiều|xạm|bth|hh|hhtd|dùng|tuỳ|theo|từng|nào|cũng|cx|sài|đc|dcc|h)\b'
    r'|ใช้ได้ทุกสภาพผิว+|ได้ทุกสภาพผิว|ทุกสภาพผิว|สภาพผิว|ผิวแพ้ง่าย|แพ้ง่าย|ผิว|มัน|แห้ง|ผสม|สิว|สองสี|และ|มี|ริ้วรอย|ตามวัย|มาก|ค่ะ|敏感肌|乾燥肌|脂性肌|混合肌|インナードライ', re.I)


def _head(names):
    return re.compile(r'^[ \t]*(?:' + '|'.join(map(re.escape, names)) + r')[ \t]*[:：][ \t]*(.*)$', re.M | re.I)


RE_DROP, RE_SKIN = _head(HEAD_DROP), _head(HEAD_SKIN)
# 'fine line: …'처럼 주름·제품군을 말하는 line은 메신저 이름이 아니다
NOT_LINE = ''.join(f'(?<!{w}[ -])' for w in ('fine', 'smile', 'laugh', 'frown', 'expression', 'wrinkle', 'bottom', 'product'))


SEP = r'[ .\u00a0\u2010-\u2014-]'   # 전화번호 숫자 사이의 기호. 긴 줄표(–)와 줄바꿈 없는 공백도 본다
# 전화번호로 보지 않는 숫자. 날짜는 2020년대만, 금액은 '150.000 200.000'처럼 백 단위로 끝나는 값이 이어질 때만 인정한다
DATE = r'(?:202\d(?P<ymd>[.-])(?:0?[1-9]|1[0-2])(?P=ymd)(?:0?[1-9]|[12]\d|3[01])|(?:0?[1-9]|[12]\d|3[01])(?P<dmy>[.-])(?:0?[1-9]|1[0-2])(?P=dmy)202\d)(?![.-]?\d)'
AMOUNT = r'[1-9]\d{0,2}\.(?:\d{3}\.)?\d00(?![.]?\d)'
RE_PHONE = re.compile(rf'(?<!\d)(?:(?P<keep>{DATE}|{AMOUNT}(?:\s?[ ~\u2013-]\s?{AMOUNT})+)|\+?\d(?:{SEP}?\d){{8,14}}(?!\d))')   # 전화번호는 15자리까지. 더 길면 '100000…점' 같은 표현이다
# 싱가포르 번호는 8자리라 다른 숫자와 헷갈린다. 싱가포르 리뷰이거나 앞에 연락 낱말이 있을 때만 가린다
PHONE8 = rf'[689]\d{{3}}{SEP}?\d{{4}}(?!\d)'
RE_PHONE8_SGP = re.compile(r'(?<!\d)' + PHONE8)
RE_PHONE8_WORD = re.compile(r'(?<![A-Za-z])((?:whats\s?app|wa|call|sms|tel|telp|phone|mobile|contact|hotline|hp)(?![A-Za-z])[^\d\n]{0,15})' + PHONE8, re.I)


def _number(m):
    """전화번호는 가리고, 날짜·금액과 같은 숫자만 반복한 글(태국어 웃음 5555…)은 남긴다"""
    return m.group() if m['keep'] or len(set(re.findall(r'\d', m.group()))) == 1 else '[번호]'


RE_MASK = [(re.compile(r'(?:https?://|www\.)\S+', re.I), '[링크]'),
           # http 없이 쓴 주소. '/'가 있을 때만 가린다('nhanh.shop tư vấn'은 띄어쓰기를 빠뜨린 문장)
           (re.compile(r'(?<![\w@.-])(?:[a-z0-9-]+\.)+(?:com|net|org|ly|me|gl|ee|id|co|vn|th|shop)/\S+', re.I), '[링크]'),
           (re.compile(r'[\w.+-]+[@＠][\w-]+\.[\w.]+'), '[이메일]'),
           (re.compile(r'(?<![A-Za-z0-9._%+-])[@＠][\w.]{3,}'), '[계정]'),   # 태국어처럼 띄어 쓰지 않는 글자 바로 뒤도 찾는다
           # tiktok은 'tiktok: great'처럼 문장이 이어지기 쉬워 넣지 않는다
           (re.compile(r'(?<![A-Za-z])' + NOT_LINE + r'(?:line|zalo|whatsapp|telegram|instagram|facebook|fb|kakao(?:talk)?|wechat|viber|ig|id|ไลน์|ไอดี)'
                       r'\s*(?:id)?\s*[:：]\s*[A-Za-z0-9][\w.-]{3,}', re.I), '[계정]'),
           (re.compile(r'(?<![A-Za-z])(?:line|zalo|whatsapp|telegram|ig)\s*id\s+[A-Za-z0-9][\w.-]{3,}', re.I), '[계정]'),   # 콜론 없이 쓴 ID
           # 괄호는 지역번호 자리에서만 본다('18008098 (0d)'의 요금 표시를 번호로 잇지 않게)
           (re.compile(r'(?<!\d)(?:\+?\d{1,3}[ .-]?)?\(\d{1,4}\)[ .-]?\d(?:[ .-]?\d){5,11}(?!\d)'), '[번호]'),
           (RE_PHONE, _number),
           (RE_PHONE8_WORD, r'\1[번호]')]


def only_skin_type(value):
    """피부 타입 낱말이나 자판을 누른 글자만 있으면 True"""
    rest = re.findall(r'[^\W\d_]+', RE_SKIN_WORD.sub(' ', value))
    return all(_garbled(w) for w in rest)


def _mask_plain(text, words, country):
    for rx, to in RE_MASK:
        text = rx.sub(to, text)
    if country == 'SGP':
        text = RE_PHONE8_SGP.sub('[번호]', text)
    for w in words:
        text = text.replace(w, '[이름]')
    return text


def mask(text, words=(), country=''):
    """연락처를 가린다. 이름처럼 규칙으로 찾을 수 없는 말은 words(개인정보_직접가림.csv)로 받는다.
    URL 인코딩(user%40a.com)을 풀었을 때 가릴 것이 나오면 푼 글을 가려서 쓰고, 아니면 글을 그대로 둔다"""
    plain = text
    for _ in range(3):   # 두 번 넘게 인코딩한 글(%2540)까지 푼다
        plain = urllib.parse.unquote(plain)
    if plain != text:
        masked = _mask_plain(plain, words, country)
        if masked != plain:
            return masked
    return _mask_plain(text, words, country)


def text_hash(text):
    """분류할 때 읽은 글과 지금 글이 같은지 20번에서 확인하는 값"""
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def text_key(text):
    """대소문자·기호·띄어쓰기만 다른 글을 같은 글로 보는 값. 태국어처럼 결합 글자를 쓰는 말의 모음은 남긴다"""
    return ''.join(c for c in text.casefold() if unicodedata.category(c)[0] in 'LMN')


def gold_keys(gold):
    return {text_key(t) for t in gold.values()}


def use_of(review_id, text, gold, keys=None):
    """eval: 시험 전용 / classify_only: 분류는 하되 시험 글과 똑같아 학습 금지 / classify. gold: {리뷰 ID: 본문}
    keys: gold_keys(gold)를 미리 구한 값. 리뷰마다 부를 때는 넘겨서 다시 계산하지 않는다"""
    if review_id in gold:
        return 'eval'
    return 'classify_only' if text_key(text) in (gold_keys(gold) if keys is None else keys) else 'classify'


def clean_text(raw, words=(), country=''):
    """(정리한 본문, 피부 타입). '건성' 같은 피부 타입이 불만으로 읽히지 않게 따로 뺀다"""
    t = unicodedata.normalize('NFC', raw or '').replace('\r', '\n')
    skins = []

    def skin(m):
        v = m.group(1).strip()
        skins.append(v)
        return v if len(v) > SKIN_MAX or not only_skin_type(v) else ''
    t = RE_SKIN.sub(skin, t)
    t = RE_DROP.sub(lambda m: m.group(1), t)
    t = mask(t, words, country)
    t = '\n'.join(x for x in (re.sub(r'\s+', ' ', s).strip() for s in t.split('\n')) if x)
    if not t:   # 피부 타입만 쓴 글: 길면 본문으로 되돌린다
        t = mask('\n'.join(s for s in skins if len(s) >= SKIN_ONLY_MIN), words, country)
    return t, mask(' / '.join(s for s in skins if s), words, country)


def _garbled(token):
    s = ''.join(c for c in unicodedata.normalize('NFD', token.lower()) if not unicodedata.combining(c))
    s = re.sub(r'(.)\1+', r'\1', s)   # 'lắmmmmm'처럼 늘여 쓴 말은 의미 있는 말로 본다
    return bool(re.search(r'[bcdfghjklmnpqrstvwxz]{7,}', s) or re.search(r'([a-z]{2,4})\1{3,}', s))


def status_of(raw, text):
    """본문 없음 / 의미 없음(글자 없음·자판 누르기) / 분석 가능"""
    if not (raw or '').strip():
        return '본문 없음'
    letters = [c for c in text if unicodedata.category(c)[0] == 'L' or '\u0e30' <= c <= '\u0e4e']   # 태국어 모음(ดี = 좋아요)도 센다
    if len(letters) < 2:
        return '의미 없음'
    words = re.findall(r'[^\W\d_]+', text)
    clean = [w for w in words if len(w) >= 2 and not _garbled(w)]
    if len(clean) < CLEAN_WORDS and sum(len(w) for w in words if _garbled(w)) >= GARBLED_SHARE * sum(map(len, words)):
        return '의미 없음'
    return '분석 가능'


SCRIPTS = [('my', r'[\u1000-\u109f]'), ('th', r'[\u0e00-\u0e7f]'), ('ja', r'[\u3040-\u30ff]'), ('ko', r'[\uac00-\ud7a3]'),
           ('zh', r'[\u4e00-\u9fff]'), ('ru', r'[\u0400-\u04ff]'), ('ar', r'[\u0600-\u06ff]')]
VI = r'[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]'
WORDS = {
    'en': 'the and is it this my i for very good love product skin was have of to',
    'id': 'yang dan ini di nya sudah saya aku bagus kulit wajah banget tidak dengan cocok untuk',
    'es': 'el la que de muy es y piel producto me excelente bueno buena gracias para una los',
    'fr': 'le la est et très je les bien peau produit une pour pas des ce sur',
    'de': 'und ist die das ich sehr der nicht haut gut mit ein es auf produkt',
    'it': 'il la è e di che molto pelle prodotto una per mi non lo ho consiglio',
    'tl': 'ang ng sa na ko siya maganda po talaga naman yung mga salamat ito pa',
}
WORDS = {k: set(v.split()) for k, v in WORDS.items()}


def language_of(text, country=''):
    """글자 모양과 자주 쓰는 단어로 추정. 짧아서 알 수 없으면 '미확인'"""
    for code, rx in SCRIPTS:
        n = len(re.findall(rx, text))
        if n and n >= SCRIPT_SHARE * sum(c.isalpha() or unicodedata.combining(c) > 0 or '\u0e00' <= c <= '\u109f' for c in text):
            return code
    if re.search(VI, text.lower()):
        return 'vi'
    words = re.findall(r'[^\W\d_]+', text.lower())
    score = sorted(((sum(w in v for w in words), k) for k, v in WORDS.items()), reverse=True)
    best = score[0][1] if score[0][0] and score[0][0] > score[1][0] else '미확인'
    return 'ms' if best == 'id' and country == 'MYS' else best   # 말레이어는 인도네시아어와 단어가 겹쳐 판매 나라로 나눔


def load_raw(folder, products):
    """담당 폴더의 리뷰를 (리뷰 ID, 상품 ID)로 합친다. 겹치면 나중에 받은 것을 남긴다"""
    best, n = {}, 0
    for f in sorted(glob.glob(os.path.join(folder, '담당*', '*', '*.json'))):
        with open(f, encoding='utf-8') as fh:
            d = json.load(fh)
        pid = str(d['product_id'])
        require(pid in products and products[pid]['country'] == d['country'], ('대상상품.csv와 맞지 않음', f))
        for pg in d['pages'].values():
            for r in pg['reviews']:
                n += 1
                key = (str(r['review_id']), pid)
                if key not in best or best[key][1] < pg['at']:
                    best[key] = (r, pg['at'])
    return best, n


def fix_types(products):
    """TYPE_FIXES에 적은 상품의 제품 유형을 바꾼다"""
    for pid, kind in TYPE_FIXES.items():
        if pid in products:
            products[pid] = {**products[pid], 'product_type': kind}


def is_excluded(r):
    return r['product_id'] in EXCLUDED_PRODUCTS or (r['review_id'], r['product_id']) in EXCLUDED_REVIEWS


def utc(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).strftime('%Y-%m-%d')


def by_country_type(rows):
    """[((나라, 제품 유형), 리뷰 목록)]. 나라마다 '전체'가 따로 있다. 20·21번도 쓴다"""
    groups = collections.defaultdict(list)
    for r in rows:
        groups[(r['country'], '전체')].append(r)
        groups[(r['country'], r['product_type'])].append(r)
    return sorted(groups.items())


def lack_reasons(texts, products):
    """'데이터 부족'인 이유. 충분하면 빈 목록"""
    return [w for w, bad in ((f'글 {MIN_TEXTS}건 미만', texts < MIN_TEXTS), (f'상품 {MIN_PRODUCTS}개 미만', products < MIN_PRODUCTS)) if bad]


def group_summary(rows, label):
    out = []
    for (c, t), g in by_country_type(rows):
        ok = [r for r in g if r['text_status'] == '분석 가능']
        shops = collections.Counter(r['shop_name'] for r in ok)
        prods = len({r['product_id'] for r in ok})
        lack = lack_reasons(len(ok), prods)
        out.append({'country': c, 'product_type': t, 'reviews': len(g), 'usable_texts': len(ok), 'products': prods,
                    'top_shop_pct': round(100 * max(shops.values()) / len(ok), 1) if ok else '',
                    'low_rating': sum(int(r['rating']) <= LOW_RATING for r in g), 'low_rating_texts': sum(int(r['rating']) <= LOW_RATING for r in ok),
                    'first_date': min(r['review_date'] for r in g), 'last_date': max(r['review_date'] for r in g),
                    'data_status': '데이터 부족' if lack else '사용 가능', 'reason': ' · '.join(lack), 'stage': label})
    return out


def pick_sample(ok):
    """정답 표본. 나라별 수(QUOTA) 안에서 3점 이하를 절반까지 먼저 뽑고 나머지는 무작위로 채운다"""
    rng = random.Random(SEED)
    ok = sorted(ok, key=lambda r: (r['review_id'], r['product_id']))
    picked = []
    for country, want in QUOTA.items():
        pool = [r for r in ok if r['country'] == country]
        low = [r for r in pool if int(r['rating']) <= LOW_RATING]
        first = rng.sample(low, min(want // 2, len(low)))
        used = {r['review_id'] for r in first}
        rest = [r for r in pool if r['review_id'] not in used]
        picked += [(r, '3점 이하') for r in first]
        picked += [(r, '무작위') for r in rng.sample(rest, min(want - len(first), len(rest)))]
    return picked


def main():
    p = paths()
    src = os.path.join(p['BASE'], '코드', '리뷰수집_팀원용')
    out = os.path.join(p['OUT'], '리뷰')
    started = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    products = {r['product_id']: r for r in rd(os.path.join(src, '대상상품.csv'))}
    fix_types(products)
    raw, n_raw = load_raw(os.path.join(src, '결과'), products)
    require(raw, '리뷰가 없습니다')
    os.makedirs(out, exist_ok=True)

    # 사람이 읽고 찾은 이름. 이름이 저장소에 남지 않게 코드가 아니라 결과 폴더의 파일에 둔다
    names, name_path = collections.defaultdict(list), os.path.join(out, '개인정보_직접가림.csv')
    # 없는 채로 돌리면 이름이 sLLM 입력에 그대로 나가므로 멈춘다
    require(os.path.exists(name_path), f'{name_path}이 없습니다. 기존 결과 폴더에서 복사하세요. 처음이면 제목 줄(review_id,가릴 말)만 있는 파일을 만들고 결과의 이름을 직접 확인하세요')
    with open(name_path, encoding='utf-8-sig') as f:
        filled = f.read().strip()
    require(filled, f'{name_path}이 빈 파일입니다. 기존 결과 폴더에서 다시 복사하세요')
    to_hide = rd(name_path)
    if not to_hide:
        print(f'주의: 가릴 이름이 0개입니다. 이름이 결과에 그대로 남을 수 있으니 {name_path}을 확인하세요')
    for r in to_hide:
        names[r['review_id'].lstrip('R')].append(r['가릴 말'])
    rows, outside = [], 0
    for (rid, pid), (r, at) in sorted(raw.items()):
        day = utc(r['review_timestamp_ms'] / 1000)
        if not START <= day <= END:
            outside += 1
            continue
        q = products[pid]
        text, skin = clean_text(r['review_text'], names[rid], q['country'])
        rows.append({'review_id': rid, 'product_id': pid, 'country': q['country'], 'product_type': q['product_type'],
                     'shop_name': q['shop_name'], 'sku': mask(re.sub(r'^Item:\s*', '', r.get('sku_variant_text') or ''), names[rid], q['country']),
                     'rating': r['rating'], 'review_date': day, 'language': language_of(text, q['country']) if text else '', 'skin_type_text': skin,
                     'text_status': status_of(r['review_text'], text), 'text_clean': text, 'text_original': mask(r['review_text'] or '', names[rid], q['country']),
                     'collected_at': utc(at)})
    cols = list(rows[0])
    dropped = [r for r in rows if is_excluded(r)]
    rows = [r for r in rows if not is_excluded(r)]
    dropped_products = sum(r['product_id'] in EXCLUDED_PRODUCTS for r in dropped)
    ok = [r for r in rows if r['text_status'] == '분석 가능']
    write(os.path.join(out, 'reviews_clean.csv'), rows, cols)
    write(os.path.join(out, 'reviews_excluded.csv'), dropped, cols)
    write(os.path.join(out, '제외상품.csv'), [{'product_id': i, 'country': products[i]['country'], 'product_type': products[i]['product_type'],
                                           'title': products[i]['title'], '이유': why, '뺀 리뷰': sum(r['product_id'] == i for r in dropped),
                                           '뺀 글(분석 가능)': sum(r['product_id'] == i and r['text_status'] == '분석 가능' for r in dropped)}
                                          for i, why in EXCLUDED_PRODUCTS.items() if i in products],
          ['product_id', 'country', 'product_type', 'title', '이유', '뺀 리뷰', '뺀 글(분석 가능)'], bom=True)

    # 별점은 넣지 않는다: 별점과 문장 감성을 같은 것으로 보지 않기 위해서다. 정답표본에 든 리뷰는 학습에 쓰지 않도록 표시
    gold_path = os.path.join(out, '정답표본_200건.csv')
    if os.path.exists(gold_path):
        gold, kept = rd(gold_path), True
    else:
        kept = False
        gold = [{'번호': i, 'review_id': 'R' + r['review_id'], '나라': r['country'], '제품 유형': r['product_type'], '언어': r['language'],
                 '뽑은 기준': why, '본문': r['text_clean'], '한국어 뜻': '', '만족 주제': '', '불만 주제': '', '아직 사용 전(O)': '', '메모': ''}
                for i, (r, why) in enumerate(pick_sample(ok), 1)]
        write(gold_path, gold, list(gold[0]), bom=True)
        print('주의: 정답표본을 새로 뽑았습니다. 기존 표본이 있으면 복사한 뒤 다시 실행하세요(전에 시험용이던 글이 학습용이 될 수 있음)')
    gold_text = {g['review_id'][1:]: g['본문'] for g in gold}
    moved = [r['review_id'] for r in rows if r['review_id'] in gold_text and gold_text[r['review_id']].split() != r['text_clean'].split()]
    if moved:
        print(f'주의: 정답표본의 글이 바뀌었습니다. 정답을 다시 확인하세요: {moved}')
    keys = gold_keys(gold_text)
    with open(os.path.join(out, 'sllm_review_input.jsonl'), 'w', encoding='utf-8', newline='\n') as f:
        for r in ok:
            f.write(json.dumps({'review_id': r['review_id'], 'product_type': r['product_type'], 'language': r['language'],
                                'text': r['text_clean'], 'use': use_of(r['review_id'], r['text_clean'], gold_text, keys)}, ensure_ascii=False) + '\n')

    summary = group_summary(rows, '중간 결과')
    write(os.path.join(out, 'review_summary.csv'), summary, list(summary[0]), bom=True)
    count = collections.Counter(r['text_status'] for r in rows)
    log = {'읽은 시각': started, '기간(UTC)': f'{START}~{END}', '받은 행': n_raw, '중복 제외': n_raw - len(raw), '기간 밖 제외': outside, '상품 제외': dropped_products, '글 제외': len(dropped) - dropped_products,
           '남은 리뷰': len(rows), '본문 없음': count['본문 없음'], '의미 없음': count['의미 없음'], '분석 가능': len(ok), '이름 가림 목록': len(to_hide),
           '정답표본': f"{len(gold)}건 ({'기존 파일 유지' if kept else '새로 만듦'})"}
    hist = os.path.join(out, '처리기록.csv')
    write(hist, (rd(hist) if os.path.exists(hist) else []) + [log], list(log), bom=True)
    require(len(rows) == len({(r['review_id'], r['product_id']) for r in rows}), '중복이 남음')
    require(sum(count.values()) == len(rows) and n_raw == (n_raw - len(raw)) + outside + len(dropped) + len(rows), '건수가 맞지 않음')
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
