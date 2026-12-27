# rules.csv 생성 · 기준: 설계 문서 2.4·3.1 rules, 인계 문서 5.5 (근거 기반 구축: 그룹 23 · 충돌 18 · pH 42 · 처방 점검 10 + 광고 표현 169)
# 규칙 정의: rules_definitions.py(팀이 근거 위치와 함께 적어 둔 그룹·pH·충돌·처방 정의, 데이터만)를 import
# 근거 논문 수: 원본데이터/논문/ (epmc_papers.csv · combo_papers_pmc.csv · fulltext_xml) 에서 다시 셈
#   - rules_build.py가 읽던 combo_pair_summary.csv · cir_core_status.csv 는 원본데이터에 없어 사용 안 함 (2026-12-18)
# 광고 표현: 원본데이터/규제표/ad_expressions_kr_2026-11-30.csv (113) · ad_efficacy_jp_56.csv (56)
import collections, copy, csv, html, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import RAW, OUT, LOG, today, rd, write, update_record, source_id, check_len, table_cols, GRADE, sources, require

import rules_definitions   # 팀 규칙 정의(데이터만). 원본 위치는 규칙 담당과 확정 전
csv.field_size_limit(10**9)


# ── 1. 팀 규칙 정의 읽기: 아래에서 그룹 코드를 바꾸므로 모듈 값을 건드리지 않게 복사해서 씀 ──
groups, ph, conf, form = copy.deepcopy((rules_definitions.groups, rules_definitions.ph, rules_definitions.conf, rules_definitions.form))
TR, SIG = rules_definitions.TR, rules_definitions.SIG
# rule_id VARCHAR(20) = 'G-' + 그룹 코드 → 18자 넘는 그룹 코드만 줄여 씀 (pH·충돌 규칙·성분 group_ids도 같은 코드)
CODE = {'DIMETHYL_OXAZOLIDINE': 'DM_OXAZOLIDINE'}
for g in groups:
    if len('G-' + g['group_id']) > 20: require(g['group_id'] in CODE, g['group_id'])
for lst, keys in ((groups, ['group_id']), (ph, ['group_id']), (conf, ['group_a', 'group_b'])):
    for x in lst:
        for k in keys: x[k] = CODE.get(x[k], x[k])
require((len(groups), len(conf), len(ph), len(form)) == (23, 18, 42, 10), (len(groups), len(conf), len(ph), len(form)))

# ── 2. 근거 논문 문장 다시 세기 (원본데이터/논문만) ──
clean = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()
docs = []
for f in ['논문/epmc_papers.csv', '논문/combo_papers_pmc.csv']:
    for r in rd(os.path.join(RAW, f)):
        docs.append((r['pmcid'], r['year'], r['license'], r['url'], '초록', clean(r['title']) + '. ' + clean(r['abstract'])))
ftd = os.path.join(RAW, '논문', 'fulltext_xml')
for fn in sorted(os.listdir(ftd)):
    with open(os.path.join(ftd, fn), encoding='utf-8', errors='ignore') as fh:
        t = fh.read()
    docs.append((fn[:-4], '', '', f'https://pmc.ncbi.nlm.nih.gov/articles/{fn[:-4]}/', '본문', clean(re.sub(r'<ref-list.*?</ref-list>', ' ', t, flags=re.S))))
ev, seen = [], set()
for c in conf:
    a, b = TR.get(c['group_a']), TR.get(c['group_b'])
    if not a or not b: continue
    for pmc, yr, lic, url, part, text in docs:
        if not (a.search(text) and b.search(text)): continue
        for s in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text):
            if len(s) < 600 and a.search(s) and b.search(s) and SIG.search(s) and (c['rule_id'], s[:120]) not in seen:
                seen.add((c['rule_id'], s[:120]))
                ev.append({'rule_id': c['rule_id'], 'pmcid': pmc, 'year': yr, 'part': part, 'sentence': s, 'url': url, 'license': lic})
n_sent = collections.Counter(e['rule_id'] for e in ev)
n_pap = {k: len({e['pmcid'] for e in ev if e['rule_id'] == k}) for k in n_sent}

# ── 3. 출처 ID 연결 (sources.csv 문서 file_path · 데이터셋 ID) ──
def sid_by_file(part): return source_id(file=part)
# 출처 번호는 sources.csv에서 이름으로 한 번씩만 찾는다(02가 번호를 다시 매겨도 따라감). 아래 판정·문구는 숫자 대신 이 값을 씀
SID = {'CIR': source_id('미국 CIR'), 'REG_TEXT': source_id('각국 규제 원문'), 'EU_ANNEX': source_id('EU 화장품 규정'),
       'PMC': source_id('NCBI PMC'), 'ASEAN_III': sid_by_file('asean_annex_III_2026-06-22.pdf'),
       'TDS': source_id('원료사 공개 TDS'), 'US_LABEL': source_id('미국 의약품 설명서'), 'WHEY': source_id('유청 표백 시험 논문'),
       'KR_SAFETY': sid_by_file('mfds_cosmetic_safety_rule_2026-19_full.pdf'), 'EU_RETINOL': sid_by_file('CELEX_32024R0996_EN_TXT.pdf'), 'MFDS_API': source_id('식약처 공공데이터 OpenAPI'), 'OBF': source_id('Open Beauty Facts'),
       'AD_KR': sid_by_file('kr_mfds_cosmetic_ad_guideline_0086-08_2026-11-30.pdf'), 'AD_JP': sid_by_file('jp_osaka_cosmetics_efficacy_56.html')}
