# evidence.csv 생성 — 성분별 논문 근거 문장 (설계 evidence 표의 efficacy·concentration 행) · 2026-12-22 이슈 #22
# 입력: 가공데이터_수집단계초안/성분효능/ingredient_efficacy_evidence.csv(수집 단계에서 뽑은 문장, 5,343행)
#       같은 폴더의 ingredient_concentration_evidence.csv(농도를 언급한 문장)
#       전처리데이터/ingredients.csv(03), papers.csv(07)
# 출력: 전처리데이터/evidence.csv · _기록/evidence_제외목록.csv(효능) · _기록/evidence_농도_제외목록.csv(읽고 뺀 농도 문장) · _기록/evidence_조합_제외목록.csv · _기록/evidence_수치_제외목록.csv
# 규칙:
#   - 07을 통과한 논문(CC BY·CC0, 2023~2026, 철회·주제 밖 제외)의 문장만. INCI가 성분 표에 없으면 제외(PDRN만 표준 INCI로 바꿔 찾음)
#   - 한 문장에 효능이 여러 개면 효능마다 한 행(설계의 effect_code는 한 칸에 하나). 문장 순서는 원본 순서 그대로
#   - 같은 성분·논문·효능·문장은 한 번만
#   - 다른 물질의 문장이면 문장에 적힌 성분으로 옮기고, 옮길 곳이 없거나 본문이 아니면 relation에 표시해 남김(_evidence_names.py, 2026-12-23 사용자 결정)
#   - 사람이 검수하지 않은 문장이라 review_status는 모두 '자동 추출'
#   - 농도(concentration)는 성분 이름 바로 옆에 적힌 바르는 제품의 배합 농도만(_concentration.py). 권장량·규제 한도가 아님
#   - 이슈 #49에서 더한 논문 31편은 자동으로 뽑지 않고 evidence_added.csv(이 폴더)에 고른 것만 넣음. 섞은 제품을 시험한 논문이 많아
#     키워드로 뽑으면 제품 효과가 성분 하나의 효능으로 들어가기 때문. 표에는 문장을 찾을 짧은 글(anchor)만 있고 문장은 원본에서 그대로 가져옴
#   - 두 성분이 함께 나오기만 한 문장('함께 언급')과 '시너지 후보'·'주의 후보', 개선율(result)·순도(purity)·참고 수치(number) 문장도 종류를 나눠 넣음(_evidence_restore.py, 2026-12-23 사용자 결정)
#     모두 읽고 정한 판정은 evidence_restore_review.csv. 개선율은 그 성분의 결과로 확인한 것만, 다른 물질이 이어진 행은 뺌
#   - 2026-12-24 전체 논문 수집에서 고른 행(원본데이터/논문/전체수집_2026-12-24/정리파일_추가분/evidence_추가분.csv)을 뒤에 붙임
#   - 효능 문장은 모두 읽은 판정(evidence_reading.csv)으로 relation 표시와 효능을 바로잡고, 행 하나씩 고친 것은 evidence_fixes.csv(2026-12-24)
#   - relation '시너지'·'주의'인 조합(combo)은 위 31편과 기존 논문 전체(2026-12-23에 제목·초록의 조합 문장을 다시 읽음)에서 고른 것만(evidence_added.csv). 문장이 두 성분을 함께 쓴 효과가 더 크다고 직접 말할 때만 '시너지'(다른 연구를 인용한 설명은 뺌)
import collections, html, os
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, RAW, OUT, LOG, today, rd, write, update_record, table_cols, check_len, require
from _matching import INLINE_TAG
import _concentration, _evidence_added, _evidence_names, _evidence_reading, _evidence_restore

SRC = os.path.join(BASE, '가공데이터_수집단계초안', '성분효능', 'ingredient_efficacy_evidence.csv')
# 원본의 효능 표기 → ingredients.effect_codes와 같은 코드. 모르는 표기가 나오면 멈춤
EFFECTS = {'보습': '보습', '진정': '진정', '장벽': '장벽', '항산화': '항산화', '각질': '각질', '미백·톤': '미백',
           '주름·탄력': '주름', '피지·모공': '피지', '자외선': '자외선'}

