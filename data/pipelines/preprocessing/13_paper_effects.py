# 13. 효능 분류가 빈 핵심 성분을 논문 근거 문장으로 채움 (빈칸 채우기: 2026-12-23 사용자 승인)
#   03은 CosIng 기능·식약처 고시로만 효능을 정해, CosIng 기능이 'SKIN CONDITIONING'뿐인 판테놀·트라넥사믹애씨드 등이 비어 있었음
# 입력: 전처리데이터/ingredients.csv(03), evidence.csv(12), regulations.csv(05)
# 출력: ingredients.csv(effect_codes·effect_basis만 고침) · _기록/ingredients_검수_논문효능.csv(채운 것과 비워 둔 이유)
# 규칙:
#   - 03이 정한 효능은 바꾸지 않음. 빈 핵심 성분만 채우고 검수 칸에 '자동 추출·검수 전'으로 표시
#   - 성분 이름이 문장에 정확히 있는 문장만 셈(수집 단계가 비슷한 이름의 다른 물질 문장도 뽑았음)
#   - 서로 다른 논문 3편 이상이고(2026-12-23 사용자 결정, 처음 5편은 작업 중 임의로 정한 값), 가장 많은 효능의 절반 이상인 효능만. 논문 수는 언급한 논문 수이지 효과가 증명된 수가 아님
#   - 12가 '이름 확인 필요'·'본문 아님'으로 표시한 문장은 세지 않음(그 성분의 효능 근거로 보여 주지 않는 문장)
#   - 읽어 보니 그 성분의 그 효능을 말하지 않는 논문(READ_OUT)은 세지 않음
#   - 한국 금지 성분의 효능은 effect_codes가 아니라 effect_basis의 '_참고'에 '한국 금지 성분'으로 적음(효능으로 찾은 추천 후보에 저절로 나오지 않게)
#   - 그래도 비는 성분은 effects_extra.csv(문장을 읽고 정함, 2026-12-23 사용자 결정)로 채움:
#     '논문 적음'(1~2편)과 '참고'(다른 종·시술 병행·팀 분류만) 모두 '_참고'에만 적음. effect_codes에 넣으면 백엔드 추천이
#     논문 1편뿐인 성분을 근거가 많은 성분보다 먼저 보여 줌(2026-12-23 PR #66 검토)
#   여러 번 돌려도 결과가 같음(이전에 13이 채운 것은 지우고 다시 셈)
import collections, json, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import EVIDENCE_LABELS, FEW_PAPERS, PAPER_BASIS as BASIS, REFER, OUT, LOG, rd, write, table_cols, require

