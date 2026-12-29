"""승인 칸 읽기와 승인한 논문 붙이기(_new_papers.py, add_approved_papers.py, _added_rows.py)"""

import csv
import json
import os

import _new_papers as np
import add_approved_papers as add
import pytest
from _added_rows import changed_rows
from _common import HERE, CheckError, rd, write
from _snapshots import RECORD_FILE

INCI = {"ING1": "NIACINAMIDE", "ING2": "RETINOL"}
SENTENCE = "Topical niacinamide improved skin hydration in human volunteers."


def source(**changed):
    base = {
        **{
            "종류": "효능",
            "INCI": "NIACINAMIDE",
            "INCI_B": "",
            "조합_구분": "",
            "문장_위치": "결과",
        },
        **{"paper_id": "PMC3", "ingredient_id": "ING1", "ingredient_id_B": "", "문장": SENTENCE},
    }
    return {**base, **changed}


def combo(**changed):
    pair = {"INCI": "RETINOL", "INCI_B": "NIACINAMIDE"}
    ids = {"ingredient_id": "ING2", "ingredient_id_B": "ING1"}
    return source(종류="조합", 조합_구분="시너지", **pair, **ids, **changed)


def review(number="C001", mark="O", made=None, **changed):
    made = made or source()
    row = {"승인": mark, "후보번호": number, **{c: made[c] for c in ("paper_id", "INCI", "INCI_B")}}
    judged = {"효능": "보습", "시험_대상": "사람", "쓴_방법": "바름", "결과_방향": "좋음"}
    return {**row, "문장": made["문장"], **judged, "섞은_제품": "", **changed}


@pytest.fixture
def papers_dir(tmp_path):
    return tmp_path / "논문"


def make_run(
    papers_dir, reviews, sources=None, day="2027-01-05", year="2026", encoding="utf-8-sig"
):
    folder = papers_dir / np.RUNS / day
    (folder / np.BODIES).mkdir(parents=True)
    sources = sources or {"C001": source()}
    paper = {"doi": "10.1/new", "year": year, "title": "&lt;i&gt;Skin&lt;/i&gt; study"}
    papers = [
        {"paper_id": pid, **paper, "authors": "Kim A", "license": "cc by"}
        for pid in {s["paper_id"] for s in sources.values()}
    ]
    for item in papers:
        (folder / np.BODIES / f"{item['paper_id']}.xml").write_text("<article/>")
    for name, value in ((np.SEARCH_FILE, papers), (np.SOURCE_FILE, sources), (RECORD_FILE, {})):
        (folder / name).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    with open(folder / np.REVIEW_FILE, "w", encoding=encoding, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(reviews[0]))
        writer.writeheader()
        writer.writerows(reviews)
    return folder


def approve(papers_dir, *reviews, sources=None, **options):
    make_run(papers_dir, list(reviews), sources, **options)
    return np.read_approvals(str(papers_dir))


@pytest.mark.parametrize(
    ("mark", "count"), [("O", 1), ("o", 1), ("ㅇ", 1), (" O ", 1), ("", 0), ("x", 0)]
)
def test_only_marked_rows_are_approved(papers_dir, mark, count):
    assert len(approve(papers_dir, review(mark=mark))) == count


def test_every_mistake_is_reported_at_once(papers_dir):
    wrong = [
        review("C001", mark="?"),
        review("C002", 결과_방향="확인 필요"),
        review("C003", 시험_대상="사람, 동물"),
        review("C004", 효능="보습|탄력"),
        review("C005", paper_id="PMC9"),
    ]
    sources = {f"C00{n}": source() for n in range(1, 6)}
    with pytest.raises(CheckError) as error:
        approve(papers_dir, *wrong, sources=sources)
    for number in sources:
        assert f"2027-01-05 {number}" in str(error.value)