DOCS = [('mfds_cosmetic_safety_rule', sid_by_file('mfds_cosmetic_safety_rule_2026-19_full.pdf')),
        ('자주하는질문집', sid_by_file('2026_자주하는질문집_화장품_안내서-1551-01.pdf')),
        ('asean_annex_III', SID['ASEAN_III']),
        ('ASEAN', SID['ASEAN_III']),
        ('us_FR_2005', sid_by_file('us_FR_2005-01-10_AHA_labeling_guidance_notice.pdf')),
        ('uk_annex_V', SID['REG_TEXT']), ('KR 별표', SID['REG_TEXT']), ('kr_annex2', SID['REG_TEXT']),
        ('EU Annex III', SID['EU_ANNEX']), ('EU/ASEAN Annex III', SID['EU_ANNEX']),
        ('CIR', SID['CIR']), ('PMC', SID['PMC'])]
def first_source(text):
    pos = [(text.find(k), sid) for k, sid in DOCS if k in text]
    return min(pos)[1] if pos else ''

# 가공 파일을 가리키던 근거 문구 → DB 테이블 이름 (규칙 내용은 그대로)
REPL = [('규제표/ingredient_country_matrix.csv ; 성분효능/식약처_API/mfds_restricted_ingredients.csv', 'regulations 테이블(v_ingredient_country_status)'),
        ('규제표/reg_long.csv ; mfds_restricted_by_country.csv', 'regulations 테이블(max_conc_pct·conditions)'),
        ('논문/combo_pair_summary.csv ; 시장_가격/OpenBeautyFacts/obf_ingredient_pair_cooccurrence.csv',
         'rules(conflict)·evidence 테이블 ; 제품 동시 출현은 DB 미적재 참고 파일(원본데이터/시장_가격/OpenBeautyFacts/)'),
        ('ingredient_conflict_rules·조합 근거표(논문)·제품 동시 출현(OBF)', 'rules(conflict)·evidence(논문 근거)·제품 동시 출현(OBF, 참고)'),
        ('ingredient_conflict_rules.csv X01~X05', 'rules 테이블 X01~X05'), ('ingredient_ph_ranges.csv', 'rules 테이블(rule_type=ph)'),
        ('(성분효능/cir_core_status.csv)', '(CIR 포털)'), ('시장_가격/OpenBeautyFacts/obf_skincare_products.csv', 'DB 미적재 참고 파일(원본데이터/시장_가격/OpenBeautyFacts/)')]
replaced = []
def fix(text, rid):
    for a, b in REPL:
        if a in text: text = text.replace(a, b); replaced.append({'rule_id': rid, '바꾸기 전': a, '바꾼 뒤': b})
    return text

SEV_OK = {'경고', '주의', '참고'}
rows = []
def add(**r):
    base = dict(rule_id='', rule_type='', country_code='', target_a='', target_b='', ph_min='', ph_max='', kind='', severity='', message='', grade='', source_id='')
    base.update({k: ('' if v is None else v) for k, v in r.items()}); rows.append(base)
def num(v): return '' if v in ('', None) else f'{float(v):.1f}'

