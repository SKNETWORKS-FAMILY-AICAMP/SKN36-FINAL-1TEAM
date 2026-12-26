"""파일·경로·실행 순서와 상관없는 순수 함수 모음 (이름 정리·라이선스 판별·정규식 감싸기·전성분 나누기).
전처리 스크립트(이름이 숫자로 시작해 import할 수 없음)에 있던 함수를 그대로 옮겨, tests/에서 데이터 없이 테스트한다.
쓰는 곳: 03_ingredients(clean·split_names), 05_regulations(cas_ok·asean_members·semicolon_pieces), 06_rules(group_rx), 07_papers(lic_norm·paper_id·merge_key),
      10_product_type_ingredients(split_ing·product_types), 11_ingredient_aliases(everyday_variants·name_key·pg_list)
"""
import re
import hashlib
import html
import unicodedata
from collections import Counter
from urllib.parse import quote


# ── 03 성분: 이름 정리·동의어 나누기 ──
FULLWIDTH = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
FULLWIDTH[0x3000] = 0x20
def clean(s):
    """앞뒤 공백·탭·줄바꿈·특수 공백 정리, 전각 영숫자·기호 → 반각 (한글은 그대로)"""
    s = (s or '').translate(FULLWIDTH)
    s = re.sub(r'\(cid:\d+\)', ' ', s)   # 2026-12-18: PDF 추출 깨짐 흔적
    s = re.sub(r'[\s\u00a0\u202f\u2007\u200b]+', ' ', s)
    return s.strip()

def split_names(s):
    """동의어·구명칭 나누기: 쉼표·줄바꿈 기준, 숫자 사이 쉼표(1,2-헥산다이올)는 이름의 일부라 나누지 않음
    2026-12-18: 한쪽만 숫자인 쉼표('Basic Red 76,CI 12245')는 나누고,
    위치 표시 'N,N-'·'N,N'-'(앞뒤 한 글자 + 하이픈)는 이름의 일부라 나누지 않음. 공백 뒤 줄바꿈(' \\n')은 칸 안 줄넘김이라 공백으로 이음"""
    s = re.sub(r' +[\r\n]+', ' ', s or '')
    parts, last = [], 0
    for m in re.finditer(r',|[\r\n]+', s):
        if m.group() == ',':
            pre, post = s[:m.start()], s[m.end():]
            if re.search(r'\d$', pre) and re.match(r'\d', post): continue
            if re.search(r'(?<![A-Za-z])[A-Za-z]$', pre) and re.match(r"[A-Za-z]['’′]?-", post): continue
        parts.append(s[last:m.start()]); last = m.end()
    parts.append(s[last:])
    return [p for p in (clean(x) for x in parts) if p]


# ── 06 규칙: 그룹 INCI 정규식 감싸기 ──
# 2026-12-18: 팀 정의 정규식이 앞뒤 경계 없이 부분일치해서 다른 물질이 그룹에 묶임
#   (THIOGLYCOLIC ACID→AHA, DI-T-BUTYLHYDROQUINONE→HYDROQUINONE, ACETYLSALICYLIC ACID→BHA, NICOTINAMIDE MONONUCLEOTIDE→NIACINAMIDE 등)
#   → 앞뒤가 영문자가 아닐 때만 일치하도록 감쌈(숫자·하이픈·공백·끝은 허용). PEPTIDE는 계열 부분일치가 의도라 그대로.
#   그룹별 제외어: 단어 경계로도 안 걸러지는 효소·뉴클레오타이드·고분자·발효 혼합물(/)
# 2026-12-20: 식약처 정의로 다른 물질·혼합물 확인 → 제외
#   NIACINAMIDE: 나이아신아마이드리보사이드클로라이드(CAS 23111-00-4)·비타민 8종 혼합물(/) · VITE: 토코페롤/밀폴리펩타이드·PICHIA…/…TOCOPHEROL 발효 여과물(/)
#   UV_MINERAL: 알루미늄징크옥사이드(다른 무기산화물) · PEPTIDE: 카멜리나 올레오솜·페디오코쿠스 발효 여과물. PHA 갈락토오스는 팀 그룹 표에 직접 적힌 것이라 그대로
GROUP_EXCL = {'AHA': 'POLYMER', 'PHA': 'DEHYDROGENASE', 'NIACINAMIDE': 'NUCLEOTIDE|RIBOSIDE|/', 'PH_ADJ_BASE': '/',
              'VITE': '/', 'UV_MINERAL': 'ALUMINUM ZINC OXIDE', 'PEPTIDE': 'OLEOSOME|FERMENT',
              # 2026-12-20: 정유 그룹이 티트리 잎수·잎가루·잎추출물, 'LEAF OIL FERMENT FILTRATE' 같은 발효물까지 잡음 → 정유가 아닌 형태 제외
              'ESSENTIAL_OIL': 'FERMENT|FILTRATE|EXTRACT|WATER|POWDER'}