def test_file_saved_by_excel_keeps_the_original_sentence(papers_dir):
    """엑셀이 cp949로 저장해 글자가 바뀌어도 근거에는 원문이 들어간다"""
    original = source(문장="β-glucan improved hydration by 5 µm².")
    broken = review(made=original, 문장="?-glucan improved hydration by 5 ?m?.")
    approvals = approve(papers_dir, broken, sources={"C001": original}, encoding="cp949")
    assert np.new_evidence(approvals, INCI)[0]["sentence"] == original["문장"]


def test_approved_sentence_becomes_one_row_per_effect(papers_dir):
    rows = np.new_evidence(approve(papers_dir, review(효능="보습|장벽")), INCI)
    assert [r["effect_code"] for r in rows] == ["보습", "장벽"]
    first = rows[0]
    assert (first["evidence_rank"], first["relation"], first["in_evidence_csv"]) == (1, "", "true")
    assert (first["review_status"], first["label_method"]) == ("검수 완료", "사람 확인")


@pytest.mark.parametrize(
    ("changed", "rank", "relation", "in_csv"),
    [
        ({"시험_대상": "세포·시험관", "쓴_방법": "세포에 처리"}, 2, "", "true"),
        ({"섞은_제품": "예"}, 3, "", "true"),
        ({"쓴_방법": "먹음"}, 9, "본문 아님", "true"),
        ({"결과_방향": "차이 없음"}, 9, "", "false"),
    ],
)
def test_judgement_decides_how_the_row_is_used(papers_dir, changed, rank, relation, in_csv):
    row = np.new_evidence(approve(papers_dir, review(**changed)), INCI)[0]
    assert (row["evidence_rank"], row["relation"], row["in_evidence_csv"]) == (
        rank,
        relation,
        in_csv,
    )


def test_combo_ids_are_in_db_order(papers_dir):
    approvals = approve(papers_dir, review(made=combo()), sources={"C001": combo()})
    row = np.new_evidence(approvals, INCI)[0]
    assert (row["ingredient_id"], row["ingredient_b"], row["relation"]) == (
        "ING1",
        "ING2",
        "시너지",
    )
    assert (row["effect_code"], row["evidence_rank"]) == ("", "")


def test_changed_ingredient_number_stops(papers_dir):
    approvals = approve(papers_dir, review())
    with pytest.raises(CheckError, match="성분 번호"):
        np.new_evidence(approvals, {"ING1": "RETINOL"})


@pytest.mark.parametrize(
    ("test", "note", "sentence", "subject", "route", "mixed"),
    [
        ("동물·세포·시험관", "", "x", "동물+세포·시험관", "확인 필요", ""),
        ("세포·시험관", "성분 여러 개", "x", "세포·시험관", "세포에 처리", "예"),
        ("사람", "먹는 시험", "x", "사람", "먹음", ""),
        ("확인 필요", "", SENTENCE, "확인 필요", "바름", ""),
    ],
)
def test_guess_fills_the_judgement_columns(test, note, sentence, subject, route, mixed):
    row = {"test": test, "note": note, "sentence": sentence, "effects": "보습"}
    made = np.guess({**row, "direction": np.BETTER})
    assert made == {
        **{"효능": "보습", "시험_대상": subject, "쓴_방법": route},
        **{"결과_방향": "좋음", "섞은_제품": mixed},
    }


def test_paper_row_and_period(papers_dir):
    paper = np.approved_papers(approve(papers_dir, review(), year="2027"))["PMC3"]
    assert (paper["title"], paper["license"]) == ("Skin study", "CC BY")
    assert np.in_period(paper)
    assert not np.in_period({**paper, "year": "2028"})


def test_same_doi_as_a_listed_paper_stops():
    listed = [{"paper_id": "DOI1", "doi": "10.1/NEW"}, {"paper_id": "PMC1", "doi": ""}]
    added = {"PMC1": {"doi": "10.1/x"}, "PMC3": {"doi": "10.1/new"}}
    with pytest.raises(CheckError, match="DOI"):
        add.only_new_papers(listed, added)
    assert list(add.only_new_papers(listed[1:], added)) == ["PMC3"]