REVIEW = '자동 추출·검수 전'
FEW = f'{FEW_PAPERS}(읽고 정함)'
MIN_PAPERS, MIN_RATIO = 3, 0.5
NOT_CODE = {'자외선'}   # 자외선은 식약처 고시(03)로만 넣고 논문 문장으로는 채우지 않음. 비율을 볼 때는 함께 셈
UNSURE = EVIDENCE_LABELS[:2]   # '이름 확인 필요', '본문 아님'
NOT_PROSE = re.compile(r'\bkeywords?\s*:|status released', re.I)   # 키워드 줄·페이지 설정 글자
# 표준 INCI → 문장에 있어야 하는 이름. 전체 문장을 읽고 정함
NAMES = {
    'AZELAIC ACID': r'\bazelaic acid\b',
    'BENZOYL PEROXIDE': r'\bbenzoyl peroxide\b|\bBPO\b',
    'CERAMIDE NP': r'\bceramide\W?(?:NP|3)\b|\bcer\W?(?:\[?NP\]?)',
    'PANTHENOL': r'\bpanthenol\b|\bdexpanthenol\b',
    'GLYCOLIC ACID': r'(?<!co-)(?<!co‐)(?<!co‑)\bglycolic acid\b',
    'TRANEXAMIC ACID': r'\btranexamic acid\b',
    'PALMITOYL TRIPEPTIDE-1': r'\bpalmitoyl\W+tripeptide\W?1\b|\bpal\W?GHK\b',
    'GLUCONOLACTONE': r'\bgluconolactone\b',
    'MANDELIC ACID': r'\bmandelic acid\b',
    'CAFFEINE': r'\bcaffeine\b',
    'PHYTOSPHINGOSINE': r'\bphytosphingosine\b',
    'LACTOBACILLUS FERMENT LYSATE': r'\blact\w*bacillus\b.*\b(?:lysate|ferment)',
    'PROPOLIS EXTRACT': r'\bpropolis\b',
    'ARTEMISIA VULGARIS EXTRACT': r'\b(?:artemisia|A\.)\W+vulgaris\b',
    'HOUTTUYNIA CORDATA EXTRACT': r'\bhouttuynia\b',
    'RETINAL': r'\bretinaldehyde\b',
    'HYDROXYPINACOLONE RETINOATE': r'\bhydroxypinacolone retinoate\b|\bHPR\b',
    'GLUTATHIONE': r'\bglutathione\b(?!\W+(?:S\W+)?(?:peroxid|reductase|transferase|synth))',
    'ECTOIN': r'\bectoine?\b',
    'POLYGLUTAMIC ACID': r'\bpoly\W?(?:γ\W?|gamma\W?)?glutamic acid\b',
    'TITANIUM DIOXIDE': r'\btitanium dioxide\b|\bTiO',
    'SODIUM DNA': r'\bPDRN\b|\bpolydeoxyribonucleotides?\b|\bsodium DNA\b',
    'SH-OLIGOPEPTIDE-1': r'\bsh\W?oligopeptide\W?1\b',
    'BUTYROSPERMUM PARKII (SHEA) BUTTER': r'\bshea\b',
    'GLABRIDIN': r'\bglabridin\b',
    # 몸속 조효소·NADPH·전구체(NMN) 이야기가 대부분이라 바르는 NAD+를 말하는 문장만
    'NICOTINAMIDE ADENINE DINUCLEOTIDE': r'\bexogenous nicotinamide adenine dinucleotide\b|topical application of NAD',
}
# 핵심 성분은 아니지만 12가 문장을 바로잡아 논문 근거가 충분해진 성분(2026-12-23). 나머지는 섞은 제품·주사·몸속 물질 이야기가 많아 넣지 않음
MORE = {'GLABRIDIN'}
# 2026-12-23 PR #47 검토에서 읽고 뺀 것(사용자 승인): (논문, 표준 INCI, 효능) → 이유. 문장은 evidence에 그대로 있음
READ_OUT = {
    ('PMC12417306', 'SODIUM DNA', '보습'): '히알루론산과 섞는 주사의 앞으로의 연구 제안',
    ('PMC13207747', 'SODIUM DNA', '보습'): '보습은 함께 쓴 히알루론산의 역할',
    ('PMC13256218', 'SODIUM DNA', '보습'): '보습은 함께 쓴 히알루론산의 역할',
    ('PMC13353946', 'SODIUM DNA', '보습'): '보습만으로는 결과를 설명할 수 없다는 문장',
    ('PMC13830184', 'CAFFEINE', '주름'): '쥐에게 먹인 시험',
    ('PMC13530080', 'CAFFEINE', '주름'): 'mg/kg으로 투여한 동물 상처 시험',
    ('PMC13264829', 'SODIUM DNA', '장벽'): '시술 뒤 장벽이 없을 때 투과가 늘어난다는 문장',
    ('PMC13801838', 'SODIUM DNA', '장벽'): 'PDRN은 비교 대상이고 장벽 개선을 직접 보여 주지 않는다고 적음',
    # 3편으로 낮추며 새로 들어올 효능의 문장을 모두 읽고 뺀 것
    ('PMC10608815', 'GLUCONOLACTONE', '각질'): '화학 구조 그림의 설명 글자',
    ('PMC12979692', 'CERAMIDE NP', '보습'): '바른 성분이 아니라 피부 속 세라마이드엔피가 늘었다는 결과',
    ('PMC12979692', 'CERAMIDE NP', '장벽'): '바른 성분이 아니라 피부 속 세라마이드엔피가 늘었다는 결과',
    ('PMC13685726', 'CERAMIDE NP', '보습'): '시판 보습제의 성분 나열',
    ('PMC12844149', 'BUTYROSPERMUM PARKII (SHEA) BUTTER', '보습'): '크림 재료를 나열한 문장',
    ('PMC11900206', 'BUTYROSPERMUM PARKII (SHEA) BUTTER', '보습'): '함께 쓴 크림의 성분 나열',
    ('PMC10220966', 'BUTYROSPERMUM PARKII (SHEA) BUTTER', '항산화'): '항산화는 함께 쓴 감마오리자놀의 역할',
    ('PMC12844149', 'BUTYROSPERMUM PARKII (SHEA) BUTTER', '항산화'): '여러 재료를 묶어 말한 문장',
    ('PMC10422440', 'GLABRIDIN', '항산화'): '항산화는 함께 쓴 3-O-에틸아스코빅애씨드의 역할',
    ('PMC13184438', 'GLABRIDIN', '미백'): '다른 제품과 견준 비교 물질',
    ('PMC13516491', 'GLABRIDIN', '항산화'): '활성산소에 반응하는 전달체가 글라브리딘을 내보냈다는 문장',
    ('PMC12692092', 'GLABRIDIN', '항산화'): '감초 성분이 조건에 따라 산화를 돕기도 한다는 문장',
    ('PMC13604101', 'ECTOIN', '미백'): '멜라닌 지수에 차이가 없었다는 결과',
    ('PMC13799861', 'ECTOIN', '미백'): '색소에 대한 효과의 근거가 약하다고 적음',
}

