"""19_sllm_evidence.py: 후보 거르기와 성분 단위 묶음"""
import csv
import importlib
import json

import pytest
from _common import CheckError
from _evidence_reading import sentence_key  # 서비스의 문장 번호와 같아야 함

se = importlib.import_module('19_sllm_evidence')


def test_candidate_filter():
    good = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    assert se.is_candidate(good, 1)
    assert not se.is_candidate(good, 2)
    assert not se.is_candidate('We did not observe a decrease in inflammation in patients treated with the cream.', 1)
    assert not se.is_candidate('Too short.', 1)
    assert not se.is_candidate('Abbreviations AQP aquaporin HA hyaluronic acid IHC immunohistochemistry', 1)


def test_candidate_has_task_and_licenses(tmp_path, monkeypatch):
    """T-01: 데이터마다 태스크·출처·이용 권한. fact 안은 팀 계약 형식 그대로"""
    text = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'effect_code': '보습', 'paper_id': p, 'sentence': text, 'evidence_rank': '1'} for p in ('P1', 'P2')]
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}, {'paper_id': 'P2', 'license': 'CC0', 'year': 2025}], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    se.main()
    row = json.loads((tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8'))
    assert (row['task'], row['licenses'], row['fact']['source_ids']) == ('ingredient_consult', ['CC BY', 'CC0'], ['P1', 'P2'])
    assert set(row['fact']) == {'fact_id', 'kind', 'value', 'source_ids'}
    # 서비스가 모델에 넘기는 모양. 두 논문의 같은 문장은 서비스처럼 처음 것만 쓴다
    assert row['service_fact'] == {'fact_id': f'paper:I1:P1:{sentence_key(text)}', 'kind': 'literature', 'value': f'판테놀 관련 논문: {text} (2024)', 'source_ids': ['P1']}
    assert row['service_deferred'] is False


def test_service_shape_follows_service_rules(tmp_path, monkeypatch):
    """표시가 붙은 문장과 서비스가 거르는 문장은 빠지며, 미루는 문장은 표시만 남음"""
    title = 'Betaine improves hydration and restores the damaged barrier of dry skin.'
    good = 'Betaine cream improved the hydration of dry skin in healthy adult volunteers.'
    other = 'Cocamidopropyl betaine improved the hydration of dry skin in adult volunteers.'
    mice = 'Betaine cream improved the hydration of dry skin in mice after four weeks.'
    cited = 'Betaine is known to improve the hydration of dry skin in healthy adult volunteers.'
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'effect_code': e, 'paper_id': 'P1', 'sentence': s, 'relation': m, 'evidence_rank': n}
          for s, e, m, n in ((title, '보습', '논문 제목', '9'), (good, '보습', '', '1'), (good, '장벽', '', '4'), (other, '보습', '', '1'), (mice, '보습', '', '2'), (cited, '보습', '', '4'))]
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '베타인', 'inci_name': 'BETAINE', 'is_core': 'true'}],
             ['ingredient_id', 'name_ko', 'inci_name', 'is_core'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    se.main()
    lines = (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8').splitlines()
    got = {r['fact']['value']: (r['service_fact']['fact_id'], r['service_deferred'], r['effects']) for r in map(json.loads, lines)}
    # 쓰는 순서가 1·2인 효능만 남는다(good의 장벽은 4)
    assert got == {good: (f'paper:I1:P1:{sentence_key(good)}', False, ['보습']), mice: (f'paper:I1:P1:{sentence_key(mice)}', True, ['보습'])}
    with open(tmp_path / 'sLLM' / '근거문장_제외.csv', encoding='utf-8-sig', newline='') as f:
        assert {r['문장']: r['뺀 이유'] for r in csv.DictReader(f)} == {other: se.NOT_SERVED, cited: se.NOT_SERVED}


def test_one_service_fact_has_one_candidate(tmp_path, monkeypatch):
    """부호만 다른 같은 문장이 남아 있으면 같은 서비스 번호의 후보가 둘이 되므로 만들지 않음"""
    text = 'Panthenol cream at 0.5-1.5% improved the hydration of dry skin in healthy adults.'
    base = {'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'paper_id': 'P1'}
    base['evidence_rank'] = '1'
    tables = {
        'evidence.csv': [
            {**base, 'effect_code': '보습', 'sentence': text},
            {**base, 'effect_code': '장벽', 'sentence': text.replace('-', '–')},
        ],
        'papers.csv': [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}],
        'ingredients.csv': [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}],
    }
    for name, rows in tables.items():
        se.write(str(tmp_path / name), rows, list(rows[0]))
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    with pytest.raises(CheckError, match='서비스 번호가 겹침'):
        se.main()
    assert not (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').exists()


def test_missing_rank_column_stops(tmp_path, monkeypatch):
    """27을 돌리지 않은 근거 파일로는 후보를 만들지 않음"""
    se.write(str(tmp_path / 'evidence.csv'), [{'evidence_type': 'efficacy'}], ['evidence_type'])
    for name in ('papers.csv', 'ingredients.csv'):
        se.write(str(tmp_path / name), [], ['paper_id', 'license', 'ingredient_id'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    with pytest.raises(CheckError, match='27'):
        se.main()


def test_skip_file_moves_sentence_to_dropped(tmp_path, monkeypatch):
    texts = ['Panthenol cream improved the hydration of dry skin in healthy adults.', 'Panthenol peel improved the hydration of dry skin in healthy adults.']
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'effect_code': '보습', 'paper_id': 'P1', 'sentence': s, 'evidence_rank': '1'} for s in texts]
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    skip = tmp_path / 'skip.csv'
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: str(skip) if name == '--skip-file' else None)
    se.write(str(skip), [{'fact_id': se.fact_id('I1', texts[1])}], ['fact_id'])
    se.main()
    lines = (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8').splitlines()
    assert [json.loads(line)['fact']['value'] for line in lines] == texts[:1]
    with open(tmp_path / 'sLLM' / '근거문장_제외.csv', encoding='utf-8-sig', newline='') as f:
        assert [(r['문장'], r['뺀 이유']) for r in csv.DictReader(f)] == [(texts[1], se.REFERENCE_ONLY)]
    # 다시 만들 때는 앞에서 쓴 묶음 파일을 넘긴다
    given = {'--skip-file': str(skip), '--fold-file': str(tmp_path / 'sLLM' / '성분_묶음.csv')}
    monkeypatch.setattr(se, '_arg', given.get)
    # 서비스가 쓰지 않아 이미 빠진 문장이 목록에 있어도 멈추지 않는다
    se.write(str(tmp_path / 'evidence.csv'), [ev[0], {**ev[1], 'evidence_rank': '3'}], list(ev[0]))
    se.main()
    with open(tmp_path / 'sLLM' / '근거문장_제외.csv', encoding='utf-8-sig', newline='') as f:
        assert [(r['문장'], r['뺀 이유']) for r in csv.DictReader(f)] == [(texts[1], se.NOT_SERVED)]
    se.write(str(skip), [{'fact_id': 'EV-없는번호'}], ['fact_id'])
    with pytest.raises(BaseException, match='뺄 문장이 후보에 없음'):
        se.main()


def test_each_ingredient_has_one_fold():
    fold = se.assign_folds({f'I{i}': i + 1 for i in range(20)})
    assert len(fold) == 20 and set(fold.values()) == {1, 2, 3, 4, 5}


def test_paper_stays_in_one_fold():
    fold = {'I1': 1, 'I2': 2}
    items = {('I1', 'a'): {'papers': {'P1'}}, ('I1', 'b'): {'papers': {'P1'}},
             ('I2', 'c'): {'papers': {'P1'}}, ('I2', 'd'): {'papers': {'P2'}}, ('I2', 'e'): {'papers': {'P1', 'P2'}}}
    assert se.papers_of_other_folds(items, fold) == {('I2', 'c'), ('I2', 'e')}


def test_fact_id_depends_only_on_ingredient_and_sentence():
    mod = importlib.import_module('19_sllm_evidence')
    assert mod.fact_id('I1', 'a') == mod.fact_id('I1', 'a')
    assert len({mod.fact_id('I1', 'a'), mod.fact_id('I2', 'a'), mod.fact_id('I1', 'b')}) == 3


def test_uncertain_or_failed_result_is_not_a_candidate():
    assert not se.is_candidate('The cream failed to improve skin hydration in healthy adult volunteers.', 1)
    assert not se.is_candidate('Evidence for the effect of the serum on wrinkles remains inconclusive.', 1)


@pytest.mark.parametrize('text', [
    'The serum fails to restore the lipid content of the damaged skin barrier.',
    'The panthenol cream had no effect on the elasticity of aged facial skin.',
    'Topical panthenol had no measurable effects on wrinkle depth after eight weeks.',
    'Topical panthenol was not effective against melasma in this small group.',
    'The change in skin hydration was not statistically significant after four weeks.',
    "The cream didn't change the redness score of the volunteers during the trial.",
    'Evidence for its brightening effect in human skin is limited and conflicting.',
    'Redness fell in both groups without significant between-group differences.',
    'The effect of oral panthenol on human skin has not been fully elucidated so far.',
    'There is a relative lack of high-quality trials on the oral intake of panthenol.',
    'There has been limited research on panthenol as a stand-alone acne therapy.',
    'There is insufficient evidence that panthenol reduces the depth of wrinkles.',
    'The oil with panthenol provided no additional wrinkle benefit over the oil alone.',
    'These findings do not provide robust evidence of an effect of panthenol on redness.',
    'The mRNA results do not directly establish improved barrier function in human skin.',
    'Clinical evidence for the efficacy of panthenol against acne remains inconsistent.',
    'Several studies report better elasticity, but these findings are not universally consistent.',
    'The improvement cannot be attributed specifically to panthenol in this case series.',
    'The panthenol cream was not superior to the vehicle in improving skin hydration.',
    'There was no difference in skin hydration between panthenol and the vehicle cream.',
    'There were no statistically significant differences in TEWL between the two groups.',
])
def test_negative_wording_is_kept_apart(text):
    assert se.weak_reason(text, 1) == se.NEGATIVE


@pytest.mark.parametrize('text', [
    'Panthenol not only hydrates the skin but also restores the damaged skin barrier.',
    'Panthenol improved skin that was dry because of insufficient sleep and cold air.',
    'Panthenol cream improved skin hydration and had no side effects in all volunteers.',
    'Panthenol cream improved skin hydration and showed no adverse effects at week 8.',
    'Panthenol cream improved skin hydration without significant side effects or itching.',
    'Panthenol prevents barrier failure and improves the hydration of sensitive skin.',
    'Panthenol cream improved skin hydration with no difference in adverse events from the vehicle.',
    'Panthenol improved hydration, with no statistically significant differences in side effects.',
    'Panthenol gave consistent improvement in skin hydration and provided additional benefits.',
    'Panthenol was superior to the vehicle, and the improvement can be attributed to hydration.',
])
def test_positive_wording_stays(text):
    assert se.weak_reason(text, 1) == ''


@pytest.mark.parametrize('text, n, reason', [
    ('Key words: panthenol, hydration, skin barrier, wound healing, moisturizer', 1, '약어·키워드'),
    ('Index Terms panthenol, hydration, skin barrier, wound healing, moisturizer', 1, '약어·키워드'),
    ('Methods: panthenol cream was applied twice a day to the forearm for a month.', 1, '방법·배경'),
    ('However, panthenol cream improved the hydration of the skin in the trial.', 1, '단서가 붙음'),
    ('Panthenol and glycerin hydrate the skin and restore the damaged barrier.', 2, '여러 성분에 연결됨'),
    ('Panthenol hydrates.', 1, '길이'),
    ('Panthenol ' + 'hydrates the skin ' * 30, 1, '길이'),
])
def test_reason_is_recorded(text, n, reason):
    assert se.weak_reason(text, n) == reason


def test_shared_or_marked_sentences_are_left_out(tmp_path, monkeypatch):
    """농도 근거로도 쓰인 문장(띄어쓰기가 달라도)과 relation에 표시가 붙은 효능 문장은 학습 후보에서 빠짐"""
    good = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    result = 'After eight weeks the panthenol cream improved skin hydration by 41.04% over the vehicle.'
    both = 'A cream with 5% panthenol increased the hydration of the stratum corneum.'
    compared = 'The new humectant improved skin hydration more than a panthenol solution did in dry skin.'
    negative = 'The panthenol cream fails to improve the hydration of very dry skin in winter.'
    title = 'Panthenol cream improves hydration and restores the damaged barrier of dry skin.'
    ev = [{'evidence_type': t, 'ingredient_id': 'I1', 'effect_code': e, 'paper_id': 'P1', 'sentence': s, 'relation': m, 'evidence_rank': '1' if t == 'efficacy' else ''}
          for t, e, s, m in (('efficacy', '보습', good, ''), ('efficacy', '보습', both, ''), ('efficacy', '보습', negative, ''), ('efficacy', '장벽', negative, ''), ('efficacy', '보습', title, '논문 제목'),
                             ('efficacy', '보습', result, ''), ('result', '', result, ''),
                             ('efficacy', '보습', compared, ''),
                             ('concentration', '', both.replace('5% ', '5 % '), ''))]
    ev.append({**ev[0], 'evidence_type': 'result', 'ingredient_id': 'I2', 'effect_code': '', 'sentence': compared})
    # 다른 성분의 농도 근거와만 겹치는 문장은 남김
    ev.append({**ev[0], 'evidence_type': 'concentration', 'ingredient_id': 'I2', 'effect_code': ''})
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    se.main()
    text = (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8')
    assert result in text   # 그 성분의 개선율로 확인한 문장은 남김
    assert compared not in text   # 주인이 다른 성분인 문장
    assert good in text and both not in text and title not in text and negative not in text
    # 뺀 문장은 이유와 함께 한 줄씩 남음. relation 표시가 있는 제목은 효능 근거가 아니라 여기에도 없음
    with open(tmp_path / 'sLLM' / '근거문장_제외.csv', encoding='utf-8-sig', newline='') as f:
        dropped = list(csv.DictReader(f))
    assert {r['문장']: r['뺀 이유'] for r in dropped} == {both: se.SHARED, compared: se.SHARED, negative: se.NEGATIVE}
    assert len(dropped) == 3 and {r['효능'] for r in dropped if r['문장'] == negative} == {'보습·장벽'}
    assert {r['fact_id'] for r in dropped if r['문장'] == negative} == {se.fact_id('I1', negative)}


def test_fixed_folds_stay_when_ingredients_grow():
    """한 번 정한 성분의 묶음은 근거가 늘어도 그대로고, 새 성분만 가장 적게 찬 묶음에 들어간다"""
    counts = {f'I{i}': i + 1 for i in range(20)}
    before = se.assign_folds(counts)
    grown = {**counts, 'I20': 30, 'I21': 1}
    for iid in counts:
        grown[iid] += 5   # 기존 성분에 근거가 늘어도 번호는 그대로여야 한다
    after = se.assign_folds(grown, before)
    assert {i: after[i] for i in counts} == before
    assert set(after) == set(grown) and set(after.values()) <= set(range(1, se.FOLDS + 1))


def test_fold_file_is_written_and_reused(tmp_path, monkeypatch):
    text = 'Panthenol cream improved the hydration of dry skin in healthy adult volunteers.'
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'effect_code': '보습', 'paper_id': 'P1', 'sentence': text, 'evidence_rank': '1'}]
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    se.main()
    written = se.rd(str(tmp_path / 'sLLM' / '성분_묶음.csv'))
    assert written == [{'ingredient_id': 'I1', 'fold': '1'}]

    # 정해 둔 묶음이 있는데 --fold-file을 빠뜨리면 덮어쓰지 않고 멈춘다
    before = (tmp_path / 'sLLM' / '성분_묶음.csv').read_bytes()
    with pytest.raises(BaseException, match='이미 정한 묶음 파일이 있음'):
        se.main()
    assert (tmp_path / 'sLLM' / '성분_묶음.csv').read_bytes() == before

    # 넘긴 번호를 그대로 쓴다
    fold_file = tmp_path / 'fold.csv'
    se.write(str(fold_file), [{'ingredient_id': 'I1', 'fold': 4}], ['ingredient_id', 'fold'])
    monkeypatch.setattr(se, '_arg', lambda name: str(fold_file) if name == '--fold-file' else None)
    se.main()
    lines = (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8').splitlines()
    assert [json.loads(line)['fold'] for line in lines] == [4]

    # 1~5가 아닌 번호는 막는다
    se.write(str(fold_file), [{'ingredient_id': 'I1', 'fold': 9}], ['ingredient_id', 'fold'])
    with pytest.raises(BaseException, match='묶음 번호가'):
        se.main()


def test_fold_number_stays_while_ingredient_has_no_evidence(tmp_path, monkeypatch):
    """근거가 없어진 성분의 번호도 새 묶음 파일에 남고, 근거가 돌아오면 같은 번호를 쓴다"""
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': i, 'effect_code': '보습', 'paper_id': f'P{i}', 'evidence_rank': '1',
           'sentence': f'{name} cream improved the hydration of dry skin in healthy adult volunteers.'}
          for i, name in (('I1', 'Panthenol'), ('I2', 'Betaine'))]
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': r['paper_id'], 'license': 'CC BY', 'year': 2024} for r in ev], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}, {'ingredient_id': 'I2', 'name_ko': '베타인', 'is_core': 'true'}],
             ['ingredient_id', 'name_ko', 'is_core'])
    fold_file = tmp_path / 'fold.csv'
    se.write(str(fold_file), [{'ingredient_id': 'I1', 'fold': 4}, {'ingredient_id': 'I2', 'fold': 5}], ['ingredient_id', 'fold'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: str(fold_file) if name == '--fold-file' else None)

    se.write(str(tmp_path / 'evidence.csv'), ev[:1], list(ev[0]))   # I2의 근거가 없어짐
    se.main()
    written = tmp_path / 'sLLM' / '성분_묶음.csv'
    assert se.rd(str(written)) == [{'ingredient_id': 'I1', 'fold': '4'}, {'ingredient_id': 'I2', 'fold': '5'}]

    fold_file.write_bytes(written.read_bytes())   # 새로 쓴 파일을 다음 실행에 넘김
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))   # I2의 근거가 돌아옴
    se.main()
    lines = (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8').splitlines()
    assert {r['ingredient_id']: r['fold'] for r in map(json.loads, lines)} == {'I1': 4, 'I2': 5}


def test_empty_fold_file_stops(tmp_path, monkeypatch):
    """제목 줄만 있는 묶음 파일을 넘기면 전부 다시 나누지 않고 멈춘다"""
    text = 'Panthenol cream improved the hydration of dry skin in healthy adult volunteers.'
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'effect_code': '보습', 'paper_id': 'P1', 'sentence': text, 'evidence_rank': '1'}]
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY', 'year': 2024}], ['paper_id', 'license', 'year'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    fold_file = tmp_path / 'fold.csv'
    se.write(str(fold_file), [], ['ingredient_id', 'fold'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: str(fold_file) if name == '--fold-file' else None)
    with pytest.raises(BaseException, match='묶음 파일에 행이 없음'):
        se.main()
    assert not (tmp_path / 'sLLM').exists()   # 결과 파일을 쓰기 전에 멈춤