def test_rows_are_added_after_the_old_ones(papers_dir, tmp_path):
    approvals = approve(papers_dir, review(), review("C002", 결과_방향="나쁨"), sources={
        "C001": source(), "C002": source(문장="Niacinamide worsened hydration in volunteers.")
    })  # fmt: skip
    folder = tmp_path / "결과"
    (folder / "Neo4j용").mkdir(parents=True)
    names = [{"ingredient_id": i, "inci_name": n} for i, n in INCI.items()]
    write(str(folder / "ingredients.csv"), names, list(names[0]))
    old_paper = dict.fromkeys(add.table_cols("papers"), "") | {"paper_id": "PMC1"}
    old = np.new_evidence(approvals, INCI)[0] | {"paper_id": "PMC1", "evidence_key": "EV-old"}
    write(str(folder / "papers.csv"), [old_paper], list(old_paper))
    columns = add.table_cols("evidence")
    write(str(folder / "evidence.csv"), [old], columns, extrasaction="ignore")
    write(str(folder / add.NEO4J_EVIDENCE), [old], list(old))
    add.add_rows(str(folder), np.approved_papers(approvals), approvals)
    assert [r["paper_id"] for r in rd(str(folder / "papers.csv"))] == ["PMC1", "PMC3"]
    assert len(rd(str(folder / "evidence.csv"))) == 2  # 나빠진 결과는 Neo4j용에만
    assert len(rd(str(folder / add.NEO4J_EVIDENCE))) == 3


def test_only_folders_made_here_are_replaced(tmp_path):
    making, target = tmp_path / "새_만드는중", tmp_path / "새"
    for folder, text in ((making, "new"), (target, "old")):
        folder.mkdir()
        (folder / "a.csv").write_text(text)
    with pytest.raises(CheckError):
        add.check_places(str(tmp_path / "base"), str(target))
    with pytest.raises(CheckError):
        add.remove_made(str(target), add.MARK_FILE)
    for folder in (making, target):
        add.write_mark(str(folder), add.MARK_FILE, {})
    add.replace_folder(str(making), str(target), add.MARK_FILE)
    assert (target / "a.csv").read_text() == "new"
    assert sorted(os.listdir(tmp_path)) == ["새"]


def test_base_folder_is_never_the_target(tmp_path, monkeypatch):
    with pytest.raises(CheckError, match="같습니다"):
        add.check_places(str(tmp_path), str(tmp_path))
    monkeypatch.setenv("FITCH_RAG_DIR", "x")
    with pytest.raises(CheckError, match="FITCH_RAG_DIR"):
        add.check_places(str(tmp_path / "a"), str(tmp_path / "b"))


def test_no_step_touches_a_database():
    scripts = {script for _, script, _ in add.STEPS}
    assert not any(script.startswith("load_") for script in scripts)
    assert all(os.path.exists(os.path.join(HERE, script)) for script in scripts)


def test_grade_change_lists_what_changed():
    def row(effect, grade, refer=False):
        basis = {effect: {"등급": grade}}
        basis = {add.REFER: basis} if refer else basis
        return {"name_ko": "성분", "effect_basis": json.dumps(basis)}

    changes = add.grade_changes([row("보습", "D", refer=True)], [row("보습", "B")])
    assert changes == [{"성분": "성분", "효능": "보습", "전": "D", "후": "B"}]
    assert add.grade_changes([row("보습", "B")], [row("보습", "B")]) == []


def test_old_values_must_stay():
    old = [{"paper_id": "a"}, {"paper_id": "b"}]
    assert changed_rows("papers.csv", old, [*old, {"paper_id": "c"}]) == []
    assert changed_rows("papers.csv", old, [old[0], {"paper_id": "c"}])
    graded = [{"ingredient_id": "1", "effect_codes": "x", "effect_basis": "", "cas_no": "1"}]
    assert changed_rows("ingredients.csv", graded, [graded[0] | {"effect_codes": "y"}]) == []
    assert changed_rows("ingredients.csv", graded, [graded[0] | {"cas_no": "2"}])