ING = rd(os.path.join(OUT, 'ingredients.csv'))
prohibited = {r['ingredient_id'] for r in rd(os.path.join(OUT, 'regulations.csv')) if r['jurisdiction_code'] == 'KR' and r['status'] == 'prohibited'}
sentences = collections.defaultdict(list)
for e in rd(os.path.join(OUT, 'evidence.csv')):
    if e['evidence_type'] == 'efficacy' and e['review_status'] != '오탐 제외':
        sentences[e['ingredient_id']].append(e)

log, used = [], set()
EXTRA = collections.defaultdict(list)
for x in rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'effects_extra.csv')):
    require(x['level'] in (FEW_PAPERS, '참고') and (x['paper_ids'] or x['level'] == '참고'), ('effects_extra.csv 구분', x))
    EXTRA[x['inci']].append(x)


def extra(r, basis):
    """effects_extra.csv의 효능을 basis의 '_참고'에 넣음. 근거 문장이 evidence에 없으면 멈춤"""
    have = {(e['paper_id'], e['effect_code']) for e in sentences[r['ingredient_id']]}
    for x in EXTRA[r['inci_name']]:
        ids = [p for p in x['paper_ids'].split(';') if p]
        require(all((p, x['effect_code']) in have for p in ids), ('effects_extra.csv의 논문 문장이 evidence에 없음', r['name_ko'], x))
        item = {'근거': [FEW if x['level'] == FEW_PAPERS else '참고'], '논문 수': len(ids), '검수': REVIEW, '설명': x['note']}
        basis.setdefault(REFER, {})[x['effect_code']] = item


