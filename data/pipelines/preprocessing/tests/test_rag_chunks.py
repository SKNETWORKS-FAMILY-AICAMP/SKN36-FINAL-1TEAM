"""30번 테스트 — 만든 자료로 작은 데이터 폴더를 꾸며 끝까지 실행한다."""

import csv
import importlib
import json
import subprocess
import sys
from pathlib import Path

import _rag_sources as sources
import check_rag_chunks as checks
import pytest
from _common import CheckError
from _new_papers import BODIES, RUNS
from _rag_settings import ABSTRACT_LISTS, ABSTRACT_RECORDS, XML_FOLDERS
from _snapshots import RECORD_FILE

FOLDER = Path(__file__).resolve().parent.parent
chunks_step = importlib.import_module("30_rag_chunks")
SENTENCE = "Retinol cream reduced facial wrinkles in volunteers after twelve weeks of use."


def save(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def paper(paper_id, title):
    return {
        "paper_id": paper_id,
        "title": title,
        "year": "2024",
        "license": "CC BY",
        "url": f"https://example.org/{paper_id}",
        "has_fulltext": "true",
    }


@pytest.fixture
def data_dir(tmp_path):
    raw = tmp_path / "원본데이터" / "논문"
    out = tmp_path / "전처리데이터"
    for name in XML_FOLDERS:
        (raw / name).mkdir(parents=True)
    body = f"<sec><title>Results</title><p>{SENTENCE}</p></sec>"
    (raw / "fulltext_xml" / "PMC1.xml").write_text(f"<article><body>{body}</body></article>")
    for name in ABSTRACT_LISTS:
        text = f"<h4>Results</h4>{SENTENCE.replace('Retinol', 'Panthenol')}"
        save(raw / name, [{"pmcid": "", "pmid": "9", "abstract": text}])
    for name in ABSTRACT_RECORDS:
        (raw / name).parent.mkdir(parents=True, exist_ok=True)
        (raw / name).write_text("", encoding="utf-8")
    save(out / "papers.csv", [paper("PMC1", "Retinol cream"), paper("PMID9", "Panthenol")])
    core = {"is_core": "true", "effect_codes": ""}
    save(
        out / "ingredients.csv",
        [
            {"ingredient_id": f"ING{i:05d}", "inci_name": name, **core}
            for i, name in ((1, "Retinol"), (2, "Panthenol"))
        ],
    )
    kind = {"lang": "en", "kind": "INCI"}
    save(
        out / "ingredient_aliases.csv",
        [
            {"alias": "Retinol", "ingredient_id": "ING00001", **kind},
            {"alias": "Panthenol", "ingredient_id": "ING00002", **kind},
        ],
    )
    save(
        out / "Neo4j용" / "evidence_neo4j.csv",
        [
            {
                "evidence_key": "E1",
                "paper_id": "PMC1",
                "sentence": SENTENCE,
                "test_subject": "사람",
                "ingredient_id": "ING00001",
                "ingredient_b": "",
            }
        ],
    )
    return tmp_path


def run_step(name, data_dir, *arguments):
    command = [sys.executable, "-X", "utf8", str(FOLDER / name), "--data-dir", str(data_dir)]
    return subprocess.run(
        [*command, *arguments], capture_output=True, text=True, encoding="utf-8", check=False
    )


def test_unknown_ingredient_in_name_rules_stops(data_dir):
    done = run_step("30_rag_chunks.py", data_dir)
    assert done.returncode != 0
    assert "없는 성분 번호" in done.stderr  # 넓은 이름 목록의 성분이 이 작은 자료에는 없다


@pytest.fixture
def run_chunks(data_dir, monkeypatch, tmp_path):
    """30번을 이 작은 자료로 실행한다. 인자를 그대로 넘긴다"""
    rules = tmp_path / "rules.csv"
    save(rules, [{"kind": "generic", "name": "water", "ingredient_id": ""}])
    monkeypatch.setattr(chunks_step, "INGREDIENT_NAMES", str(rules))
    folders = {
        "BASE": str(data_dir),
        "RAW": str(data_dir / "원본데이터"),
        "OUT": str(data_dir / "전처리데이터"),
    }
    monkeypatch.setattr(chunks_step, "paths", lambda: folders)

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["30", *arguments])
        chunks_step.main()
        return data_dir / "전처리데이터" / "RAG" / "1000" / "rag_chunks.csv"

    return run


def test_chunks_checks_and_rerun(run_chunks):
    result = run_chunks()
    first = result.read_bytes()
    run_chunks()
    assert result.read_bytes() == first
    chunks = read(result)
    assert [chunk["chunk_id"] for chunk in chunks] == ["PMC1-001", "PMID9-001"]
    assert [chunk["ingredient_ids"] for chunk in chunks] == ["ING00001", "ING00002"]
    assert (chunks[0]["test_subject"], chunks[0]["evidence_keys"]) == ("사람", "E1")
    assert (chunks[0]["section"], chunks[1]["section"]) == ("결과", "초록")