# 3-1 그룹 23
# 그룹 정규식 감싸기(앞뒤 경계·그룹별 제외어)는 _matching.group_rx — 이유와 제외어 목록은 그쪽 주석
from _matching import group_rx
# 2026-12-18: 식약처 원료성분 목록(ingredients 기준)에 없는 성분만으로 된 그룹 → ingredients.group_ids 구성원 0
#   성분을 따로 추가하지 않고(식약처 기준 유지), 판정은 제품 INCI 원문에 target_a 정규식을 직접 적용하라고 규칙에 적음 (X16이 이 그룹을 씀)
#   2026-12-23: 벤조일퍼옥사이드·아젤라익애씨드는 03이 식약처 제한성분 자료로 추가해 구성원이 생김 → 뺌
NOT_IN_MFDS = {'HYDROQUINONE': '하이드로퀴논은'}
NOT_IN_GROUP_NOTE = '그룹 성분이 식약처 원료성분 목록에 없어 ingredients.group_ids 구성원 0 → 제품 INCI 원문에 해당 G- 행 target_a 정규식을 직접 적용'
# 2026-12-27: 그룹 정의에 출처 번호를 연결. 출처는 그룹 이름·설명을 뒷받침할 뿐이고, 어떤 성분을 묶을지(target_a)는 팀이 정한 기준이라 등급은 그대로
#   칸이 하나라 대표 출처만 넣고 무엇을 확인했는지는 문구 끝에 적음. 논문은 sources에 낱개로 없어 PMC 묶음 번호를 씀
GROUP_REF = {'AHA': ('PMC', 'PMC12536229(글라이콜릭·시트릭·말릭·타타릭·락틱애씨드를 AHA로 설명, 만델릭은 없음)'),
             'BHA': ('PMC', 'PMC10974767(살리실릭애씨드를 BHA로 설명)'),
             'PHA': ('PMC', 'PMC10221517(글루코노락톤), PMC12388456(락토바이오닉애씨드). 갈락토오스가 PHA라는 근거는 못 찾음'),
             'RETINOID': ('EU_RETINOL', 'EU 2024/996(레티놀·레티닐아세테이트·레티닐팔미테이트의 한도. 다른 성분은 없음)'),
             'VITC_LAA': ('PMC', 'PMC11435238(흡수에 pH 3.5 미만 필요), PMC10144955(산성에서 가장 안정)'),
             'VITC_DERIV': ('PMC', 'PMC11736994(아스코빌팔미테이트·소듐아스코빌포스페이트를 비타민C 유도체로 설명)'),
             'NIACINAMIDE': ('MFDS_API', '식약처 원료성분 자료의 성분명'), 'TXA': ('MFDS_API', '식약처 원료성분 자료의 성분명'),
             'FERULIC': ('MFDS_API', '식약처 원료성분 자료의 성분명'), 'AZELAIC': ('MFDS_API', '식약처 제한성분 자료의 성분명'),
             'BPO': ('KR_SAFETY', '한국 안전기준 별표 1(금지). EU는 부속서 III 94번'),
             'HYDROQUINONE': ('KR_SAFETY', '한국 안전기준 별표 1(금지). EU는 부속서 II 1339번'),
             'DM_OXAZOLIDINE': ('KR_SAFETY', '한국 안전기준 별표 2(보존제 0.05%, pH 6 초과). EU는 부속서 V 45번'),
             'PH_ADJ_BASE': ('KR_SAFETY', '한국 안전기준 별표 2(pH 조정 목적이면 최종 pH 11 이하)'),
             'PEROXIDE': ('EU_ANNEX', 'EU 부속서 III 12번(과산화수소와 이를 내는 물질, 카바마이드퍼옥사이드 포함)'),
             'KOJIC': ('EU_ANNEX', 'EU 부속서 III 375번(얼굴·손 1%)'),
             'ARBUTIN': ('EU_ANNEX', 'EU 부속서 III 377번(알파 얼굴 크림 2%)·378번(베타 얼굴 크림 7%)'),
             'UV_ORGANIC': ('EU_ANNEX', 'EU 부속서 VI(자외선차단제 목록)'), 'UV_MINERAL': ('EU_ANNEX', 'EU 부속서 VI 27번(티타늄디옥사이드)·30번(징크옥사이드)'),
             'VITE': ('PMC', 'PMC10144563(토코페롤과 토코페릴아세테이트를 비타민E로 설명)'),
             'PEPTIDE': ('PMC', 'PMC11834113(팔미토일트라이펩타이드·팔미토일펜타펩타이드 등을 펩타이드로 설명)'),
             'COPPER_PEPTIDE': ('PMC', 'PMC11834113(카퍼트라이펩타이드-1을 펩타이드의 예로 듦)'),
             'ESSENTIAL_OIL': ('PMC', 'PMC13070715(정유에 향료 알레르기 유발 성분이 들어 있음)')}
require(set(GROUP_REF) == {g['group_id'] for g in groups}, set(GROUP_REF) ^ {g['group_id'] for g in groups})
for g in groups:
    empty = (f" · {NOT_IN_MFDS[g['group_id']]} 식약처 원료성분 목록에 없어 ingredients.group_ids 구성원 0 → 판정은 제품 INCI 원문에 target_a 정규식을 직접 적용(group_ids로 찾지 말 것)"
             if g['group_id'] in NOT_IN_MFDS else '')
    add(rule_id=f"G-{g['group_id']}", rule_type='group', target_a=group_rx(g['group_id'], g['inci_regex']), kind='성분 그룹', severity='참고',
        message=f"{g['group_name']}" + (f" · {g['note']}" if g['note'] else '') + (f" · 핵심 성분 {g['core_ids']}" if g['core_ids'] else '') + ' · INCI 정규식(대문자) 매칭 · 팀 정의' + (' (계열 부분일치 유지)' if g['group_id'] == 'PEPTIDE' else '(2026-12-18 앞뒤 경계 추가)') + empty + f" · 출처: {GROUP_REF[g['group_id']][1]}",
        grade='yellow', source_id=SID[GROUP_REF[g['group_id']][0]])
# 3-2 pH 42
# 2026-12-18: CIR(sources '미국 CIR')은 이용 범위표상 화면 '링크만'·RAG·학습 불가·본문 사용은 CIR 허가 필요
#   → 보고서 내용을 요약한 행은 내용을 빼고 '보고서·쪽·링크'만 남김(가장 엄격한 값). 원래 문구는 _보관_미사용자료/CIR문구정리전_2026-12-18
CIR_LINK_ONLY = {'PH10', 'PH11', 'PH12', 'PH13', 'PH17', 'PH24', 'PH25', 'PH27'}
CIR_FIX = {'PH16': 'CIR 2025 아스코빌글루코사이드 보고서에 안정성 관련 pH 언급 있음(아래 행 링크). SAP/MAP 2005 보고서에는 제형 pH 없음',
           'PH26': 'CIR 2026 아스코빅애씨드 재검토·2005 보고서 확인: 제형 pH 없음(pH 관련 시험 내용은 위 행 링크의 보고서에서 직접 확인). 안전 상한·하한은 원료사 TDS 확인 필요',
           # 2026-12-20: 보고서 내용을 옮긴 설명(용도·언급·시험 종류)을 빼고 '확인함 · 제형 pH 없음 · 보고서'만
           'PH09': 'CIR 2025 보고서 확인: 권장·제형 pH 없음(pH 관련 시험은 아래 행 링크). 적정 범위는 원료사 TDS·문헌 확인 필요',
           'PH14': 'CIR 2026 글리코락톤 보고서(IJT 45 Suppl 2) 확인: 화장품 제형 pH 없음. 원료사 TDS 확인 필요',
           'PH15': 'CIR 레티놀 2008 재검토 요약·2017 재검토 문서 확인: 제형 pH 없음. 1987 원보고서는 확인 못 함(미확인). 원료사 TDS 확인 필요',
           'PH20': 'CIR 2012 디카복실산 보고서(IJT 31 Suppl 1) 확인: 제형 pH 없음',
           'PH21': 'CIR 2010 보고서(IJT 29 Suppl 4)·데이터시트 확인: 제형 pH 없음. 원료사 TDS 확인 필요',
           'PH28': 'CIR 2005 보고서 확인: 안정 pH 없음(pH 관련 시험은 위 행 링크). 원료사 TDS 확인 필요'}