for r in ING:
    basis = json.loads(r['effect_basis']) if r['effect_basis'] else {}
    basis.pop(REFER, None)
    if any({BASIS, FEW} & set(v['근거']) for k, v in basis.items() if not k.startswith('_')):
        basis = {k: v for k, v in basis.items() if k.startswith('_')}
        r['effect_codes'] = ''
    r['effect_basis'] = json.dumps(basis, ensure_ascii=False) if basis else ''
    banned = r['ingredient_id'] in prohibited
    # 한국 금지 성분은 핵심이 아니어도 이름 규칙이 있으면 '_참고'에 적음
    if r['effect_codes'] or not (r['is_core'] == 'true' or r['inci_name'] in EXTRA or r['inci_name'] in MORE or banned and r['inci_name'] in NAMES): continue
    papers = collections.defaultdict(set)
    if not sentences[r['ingredient_id']]: why = '논문 문장 없음'
    elif r['is_core'] != 'true' and not banned and r['inci_name'] not in MORE: why = ''
    else:
        require(r['inci_name'] in NAMES, ('이름 규칙이 없는 핵심 성분 — 문장을 읽고 NAMES에 추가할 것', r['name_ko'], r['inci_name']))
        rx = re.compile(NAMES[r['inci_name']], re.I)
        for e in sentences[r['ingredient_id']]:
            if (e['paper_id'], r['inci_name'], e['effect_code']) in READ_OUT: used.add((e['paper_id'], r['inci_name'], e['effect_code'])); continue
            if e.get('relation') in UNSURE: continue
            if rx.search(e['sentence']) and not NOT_PROSE.search(e['sentence']): papers[e['effect_code']].add(e['paper_id'])
        why = f'논문 {MIN_PAPERS}편 이상인 효능 없음'
    count = sorted(((len(v), k) for k, v in papers.items()), key=lambda x: (-x[0], x[1]))
    top = count[0][0] if count else 0
    chosen = [(n, k) for n, k in count if k not in NOT_CODE and n >= MIN_PAPERS and n >= top * MIN_RATIO]
    if chosen and banned:
        basis[REFER] = {k: {'근거': [BASIS], '논문 수': n, '검수': REVIEW, '설명': '한국 금지 성분 · 추천에 쓰지 않음'} for n, k in chosen}
        r['effect_basis'] = json.dumps(basis, ensure_ascii=False); chosen, why = [], '한국 금지 성분 → 참고에만 적음'
    elif not chosen and not banned:
        extra(r, basis)
        r['effect_basis'] = json.dumps(basis, ensure_ascii=False) if basis else ''
        if any(FEW in v['근거'] for v in basis.get(REFER, {}).values()): why = '논문 1~2편 → 참고에만 적음'
        elif REFER in basis: why = '근거가 약함 → 참고에만 적음'
    if chosen:
        for n, k in chosen: basis[k] = {'근거': [BASIS], '논문 수': n, '검수': REVIEW}
        r['effect_codes'] = '{' + ','.join(f'"{k}"' for _, k in chosen) + '}'
        r['effect_basis'] = json.dumps(basis, ensure_ascii=False); why = ''
    log.append({'ingredient_id': r['ingredient_id'], 'name_ko': r['name_ko'], '채운 효능': '·'.join(k for _, k in chosen), '참고 효능': '·'.join(basis.get(REFER, {})),
                '효능별 논문 수': ' '.join(f'{k} {n}' for n, k in count), '비워 둔 이유': why})
# 문장이 있는 성분인데 목록의 논문이 안 나오면 원본이 바뀐 것
stale = {k for k in READ_OUT if any(r['inci_name'] == k[1] and sentences[r['ingredient_id']] for r in ING)} - used
require(not stale, ('읽고 뺀 효능 논문이 근거에 없음 — 목록을 다시 볼 것', stale))

write(os.path.join(OUT, 'ingredients.csv'), ING, table_cols('ingredients'))
write(os.path.join(LOG, 'ingredients_검수_논문효능.csv'), log, ['ingredient_id', 'name_ko', '채운 효능', '참고 효능', '효능별 논문 수', '비워 둔 이유'], bom=True)
print('논문으로 효능 채움', sum(bool(x['채운 효능']) for x in log), '· 비워 둠', sum(not x['채운 효능'] for x in log))
for x in log: print('  ', x['name_ko'], x['채운 효능'] or '-', '|', x['효능별 논문 수'], '|', x['비워 둔 이유'])
