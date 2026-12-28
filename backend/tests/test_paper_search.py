"""논문 검색 테스트: DB 없이 순위 합치기와 카드 고르기, 검색어 만들기만 본다."""

import sys

import pytest

from backend.app.ai.retrieval.embedding import TELEMETRY_OFF_ENV, Embedder
from backend.app.ai.retrieval.paper_search import (
    RESULT_LIMIT,
    PaperChunk,
    PaperSearch,
    is_mostly_sunscreen,
    lucene_query,
    merge_rankings,
    pick_cards,
)
from backend.app.ai.retrieval.query_terms import keyword_query


def chunk(chunk_id, paper_id, subject="세포·시험관"):
    return PaperChunk(
        chunk_id=chunk_id,
        paper_id=paper_id,
        title="",
        year=2024,
        authors=None,
        license="CC BY",
        url="",
        doi=None,
        section=None,
        content="",
        test_subject=subject,
        subject_basis=None,
        has_concentration=False,
        ingredient_ids=[],
    )


def test_symbols_cannot_become_lucene_commands():
    assert lucene_query('0.1% retinol* (vs) "AND" /x/ α') == (
        '"0" OR "1" OR "retinol" OR "vs" OR "and" OR "x" OR "α"'
    )
    assert lucene_query("?!") == ""


def test_matched_chunk_rises_but_others_stay():
    ranked = merge_rankings([["a", "b"], ["a", "b"]], {"b"}, boost=0.2)
    assert [chunk_id for chunk_id, _ in ranked] == ["b", "a"]
    assert [i for i, _ in merge_rankings([["a", "b"], ["b"]], set())] == ["b", "a"]


def test_cards_show_one_chunk_per_paper_and_people_first():
    found = [chunk("1", "P1"), chunk("2", "P1", "사람"), chunk("3", "P2", "사람"), chunk("4", "P3")]
    assert [card.chunk_id for card in pick_cards(found)] == ["3", "1", "4"]


class FakeSession:
    def __init__(self, answers):
        self.answers = answers

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return None

    def execute_read(self, work):
        return work(self)

    def run(self, query, **params):
        self.found = next(rows for part, rows in self.answers.items() if part in query)
        return self

    def data(self):
        return self.found


class FakeDriver:
    def __init__(self, answers):
        self.answers = answers

    def session(self, **options):
        assert options == {"default_access_mode": "READ"}
        return FakeSession(self.answers)


DETAIL = {name: None for name in PaperChunk.__dataclass_fields__ if name != "score"}


def paper(chunk_id, evidenced=(), mentioned=(), content="It hydrates skin."):
    return {
        "chunks": [{"chunk_id": chunk_id, "content": content}],
        "evidenced": list(evidenced),
        "mentioned": list(mentioned),
    }


def search(papers, cosine=0.5, ingredients=()):
    """키워드는 a·b 순서, 의미는 b만 찾는다"""
    answers = {
        "fulltext": [{"chunk_id": "a"}, {"chunk_id": "b"}],
        "vector": [{"chunk_id": "b", "score": (1 + cosine) / 2}],
        "evidenced": papers,
        "c.section": [{**DETAIL, "chunk_id": "a"}, {**DETAIL, "chunk_id": "b"}],
    }
    return PaperSearch(FakeDriver(answers), lambda text: [0.0]).search("retinol", ingredients)


def test_search_keeps_rank_order_and_marks_unknown_subject():
    found = search([paper("a"), paper("b")]).chunks
    assert [item.chunk_id for item in found] == ["b", "a"]
    assert found[0].test_subject == "확인 필요"


def test_far_chunks_without_the_ingredient_are_not_evidence():
    assert not search([paper("a"), paper("b")], ingredients=[["I1"]]).has_evidence
    assert not search([paper("a"), paper("b")]).has_evidence  # 성분을 못 찾은 질문
    assert search([paper("a"), paper("b")], cosine=0.89, ingredients=[["I1"]]).has_evidence


