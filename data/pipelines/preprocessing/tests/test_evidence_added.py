"""_evidence_added.py: 새 논문에서 고른 근거 문장을 원본에서 찾는 규칙 (이슈 #49, 데이터 없이)"""

import pytest

import _evidence_added
from _common import CheckError
from _evidence_added import build, pick, sentences

IDS = {"A": {"ING2"}, "B": {"ING1"}, "TWO": {"ING3", "ING4"}}
TEXTS = {"PMID1": ["A and B act synergistically.", "A cream with 2.5% A was used."]}


def choice(**kw):
    base = dict.fromkeys(("paper_id", "type", "inci", "inci_b", "effect_code", "conc_pct", "relation", "anchor", "note"), "")
    return {**base, "paper_id": "PMID1", "inci": "A", **kw}


def test_sentences_drop_headings_and_references_but_keep_inequality():
    text = ("<front><p>Front.</p></front><h4>Results</h4>CO<sub>2</sub> fell (p < 0.05). It rose &gt; 2."
            "<title>Methods</title><p>We <?pmc size 3?>used A.</p><ref-list>Old A.</ref-list>")
    assert sentences(text) == ["CO2 fell (p < 0.05).", "It rose > 2.", "We used A."]


def test_pick_needs_exactly_one_sentence():
    assert pick(["x one.", "x one.", "two."], "x one") == "x one."
    for anchor in ("missing", "o", ""):
        with pytest.raises(CheckError):
            pick(["x one.", "two."], anchor)


def test_combo_row_is_ordered_for_db_check():
    rows, out = build([choice(type="combo", inci_b="B", relation="시너지", anchor="synergistically"),
                       choice(type="제외", note="이유")], TEXTS, IDS)
    assert (rows[0]["ingredient_id"], rows[0]["ingredient_b"]) == ("ING1", "ING2")
    assert rows[0]["review_status"] == "자동 추출" and rows[0]["effect_code"] == ""
    assert out == [{"paper_id": "PMID1", "사유": "이유"}]


@pytest.mark.parametrize("bad", [
    {"type": "combo", "inci_b": "B", "relation": "", "anchor": "synergistically"},   # 관계 없음
    {"type": "efficacy", "anchor": "synergistically"},                               # 효능 없음
    {"type": "concentration", "conc_pct": "5", "anchor": "2.5% A"},                  # 2.5 %를 5 %로 읽지 않음
    {"type": "efficacy", "effect_code": "보습", "inci": "TWO", "anchor": "2.5% A"},   # 성분이 둘
    {"type": "제외"},                                                                 # 사유 없음
    {"type": "제외", "note": "이유", "paper_id": "PMID9"},                            # 목록에 없는 논문
])
def test_wrong_choice_stops(bad):
    with pytest.raises(CheckError):
        build([choice(**bad)], TEXTS, IDS)


def test_load_reads_existing_papers_only_when_chosen(tmp_path, monkeypatch):
    head = "pmcid,pmid,title,abstract\n"
    added = tmp_path / "added"
    added.mkdir()
    (added / "one.csv").write_text(head + "PMC1,1,New paper.,A and B act synergistically.\n", encoding="utf-8")
    (tmp_path / "old.csv").write_text(head + "PMC2,2,Old paper.,A plus B was better.\nPMC3,3,Not chosen.,A plus B.\n", encoding="utf-8")
    (tmp_path / "evidence_added.csv").write_text(
        "paper_id,type,inci,inci_b,effect_code,conc_pct,relation,anchor,note\n"
        "PMC1,combo,A,B,,,시너지,synergistically,\nPMC2,combo,A,B,,,시너지,was better,\n", encoding="utf-8")
    monkeypatch.setattr(_evidence_added, "HERE", str(tmp_path))
    monkeypatch.setattr(_evidence_added, "LISTS", ("one.csv",))
    monkeypatch.setattr(_evidence_added, "EXISTING", ("old.csv",))
    rows, _ = _evidence_added.load(str(added), IDS)
    assert [r["paper_id"] for r in rows] == ["PMC1", "PMC2"]
