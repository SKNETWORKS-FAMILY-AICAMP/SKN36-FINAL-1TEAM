"""19_sllm_evidence.py: 후보 거르기와 성분 단위 묶음"""
import importlib

se = importlib.import_module('19_sllm_evidence')


def test_candidate_filter():
    good = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    assert se.is_candidate(good, 1)
    assert not se.is_candidate(good, 2)
    assert not se.is_candidate('We did not observe a decrease in inflammation in patients treated with the cream.', 1)
    assert not se.is_candidate('Too short.', 1)
    assert not se.is_candidate('Abbreviations AQP aquaporin HA hyaluronic acid IHC immunohistochemistry', 1)


def test_each_ingredient_has_one_fold():
    fold = se.assign_folds({f'I{i}': i + 1 for i in range(20)})
    assert len(fold) == 20 and set(fold.values()) == {1, 2, 3, 4, 5}


def test_fact_id_depends_only_on_ingredient_and_sentence():
    mod = importlib.import_module('19_sllm_evidence')
    assert mod.fact_id('I1', 'a') == mod.fact_id('I1', 'a')
    assert len({mod.fact_id('I1', 'a'), mod.fact_id('I2', 'a'), mod.fact_id('I1', 'b')}) == 3


def test_uncertain_or_failed_result_is_not_a_candidate():
    assert not se.is_candidate('The cream failed to improve skin hydration in healthy adult volunteers.', 1)
    assert not se.is_candidate('Evidence for the effect of the serum on wrinkles remains inconclusive.', 1)


def test_shared_or_marked_sentences_are_left_out(tmp_path, monkeypatch):
    """농도 근거로도 쓰인 문장(띄어쓰기가 달라도)과 relation에 표시가 붙은 효능 문장은 학습 후보에서 빠짐"""
    good = 'Panthenol serves as a humectant and skin-conditioning agent, promoting hydration.'
    result = 'After eight weeks the panthenol cream improved skin hydration by 41.04% over the vehicle.'
    both = 'A cream with 5% panthenol increased the hydration of the stratum corneum.'
    compared = 'The new humectant improved skin hydration more than a panthenol solution did in dry skin.'
    title = 'Panthenol cream improves hydration and restores the damaged barrier of dry skin.'
    ev = [{'evidence_type': t, 'ingredient_id': 'I1', 'effect_code': e, 'paper_id': 'P1', 'sentence': s, 'relation': m}
          for t, e, s, m in (('efficacy', '보습', good, ''), ('efficacy', '보습', both, ''), ('efficacy', '보습', title, '논문 제목'),
                             ('efficacy', '보습', result, ''), ('result', '', result, ''),
                             ('efficacy', '보습', compared, ''),
                             ('concentration', '', both.replace('5% ', '5 % '), ''))]
    ev.append({**ev[0], 'evidence_type': 'result', 'ingredient_id': 'I2', 'effect_code': '', 'sentence': compared})
    # 다른 성분의 농도 근거와만 겹치는 문장은 남김
    ev.append({**ev[0], 'evidence_type': 'concentration', 'ingredient_id': 'I2', 'effect_code': ''})
    se.write(str(tmp_path / 'evidence.csv'), ev, list(ev[0]))
    se.write(str(tmp_path / 'papers.csv'), [{'paper_id': 'P1', 'license': 'CC BY'}], ['paper_id', 'license'])
    se.write(str(tmp_path / 'ingredients.csv'), [{'ingredient_id': 'I1', 'name_ko': '판테놀', 'is_core': 'true'}], ['ingredient_id', 'name_ko', 'is_core'])
    monkeypatch.setattr(se, 'paths', lambda: {'OUT': str(tmp_path)})
    monkeypatch.setattr(se, '_arg', lambda name: None)
    se.main()
    text = (tmp_path / 'sLLM' / 'evidence_candidates.jsonl').read_text(encoding='utf-8')
    assert result in text   # 그 성분의 개선율로 확인한 문장은 남김
    assert compared not in text   # 주인이 다른 성분인 문장
    assert good in text and both not in text and title not in text