def group_rx(gid, rx):
    if gid == 'PEPTIDE': return f"^(?!.*(?:{GROUP_EXCL[gid]})).*(?:{rx})"   # 계열 부분일치는 그대로, 제외어만
    core = f'(?<![A-Z])(?:{rx})(?![A-Z])'
    return f"^(?!.*(?:{GROUP_EXCL[gid]})).*{core}" if gid in GROUP_EXCL else core


# ── 07 논문·12 근거 문장: 글자 꾸밈 태그(<i>·<sup> 등) ──
INLINE_TAG = re.compile(r'</?(?:i|b|em|strong|u|sc|sub|sup)>', re.I)


# ── 07 논문: 라이선스 표기 정규화 ──
def lic_norm(s):
    t = (s or '').lower()
    if re.search(r'\bnc\b|non-?commercial|-nc|by-nc|\bnd\b|no-?deriv|by-nd|-sa\b|sharealike', t): return 'NC/ND/SA'
    if 'publicdomain/zero' in t or re.search(r'\bcc0\b', t): return 'CC0'
    if re.search(r'licenses/by/|\bcc[ -]?by\b|creative commons attribution', t): return 'CC BY'
    return ''


# ── 10 제품 유형 집계: 전성분 글자 나누기 ──
def split_ing(text):
    t = html.unescape(text or '')                          # '&lt;'·'&gt;' HTML 글자가 성분명처럼 남던 것
    t = re.sub(r'(?i)^\s*(ingredients?|inci|composition)\s*[:：]\s*', '', t)
    t = re.sub(r'(?i)\bmay contain\b.*$', '', t)            # '+/- 함유 가능' 색소 목록은 실제 배합 아님
    out, depth, cur = [], 0, ''
    for i, ch in enumerate(t):
        if ch in '([': depth += 1
        elif ch in ')]': depth = max(0, depth - 1)
        # 2026-12-21: 가운뎃점('AQUA · GLYCERIN · …')도 구분자 — 전에는 한 덩어리로 남아 통째 매칭 실패
        if ch in ',;•·' and depth == 0 and not (ch in ',·' and cur[-1:].isdigit() and i + 1 < len(t) and t[i + 1].isdigit()):
            out.append(cur); cur = ''   # 1,2-HEXANEDIOL 같은 숫자 사이 쉼표·가운뎃점은 이름의 일부
        else: cur += ch
    # 2026-12-21 (80d7209 최종 검토): 닫히지 않은 괄호('CL 77891 (TITANIUM DIOXIDE, BHT, …')면 그 뒤가 한 덩어리 → 괄호 무시하고 구분자로 나눔
    if depth > 0 and re.search(r'[,;•·]', cur): out += re.split(r'[,;•·]', cur)
    else: out.append(cur)
    # 2026-12-21 (1d0a6ea 독립 검토): 쉼표 대신 ' - '·' & '·'(and)'·'. '·'⚫'로 나열한 전성분('Water. Glycerin. Copper Tripeptide-1. …',
    #   'AQUA - GLYCERIN - …')은 한 덩어리로 남아 첫 성분만 맞거나 통째 실패 → 쉼표로 나뉜 조각이 3개 미만일 때만 이 구분자로도 나눔
    #   (쉼표 목록 안의 'Pen - tylene Glycol' 같은 줄바꿈 하이픈은 10번 find에서 하이픈을 지워 다시 찾음)
    #   (047cb02 재검토) '. ' 뒤가 숫자여도 나눔('SHEA BUTTER. 1,2-HEXANEDIOL') · 'POLYACRYLA - MIDE' 같은 줄바꿈 하이픈은 10번이 나누기 전에 이어 붙임
    if len([x for x in out if x.strip()]) < 3:
        alt = []
        for x in out:
            alt += re.split(r'\s+(?:-|&|\(and\)|⚫|●)\s+|\s+[\'’]\s*(?=[A-Za-z])|(?<=[A-Za-z0-9\)])\.\s+(?=[A-Za-z0-9])|\s+and\s+(?=[A-Z])', x)
        if len(alt) >= 3: out = alt
    res = []
    for x in out:
        x = re.sub(r'\d+([.,]\d+)?\s*%', ' ', x)            # 함량 표시 제거
        x = re.sub(r'[\*†‡°_]+', ' ', x).strip(' .\t\r\n-')
        if re.search(r'\w', x): res.append(x)   # '<'·'>'처럼 글자 없는 조각은 버림
    return res