CIR_STATUS_STD = {'PH26': 'CIR 확인함 · 수치 없음 · 원료사 공개 TDS 참고값 있음(🟡 행)'}   # '흡수 근거만'도 보고서 내용이라 표준 문구로
NO_CIR_REPORT = {'PH22', 'PH23'}   # 'CIR 보고서 없음' 행은 CIR 출처로 연결하지 않음
PH_OTHER_SUBSTANCE = {'PH41': '아젤라익애씨드 그룹 값 아님(PAD는 다른 물질 · 원 값 pH 5.5~7.5)'}
for i, p in enumerate(ph, 1):
    rid = f'PH{i:02d}'
    s = fix(p['source'], rid)
    sid = SID['TDS'] if p['kind'].startswith('원료사 공개 TDS') else first_source(s)
    msg = f"{p['condition']} · 상태: {p['status']} · 근거: {s}"
    if rid in CIR_LINK_ONLY:
        require(sid == SID['CIR'], rid)
        msg = f"CIR 안전성 보고서에 이 성분의 pH 관련 시험·인용 내용 있음 — 내용은 링크의 보고서에서 직접 확인 · 상태: CIR 이용 조건(링크만·RAG·학습 불가)으로 내용 요약 안 함 · 근거: {s}"
    elif rid in CIR_FIX:
        require(sid == SID['CIR'], rid)
        msg = f"{p['condition']} · 상태: {CIR_STATUS_STD.get(rid, p['status'])} · 근거: {CIR_FIX[rid]}"
    elif rid in NO_CIR_REPORT:
        sid = ''
    # 2026-12-20: PH41은 아젤라익애씨드가 아니라 유도체 포타슘아젤로일다이글리시네이트(PAD) 원료 값
    #   → AZELAIC 그룹 pH 범위 계산에 들어가지 않게 ph_min·ph_max를 비우고 참고 전용으로 (수치는 message에 그대로)
    pmin, pmax, kind = num(p['ph_min']), num(p['ph_max']), p['kind']
    if rid in PH_OTHER_SUBSTANCE:
        pmin, pmax, kind = '', '', '참고 전용(다른 물질)'; msg = f"{PH_OTHER_SUBSTANCE[rid]} · {msg}"
    # 2026-12-20: 식약처 원료성분 목록에 없는 그룹(구성원 0)을 쓰는 행에도 판정 방법을 적음
    if p['group_id'] in NOT_IN_MFDS: msg += f" · {NOT_IN_GROUP_NOTE}"
    add(rule_id=rid, rule_type='ph', target_a=p['group_id'], ph_min=pmin, ph_max=pmax, kind=kind,
        severity='경고' if p['grade'] == '🟢' else '참고', message=msg, grade=GRADE[p['grade']], source_id=sid)
# 3-3 충돌·시너지 18 (등급: 규제 근거 green · 논문 2편 이상 yellow · 없으면 red — 조합 근거표 미사용)
CONF_SRC = {'X01': first_source('ASEAN'), 'X06': SID['REG_TEXT'], 'X16': SID['EU_ANNEX']}
# 2026-12-27: 근거가 확인된 규칙만 출처 번호를 더 채움. 나머지(X04·X05·X17)는 규칙을 뒷받침하는 자료를 찾지 못해 비워 둠
#   논문은 sources에 낱개로 없어 PMC 묶음 번호를 쓰고, 어느 논문인지는 문구 끝에 적음. 등급은 근거 문장 116개의 판정으로만 정하므로 그대로
#   X09·X18 논문 3편은 담당자가 2026-12-27에 확인함. 직접 시험한 결과가 아니라 배경 설명 문장임
#   X02·X03·X08은 담당자가 문장을 보고 넣기로 함(2026-12-27). X08 논문은 화장품 논문이 아니라 papers에는 넣지 않음
CONF_REF = {'X02': ('US_LABEL', '아다팔렌 설명서(미국, 2026-06-03): AHA·글리콜릭애씨드 제품을 피하라고 안내. 의약품 경고이며 화장품 레티놀을 시험한 것은 아님'),
            'X03': ('US_LABEL', '트레티노인 젤 설명서(미국, 2026-04-29): 살리실산과 함께 쓰면 자극 위험이 커질 수 있다고 안내. 의약품 경고이며 화장품 레티놀을 시험한 것은 아님'),
            'X08': ('PMC', 'PMC12608317(과산화수소가 비타민C를 산화시킴. 고분자 합성 실험의 설명이며 화장품을 시험한 것은 아님)'),
            'X07': ('WHEY', 'PMID 28780108(벤조일퍼옥사이드로 표백한 유청 단백질에서 비타민C 등이 줄어듦. 식품 시험이며 화장품을 시험한 것은 아님, 초록만 확인)'),
            'X10': ('TDS', '구리펩타이드 권장 pH 5.0~7.0(PH35, 원료사 자료)'),
            'X11': ('PMC', 'PMC13029213, PMC13858891(함께 쓴 연구, 사람 확인)'),
            'X12': ('TDS', '나이아신아마이드 권장 pH 6(PH29, 원료사 자료) · AHA pH 3.5 이상(PH02, ASEAN)'),
            'X13': ('PMC', 'PMC12568756, PMC12793811, PMC11511287, PMC12198435(사람 확인)'),
            'X14': ('PMC', 'PMC12198435, PMC12793811(사람 확인)'),
            'X15': ('PMC', 'PMC13184438(1편, 사람 확인)'),
            'X09': ('PMC', 'PMC11511287, PMC11435238(구리·금속 이온이 비타민C를 분해함. 구리펩타이드를 직접 시험한 것은 아님, 사람 확인)'),
            'X18': ('PMC', 'PMC12471997(무기·유기 차단 성분을 섞어 광안정성을 높임, 사람 확인)')}