# 원본 표기에 괄호 설명이 붙어 성분 표와 이어지지 않던 이름. EGF·NAD+도 같은 모양이지만 넣지 않음:
#   몸속 성장인자·EGFR 억제제 부작용처럼 화장품 성분 근거가 아닌 문장이 섞여 있음
INCI_FIX = {'SODIUM DNA (PDRN)': 'SODIUM DNA'}
# 2026-12-23: 바르는 EGF를 다룬 것을 읽어 확인한 논문만 넣음(나머지는 EGFR 항암제·몸속 신호 이야기)
EGF, EGF_PAPERS = 'SH-OLIGOPEPTIDE-1 (EGF)', {'PMC13569868', 'PMC11626307', 'PMC13809781'}
# 조합은 '함께 언급'까지 넣으므로 이름이 바뀐 성분을 모두 이음. 엑소좀은 어느 엑소좀인지 정할 수 없어 못 넣음
COMBO_FIX = {**INCI_FIX, EGF: 'SH-OLIGOPEPTIDE-1', 'NICOTINAMIDE ADENINE DINUCLEOTIDE (NAD+)': 'NICOTINAMIDE ADENINE DINUCLEOTIDE'}


def clean(s):
    """글자 꾸밈 태그와 줄바꿈·연속 공백만 정리. 'p < 0.05' 같은 부등호가 지워지지 않게 다른 '<…>'는 건드리지 않음"""
    s = INLINE_TAG.sub('', html.unescape(INLINE_TAG.sub('', s or '')))
    return ' '.join(s.split())


by_inci, inci_of = collections.defaultdict(set), {}
for r in rd(os.path.join(OUT, 'ingredients.csv')):
    if r['inci_name']: by_inci[r['inci_name'].upper()].add(r['ingredient_id']); inci_of[r['ingredient_id']] = r['inci_name'].upper()
papers = {r['paper_id']: r for r in rd(os.path.join(OUT, 'papers.csv'))}

raw = rd(SRC)
rows, excluded, moved, seen, n_dup = [], [], [], set(), 0
for r in raw:
    inci, pid, sentence = r['inci'].strip().upper(), r['pmcid'].strip().upper(), _evidence_names.trim_page(clean(r['sentence']))
    ids = by_inci.get('SH-OLIGOPEPTIDE-1' if inci == EGF and pid in EGF_PAPERS else INCI_FIX.get(inci, inci), set())
    why = []
    if not ids: why.append('성분 표에 없는 INCI')
    elif len(ids) > 1: why.append(f'INCI가 성분 여러 개를 가리킴 {sorted(ids)}')
    if pid not in papers: why.append('논문 목록(papers)에 없음')
    if not sentence: why.append('문장 없음')
    if why:
        excluded.append({'inci': r['inci'], 'pmcid': pid, '문장': sentence, '사유': ' · '.join(why)}); continue
    require(r['year'] == papers[pid]['year'], ('논문 연도가 papers와 다름', pid, r['year'], papers[pid]['year']))
    base = inci_of[next(iter(ids))]
    named, mark = _evidence_names.resolve(base, sentence, papers[pid]['title'])
    if named != [base] or mark: moved.append({'inci': base, 'pmcid': pid, '옮긴 성분': ' · '.join(x for x in named if x != base), '표시': mark, '문장': sentence})
    require(all(len(by_inci[x]) == 1 for x in named), ('옮길 성분이 성분 표에 하나가 아님', named))
    for iid, name in ((next(iter(by_inci[x])), y.strip()) for x in named for y in r['효능'].split('|')):
        require(name in EFFECTS, ('모르는 효능 표기', name))
        key = (iid, pid, EFFECTS[name], sentence)
        if key in seen: n_dup += 1; continue
        seen.add(key)
        rows.append({'evidence_type': 'efficacy', 'ingredient_id': iid, 'ingredient_b': '', 'effect_code': EFFECTS[name],
                     'conc_pct': '', 'relation': mark, 'paper_id': pid, 'sentence': sentence, 'review_status': '자동 추출'})

