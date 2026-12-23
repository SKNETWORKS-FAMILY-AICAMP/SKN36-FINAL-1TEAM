"""논문 효능 근거(evidence.csv) → sLLM 학습 후보. 팀 입력 형식(backend/app/ai/sllm_contract.py의 Fact)에 맞춘다

  python -X utf8 19_sllm_evidence.py --data-dir <데이터 폴더> --in-dir <evidence.csv가 있는 결과 폴더>

결과는 <결과 폴더>/sLLM/에 쓴다. 정답(답변 문장)은 만들지 않는다. 모든 문장은 사람 검수 전 후보다.
"""
import collections
import datetime
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import _arg, paths, rd, require, write

PER_INGREDIENT = 6   # 검수표에 넣을 성분별 최대 문장 수(효능을 번갈아 고름)
FOLDS = 5            # 성분 단위 묶음. 같은 성분이 학습과 평가에 함께 들어가지 않게 나눌 때 쓴다(제안)
# 연구 방법 설명, 효과가 없었다는 문장 등 근거로 쓰기 어려운 표현. 거르는 규칙일 뿐 남은 문장이 옳다는 뜻은 아니다
RE_WEAK = re.compile(r'^(Methods?|Background|Objectives?|Aims?|Introduction|Abbreviations?|Keywords?)\b|\b(did not|does not|no significant|not significant|'
                     r'avoid|however|unclear|failed to|inconclusive|was conducted|were treated|were recruited|to investigate|to evaluate|this study aim)', re.I)


def is_candidate(sentence, n_ingredients):
    """길이 40~400자, 한 성분에만 연결된 문장(여러 성분에 걸치면 누구 효과인지 불분명하고 평가에 새어 나감)"""
    return 40 <= len(sentence) <= 400 and n_ingredients == 1 and not RE_WEAK.search(sentence)


def text_key(sentence):
    """띄어쓰기·문장부호·대소문자 차이를 무시하고 같은 문장인지 비교하는 값"""
    return re.sub(r'\W', '', sentence.lower())


def fact_id(ingredient_id, sentence):
    """성분과 문장으로 정한다. 근거가 늘거나 순서가 바뀌어도 검수표의 번호가 같은 문장을 가리킨다"""
    return 'EV-' + hashlib.sha256(f'{ingredient_id}\n{sentence}'.encode()).hexdigest()[:12]


def assign_folds(counts):
    """문장이 많은 성분부터 가장 적게 찬 묶음에 넣어 크기를 맞춘다"""
    size, fold = [0] * FOLDS, {}
    for iid, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        k = size.index(min(size))
        fold[iid] = k + 1
        size[k] += n
    return fold