# ── 10 제품 유형 집계: 제품 유형 판정 (categories_tags로 판정, 제외어는 태그·제품명 둘 다) ──

TYPE_RX = {
    # 2026-12-22: face-lotions 뺌 — OBF에서 face-lotions는 보습 로션(미국식 lotion)이라 toner 69개 중 31개가 이 태그 하나로 들어와
    #   크림·세안제·바디로션이 섞였음(CETYL ALCOHOL·PETROLATUM이 toner 성분으로 집계). 토너식 로션은 lotion-tonique로 남김
    # 2026-12-21: 공백 낀 태그('facial toner', 'toner pads')와 다른 언어 태그(독 gesichtswasser, 프 tonique(s)·tonique-visage,
    #   네 reinigingstonic)를 못 잡아 토너가 덜 셌음 → 앞뒤 공백도 경계로, 낱말 추가(바디·헤어 토닉은 위 제외어로 빠짐)
    'toner': r'(^|-| )(toners?|face-toners?|facial-toners?|tonics?|face-tonics?|lotion-tonique|toniques?|tonique-visage|tonico|gesichtswasser|reinigingstonic)($|-| )',
    # 2026-12-21: 세럼·크림·세안제도 얼굴용이 분명한 현지어 태그만 더함(이탈리아 siero·crema-viso, 독 tagescreme·nachtcreme·gesichtsreinigung,
    #   네 dagcreme·gezichtscreme·gezichtsreiniging·reinigingsgel, 프 hydratant-visage·gel-nettoyant·eaux-nettoyantes 등).
    #   몸·샤워·주방용이 섞이는 넓은 태그(creme·crema·hidratante·cremes-douche·waschgel 외 detergent 등)는 넣지 않음
    'serum': r'(^|-| )(serums?|face serums?|face-serums?|facial-serums?|sueros faciales|siero|siero-viso|face ampoules?)($|-| )',
    'cream': r'(facial-creams?|face-creams?|day-creams?|night-creams?|day-and-night-creams|anti-wrinkles?-creams?|moisturi[sz]ers?|face moisturizers|moisturizing-creams?|cremas faciales'
             r'|crema-viso|tagescremes?|nachtcremes?|gesichtscremes?|dagcremes?|nachtcremes?|gezichtscremes?|cremas-de-dia|cremas-de-noche|hidratante-facial|hydratant-visage|creme-visage)',
    'cleanser': r'(^|-| )(cleansers?|face cleansers|facial cleansers|face-cleansers?|facial-cleansers?|face-wash|face wash|facial-wash|facewash|cleansing-waters?|micellar-waters?|cleansing-milks?|limpeza-facial'
                r'|cleansing oils?|gesichtsreinigung|reinigungsmilch|gezichtsreiniging|reinigingsgel|reinigingsolie|gel-nettoyant|eaux?-nettoyantes?|acqua-micellare)($|-| )',
}
# 2026-12-22: 제외어는 단어 앞부분에서만 — 전에는 태그 어디에서나 걸려 'spf'가 'feuchtigkeitspflege'(보습 관리) 안에서 걸려 세럼이 빠졌음
# 2026-12-21: 틀니 세정제('polident denture cleanser tablet')·아기용 프랑스어 태그('hygiene-pour-bebe')도 제외
# 2026-12-21 (독립 검토): 헤어 토닉('tonique-pour-cheveux')·먹는 토닉('women health restorative tonic', 'tonic-water' 음료)·
#   프랑스어·포르투갈어 눈가·손('yeux', 'olhos', 'mains')·몸('corps', 'corpo', 'corporal', 'körper')·의약품 태그도 제외
#   태그·이름은 악센트를 떼고 봄('Bébé' → bebe, 'Körper' → korper)
EXCL = (r'(^|[-\s])(body|hand|hair|shampoo|eye|lip|mouth|oral|tooth|intimate|baby|bebes?|denture|makeup|make-up|foundation|bb-cream|cc-cream|sun|spf|deodorant|foot|nail|shav|beard|scalp'
        r'|cheveux|capill|haar|beverage|drink|health|tonic-water|yeux|olhos|mains|maos|corps|corpo|corporal|korper|medicine|drug'
        # 2026-12-21 (1d0a6ea 독립 검토): 가구용 세정제('household-cleansers'·'wood-cleansers'), 세척용 생리식염수('serums-physiologiques'),
        #   메이크업 프라이머('make up'·'primer'), 코 팩·여드름 패치('nose-strips'·'patch')
        r'|household|wood|physiolog|make up|primer|nose-strips|patch|non-cosmetic'
        # 2026-12-21 (047cb02 재검토): 치아용 세럼('serums-dentaires')
        r'|dentaire|dental|leave-in)')