CONF_SRC |= {k: SID[s] for k, (s, _) in CONF_REF.items()}
# 2026-12-18: 규제 근거는 규칙의 일부만 뒷받침하고 나머지 주장(X01 '자극', X06 '레티노이드 산화')은
#   지지 논문 0편(미확인) → 가장 엄격한 값 원칙으로 green 대신 yellow. 규칙 전체가 규제 내용인 X16은 green 유지
# 2026-12-20: X06 'EU 화장품에는 BPO 사용 불가'는 사실과 다름 — EU·UK·ASEAN 부속서 III 94는 인조손톱 시스템 전문가용 0.7%만 허용(제한)
#   regulations: KR 별표1 금지(각국 규제 원문) · EU III 94(EU 화장품 규정) · UK III 94 · ASEAN III 94.
#   source_id 칸은 하나라 각국 규제 원문 그대로 두고, EU 출처 번호는 문구에 적음(번호는 SID에서 읽음)
CONF_MSG_FIX = {'X06': ('한국·EU 화장품에는 BPO 사용 불가', '한국 화장품에는 BPO 사용 불가(별표1 금지), EU·UK·ASEAN은 부속서 III 94 인조손톱 시스템 전문가용 0.7%만 허용(EU 출처 source ' + str(SID['EU_ANNEX']) + ')')}
REG_PARTIAL = {'X01': "'자극' 주장은 규제 근거 밖·지지 논문 0편", 'X06': "'레티노이드 산화' 주장은 지지 논문 0편"}
# 근거 문장 검수 결과 반영 (2026-12-18): _기록/rules_검수_근거문장_1차판정.csv
#   '사람 확인' 칸이 있으면 그 값, 없으면 '1차 판정'(Claude). 규제 근거가 아닌 규칙은 '지지' 논문 2편 이상이면 yellow, 아니면 red
JUDGE_FILE = os.path.join(LOG, 'rules_검수_근거문장_1차판정.csv')
judge = {}
if os.path.exists(JUDGE_FILE):
    for j in rd(JUDGE_FILE):
        judge[(j['rule_id'], j['pmcid'], j['sentence'][:120])] = (j['사람 확인'].strip() or j['1차 판정'], '사람' if j['사람 확인'].strip() else 'Claude 1차')
jcount = collections.defaultdict(lambda: collections.defaultdict(set)); unjudged = collections.Counter(); jby = collections.defaultdict(collections.Counter)
for e in ev:
    v = judge.get((e['rule_id'], e['pmcid'], e['sentence'][:120]))
    if v: jcount[e['rule_id']][v[0]].add(e['pmcid']); jby[e['rule_id']][v[1]] += 1
    else: unjudged[e['rule_id']] += 1
