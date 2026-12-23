"""19_sllm_evidence.py: 후보 거르기와 성분 단위 묶음"""
import importlib

se = importlib.import_module('19_sllm_evidence')


def test_candidate_filter():
    good = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    assert se.is_candidate(good, 1)
    assert not se.is_candidate(good, 2)
    assert not se.is_candidate('We did not observe a decrease in inflammation in patients treated with the cream.', 1)
    assert not se.is_candidate('Too short.', 1)


def test_each_ingredient_has_one_fold():
    fold = se.assign_folds({f'I{i}': i + 1 for i in range(20)})
    assert len(fold) == 20 and set(fold.values()) == {1, 2, 3, 4, 5}


def test_fact_id_depends_only_on_ingredient_and_sentence():
    mod = importlib.import_module('19_sllm_evidence')
    assert mod.fact_id('I1', 'a') == mod.fact_id('I1', 'a')
    assert len({mod.fact_id('I1', 'a'), mod.fact_id('I2', 'a'), mod.fact_id('I1', 'b')}) == 3
