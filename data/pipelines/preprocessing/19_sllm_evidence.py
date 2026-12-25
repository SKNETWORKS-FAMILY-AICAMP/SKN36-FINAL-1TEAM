"""논문 효능 근거(evidence.csv) → sLLM 학습 후보. 팀 입력 형식(backend/app/ai/sllm_contract.py의 Fact)에 맞춘다

  uv run --no-project --with "pydantic>=2.9,<3" --with "psycopg[binary]>=3.2,<4" python -X utf8 19_sllm_evidence.py --data-dir <데이터 폴더> --in-dir <evidence.csv가 있는 결과 폴더>
  (서비스 코드 backend/app/domains/ingredients/evidence.py를 불러와 써서 pydantic·psycopg가 필요하다. DB에는 접속하지 않는다)
  --skip-file <CSV> : 후보에서 뺄 문장의 fact_id(EV-…) 목록. 등급에서 참고로 낮춘 필링·시술 근거에 쓴다. 다시 만들 때마다 넘겨야 한다
  --fold-file <CSV> : 이미 정한 성분별 묶음(ingredient_id, fold). 그 성분은 번호를 그대로 둬서 근거가 늘어도 학습·평가 분할이 바뀌지 않는다.
                      매번 결과 폴더에 성분_묶음.csv를 쓰므로, 다음에 돌릴 때 그 파일을 넘기면 된다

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
from _evidence_restore import key as text_key

PER_INGREDIENT = 6   # 검수표에 넣을 성분별 최대 문장 수(효능을 번갈아 고름)
TASK = 'ingredient_consult'   # sllm_contract.py의 Task. 효능 근거는 성분 상담 답변의 입력으로 쓴다
FOLDS = 5  # 묶음 수(제안). 같은 성분이나 논문이 학습과 평가에 함께 들어가지 않게 나눈다
MIN_LENGTH, MAX_LENGTH = 40, 400
# 효능 학습 후보에서 빼는 표현과 이유. 위에서부터 처음 맞는 이유 하나를 적는다. 거르는 규칙일 뿐 남은 문장이 옳다는 뜻은 아니다
NEGATIVE = '부정·상반·불확실'   # 긍정 결과가 함께 적힌 문장도 들어올 수 있음. 버리지 않고 제외 파일에 남겨 판단 보류 예시로 고를 수 있게 함
WEAK = (
    (NEGATIVE, re.compile(
        r"\b(?:did not|does not|(?:did|does|was|were|is|are)n['’]t|fail(?:s|ed|ing)? to|no significant|not (?:statistically )?significant"
        r"|(?:had|has|have|showed|shows|show) no (?:(?!side|adverse|toxic|harmful)\w+ )?(?:effect|improvement|benefit)s?|not (?:effective|observed|improve\w*)|ineffective"
        r"|inconclusive|conflicting|controversial|unclear|insufficient (?:evidence|data|to)"
        r"|without (?:any )?(?:statistically )?significant (?:[\w-]+ )?(?:differences?|improvements?|changes?)"
        r"|not (?:yet )?been (?:(?:fully|adequately|sufficiently|comprehensively|clearly) )?(?:elucidated|established|characterized|assessed|evaluated|performed|demonstrated)"
        r"|(?:limited|lack of|no) (?:[\w-]+ )?(?:evidence|research|trials?|study|studies)|neither an increase"
        r"|no additional (?:[\w-]+ ){0,3}(?:benefit|effect|improvement)s?|inconsistent|not (?:[\w-]+ )?(?:consistent|superior)"
        r"|do not (?:[\w-]+ )?(?:provide|establish)\b[^.;]*?\b(?:evidence|improved|efficacy|effectiveness)|(?:cannot|could not) be (?:[\w-]+ )?attributed"
        r"|no (?:statistically significant |[\w-]+ )?differences?(?! in (?:the )?(?:side|adverse|safety|tolerability)))\b", re.I)),
    ('약어·키워드', re.compile(r'^(?:Abbreviations?|Key ?words?|Index terms)\b', re.I)),
    ('방법·배경', re.compile(r'^(?:Methods?|Background|Objectives?|Aims?|Introduction)\b'
                         r'|\b(?:was conducted|were treated|were recruited|to investigate|to evaluate|this study aim)', re.I)),
    ('단서가 붙음', re.compile(r'\b(?:avoid|however)', re.I)),
)
SHARED = '다른 근거에도 쓰임'
REFERENCE_ONLY = '등급에서 뺀 근거(필링·시술 등)'
OTHER_FOLD = '논문이 다른 묶음에도 있음'
NOT_SERVED = '서비스가 쓰지 않는 문장'


def weak_reason(sentence, n_ingredients):
    """후보에서 빼는 이유. 후보로 쓸 수 있으면 빈 글자"""
    for reason, rx in WEAK:
        if rx.search(sentence):
            return reason
    if n_ingredients != 1:
        return '여러 성분에 연결됨'   # 누구 효과인지 불분명하고 평가에 새어 나감
    return '' if MIN_LENGTH <= len(sentence) <= MAX_LENGTH else '길이'


def is_candidate(sentence, n_ingredients):
    return not weak_reason(sentence, n_ingredients)


def fact_id(ingredient_id, sentence):
    """성분과 문장으로 정한다. 근거가 늘거나 순서가 바뀌어도 검수표의 번호가 같은 문장을 가리킨다"""
    return 'EV-' + hashlib.sha256(f'{ingredient_id}\n{sentence}'.encode()).hexdigest()[:12]


def service_sentences(ingredients, papers, every):
    """서비스(TL-03)가 같은 자료로 만드는 논문 근거. (성분 ID, 비교용 글자) → PaperSentence를 찾는 함수를 돌려줌

    규칙을 여기에 베끼지 않고 서비스 코드를 불러 써서, 학습 후보와 서비스의 fact_id·kind·value가 어긋나지 않게 한다.
    fact_id는 문장 내용으로 정해져 evidence.csv의 행 순서가 바뀌어도 그대로다."""
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
    if root not in sys.path:
        sys.path.append(root)
    from backend.app.domains.ingredients import evidence, source
    year = {r['paper_id']: int(r['year']) for r in papers}
    rows = []
    for r in every:
        if r['evidence_type'] != 'efficacy':
            continue
        false_match = r.get('review_status') == '오탐 제외'
        row = (r['ingredient_id'], r['effect_code'], r['paper_id'], year[r['paper_id']], r['sentence'])
        if 'e.relation' in source.EVIDENCE_SQL:   # 이슈 #83: 표시를 여섯째 값으로 넘기면 서비스가 뺀다
            rank = int(r['evidence_rank']) if r['evidence_rank'] else None
            rows.append((*row, '오탐 제외' if false_match else r.get('relation') or '', rank))
        elif not false_match:
            rows.append(row)
    index = evidence.build_evidence(source.IngredientRows(
        ingredients=[(r['ingredient_id'], r['name_ko'], r.get('inci_name') or '', [], False, '', '') for r in ingredients],
        aliases=[], type_share=[], evidence=rows))
    served = {(iid, evidence.same_text_key(x.text)): x for iid, xs in index.sentences.items() for x in xs}
    return lambda iid, sentence: served.get((iid, evidence.same_text_key(evidence.clean_sentence(sentence))))


def assign_folds(counts, fixed=None):
    """문장이 많은 성분부터 가장 적게 찬 묶음에 넣어 크기를 맞춘다.

    fixed에 있는 성분은 그 번호를 그대로 둔다. 문장 수 차례로 담는 방식이라 근거가 조금만
    늘어도 거의 모든 성분의 번호가 바뀌는데, 그러면 평가용으로 빼 둔 성분이 학습 쪽으로
    섞인다. 한 번 정한 성분을 그대로 두면 근거가 늘어도 분할이 유지된다.
    """
    fixed = fixed or {}
    size, fold = [0] * FOLDS, {}
    for iid, n in counts.items():
        if iid in fixed:
            fold[iid] = fixed[iid]
            size[fixed[iid] - 1] += n
    for iid, n in sorted(((i, c) for i, c in counts.items() if i not in fold), key=lambda x: (-x[1], x[0])):
        k = size.index(min(size))
        fold[iid] = k + 1
        size[k] += n
    return fold


def papers_of_other_folds(items, fold):
    """여러 묶음에 걸친 논문은 문장이 가장 많은 묶음에만 둔다. 나머지 (성분, 문장)을 돌려줌"""
    count = collections.defaultdict(collections.Counter)
    for (iid, _), x in items.items():
        for paper in x['papers']:
            count[paper][fold[iid]] += 1
    home = {paper: min(c, key=lambda k: (-c[k], k)) for paper, c in count.items()}
    return {key for key, x in items.items() if any(home[p] != fold[key[0]] for p in x['papers'])}


def main():
    p = paths()
    src = _arg('--in-dir') or p['OUT']
    out = os.path.join(p['OUT'], 'sLLM')
    ing = {r['ingredient_id']: r for r in rd(os.path.join(src, 'ingredients.csv'))}
    papers = rd(os.path.join(src, 'papers.csv'))
    licenses = {r['paper_id']: r['license'] for r in papers}
    every = rd(os.path.join(src, 'evidence.csv'))
    require('evidence_rank' in every[0], 'evidence.csv에 evidence_rank 칸이 없음 — 27을 먼저 돌릴 것')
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
    items, dropped = {}, {}
    for r in ev:
        key = text_key(r['sentence'])
        reason = weak_reason(r['sentence'], len(linked[r['sentence']]))
        if reason != NEGATIVE and ((r['ingredient_id'], key) in other or (key in owner and r['ingredient_id'] not in owner[key])):
            reason = SHARED
        require(licenses.get(r['paper_id']) in ('CC BY', 'CC0'), ('학습 허용 라이선스가 아님', r['paper_id']))
        x = (dropped if reason else items).setdefault((r['ingredient_id'], r['sentence']), {'papers': set(), 'effects': set(), 'reason': reason})
        x['papers'].add(r['paper_id'])
        x['effects'].add(r['effect_code'])
    counts = collections.Counter(i for i, _ in items)
    fold_path = _arg('--fold-file')
    fixed = {r['ingredient_id']: int(r['fold']) for r in rd(fold_path)} if fold_path else {}
    require(fixed or not fold_path, ('묶음 파일에 행이 없음. 그대로 돌리면 전부 다시 나뉜다', fold_path))
    require(all(1 <= k <= FOLDS for k in fixed.values()), (f'묶음 번호가 1~{FOLDS}이 아님', sorted(set(fixed.values()))))
    fold = assign_folds(counts, fixed)
    for key in papers_of_other_folds(items, fold):
        dropped[key] = {**items.pop(key), 'reason': OTHER_FOLD}
    # 서비스가 쓰지 않는 문장(다른 물질 이야기 등)은 뺀다. 묶음을 정한 뒤에 빼서 묶음은 바뀌지 않는다
    served = service_sentences(ing.values(), papers, every)
    service = {key: served(*key) for key in items}
    for key in [k for k, x in service.items() if x is None]:
        dropped[key] = {**items.pop(key), 'reason': NOT_SERVED}
    # 등급에서 참고로 낮춘 근거. 묶음을 정한 뒤에 빼서 묶음은 바뀌지 않는다
    skip_path = _arg('--skip-file')
    skip = {r['fact_id'] for r in rd(skip_path)} if skip_path else set()
    skipped = [key for key in items if fact_id(*key) in skip]
    unknown = skip - {fact_id(*key) for key in [*items, *dropped]}   # 다른 이유로 이미 빠진 문장은 괜찮음
    require(not unknown, ('뺄 문장이 후보에 없음', len(unknown)))
    for key in skipped:
        dropped[key] = {**items.pop(key), 'reason': REFERENCE_ONLY}
    fold_out = os.path.join(out, '성분_묶음.csv')
    # 정해 둔 번호를 모르고 전부 새로 나눠 덮어쓰지 않게, 앞선 묶음 파일이 있으면 넘겨받아야 한다
    require(fold_path or not os.path.exists(fold_out),
            ('이미 정한 묶음 파일이 있음. --fold-file로 넘길 것. 일부러 다시 나누려면 파일을 다른 곳으로 옮긴 뒤 실행', fold_out))
    counts = collections.Counter(i for i, _ in items)
    rows = []
    for (iid, sentence), x in sorted(items.items()):
        rows.append({'task': TASK, 'licenses': sorted({licenses[i] for i in x['papers']}),
                     'ingredient_id': iid, 'name': ing[iid]['name_ko'], 'is_core': ing[iid]['is_core'] == 'true', 'effects': sorted(x['effects'] & service[iid, sentence].effects),   # 서비스가 쓰는 효능만(순서 1·2)
                     'fold': fold[iid], 'review_status': '검수 전',
                     'fact': {'fact_id': fact_id(iid, sentence), 'kind': 'ingredient_property', 'value': sentence, 'source_ids': sorted(x['papers'])},
                     # 서비스가 모델에 넘기는 모양 그대로. 학습 입력에는 이쪽을 쓴다. deferred는 서비스가 뒤로 미루는 문장(먹는 연구·동물실험·필러·제조 방법)
                     'service_fact': service[iid, sentence].fact.model_dump(), 'service_deferred': service[iid, sentence].weak})
    require(len({r['fact']['fact_id'] for r in rows}) == len(rows), '근거 번호가 겹침')
    served_ids = collections.Counter(r['service_fact']['fact_id'] for r in rows)
    repeated = [i for i, n in served_ids.items() if n > 1]
    require(not repeated, ('서비스 번호가 겹침(부호만 다른 같은 문장)', repeated))
    os.makedirs(out, exist_ok=True)
    # 다음에 돌릴 때 --fold-file로 넘기면 이 번호가 유지된다. 넘겨받은 번호는 이번에 후보가 없는 성분도 남긴다
    kept_folds = {**fixed, **fold}
    write(fold_out, [{'ingredient_id': i, 'fold': kept_folds[i]} for i in sorted(kept_folds)],
          ['ingredient_id', 'fold'], bom=True)
    with open(os.path.join(out, 'evidence_candidates.jsonl'), 'w', encoding='utf-8', newline='\n') as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in rows)

    # 뺀 문장도 이유와 함께 남긴다. 학습에 바로 쓰는 파일이 아니다
    write(os.path.join(out, '근거문장_제외.csv'),
          [{'fact_id': fact_id(iid, s), '성분': ing[iid]['name_ko'], '뺀 이유': x['reason'], '효능': '·'.join(sorted(x['effects'])), '문장': s,
            '논문': ' '.join(sorted(x['papers'])), '검수': '검수 전'} for (iid, s), x in sorted(dropped.items(), key=lambda d: (d[1]['reason'], d[0]))],
          ['fact_id', '성분', '뺀 이유', '효능', '문장', '논문', '검수'], bom=True)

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
        print(f'주의: 검수표 {lost}행이 이번 후보에 없습니다. 근거 폴더(--in-dir)가 맞는지 확인하고, 맞으면 {sheet_path}의 이름을 바꿔 둔 뒤 다시 실행하세요')
    print(json.dumps({'효능 근거 행': len(ev), '서로 다른 문장': len(linked), '뺀 문장(이유별)': dict(collections.Counter(x['reason'] for x in dropped.values()).most_common()), '검수 후보': len(rows),
                      '서비스가 뒤로 미루는 후보': sum(r['service_deferred'] for r in rows), '성분': len(counts),
                      '10개 이상인 성분': sum(v >= 10 for v in counts.values()), '핵심 성분': len(by),
                      '검수표': f"{len(sheet)}행" + (' (기존 파일 유지)' if kept else ''),
                      '묶음별 성분 수': dict(sorted(collections.Counter(fold.values()).items()))}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