for c in conf:
    reg = c['evidence_plan'].startswith('규제'); k = c['rule_id']; pc, sc = n_pap.get(k, 0), n_sent.get(k, 0)
    jc = jcount.get(k, {}); sup = len(jc.get('지지', ()))
    if judge and not unjudged[k]:   # 검수 반영
        grade = ('yellow' if k in REG_PARTIAL and sup < 2 else 'green') if reg else ('yellow' if sup >= 2 else 'red')
        paper = (f" · 논문 검수(사람 확인 {jby[k]['사람']}문장" + (f" · Claude 1차 {jby[k]['Claude 1차']}문장, 사람 확인 필요" if jby[k]['Claude 1차'] else "") + "): 지지")+f" {sup}편 · 간접 {len(jc.get('간접', ()))}편 · 반대 {len(jc.get('반대', ()))}편 · 무관 {len(jc.get('무관', ()))}편" if pc else ''
    else:                           # 검수 전: 후보 논문 수 기준
        grade = 'green' if reg else ('yellow' if pc >= 2 else 'red')
        paper = f" · 관련 문장 후보 {sc}개(논문 {pc}편) — 규칙 내용을 직접 뒷받침하는지 검수 필요" if pc else ''
    status = ('규제 부분은 원문 확인 · 화학 반응 주장은 미확인' if reg and c['group_a'] == 'BPO' else ('규제 원문 근거' if reg else '')) + \
             (f" · 등급 yellow: {REG_PARTIAL[k]}" if grade == 'yellow' and k in REG_PARTIAL else '') + \
             (paper or (' · 논문 근거 후보 없음(미확인)' if not reg else ''))
    sev = c['severity'] if c['severity'] in SEV_OK else '참고'
    kind = c['type'] if c['severity'] != '시너지' or '시너지' in c['type'] else f"시너지 · {c['type']}"
    cmsg = c['message']
    if k in CONF_MSG_FIX:
        old, new = CONF_MSG_FIX[k]; require(old in cmsg, k); cmsg = cmsg.replace(old, new)
    if k in CONF_REF: status = status.replace('논문 근거 후보 없음(미확인)', '화장품에서 시험한 논문 후보 없음' if k == 'X07' else '두 성분을 함께 시험한 논문 후보 없음')
    if c['group_a'] in NOT_IN_MFDS or c['group_b'] in NOT_IN_MFDS: status += f" · {NOT_IN_GROUP_NOTE}"
    add(rule_id=k, rule_type='conflict', target_a=c['group_a'], target_b=c['group_b'], kind=kind, severity=sev,
        message=f"{cmsg} · {status.strip(' ·')} · 근거 계획: {c['evidence_plan']}" + (f" · 출처: {CONF_REF[k][1]}" if k in CONF_REF else ''), grade=grade, source_id=CONF_SRC.get(k, ''))
# 3-4 처방 점검 10
# 2026-12-27: F07·F08은 규제표, F10은 제품 자료를 읽는 규칙이라 그 출처를 연결. F02·F03·F06은 다른 규칙을 조합하는 팀 계산 기준이라 비워 둠
FORM_SRC = {'F07': SID['REG_TEXT'], 'F08': SID['REG_TEXT'], 'F10': SID['OBF']}
F_GRADE = {'F01': 'green', 'F04': 'green', 'F05': 'green', 'F07': 'green', 'F08': 'green', 'F09': 'green'}
F_SEV = {'주의/경고': '주의', '표시 의무': '경고'}
for f in form:
    s = fix(f['source'], f['rule_id']); logic = fix(f['logic'], f['rule_id'])
    sev = F_SEV.get(f['severity'], f['severity'])
    note = {'주의/경고': ' (2개 이상 주의, 3개 이상 경고)', '표시 의무': ' (표시 의무)'}.get(f['severity'], '')
    add(rule_id=f['rule_id'], rule_type='formula', kind='처방 점검', severity=sev, message=f"{f['name']}: {logic}{note} · 근거: {s}",
        grade=F_GRADE.get(f['rule_id'], 'yellow'), source_id=FORM_SRC.get(f['rule_id']) or (first_source(s) if f['rule_id'] in F_GRADE else ''))
# 3-5 광고 표현 169
AD_KR_FILE = 'ad_expressions_kr_2026-11-30.csv'   # 읽기·8장 기록 같이 씀
KR = rd(os.path.join(RAW, '규제표', AD_KR_FILE))
JP = rd(os.path.join(RAW, '규제표', 'ad_efficacy_jp_56.csv'))
# 2026-12-18: 원본 CSV에 PDF 줄바꿈 자리 공백이 단어 안에 남음('코스 메슈티컬') → 글자 매칭이 안 됨
#   가이드라인 PDF(kr_mfds_cosmetic_ad_guideline_0086-08) 원문대로 붙임. '표현1)'·'지수2)'의 각주 번호는 뗌
AD_FIX = [('활성화시 킨다', '활성화시킨다'), ('억제 한다', '억제한다'), ('정보제 공을', '정보제공을'), ('코스 메슈티컬', '코스메슈티컬'),
          ('의약 품', '의약품'), ('피부 과시술용', '피부과시술용'), ('않았 다는', '않았다는'), ('엑소 좀', '엑소좀'), ('들어 있 는', '들어 있는'),
          ('다르거 나', '다르거나'), ('바르 는', '바르는'), ('대한화장품 협회', '대한화장품협회'), ('에 서', '에서'), ('테트라 히드로칸나비놀', '테트라히드로칸나비놀'),
          ('칸나비디 올', '칸나비디올'), ('명칭이 나', '명칭이나'), ('내수성자 외선차단지수', '내수성자외선차단지수'), ('자외선A차단등 급', '자외선A차단등급'),
          ('표현1)', '표현'), ('지수2)', '지수'), ('규 정', '규정'), ('사 용', '사용'), ('유기농화 장품', '유기농화장품'), ('심사 받은', '심사받은'),
          ('보호 하는', '보호하는'), ('불가 능', '불가능'), ('가이드 라인', '가이드라인'), ('방지 하기', '방지하기')]
