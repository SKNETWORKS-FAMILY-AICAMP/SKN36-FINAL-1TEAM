import copy

import embed_chunks as ec
import load_neo4j_chunks as lc
import numpy as np
import pytest
from _common import CheckError
from _rag_vectors import read_vectors, save_vectors, text_hash

PREFIX = lc.EMBED_MODEL.passage_prefix


def chunk(number, content, **values):
    row = dict.fromkeys((*lc.TEXT_COLS, "ingredient_ids", "ingredient_ids_broad"), "")
    row |= {"chunk_id": f"PMC1-{number:03d}", "paper_id": "PMC1", "chunk_order": str(number)}
    return {**row, "content": content, "has_concentration": "true", **values}


def link(key, chunk_id):
    return {"evidence_key": key, "chunk_id": chunk_id}


@pytest.fixture
def rows():
    first = chunk(1, "one", ingredient_ids="ING1", ingredient_ids_broad="ING2")
    return [first, chunk(2, "two")]


@pytest.fixture
def vectors(rows):
    size = lc.EMBED_MODEL.dimensions
    return {text_hash(PREFIX, r["content"]): np.ones(size, dtype=np.float32) for r in rows}


def test_paper_holds_its_chunks_and_links(rows, vectors):
    links = [link("EV-1", "PMC1-001"), link("EV-hidden", "PMC1-001"), link("EV-2", "")]
    papers = lc.build_papers(rows, links, vectors, {"EV-1", "EV-2"})
    first = papers["PMC1"]["chunks"][0]
    assert first["evidence_keys"] == ["EV-1"]  # 그래프에 넣지 않은 근거는 잇지 않는다
    assert [m["name_match"] for m in first["mentions"]] == ["같은 이름", "넓은 이름"]
    assert lc.expected_counts(papers) == {"Chunk": 2, "PART_OF": 2, "MENTIONS": 2, "FOUND_IN": 1}


def test_version_changes_with_text_link_and_vector(rows, vectors):
    def version(rows, links, vectors):
        return lc.build_papers(rows, links, vectors, {"EV-1"})["PMC1"]["version"]

    base = version(rows, [], vectors)
    assert version(copy.deepcopy(rows), [], vectors) == base
    assert version(rows, [link("EV-1", "PMC1-001")], vectors) != base
    assert version(rows, [], {k: v * 2 for k, v in vectors.items()}) != base


def test_broken_files_stop_before_writing(rows, vectors):
    with pytest.raises(CheckError, match="벡터가 없는 조각 1개"):
        lc.build_papers([*rows, chunk(3, "three")], [], vectors, set())
    with pytest.raises(CheckError, match="겹침"):
        lc.build_papers([rows[0], rows[0]], [], vectors, set())
    with pytest.raises(CheckError, match="벡터 크기"):
        lc.build_papers(rows, [], {k: v[:3] for k, v in vectors.items()}, set())
    with pytest.raises(CheckError, match="없는 조각"):
        lc.build_papers(rows, [link("EV-1", "PMC9-001")], vectors, {"EV-1"})


def test_unknown_paper_or_ingredient_stops(rows, vectors):
    papers = lc.build_papers(rows, [], vectors, set())
    with pytest.raises(CheckError, match="그래프에 없는 논문"):
        lc.check_graph(papers, set(), {"ING1", "ING2"})
    with pytest.raises(CheckError, match="ING2"):
        lc.check_graph(papers, {"PMC1"}, {"ING1"})


def test_only_new_texts_are_embedded(rows, vectors, tmp_path):
    path = str(tmp_path / "v.npz")
    assert read_vectors(path) == {}
    save_vectors(path, vectors)
    saved = read_vectors(path)
    assert set(saved) == set(vectors)
    waiting = ec.new_texts([*rows, chunk(3, "longer text"), chunk(4, "new")], saved)
    assert list(waiting.values()) == [f"{PREFIX}new", f"{PREFIX}longer text"]