# 2026-12-22: 제품명에도 같은 제외 — 태그에 없어도 이름이 'Body lotion'·'Hand cream'·'… SPF 35'면 얼굴용 4유형이 아님
#   이름은 브랜드(예: Sunday Riley)와 겹치지 않게 낱말 전체로만 봄
EXCL_NAME = re.compile(r'\b(ips\s?\d+|lingettes?|wipes?|pads?|self[- ]?tan\w*|autobronz\w*|body|hands?|hair|shampoo|eyes?|lips?|mouth|oral|toothpaste|tooth|intimate|baby|denture|polident|makeup|make-up|foundation|bb cream|cc cream|'
                       r'sunscreen|sun cream|sunblock|spf\d*|fps\d*|deodorant|foot|feet|nails?|shaving|shave|beard|scalp|bebe|yeux|olhos|cheveux|corps|corporal|'
                       r'primer|patch|physiologique|wood|household|'
                       # 2026-12-21 (047cb02 재검토): 손('mains')·속눈썹('cils')·외음부·헤어 컨디셔너·근육·관절·치아 제품. 이름에는 generic_name도 넣어 봄
                       r'mains|cils|vulva|conditioner|muscle|joint|dentaire|dental|'
                       # 2026-12-21 (2ff02b7 재검토): 헤어 리브인('Leave-in … Serum Treatment')
                       r'leave-in|'
                       # 2026-12-21 (2ff02b7 재검토): 'Facial and Body'(Eucerin)는 빠지는데 네덜란드어 '…het gezicht, het lichaam en de babybilletjes'(Corine de Farme)는
                       #   남던 것 → 다른 언어의 몸 낱말도(lichaam·cuerpo·corpo·körper)
                       r'lichaam|cuerpo|corpo|k[oö]rper)\b', re.I)
