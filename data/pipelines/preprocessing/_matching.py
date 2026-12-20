"""파일·경로·실행 순서와 상관없는 순수 함수 모음 (이름 정리·라이선스 판별·정규식 감싸기·전성분 나누기).
전처리 스크립트(이름이 숫자로 시작해 import할 수 없음)에 있던 함수를 그대로 옮겨, tests/에서 데이터 없이 테스트한다.
쓰는 곳: 03_ingredients(clean·split_names), 06_rules(group_rx), 07_papers(lic_norm), 10_product_type_ingredients(split_ing)
"""
import re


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


# ── 07 논문: 라이선스 표기 정규화 ──
def lic_norm(s):
    t = (s or '').lower()
    if re.search(r'\bnc\b|non-?commercial|-nc|by-nc|\bnd\b|no-?deriv|by-nd|-sa\b|sharealike', t): return 'NC/ND/SA'
    if 'publicdomain/zero' in t or re.search(r'\bcc0\b', t): return 'CC0'
    if re.search(r'licenses/by/|\bcc[ -]?by\b|creative commons attribution', t): return 'CC BY'
    return ''


# ── 10 제품 유형 집계: 전성분 글자 나누기 ──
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
