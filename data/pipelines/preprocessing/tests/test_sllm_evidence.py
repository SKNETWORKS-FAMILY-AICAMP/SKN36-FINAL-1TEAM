"""19_sllm_evidence.py: 후보 거르기와 성분 단위 묶음"""
import importlib
import json

se = importlib.import_module('19_sllm_evidence')


def test_candidate_filter():
    good = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    assert se.is_candidate(good, 1)
    assert not se.is_candidate(good, 2)
    assert not se.is_candidate('We did not observe a decrease in inflammation in patients treated with the cream.', 1)
    assert not se.is_candidate('Too short.', 1)


def test_candidate_has_task_and_licenses(tmp_path, monkeypatch):
    """T-01: 데이터마다 태스크·출처·이용 권한. fact 안은 팀 계약 형식 그대로"""
    text = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    ev = [{'evidence_type': 'efficacy', 'ingredient_id': 'I1', 'effect_code': '보습', 'paper_id': p, 'sentence': text} for p in ('P1', 'P2')]
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY'}, {'paper_id': 'P2', 'license': 'CC0'}], ['paper_id', 'license'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    se.main()
    row = json.loads((tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8'))
    assert (row['task'], row['licenses'], row['fact']['source_ids']) == ('ingredient_consult', ['CC BY', 'CC0'], ['P1', 'P2'])
    assert set(row['fact']) == {'fact_id', 'kind', 'value', 'source_ids'}


def test_each_ingredient_has_one_fold():
    fold = se.assign_folds({f'I{i}': i + 1 for i in range(20)})
    assert len(fold) == 20 and set(fold.values()) == {1, 2, 3, 4, 5}


def test_fact_id_depends_only_on_ingredient_and_sentence():
    mod = importlib.import_module('19_sllm_evidence')
    assert mod.fact_id('I1', 'a') == mod.fact_id('I1', 'a')
    assert len({mod.fact_id('I1', 'a'), mod.fact_id('I2', 'a'), mod.fact_id('I1', 'b')}) == 3