# 2026-12-21 (1d0a6ea 독립 검토): 크림 태그(facial-creams·moisturizer)는 얼굴 제품 전반에 붙어 세안 크림·폼·마스크·비누·우유(udder) 크림·
#   바디 겸용(터키어 vücut)·독일어 자외선 차단(LSF 30·UV50)·패드가 크림으로 셌음 → 크림 판정에만 이 제외어(태그·이름)를 더 봄
CREAM_EXCL = re.compile(r'nettoy|cleans|foam|wash|soap|savon|seife|scrub|desincrust|(?<![a-z])mask|masque|mascarilla|uier|udder|vucut|\blsf\s?\d|\buv\s?\d\d|\bpads?\b|p[lł]atki', re.I)   # 'mudmasky'(브랜드)는 아님
KEEP_NAME = re.compile(r'\b(cream|creme|crème|crema|krem|kremi|creme|moisturi[sz]er|nemlendirici|gel-cream|lait|demaquillant|démaquillant)', re.I)
SERUM_NAME = re.compile(r'\b(serum|essence|booster|ampoule)\b', re.I)
TONER_NAME = re.compile(r'\b(tonic|tonique|toner|tonico|tonikum|gesichtswasser)\b', re.I)
CLEANSE_RX = re.compile(r'nettoy|cleans|foam|wash|soap|savon|seife|scrub|desincrust', re.I)
MASK_RX = re.compile(r'(?<![a-z])mask|masque|mascarilla|\bargile\b', re.I)   # (80d7209 최종 검토) 점토 팩 'Argile verte'
def _plain(s): return ''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn')
def product_types(tags, name=''):
    """OBF 제품 1개 → 해당하는 유형 목록(정렬). 제외 대상(바디·눈가·선크림 등)이면 빈 목록"""
    if any(re.search(EXCL, _plain(t)) for t in tags) or EXCL_NAME.search(_plain(name)): return []
    hit = {k for k, rx in TYPE_RX.items() for t in tags if re.search(rx, t)}
    if 'cream' in hit and (any(CREAM_EXCL.search(_plain(t)) for t in tags) or CREAM_EXCL.search(_plain(name))):
        hit.discard('cream')
        # 2026-12-21 (047cb02 재검토 → 사용자 결정): 세안 크림·폼·스크럽·비누(크림 태그가 붙은 얼굴 세정 제품)는 버리지 않고 세안제로
        #   (마스크·우유 크림·바디 겸용·자외선 차단·패드는 세안제가 아니라 그대로 뺌)
        #   이름이 비누('savon au lait de chèvre')면 태그의 'face-masks'는 잘못 붙은 것으로 보고 무시
        masky = MASK_RX.search(_plain(name)) or (any(MASK_RX.search(_plain(t)) for t in tags) and not re.search(r'soap|savon|seife', _plain(name), re.I))
        if not hit and not masky and \
                (any(CLEANSE_RX.search(_plain(t)) for t in tags) or CLEANSE_RX.search(_plain(name))):
            hit.add('cleanser')
    # 2026-12-21 (047cb02 재검토): 마스크는 세안제도 아님(클레이 마스크가 cleansers·face-masks 태그로 세안제에 들어감)
    if 'cleanser' in hit and (MASK_RX.search(_plain(name)) or (any(MASK_RX.search(_plain(t)) for t in tags) and not re.search(r'soap|savon|seife', _plain(name), re.I))):
        hit.discard('cleanser')   # 이름이 비누면 태그 'face-masks'는 잘못 붙은 것으로 봄
    # 2026-12-21 (2ff02b7 재검토): 태그는 크림·세안제인데 제품명이 세럼·에센스·토닉이면 이름대로
    #   ('ALBA PEPTIDE SERUM'·'Hyaluron Serum'이 facial-creams 태그, 'Lotion Tonique'·'Tonique visage'가 cleansers 태그)
    nm = _plain(name)
    #   이름에 크림·세안 낱말도 있으면('Crema … booster', 'Sérum Crème', 'Facial wash', 'Lait démaquillant OU Lotion tonique') 태그대로 둠
    #   크림 낱말은 제품명(' | ' 앞)에서만 봄 — generic_name 'Crème de soin'(Clarins 'Double Serum')은 일반 설명이라
    # 2026-12-21 (80d7209 최종 검토): 마스크는 세럼·토너도 아님('Face Serum + Mask')
    if MASK_RX.search(nm.split(' | ')[0]): hit -= {'serum', 'toner'}
    #   (80d7209 최종 검토) 유형이 둘 이상('Banana Bright Vitamin C Serum'이 serum·cream, 'Rice Toner'가 toner·cleanser)이어도 이름이 분명하면 이름대로
    if (hit == {'cream'} or hit == {'cleanser'} or len(hit) > 1) and not KEEP_NAME.search(nm.split(' | ')[0]) and not CLEANSE_RX.search(nm):
        if SERUM_NAME.search(nm) and not TONER_NAME.search(nm): hit = {'serum'}
        elif TONER_NAME.search(nm) and not SERUM_NAME.search(nm): hit = {'toner'}
    return sorted(hit)


# ── 05 규제: CAS 검증·ASEAN 부속서 칸의 구성원 나누기·';' 이름 조각 ──
def cas_ok(c):
    """CAS 번호 끝자리(검증 숫자)가 맞는지"""
    d = c.replace('-', '')
    return sum(i * int(x) for i, x in enumerate(reversed(d[:-1]), 1)) % 10 == int(d[-1])

# 2026-12-22: ASEAN 부속서 VI·VII 칸은 'Ammonium propionate (CAS No. 17496-08-1) / Calcium propionate (CAS No. …)'처럼
#   구성원 이름 뒤에 CAS가 붙고, PDF 줄바꿈으로 '1863-63- 4'처럼 번호 중간에 공백이 끼기도 함
CAS_LOOSE = re.compile(r'(?<![\d-])(\d{2,7})-\s?(\d{2})-\s?(\d{1,2})(?![\d])')
# 2026-12-21: 'esters of benzoic acid'도 묶음 제목 끝으로 봄(VI 1a 'Salts of benzoic acid … and esters of benzoic acid Ammonium benzoate')
ASEAN_HEAD = re.compile(r'.*(?:\(INCI\)|\(\+\)|:|\bsalts\b(?:\s*\(\d+\))?|\(\d+\)|\besters of [\w-]+ acid\b)\s*', re.I)
def loose_cas(m):
    """CAS_LOOSE 일치 → CAS 글자. 끝자리가 '07'처럼 0으로 시작하는 두 자리면(PDF 줄바꿈 '7773-03- 07')
    한 자리로 줄여 검증 숫자가 맞을 때만 그 번호로"""
    a, b, c = m.groups()
    if len(c) == 2 and c[0] == '0' and cas_ok(f'{a}-{b}-{c[1]}'): return f'{a}-{b}-{c[1]}'
    return f'{a}-{b}-{c}'