# 2026-12-18: 남은 줄바꿈 공백도 원문(PDF)대로 붙이고, 가운뎃점 3종(· ‧ ․)을 '·' 하나로, '진단· 치료'의 점 뒤 공백 제거
AD_FIX += [('경우 에는', '경우에는'), ('사용 하려면', '사용하려면'), ('대한화장 품협회', '대한화장품협회'), ('원료시험성 적서', '원료시험성적서')]
# 2026-12-20: PDF 줄 끝(공백 없는 줄바꿈)에서 띄어진 곳 — '뛰어 나다'(p.10→11), 같은 문서 다른 곳에서 붙여 쓰는
#   '제조관리기록서'·'기능성화장품'·'無(무)' — PDF에서 줄바꿈 자리임을 확인한 곳만(13쪽 KR-AD-060 '· 기능성 화장품 심사'는 원문 띄어쓰기라 그대로).
#   '이너 케어'·'피부 노화'는 원문도 띄어 쓰는 경우가 있어 그대로
AD_FIX += [('뛰어 나다', '뛰어나다'), ('제조 관리기록서', '제조관리기록서'), ('또는 기능성 화장품 안전성', '또는 기능성화장품 안전성'),
           ('개선 기능성 화장품으로서', '개선 기능성화장품으로서'), ('無 (무)', '無(무)')]
def ad_fix(v):
    for bad, good in AD_FIX: v = v.replace(bad, good)
    v = v.replace('‧', '·').replace('․', '·')
    return re.sub(r'(?<=[가-힣])·\s+(?=[가-힣])', '·', v)
# 2026-12-20: '표현1)'의 각주 번호를 떼면서 각주 내용이 빠짐 → 예외·비고 앞에 각주 원문을 붙임
#   (가이드라인 PDF 19쪽 각주 1). 배합금지 원료 무첨가 표현은 KR-AD-072(금지 표현)가 우선
AD_FOOTNOTE = {'KR-AD-111': '각주 1) 금지표현(배합금지 원료를 사용하지 않았다는 표현)을 제외한 경우에 한함 → 배합금지 원료의 무(無) 표현은 KR-AD-072(금지 표현) 적용',
               #'지수2)'의 각주 2) 원문
               'KR-AD-113': '각주 2) ISO 16128: 화장품의 천연·유기농 계산값을 얻기 위한 방법(가이드라인)'}
for r in KR:
    r = {**r, 'expression': ad_fix(r['expression']), 'exception_or_note': ad_fix(r['exception_or_note']), 'category': ad_fix(r['category'])}
    if r['id'] in AD_FOOTNOTE:
        _rest = r['exception_or_note'].strip().lstrip('·').strip()
        r['exception_or_note'] = AD_FOOTNOTE[r['id']] + (' · ' + _rest if _rest else '')
    add(rule_id=r['id'], rule_type='ad_expression', country_code=r['country'], target_a=r['expression'].strip(), kind=r['kind'],
        severity={'금지 표현': '경고', '실증 필요': '주의'}[r['kind']],
        message=f"{r['category'].strip()}" + (f" · 예외·비고: {r['exception_or_note'].strip()}" if r['exception_or_note'].strip() else '') + f" · 근거: {r['law_ref']} · {r['source']}",
        grade='green', source_id=SID['AD_KR'])
for r in JP:
    add(rule_id=r['id'], rule_type='ad_expression', country_code=r['country'], target_a=r['expression_ja'].strip(), kind='허용 효능',
        severity='참고', message=f"일본 화장품 효능 범위 56항목 중 {r['no']}번(이 범위 안의 표현만 허용) · 근거: {r['source']}", grade='green', source_id=SID['AD_JP'])

# 2026-12-23: ASEAN 광고 지침(피부 제품 예시)·EU 광고 공통 기준·인도네시아·태국 자국 지침. 나라마다 한 행(rule_id 끝이 국가 코드)
#   kind가 '기준'으로 끝나는 행(금지 기준·실증 기준)은 단어 목록이 아니라 작성 기준이라 글자로 찾지 않음(EU·영국은 모두 기준).
#   원문 한 칸에 표현이 여럿 묶인 행은 search에 완성된 문구로 풀어 적고(';'로 구분), 원문은 message에 남김.
#   영국은 같은 기준을 유지(legislation.gov.uk/eur/2013/655, 2026-12-23 확인)
COUNTRIES = rd(os.path.join(OUT, 'countries.csv'), 'utf-8')
def countries_in(*jurisdictions):
    return sorted(c['country_code'] for c in COUNTRIES if c['jurisdiction_code'] in jurisdictions)


AD_REGION = {'ASEAN': (countries_in('ASEAN'), sid_by_file('asean_claims_guideline_NPRA_annex1_part8.pdf'),
                       '금지 표현의 예시이며 전체 목록이 아님 · 최종 판단은 각 나라 관청'),
             'EU': (countries_in('EU', 'UK'), sid_by_file('eu_reg_655_2013_claims_criteria.pdf'), '단어 목록이 아니라 문구를 쓸 때 지킬 기준이며 규정의 모든 항목은 아님'),
             'IDN': (('IDN',), source_id('인도네시아 BPOM 규정 3/2022'), '원문이 예시로 든 표현이며 전체 목록이 아님 · 비슷한 허용 표현이 있어 글자만 보고 막지 않고 낱말 단위로 찾음'),
             # 태국은 문서가 셋이라 근거(ref) 앞부분으로 출처를 고름
             'THA': (('THA',), {'태국 FDA 화장품 광고 안내서': source_id('태국 FDA 화장품 광고 안내서'), '태국 FDA 광고 문구 요약표': source_id('태국 FDA 화장품 광고 문구 요약표'),
                                '태국 FDA 효능 문구 지침': source_id('태국 FDA 효능 문구 지침')}, '원문이 예시로 든 표현이며 전체 목록이 아님 · 비슷한 허용 표현이 있어 글자만 보고 막지 않음')}