# ── 농도: 같은 성분·논문·농도에 글자만 조금 다른 문장(하이픈·공백 차이)은 한 번만 ──
n_eff, conc_raw, conc_out, conc_seen, n_conc_dup, used = len(rows), rd(os.path.join(os.path.dirname(SRC), 'ingredient_concentration_evidence.csv')), [], set(), 0, set()
for r in conc_raw:
    inci, pid, sentence = r['inci'].strip().upper(), r['pmcid'].strip().upper(), clean(r['sentence'])
    ids = by_inci.get(INCI_FIX.get(inci, inci), set())
    if len(ids) != 1 or pid not in papers: continue
    iid = next(iter(ids))
    for v in _concentration.find(inci, sentence):
        why = _concentration.READ_OUT.get((pid, inci, v))
        if why:
            used.add((pid, inci, v)); conc_out.append({'inci': r['inci'], 'pmcid': pid, '농도(%)': f'{v:g}', '문장': sentence, '사유': why}); continue
        key = (iid, pid, v, _evidence_restore.key(sentence))
        if key in conc_seen: n_conc_dup += 1; continue
        conc_seen.add(key)
        rows.append({'evidence_type': 'concentration', 'ingredient_id': iid, 'ingredient_b': '', 'effect_code': '',
                     'conc_pct': f'{v:g}', 'relation': '', 'paper_id': pid, 'sentence': sentence, 'review_status': '자동 추출'})
require(used == set(_concentration.READ_OUT), ('읽고 뺀 농도 문장이 원본에 없음 — 목록을 다시 볼 것', set(_concentration.READ_OUT) - used))
n_conc = len(rows)

# ── 이슈 #49: 새 논문 31편에서 읽고 고른 문장 ──
added, added_out = _evidence_added.load(os.path.join(RAW, '논문', '조합논문_추가_2026-12-23'), by_inci)
require({r['paper_id'] for r in added + added_out} <= set(papers), '새 근거의 논문이 papers에 없음')
rows += added

# ── 되살린 문장(2026-12-23 사용자 결정): 함께 언급·후보 조합, 개선율·순도 ──
have = {(r['ingredient_id'], r['ingredient_b'], r['paper_id']) for r in added if r['evidence_type'] == 'combo'}
def one_id(inci):
    ids = by_inci.get(COMBO_FIX.get(inci.strip().upper(), inci.strip().upper()), set())
    return next(iter(ids)) if len(ids) == 1 else ''
combo_raw = rd(os.path.join(BASE, '가공데이터_수집단계초안', '논문', 'combo_pair_evidence.csv'))
review = rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'evidence_restore_review.csv'))
combo_review, number_review = _evidence_restore.load_review(review)
restored, combo_out = _evidence_restore.combo_rows(combo_raw, one_id, papers, have, clean, combo_review, inci_of)
num_out, unread = [], []
num_seen = {(r['ingredient_id'], r['paper_id'], _evidence_restore.key(r['sentence'])) for r in rows if r['evidence_type'] == 'concentration'}
for r in conc_raw:
    inci, pid, sentence = r['inci'].strip().upper(), r['pmcid'].strip().upper(), clean(r['sentence'])
    ids, kind = by_inci.get(INCI_FIX.get(inci, inci), set()), _evidence_restore.number_kind(sentence)
    if len(ids) != 1 or pid not in papers or not kind: continue
    iid = next(iter(ids)); k = (iid, pid, _evidence_restore.key(sentence))
    if k in num_seen: continue
    num_seen.add(k)
    judged = _evidence_restore.judge_number(number_review, pid, inci_of[iid], sentence)
    if judged: judged['used'] = True
    elif kind == 'result': unread.append((pid, inci, sentence)); continue
    decision = judged['decision'] if judged else ''
    if decision == _evidence_restore.DROP:
        num_out.append({'inci': r['inci'], 'pmcid': pid, '종류': kind, '문장': sentence, '사유': judged['reason']}); continue
    if judged and judged['inci_to']:   # 문장에 적힌 성분으로 바로잡음
        iid = one_id(judged['inci_to']); require(iid, ('판정표의 바꿀 성분이 성분 표에 없음', judged['inci_to']))
        if (iid, pid, _evidence_restore.key(sentence)) in num_seen: continue
        num_seen.add((iid, pid, _evidence_restore.key(sentence)))
    relation = decision if decision in _evidence_restore.NUMBER_KINDS else ''
    kind = 'number' if relation else {_evidence_restore.CONC: 'concentration', _evidence_restore.PURE: 'purity', _evidence_restore.RESULT_OK: 'result'}.get(decision, kind)
    for v in judged['value'].split(';') if kind == 'concentration' else ['']:
        restored.append({'evidence_type': kind, 'ingredient_id': iid, 'ingredient_b': '', 'effect_code': '', 'conc_pct': v,
                         'relation': relation, 'paper_id': pid, 'sentence': sentence, 'review_status': '자동 추출'})
