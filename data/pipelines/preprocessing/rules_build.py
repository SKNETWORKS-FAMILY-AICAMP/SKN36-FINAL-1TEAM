"""성분 pH·충돌 규칙표 (가공 데이터). 근거는 보유 원문·논문에서 자동 연결, 없으면 '미확인'.
출력: 성분효능/규칙표/ {ingredient_groups, ingredient_ph_ranges, ingredient_conflict_rules, formula_check_rules, rule_evidence_papers}.csv
"""
import csv, re, os, sys, html
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 rules_definitions를 찾게
from rules_definitions import D, groups, ph, conf, form, TR, SIG   # 규칙 정의(데이터)는 rules_definitions.py
csv.field_size_limit(10**9)
R = sys.argv[1]; OUT = os.path.join(R, '성분효능', '규칙표'); os.makedirs(OUT, exist_ok=True)

clean = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()
docs = []
for f in ['논문/epmc_papers.csv', '논문/combo_papers_pmc.csv']:
    with open(os.path.join(R, f), encoding='utf-8-sig') as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        docs.append((r['pmcid'], r['year'], r['license'], r['url'], '초록', clean(r['title']) + '. ' + clean(r['abstract'])))
seen = {d[0] for d in docs}
ftd = os.path.join(R, '논문', 'fulltext_xml')
for fn in os.listdir(ftd):
    with open(os.path.join(ftd, fn), encoding='utf-8', errors='ignore') as fh:
        t = fh.read()
    body = re.sub(r'<ref-list.*?</ref-list>', ' ', t, flags=re.S)
    docs.append((fn[:-4], '', 'cc by/cc0', f'https://pmc.ncbi.nlm.nih.gov/articles/{fn[:-4]}/', '본문', clean(body)))
ev = []
for c in conf:
    a, b = TR.get(c['group_a']), TR.get(c['group_b'])
    if not a or not b: continue
    for pmc, yr, lic, url, part, text in docs:
        if not (a.search(text) and b.search(text)): continue
        for s in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text):
            if len(s) < 600 and a.search(s) and b.search(s) and SIG.search(s):
                ev.append(dict(rule_id=c['rule_id'], pmcid=pmc, year=yr, part=part, sentence=s, url=url, license=lic))
# 중복 문장 제거
uniq, ev2 = set(), []
for e in ev:
    k = (e['rule_id'], e['sentence'][:120])
    if k not in uniq: uniq.add(k); ev2.append(e)
n_ev = defaultdict(int); papers = defaultdict(set)
for e in ev2: n_ev[e['rule_id']] += 1; papers[e['rule_id']].add(e['pmcid'])
# 조합 근거표(논문)에서 그룹 대응 core 쌍 신호
with open(os.path.join(R, '논문', 'combo_pair_summary.csv'), encoding='utf-8-sig') as fh:
    summ = list(csv.DictReader(fh))
cores = {g['group_id']: set(filter(None, g['core_ids'].split(';'))) for g in groups}
for c in conf:
    ca, cb = cores.get(c['group_a'], set()), cores.get(c['group_b'], set())
    hit = [s for s in summ if {s['pair'].split('+')[0], s['pair'].split('+')[1]} & ca and {s['pair'].split('+')[0], s['pair'].split('+')[1]} & cb and s['pair'].split('+')[0] != s['pair'].split('+')[1]]
    c['combo_table_pairs'] = '; '.join(f"{s['pair']}(논문{s['n_papers']}·시너지{s['n_synergy']}·주의{s['n_caution']})" for s in hit)
    c['paper_sentences'] = n_ev[c['rule_id']]
    c['paper_count'] = len(papers[c['rule_id']])
    reg = c['evidence_plan'].startswith('규제')
    c['grade'] = '🟢' if reg else ('🟡' if c['paper_count'] >= 2 or hit else '🔴')
    c['status'] = ('규제 부분은 원문 확인 · 화학 반응 주장은 미확인' if reg and c['group_a'] in ('BPO',) else ('규제 원문 근거' if reg else '')) + (f" · 관련 문장 후보 {c['paper_sentences']}개(논문 {c['paper_count']}편) — 규칙 내용을 직접 뒷받침하는지 검수 필요" if c['paper_count'] else (' · 논문 근거 후보 없음(미확인)' if not reg else ''))
    c['status'] = c['status'].strip(' ·')

def w(name, rows, cols):
    with open(os.path.join(OUT, name), 'w', newline='', encoding='utf-8-sig') as f:
        wr = csv.DictWriter(f, cols, extrasaction='ignore'); wr.writeheader(); wr.writerows(rows)
w('ingredient_groups.csv', groups, ['group_id', 'group_name', 'inci_regex', 'core_ids', 'note'])
w('ingredient_ph_ranges.csv', [dict(p, checked=D) for p in ph], ['scope', 'group_id', 'condition', 'ph_min', 'ph_max', 'kind', 'source', 'grade', 'status', 'checked'])
w('ingredient_conflict_rules.csv', conf, ['rule_id', 'group_a', 'group_b', 'type', 'message', 'severity', 'grade', 'status', 'paper_count', 'paper_sentences', 'combo_table_pairs', 'evidence_plan', 'review_result', 'reviewer'])
w('formula_check_rules.csv', form, ['rule_id', 'name', 'logic', 'severity', 'source'])
w('rule_evidence_papers.csv', ev2, ['rule_id', 'pmcid', 'year', 'part', 'sentence', 'url', 'license'])
with open(os.path.join(OUT, 'README.txt'), 'w', encoding='utf-8') as fh:
    fh.write(
'[가공 데이터] 성분 pH·충돌 규칙표 (FIT:CH 팀 작성, ' + D + ')\n'
'- 배합 안전성 판정이 아니라 참고용 경고·근거 표시입니다(요구사항 UI-20).\n'
'- 등급: 🟢 규제 원문 확인 · 🟡 관련 논문 문장 후보 있음(규칙을 직접 뒷받침하는지 사람 검수 필요) · 🔴 근거 없음(미확인)\n'
'- ingredient_groups: 성분 → 그룹 매칭(INCI 정규식)\n- ingredient_ph_ranges: 그룹별 pH 조건\n'
'- ingredient_conflict_rules: 그룹 쌍 규칙 + 논문 근거 수\n- formula_check_rules: 성분 10개 이상 처방 전체 점검 규칙\n'
'- rule_evidence_papers: 규칙별 근거 문장(논문 초록·본문, CC BY/CC0)\n'
'- 원본 근거: 규제원문/, 논문/, 성분효능/cir_core_status.csv\n')
print('groups', len(groups), 'ph', len(ph), 'conflict', len(conf), 'formula', len(form), 'evidence', len(ev2))
for c in conf: print(c['rule_id'], c['group_a'], c['group_b'], c['grade'], c['paper_count'], c['paper_sentences'], '|', c['combo_table_pairs'][:80])