def main():
    p = paths()
    src = _arg('--in-dir') or p['OUT']
    out = os.path.join(p['OUT'], 'sLLM')
    ing = {r['ingredient_id']: r for r in rd(os.path.join(src, 'ingredients.csv'))}
    licenses = {r['paper_id']: r['license'] for r in rd(os.path.join(src, 'papers.csv'))}
    every = rd(os.path.join(src, 'evidence.csv'))
    ev = [r for r in every if r['evidence_type'] == 'efficacy' and not r.get('relation')]   # '이름 확인 필요'·'본문 아님'·'논문 제목'은 뺌
    # 같은 성분의 농도·조합·참고 수치·순도 근거로도 쓰인 문장은 효능 학습에서 뺌. 'result'는 그 성분의 개선율로 읽고 확인한 문장이라 남김
    other = {(i, text_key(r['sentence'])) for r in every if r['evidence_type'] not in ('efficacy', 'result')
             for i in (r['ingredient_id'], r.get('ingredient_b')) if i}
    # 다른 성분의 개선율·순도로 읽고 확인한 문장은 주인이 그 성분임(예: 코직애씨드는 비교 대상일 뿐인 문장)
    owner = collections.defaultdict(set)
    for r in every:
        if r['evidence_type'] in ('result', 'purity'):
            owner[text_key(r['sentence'])].add(r['ingredient_id'])
    linked = collections.defaultdict(set)
    for r in ev:
        linked[r['sentence']].add(r['ingredient_id'])
    items, shared = {}, set()
    for r in ev:
        key = text_key(r['sentence'])
        if (r['ingredient_id'], key) in other or (key in owner and r['ingredient_id'] not in owner[key]):
            shared.add(r['sentence'])
        elif is_candidate(r['sentence'], len(linked[r['sentence']])):
            require(licenses.get(r['paper_id']) in ('CC BY', 'CC0'), ('학습 허용 라이선스가 아님', r['paper_id']))
            x = items.setdefault((r['ingredient_id'], r['sentence']), {'papers': set(), 'effects': set()})
            x['papers'].add(r['paper_id'])
            x['effects'].add(r['effect_code'])
    counts = collections.Counter(i for i, _ in items)
    fold = assign_folds(counts)
    rows = []
    for (iid, sentence), x in sorted(items.items()):
        rows.append({'ingredient_id': iid, 'name': ing[iid]['name_ko'], 'is_core': ing[iid]['is_core'] == 'true', 'effects': sorted(x['effects']),
                     'fold': fold[iid], 'review_status': '검수 전',
                     'fact': {'fact_id': fact_id(iid, sentence), 'kind': 'ingredient_property', 'value': sentence, 'source_ids': sorted(x['papers'])}})
    require(len({r['fact']['fact_id'] for r in rows}) == len(rows), '근거 번호가 겹침')
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'evidence_candidates.jsonl'), 'w', encoding='utf-8', newline='\n') as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in rows)

    sheet, by = [], collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        if r['is_core']:
            by[r['name']][r['effects'][0]].append(r)
    for name in sorted(by):
        pools, picked = by[name], []
        while len(picked) < PER_INGREDIENT and any(pools.values()):
            for e in sorted(pools):
                if pools[e] and len(picked) < PER_INGREDIENT:
                    picked.append(pools[e].pop(0))
        sheet += [{'fact_id': r['fact']['fact_id'], '성분': name, '효능': '·'.join(r['effects']), '문장': r['fact']['value'],
                   '논문': ' '.join(r['fact']['source_ids']), '근거로 맞음(O/X)': '', '메모': ''} for r in picked]
    sheet_path = os.path.join(out, '근거문장_검수표.csv')
    kept = os.path.exists(sheet_path)
    if not kept:   # 사람이 채우는 파일은 덮어쓰지 않는다
        write(sheet_path, sheet, list(sheet[0]), bom=True)
    known = {r['fact']['fact_id']: r['fact']['value'] for r in rows}
    lost = sum(known.get(r['fact_id']) != r['문장'] for r in rd(sheet_path))   # 근거 파일이 바뀌면 검수표에만 남는 문장이 생길 수 있다
    with open(os.path.join(src, 'evidence.csv'), 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(out, '만든기록.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'만든 시각': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), '근거 폴더': os.path.abspath(src), 'evidence.csv sha256': digest,
                   '검수 후보': len(rows), '검수표에만 있는 문장': lost}, f, ensure_ascii=False, indent=1)
    if lost:
        print(f'주의: 검수표 {lost}행이 이번 후보에 없습니다. 근거 폴더(--in-dir)가 맞는지 확인하세요')
    print(json.dumps({'효능 근거 행': len(ev), '서로 다른 문장': len(linked), '다른 근거에도 있어 뺀 문장': len(shared), '검수 후보': len(rows), '성분': len(counts),
                      '10개 이상인 성분': sum(v >= 10 for v in counts.values()), '핵심 성분': len(by),
                      '검수표': f"{len(sheet)}행" + (' (기존 파일 유지)' if kept else ''),
                      '묶음별 성분 수': dict(sorted(collections.Counter(fold.values()).items()))}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