require(not unread, ('개선율로 뽑혔지만 읽지 않은 문장 — evidence_restore_review.csv에 판정을 더할 것', unread[:5], len(unread)))
stale = [(x['paper_id'], x['inci_a'], x['inci_b'], x['anchor']) for x in review if not x.get('used')]
require(not stale, ('evidence_restore_review.csv의 행이 원본 문장과 이어지지 않음', stale[:5], len(stale)))
rows += restored

# ── 2026-12-24: 전체 논문 수집에서 고른 근거를 붙이고, 읽은 판정으로 바로잡음 ──
HERE = os.path.dirname(os.path.abspath(__file__))
collected = rd(os.path.join(RAW, '논문', '전체수집_2026-12-24', '정리파일_추가분', 'evidence_추가분.csv'))
require({r['paper_id'] for r in collected} <= set(papers), '전체 수집 근거의 논문이 papers에 없음')
reading = _evidence_reading.load_reading(rd(os.path.join(HERE, 'evidence_reading.csv')))
final_rows, read_out = _evidence_reading.apply_fixes(rows + collected, rd(os.path.join(HERE, 'evidence_fixes.csv')), inci_of)
relabeled, kept, final_keys = [], [], set()
for r in final_rows:
    before = (r['effect_code'], r['relation'])
    if r['evidence_type'] == 'efficacy':
        label = _evidence_reading.reading_of(reading, r)
        r['effect_code'] = _evidence_reading.corrected_effect(label, inci_of[r['ingredient_id']], r['effect_code'])
        r['relation'] = r['relation'] or _evidence_reading.relation_of(label, inci_of[r['ingredient_id']], r['effect_code'])
    key = _evidence_reading.evidence_key(r)
    if key in final_keys: read_out.append({**r, 'reason': '효능을 바로잡으니 이미 있는 행과 같아짐'}); continue
    final_keys.add(key); kept.append(r)
    if before != (r['effect_code'], r['relation']):
        relabeled.append({'evidence_key': key, 'paper_id': r['paper_id'], '전 효능': before[0], '후 효능': r['effect_code'], '전 표시': before[1], '후 표시': r['relation'],
                          '이유': _evidence_reading.exclude_reason(label, inci_of[r['ingredient_id']], r['effect_code']) or '문장이 말하는 효능으로 바로잡음', '문장': r['sentence']})
for r in kept: check_len('evidence', r)