AD_MORE = rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ad_expressions_asean_eu.csv'))
for r in AD_MORE:
    codes, sid, note = AD_REGION[r['region']]
    if isinstance(sid, dict):
        hit = [v for k, v in sid.items() if r['ref'].startswith(k)]
        require(len(hit) == 1, ('광고 표현 출처를 고를 수 없음', r)); sid = hit[0]
    for code in codes:
        add(rule_id=f"{r['region']}-AD-{r['id']}-{code}", rule_type='ad_expression', country_code=code, target_a=r['search'] or r['expression'], kind=r['kind'],
            severity='주의' if r['kind'].startswith('실증') else '경고', grade='green', source_id=sid,
            message=r['ko'] + (f" · 원문: {r['expression']}" if r['search'] else '') + (f" · 고치는 방향: {r['direction']}" if r['direction'] else '') + f" · {note} · 근거: {r['ref']}")

# ── 4. 설계 제약 검사 ──
C = {c['country_code'] for c in COUNTRIES}
ids = [r['rule_id'] for r in rows]; require(len(ids) == len(set(ids)), '규칙 코드 중복')
for r in rows:
    require(r['rule_type'] in ('group', 'conflict', 'ph', 'formula', 'ad_expression') and r['grade'] in ('green', 'yellow', 'red') and r['kind'] and r['message'])
    check_len('rules', r)
    if r['ph_min'] and r['ph_max']: require(float(r['ph_min']) <= float(r['ph_max']))
    if r['rule_type'] == 'conflict': require(r['target_a'] and r['target_b'])
    if r['rule_type'] == 'ad_expression': require(r['country_code'] in C and r['target_a'])
    if r['country_code']: require(r['country_code'] in C)
    if r['source_id']: require(any(s['source_id'] == str(r['source_id']) for s in sources()))
gids = {g['group_id'] for g in groups} | {'(전체)'}
require(all(r['target_a'] in gids for r in rows if r['rule_type'] in ('ph', 'conflict')) and all(r['target_b'] in gids for r in rows if r['rule_type'] == 'conflict'))

COLS = table_cols('rules')
write(os.path.join(OUT, 'rules.csv'), rows, COLS)
write(os.path.join(LOG, 'rules_검수_근거문장후보.csv'), ev, ['rule_id', 'pmcid', 'year', 'part', 'sentence', 'url', 'license'], bom=True)
replaced += [{'rule_id': f'G-{v}', '바꾸기 전': f'그룹 코드 {k}', '바꾼 뒤': f'그룹 코드 {v} (rule_id 20자 제한)'} for k, v in CODE.items()]
write(os.path.join(LOG, 'rules_근거문구_변경.csv'), replaced, ['rule_id', '바꾸기 전', '바꾼 뒤'], bom=True)

# ── 5. 8장 기록 ──
cnt = collections.Counter(r['rule_type'] for r in rows); gr = collections.Counter(r['grade'] for r in rows)
need = [r for r in rows if r['rule_type'] == 'conflict' and n_pap.get(r['rule_id'])]
update_record('rules', {
    '테이블': 'rules',
    '원본 파일': '규칙 정의: data/pipelines/preprocessing/rules_definitions.py · 근거 문장: 원본데이터/논문/epmc_papers.csv·combo_papers_pmc.csv·fulltext_xml · 광고: 원본데이터/규제표/' + AD_KR_FILE + '·ad_efficacy_jp_56.csv',
    '원본 행 수': f"정의 {len(groups) + len(conf) + len(ph) + len(form)} (그룹 {len(groups)} · 충돌 {len(conf)} · pH {len(ph)} · 처방 {len(form)}) · 광고 {len(KR)}+{len(JP)}+{len(AD_MORE)}(ASEAN·EU, 나라별로 나눔) · 논문 문서 {len(docs)}",
    '결과 행 수': f"{len(rows)} (" + ' · '.join(f'{k} {v}' for k, v in cnt.items()) + ')',
    '제외 행 수와 사유': '0 · 원본에 없는 combo_pair_summary.csv·cir_core_status.csv 미사용(충돌 등급은 논문 수로만)',
    '매칭률': f"출처 ID 연결 {sum(bool(r['source_id']) for r in rows)}/{len(rows)} · 등급 green {gr['green']} · yellow {gr['yellow']} · red {gr['red']}",
    '결측(미확인) 수': f"출처 ID 없음 {sum(not r['source_id'] for r in rows)}(그룹 정의·논문 근거 규칙·계산 규칙) · pH 수치 없음 {sum(r['rule_type']=='ph' and not r['ph_min'] and not r['ph_max'] for r in rows)}",
    '사람 검수 필요 수': f"충돌 규칙 근거 문장 {len(ev)}개(규칙 {len(need)}개) — Claude 1차 판정 반영, 사람 확인 {sum(1 for v in judge.values() if v[1]=='사람')}개 · 판정 없는 문장 {sum(unjudged.values())} · 근거 문구 변경 {len(replaced)}",
    '처리 일시': today,
})
print(f"rules.csv {len(rows)}행", dict(cnt), dict(gr), '출처 연결', sum(bool(r['source_id']) for r in rows), '근거 문장 후보', len(ev), '문구 변경', len(replaced))
for c in conf: print(' ', c['rule_id'], c['group_a'], c['group_b'], next(r['grade'] for r in rows if r['rule_id'] == c['rule_id']), n_pap.get(c['rule_id'], 0))