def loose_cas_list(text):
    """글 속 CAS(번호 중간 공백 허용) 중 검증 숫자가 맞는 것만, 나온 순서대로"""
    return list(dict.fromkeys(c for c in (loose_cas(m) for m in CAS_LOOSE.finditer(clean(text))) if cas_ok(c)))
def _trim(s):
    """앞뒤 구분 기호를 떼되, 짝이 맞는 괄호('Titanium dioxide (nano)')는 남김"""
    while True:
        t = s.strip(' ,;/')
        if t.startswith(')') or (t.startswith('(') and t.count('(') > t.count(')')): t = t[1:]
        if t.endswith('(') or (t.endswith(')') and t.count(')') > t.count('(')): t = t[:-1]
        if t == s: return t
        s = t
def asean_members(text):
    """'이름 (CAS No. x) / 이름; CAS No. y; …' → [(구성원 이름, CAS)] — CAS 앞 글자를 그 CAS의 이름으로.
    'X and its salts (+) Y (CAS …)'처럼 앞에 묶음 제목이 붙은 첫 구성원은 제목을 떼고, 이름 끝 각주 번호 '(11)'은 뗌.
    2026-12-21: 이름 없이 이어지는 번호('Benzalkonium chloride (CAS No. 8001-54-5, 63449-41-2, …)')는 앞 구성원의 다른 번호로 붙임
      (전에는 이름이 빈 구성원이 되어 묶음 전체 이름의 행이 생기고 합치기에서 연결이 사라졌음).
      검증 숫자가 틀린 번호의 구성원('Propyl benzoate (CAS No. 92315-68-6)')은 버리지 않고 CAS만 비움(이름으로는 찾게)"""
    t = clean(text); out = []; start = 0
    for m in CAS_LOOSE.finditer(t):
        cas = loose_cas(m)
        seg = t[start:m.start()]; start = m.end()
        seg = re.sub(r'\(?\s*CAS\s*(No\.?|Number)?\s*:?\s*$', '', seg.strip(), flags=re.I)
        seg = _trim(re.sub(r'\s*\(\d{1,2}\)$', '', seg.strip(' ,;/')))   # 이름 끝 각주 '(11)' — 묶음 제목 끝 표시로 보지 않게 먼저 뗌
        seg = _trim(ASEAN_HEAD.sub('', seg))
        seg = _trim(re.sub(r'^(and|or)\s+(its|their)?\s*', '', seg))
        if not seg:
            if out and cas_ok(cas): out[-1] = (out[-1][0], (out[-1][1] + ' ' + cas).strip())
            continue
        out.append((seg, cas if cas_ok(cas) else ''))
    return out