def test_combination_needs_one_paper_with_every_ingredient():
    both = [["I1", "I9"], ["I2"]]  # 첫 이름은 번호가 두 개
    apart = [paper("a", evidenced=["I1"]), paper("b", evidenced=["I2"])]
    assert not search(apart, ingredients=both).has_evidence
    together = [paper("a", evidenced=["I9"], mentioned=["I2"]), paper("b")]
    assert search(together, ingredients=both).has_evidence


def test_reading_more_chunks_does_not_loosen_the_evidence_check():
    ids = [f"c{order:02}" for order in range(RESULT_LIMIT + 1)]
    answers = {
        "fulltext": [{"chunk_id": chunk_id} for chunk_id in ids],
        "vector": [],
        "evidenced": [*map(paper, ids[:-1]), paper(ids[-1], mentioned=["I1"])],
        "c.section": [{**DETAIL, "chunk_id": chunk_id} for chunk_id in ids],
    }
    found = PaperSearch(FakeDriver(answers), lambda text: [0.0]).search("retinol", [["I1"]], 100)
    assert (len(found.chunks), found.has_evidence) == (len(ids), False)


def test_evidence_sentences_keep_rank_order_without_reading_content():
    # 본문을 읽는 조회(c.section)는 답을 넣지 않아, 부르면 실패한다
    answers = {
        "fulltext": [{"chunk_id": "a"}, {"chunk_id": "b"}],
        "vector": [{"chunk_id": "b", "score": 0.75}],
        "evidenced": [paper("a", evidenced=["I1"]), paper("b")],
        "collect(e.sentence)": [{"chunk_id": "a", "sentences": ["It helps."]}],
    }
    limited = []

    def limit_time(work):
        limited.append(work)
        return work

    found = PaperSearch(FakeDriver(answers), lambda text: [0.0], limit_time)
    assert found.evidence_sentences("retinol", [["I1"]], 10) == [[], ["It helps."]]
    assert len(limited) == 4  # 모든 조회에 시간 제한이 걸린다
    # 근거가 없다고 판단하면 문장을 읽지 않는다
    del answers["collect(e.sentence)"]
    assert found.evidence_sentences("retinol", [["I2"]], 10) is None


def test_sunscreen_chunk_goes_last_but_stays():
    papers = [paper("a"), paper("b", content="Sunscreen SPF 50 was used. The UV filter is stable.")]
    assert [item.chunk_id for item in search(papers).chunks] == ["a", "b"]


def test_one_sunscreen_sentence_does_not_move_a_chunk():
    care = "Niacinamide reduces UV-induced damage. It hydrates skin. "
    assert not is_mostly_sunscreen(care + "Subjects used sunscreen daily.")
    assert is_mostly_sunscreen("Sunscreen SPF 50 was tested. It hydrates skin.")
    assert not is_mostly_sunscreen("")


def test_blank_question_finds_nothing():
    found = PaperSearch(FakeDriver({}), lambda text: [0.0]).search(" ")
    assert (found.chunks, found.has_evidence) == ([], False)


def test_keyword_query_without_translator():
    assert keyword_query("레티놀 0.1%가 주름을 줄여?", ["Retinol"]) == "0.1% ? Retinol wrinkle"


def test_usage_statistics_are_off_before_onnxruntime_loads(monkeypatch, tmp_path):
    # 불러오는 순간의 환경 변수를 적어 두는 가짜 패키지
    fake = f"import os\nSEEN = os.environ['{TELEMETRY_OFF_ENV}']\n"
    (tmp_path / "onnxruntime.py").write_text(fake, encoding="utf-8")
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setenv(TELEMETRY_OFF_ENV, "0")
    monkeypatch.delitem(sys.modules, "onnxruntime", raising=False)
    with pytest.raises(FileNotFoundError):
        Embedder(tmp_path)
    assert sys.modules.pop("onnxruntime").SEEN == "1"