write(os.path.join(OUT, 'evidence.csv'), kept, table_cols('evidence'))
write(os.path.join(LOG, 'evidence_읽고바로잡음.csv'), relabeled, ['evidence_key', 'paper_id', '전 효능', '후 효능', '전 표시', '후 표시', '이유', '문장'], bom=True)
write(os.path.join(LOG, 'evidence_읽고뺌.csv'), read_out, table_cols('evidence') + ['reason'], bom=True)
write(os.path.join(LOG, 'evidence_제외목록.csv'), excluded, ['inci', 'pmcid', '문장', '사유'], bom=True)
write(os.path.join(LOG, 'evidence_성분바로잡음.csv'), moved, ['inci', 'pmcid', '옮긴 성분', '표시', '문장'], bom=True)
write(os.path.join(LOG, 'evidence_농도_제외목록.csv'), conc_out, ['inci', 'pmcid', '농도(%)', '문장', '사유'], bom=True)
write(os.path.join(LOG, 'evidence_조합_제외목록.csv'), combo_out, ['pair', 'a_inci', 'b_inci', 'pmcid', 'signal', '문장', '사유'], bom=True)
write(os.path.join(LOG, 'evidence_수치_제외목록.csv'), num_out, ['inci', 'pmcid', '종류', '문장', '사유'], bom=True)
write(os.path.join(LOG, 'evidence_추가논문_제외목록.csv'), added_out, ['paper_id', '사유'], bom=True)
restored_n = collections.Counter((r['evidence_type'] + ' ' + r['relation']).strip() for r in restored)
kind_n = collections.Counter(r['evidence_type'] for r in added)
conc, rows = rows[n_eff:n_conc], rows[:n_eff]   # 아래 집계는 수집 단계 문장만(새 논문은 added로 따로 셈)
n_sent = len({(r['ingredient_id'], r['paper_id'], r['sentence']) for r in rows})
n_ing = len({r['ingredient_id'] for r in rows})
why_n = collections.Counter(e['사유'].split(' [')[0] for e in excluded)
update_record('evidence', {
    '테이블': 'evidence', '원본 파일': '가공데이터_수집단계초안/성분효능/ingredient_efficacy_evidence.csv · ingredient_concentration_evidence.csv', '원본 행 수': f'효능 {len(raw)} · 농도 {len(conc_raw)}',
    '결과 행 수': f'{len(kept)} (전체 수집에서 붙임 {len(collected)} · 읽고 뺌 {len(read_out)} · 표시·효능 바로잡음 {len(relabeled)} | 그 전 {len(rows) + len(conc) + len(added) + len(restored)}행: 효능 {len(rows)}: 성분 {n_ing} · 문장 {n_sent}, 효능마다 한 행 / 농도 {len(conc)} / 추가 논문 {len(added)} / 되살린 조합·수치 {len(restored)}: ' + ' · '.join(f'{k} {v}' for k, v in restored_n.items()) + ')',
    '제외 행 수와 사유': f'중복 {n_dup} · 제외 {len(excluded)} (' + '; '.join(f'{k} {v}' for k, v in why_n.items()) + ')',
    '매칭률': f'{len(raw) - len(excluded)}/{len(raw)}', '결측(미확인) 수': '-',
    '사람 검수 필요 수': f'{len(rows) + len(conc) + len(added) + len(restored)} (모두 자동 추출)', '처리 일시': today})
print(f'evidence.csv {len(kept)}행(전체 수집 {len(collected)} 붙임 · 읽고 뺌 {len(read_out)} · 바로잡음 {len(relabeled)})')
print(f'수집 단계 효능 {len(rows)}행 · 성분 {n_ing} · 문장 {n_sent} · 중복 {n_dup} · 제외 {len(excluded)}', dict(why_n))
print('효능 문장 표시', dict(collections.Counter(r['relation'] for r in rows if r['relation'])), '· 다른 성분으로 옮긴 원본 행', sum(bool(x['옮긴 성분']) for x in moved))
print(f'농도 {len(conc)}행 · 성분', len({r['ingredient_id'] for r in conc}), '· 문장', len({(r['paper_id'], r['sentence']) for r in conc}), '· 논문', len({r['paper_id'] for r in conc}), f'· 읽고 뺌 {len(conc_out)} · 중복 {n_conc_dup}')
print(f'추가 논문 {len(added)}행', dict(kind_n), '· 논문', len({r['paper_id'] for r in added}), '· 제외 기록', len(added_out))
print(f'되살린 문장 {len(restored)}행', dict(restored_n), '· 수치 제외', len(num_out), '· 조합 제외', len(combo_out), dict(collections.Counter(x['사유'].split(' [')[0] for x in combo_out)))