def test_new_batch_paper_is_added_after_the_old_chunks(data_dir, run_chunks):
    """새 논문 배치의 본문을 읽고, 전에 만든 조각은 다시 만들지 않는다"""
    result = run_chunks()
    old = read(result)
    old[0]["content"] = "전에 만든 글"  # 다시 만들면 원래 글로 돌아간다
    save(result, old)
    run_folder = data_dir / "원본데이터" / "논문" / RUNS / "2027-01-05"
    (run_folder / BODIES).mkdir(parents=True)
    body = f"<sec><title>Results</title><p>{SENTENCE}</p></sec>"
    (run_folder / BODIES / "PMC7.xml").write_text(f"<article><body>{body}</body></article>")
    (run_folder / RECORD_FILE).write_text("{}")
    out = data_dir / "전처리데이터"
    save(out / "papers.csv", [*read(out / "papers.csv"), paper("PMC7", "New cream")])
    evidence = read(out / "Neo4j용" / "evidence_neo4j.csv")
    new = {**evidence[0], "evidence_key": "E7", "paper_id": "PMC7"}
    save(out / "Neo4j용" / "evidence_neo4j.csv", [*evidence, new])
    chunks = read(run_chunks("--add"))
    assert [chunk["content"] for chunk in chunks[:2]] == [chunk["content"] for chunk in old]
    assert (chunks[2]["paper_id"], chunks[2]["evidence_keys"]) == ("PMC7", "E7")
    assert [link["evidence_key"] for link in read(result.parent / "evidence_chunk_link.csv")] == [
        "E1",
        "E7",
    ]


def test_add_stops_when_old_evidence_changed(data_dir, run_chunks):
    run_chunks()
    path = data_dir / "전처리데이터" / "Neo4j용" / "evidence_neo4j.csv"
    save(path, [{**read(path)[0], "evidence_key": "E2"}])
    with pytest.raises(CheckError, match="근거가 바뀜"):
        run_chunks("--add")


def test_new_paper_abstract_is_found_by_doi_or_title(tmp_path, monkeypatch):
    """번호가 나중에 정해진 논문은 DOI나 제목으로 초록을 찾는다. 제목이 겹치면 찾지 않는다"""
    monkeypatch.setattr(sources, "ABSTRACT_LISTS", ())
    monkeypatch.setattr(sources, "ABSTRACT_RECORDS", ("new.jsonl",))
    records = [
        {"pmcid": "", "pmid": "", "doi": "10.1/ABC", "title": "x", "abstract": "by doi"},
        {"pmcid": "", "pmid": "", "doi": "", "title": "Same: Title", "abstract": "by title"},
        {"pmcid": "", "pmid": "", "doi": "", "title": "Twice", "abstract": "unclear"},
    ]
    lines = [json.dumps(record) for record in records]
    (tmp_path / "new.jsonl").write_text("\n".join(lines), encoding="utf-8")
    papers = [
        {**paper("DOI1", "One"), "doi": "10.1/abc"},
        paper("DOI2", "same title"),
        paper("DOI3", "Twice"),
        paper("DOI4", "Twice"),
    ]
    found = sources.read_abstracts(papers, str(tmp_path))
    assert found == {"DOI1": "by doi", "DOI2": "by title"}


def test_body_without_abstract_gets_listed_abstract(data_dir):
    """PDF에서 뽑은 본문처럼 XML에 초록이 없으면 목록의 초록을 본문 앞에 둔다"""
    folder = data_dir / "원본데이터" / "논문"
    body = f"<sec><title>Results</title><p>{SENTENCE}</p></sec>"
    xml = f"<article><body>{body}</body></article>"
    (folder / XML_FOLDERS[-1] / "PMID9.xml").write_text(xml, encoding="utf-8")
    text = chunks_step.read_papers([paper("PMID9", "Panthenol")], str(folder))["PMID9"]
    assert text.source == chunks_step.FROM_XML
    assert [block.section for block in text.blocks] == ["초록", "결과"]
    assert text.blocks[1].text == SENTENCE


def test_paper_without_chunks_needs_a_reason(monkeypatch):
    monkeypatch.setattr(checks, "NO_TEXT_PAPERS", {"P2": "초록 없음"})
    checks.check_searchable({"P1", "P2"}, {"P1"})
    checks.check_searchable({"P1"}, {"P1"})
    with pytest.raises(CheckError, match="이유 없이"):
        checks.check_searchable({"P1", "P2", "P3"}, {"P1"})
    with pytest.raises(CheckError, match="뺄 논문"):
        checks.check_searchable({"P1", "P2"}, {"P1", "P2"})