def asean_alt_names(raw, members=()):
    """ASEAN 부속서 III·VI·VII 한 칸의 이름 → 연결에 쓸 다른 이름 목록(나누지 않은 행용).
    2026-12-21: '5-Chloro-2-(2,4-dichlorophenoxy) phenol (INCI) Triclosan (INN)'처럼 화학명 뒤에 일반명을 이어 적은 칸은
    통째로는 못 찾아 트리클로산·피록톤올아민 등이 ASEAN 행에 연결되지 않았음 → ① '/'·';'·'INCI Name:'·'(INCI)'·'(INN)'으로 나눈 조각
    ② 구성원 이름(같은 성분 하나로만 이어져 나누지 않은 경우) ③ 괄호 속 이름 ④ 끝에 붙은 일반명(대문자로 시작하는 영문 낱말 연속)"""
    alts = [x.strip() for x in re.split(r'\s*/\s*|\s*;\s*|\bINCI Name\s*:\s*|\s*\((?:INCI|INN)\)\s*', raw) if x.strip()]
    alts += [p for p, _ in members]
    # 괄호 속은 이름만: 숫자로 시작하거나 위치 번호('-1-')·'-yl'이 있는 화학명 조각('2,4-dichlorophenoxy', 'imidazol-1-yl')은 뺌
    alts += [x for x in re.findall(r'\(([^()]*[A-Za-z]{3}[^()]*)\)', raw) if x[:1].isalpha() and not re.search(r'-\d+-|-yl\b', x)]
    words = raw.split(' '); tail = []
    while words and re.fullmatch(r'[A-Za-z]+', words[-1]): tail.insert(0, words.pop())
    while tail and not tail[0][0].isupper(): tail.pop(0)
    if tail and words: alts.append(' '.join(tail))
    # ⑤ 2026-12-21 (부속서 III에도 씀): 같은 이름을 두 번 적은 칸('Hydroquinone Hydroquinone', 'Pyrithione Zinc Zinc pyrithione')
    #   → 앞·뒤 절반의 낱말이 같으면(순서·대소문자 무시) 뒤 절반을 이름으로
    ws = raw.split()
    if ws and len(ws) % 2 == 0:
        a, b = ws[:len(ws) // 2], ws[len(ws) // 2:]
        if sorted(w.lower() for w in a) == sorted(w.lower() for w in b): alts.append(' '.join(b))
    return [a for a in dict.fromkeys(alts) if a and a.upper() not in ('INCI', 'INN')]

def semicolon_pieces(names):
    """이름 목록 중 ';'로 이은 이름 → 조각 목록. '(p-Cresidine)'처럼 통째 괄호인 조각은 괄호를 벗기고, 4자 미만 조각은 버림"""
    pieces = [re.sub(r'^\((.*)\)$', r'\1', p).strip() for n in names if ';' in clean(n) for p in re.split(r'\s*;\s*', clean(n))]
    return [p for p in pieces if len(p) >= 4]


# ── 11 별칭 표: 식약처 표준 한글명 → 상담에서 흔히 쓰는 일상 표기 ──
# 2026-12-22 사용자 승인("1번부터 시작"): 표준명(살리실릭애씨드)만으로는 사용자가 쓰는 이름(살리실산)을 못 찾음
#   식약처 표준화 명칭은 영어 발음을 옮긴 표기(…릭애씨드·하이…·…마이드)라, 화학 용어 표기(…산·히…·…미드)와 규칙적으로 다름
#   규칙으로 만든 이름은 다른 성분 이름과 겹치거나 두 성분에서 같은 이름이 나오면 11이 버림(오탐 방지)
_HANGUL0 = 0xAC00


def _add_nieun(syl):
    """받침 없는 한글 음절에 ㄴ 받침('로' → '론'). 받침이 있으면 그대로"""
    c = ord(syl) - _HANGUL0
    return chr(ord(syl) + 4) if 0 <= c < 11172 and c % 28 == 0 else syl


def _acid(m):
    stem, tail = m.group(1), m.group(2)
    if tail == '릭' or tail == '익':
        return stem + '산'                      # 살리실릭애씨드 → 살리실산, 아젤라익애씨드 → 아젤라산
    if tail == '닉':
        return stem[:-1] + _add_nieun(stem[-1]) + '산' if stem else '닉산'   # 하이알루로닉애씨드 → 하이알루론산
    return stem + '트산'                        # 락틱애씨드 → 락트산


EVERYDAY_RULES = [
    # (규칙 이름, 바꾸는 함수) — 앞 규칙 결과에도 뒤 규칙을 다시 적용함
    ('애씨드→산', lambda s: re.sub(r'([가-힣]+?)(릭|닉|틱|익)애씨드', _acid, s)),
    ('애씨드→산(그대로)', lambda s: s.replace('애씨드', '산')),                # 코직애씨드 → 코직산
    ('하이→히', lambda s: re.sub(r'하이(알루|드로|드록시|드라)', r'히\1', s)),  # 하이알루론산 → 히알루론산
    ('글라이→글리', lambda s: s.replace('글라이', '글리')),                    # 글라이콜산 → 글리콜산
    ('마이드→미드', lambda s: s.replace('마이드', '미드')),                    # 나이아신아마이드 → 나이아신아미드
    ('다이·트라이→디·트리', lambda s: re.sub(r'(^|[\d\-,])(다이|트라이)', lambda m: m.group(1) + {'다이': '디', '트라이': '트리'}[m.group(2)], s)),
    ('메티콘→메치콘', lambda s: s.replace('메티콘', '메치콘')),                # 다이메티콘 → 디메치콘
]
MIN_VARIANT_LEN = 3   # '젖산'처럼 짧은 통칭은 백엔드 팀 사전이 맡고, 규칙 결과는 3글자 이상만(짧을수록 다른 낱말과 겹침)


def everyday_variants(name):
    """표준 한글명 → [(일상 표기, 적용한 규칙들)]. 원래 이름과 같은 결과는 빼고, 규칙은 결과마다 최대 3번 겹쳐 적용"""
    seen = {name: ''}
    frontier = [name]
    for _ in range(3):
        nxt = []
        for cur in frontier:
            for label, fn in EVERYDAY_RULES:
                out = fn(cur)
                if out != cur and out not in seen:
                    seen[out] = (seen[cur] + ' + ' if seen[cur] else '') + label
                    nxt.append(out)
        frontier = nxt
    return [(v, how) for v, how in seen.items() if v != name and len(name_key(v)) >= MIN_VARIANT_LEN]


def name_key(s):
    """별칭 비교 키: 대소문자·공백·기호 차이를 없앰(백엔드 catalog.name_key와 같은 기준)"""
    return re.sub(r"[\s\-()\[\],./·'’]+", '', (s or '').casefold())


def pg_list(s):
    """PostgreSQL 배열 글자('{"a","b c"}' 또는 '{a,b}') → 목록"""
    s = (s or '').strip()
    if not s or s == '{}':
        return []
    # 03의 pg_array가 쓴 형식: 따옴표 안의 \\·\" 는 \·" 로 되돌림
    out = []
    for quoted, bare in re.findall(r'"((?:[^"\\]|\\.)*)"|([^,{}]+)', s):
        x = re.sub(r'\\(.)', r'\1', quoted) if quoted else bare.strip()
        if x.strip():
            out.append(x.strip())
    return out


# 논문 번호(papers.paper_id) 형식: PMCID, PMC에 없으면 PMID+번호 (이슈 #49), PubMed에도 없으면 DOI+12자리
DOI_ID_LEN = 12   # 'DOI' 뒤에 붙는 SHA-1 앞부분의 글자 수
PAPER_ID = re.compile(rf'(?:PMC|PMID)\d+|DOI[0-9a-f]{{{DOI_ID_LEN}}}')


DOI_PREFIX = re.compile(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', re.IGNORECASE)


def bare_doi(doi):
    """앞뒤 공백과 주소·'doi:'를 뗀 DOI. 적는 모양이 달라도 같은 논문으로 봄"""
    return DOI_PREFIX.sub('', (doi or '').strip()).strip()


def doi_key(doi):
    """같은 논문인지 비교할 때 쓰는 DOI(소문자). 대소문자·주소가 달라도 같음"""
    return bare_doi(doi).lower()


def repeated_dois(dois):
    """두 번 이상 나온 DOI. 적는 모양이 달라도 같은 DOI로 세고, 빈 값은 세지 않음"""
    return [d for d, n in Counter(map(doi_key, dois)).items() if d and n > 1]


def paper_link(pid, doi=''):
    """원본에 링크가 없는 논문의 주소. DOI 번호인데 DOI가 없으면 ''
    (verify_outputs가 빈 필수 칸으로 알림)"""
    if pid.startswith('PMC'):
        return f'https://pmc.ncbi.nlm.nih.gov/articles/{pid}/'
    if pid.startswith('DOI'):
        doi = quote(bare_doi(doi), safe='/:;()')   # '#'·'?'가 그대로 있으면 주소가 잘림
        return f'https://doi.org/{doi}' if doi else ''
    return f'https://europepmc.org/article/MED/{pid[4:]}'


def doi_paper_id(doi, title=''):
    """PMC·PubMed에 없는 논문의 번호: 'DOI' + DOI(소문자)의 SHA-1 앞 DOI_ID_LEN자리. DOI는 길어서 VARCHAR(20)에 안 들어감
    DOI도 없으면 제목으로 만든다. 값이 같으면 다시 만들어도 같은 번호. 번호에서 DOI를 되찾을 수 없으므로 원래 DOI는 papers.doi에 둔다"""
    text = doi_key(doi) or (title or '').strip().lower()
    return 'DOI' + hashlib.sha1(text.encode('utf-8'), usedforsecurity=False).hexdigest()[:DOI_ID_LEN] if text else ''


def paper_id(pmcid, pmid):
    """papers.paper_id: PMCID가 있으면 그대로, 없으면 'PMID' + PMID. 둘 다 없거나 형식이 다르면 ''
    DOI는 길어서 VARCHAR(20)에 안 들어가고, 숫자만 쓰면 PMCID와 헷갈리므로 앞에 PMID를 붙인다"""
    pmcid, pmid = (pmcid or '').strip().upper(), (pmid or '').strip()
    pid = pmcid or 'PMID' + pmid
    return pid if PAPER_ID.fullmatch(pid) else ''


def merge_key(pid, pmid, doi, key_of):
    """같은 논문을 합칠 때 쓰는 key. PMCID가 없는 행은 이미 읽은 행과 PMID나 DOI가 같으면 그 행의 key로 합친다
    key_of: 이미 읽은 논문의 PMID·DOI → key (이 함수가 채움)"""
    same = [name + v for name, v in (('PMID', pmid), ('DOI:', doi_key(doi))) if v]
    key = pid if pid.startswith('PMC') else next((key_of[k] for k in same if k in key_of), pid)
    for k in same: key_of.setdefault(k, key)
    return key
