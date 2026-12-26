"""성분 추가분을 만들고 붙이는 규칙(원본 데이터와 네트워크 없이)"""

import csv
import json
import os
import sys

import pytest

import apply_ingredient_additions
import build_ingredient_additions
from _common import CheckError, table_cols
from _ingredient_additions import (
    BANNED,
    CELL_ONLY,
    RECOMMENDED,
    REFERENCE,
    add_effect,
    alias_ids,
    alias_rows,
    effect_rows,
    evidence_rows,
    group_ids,
    link_rows,
    match_sentences,
    new_evidence,
    not_found_row,
    official_functions,
    paper_row,
    regulation_summary,
    search_rows,
)
from _paper_text import sentence_key

TEXT = "Extract A reduced melanin in skin (p < 0.05)."
IDS = {"A": "ING1", "B": "ING2"}
NAMES = {"ING1": "A", "ING2": "B"}


def ingredient(**kw):
    base = {"ingredient_id": "ING1", "inci_name": "A", "name_ko": "가", "is_core": "false"}
    return {**base, "effect_codes": "", "effect_basis": "", **kw}


def review(paper_id="PMC1", test="세포", **kw):
    base = {"paper_id": paper_id, "inci_name": "A", "effect_code": "미백", "test_subject": test}
    return {**base, "sentence_key": sentence_key(TEXT), **kw}


def effects(reviews, banned=None, **kw):
    sentences = {(r["paper_id"], r["sentence_key"]): TEXT for r in reviews}
    return effect_rows(reviews, sentences, {"A": ingredient(**kw)}, banned or {})


# ── 문장 찾기 ──
def test_sentence_is_returned_in_original_letters():
    key = sentence_key(TEXT)
    assert match_sentences(["Other.", TEXT], {key}) == {key: TEXT}


@pytest.mark.parametrize(
    "joined", [f"Results : {TEXT}", f"{TEXT} α-Arbutin did not.", f"It was tested. {TEXT}"]
)
def test_sentence_joined_to_its_neighbour_is_found(joined):
    key = sentence_key(TEXT)
    assert match_sentences([joined], {key}) == {key: TEXT}


@pytest.mark.parametrize(
    "other", ["Extract A reduced melanin in skin (p < 0.01).", f"Extract B and e{TEXT[1:]}"]
)
def test_similar_sentence_is_not_taken(other):
    assert match_sentences([other], {sentence_key(TEXT)}) == {}


# ── 효능 단계 ──
@pytest.mark.parametrize(("papers", "stage"), [(2, REFERENCE), (3, RECOMMENDED)])
def test_stage_needs_three_papers(papers, stage):
    row = effects([review(f"PMC{n}") for n in range(papers)])[0]
    assert (row["단계"], row["논문 수"], row["주의"]) == (stage, str(papers), CELL_ONLY)


def test_two_sentences_of_one_paper_count_once():
    other = review(sentence_key=sentence_key("Another."))
    assert effects([review(), other])[0]["논문 수"] == "1"


def test_ingredient_banned_in_korea_is_reference_only():
    reviews = [review(f"PMC{n}", "사람 피부") for n in range(3)]
    assert effects(reviews, {"ING1": {"KR"}})[0]["단계"] == BANNED
    abroad = effects(reviews, {"ING1": {"EU"}})[0]
    assert (abroad["단계"], abroad["주의"]) == (RECOMMENDED, "사용 금지: EU")


def test_human_test_comes_first():
    row = effects([review("PMC1"), review("PMC2", "사람 피부")])[0]
    assert (row["논문 번호"], row["사람 피부"], row["주의"]) == ("PMC2; PMC1", "1", "")


def test_unknown_test_subject_stops():
    with pytest.raises(CheckError):
        effects([review(test="먹인 동물")])


# ── 근거 ──
def test_same_sentence_with_other_dash_is_not_added_again():
    row = evidence_rows([review()], {("PMC1", sentence_key(TEXT)): TEXT}, IDS)[0]
    assert (row["evidence_type"], row["review_status"]) == ("efficacy", "AI 확인")
    old = {**row, "sentence": TEXT.replace(" (p", "\u2009(p"), "review_status": "자동 추출"}
    assert new_evidence([row], [old]) == []
    assert new_evidence([row], [{**old, "effect_code": "보습"}]) == [row]


def test_duplicate_review_stops():
    with pytest.raises(CheckError):
        evidence_rows([review(), review()], {("PMC1", sentence_key(TEXT)): TEXT}, IDS)


# ── 이름 ──
def test_alias_skips_known_name_and_stops_on_other_owner():
    names = [{"inci_name": "A", "alias": "Vit C"}, {"inci_name": "A", "alias": "vit-c"}]
    rows = alias_rows(names, IDS, {})
    assert [(r["alias"], r["lang"]) for r in rows] == [("Vit C", "en")]
    assert alias_rows(names, IDS, alias_ids(rows)) == []
    with pytest.raises(CheckError):
        alias_rows([{"inci_name": "B", "alias": "VIT C"}], IDS, alias_ids(rows))


def test_ambiguous_name_shows_candidates():
    groups = group_ids([{"name": "산", "inci_name": n} for n in ("A", "B")], IDS)
    queries = [
        {"query": "산", "expected_inci": "B"},
        {"query": "가", "expected_inci": "B"},
        {"query": "없음", "expected_inci": "B"},
    ]
    rows = search_rows(queries, {"산": {"ING1"}, "가": {"ING1"}}, {}, groups, NAMES)
    assert [(r["전 판정"], r["후 판정"]) for r in rows] == [
        ("확인 필요", "맞음"),
        ("확인 필요", "확인 필요"),
        ("빈칸", "빈칸"),
    ]
    assert (rows[0]["후 상태"], rows[0]["후 연결 성분"]) == ("후보 묶음", "A; B")


# ── 규제·공식 기능·연결 ──
def test_missing_regulation_is_not_called_safe():
    assert "안전하다는 뜻이 아님" in regulation_summary([])
    row = {"jurisdiction_code": "KR", "status": "restricted", "max_conc_pct": "2"}
    assert regulation_summary([{**row, "leave_on_max_pct": "0.5"}] * 2) == "KR 제한 0.5%"


def test_broad_cosing_function_is_not_an_effect():
    functions = official_functions(
        [{"inci": "", "functions": "X"}, {"inci": "a", "functions": "Y"}]
    )
    assert functions == {"A": "Y"}
    search = dict.fromkeys(
        ("search_terms", "abstract_hits", "body_hits", "reason", "searched_on"), ""
    )
    assert "정할 수 없음" in not_found_row(search, ingredient(), functions)["결론"]
    basis = json.dumps({"각질": {"근거": ["CosIng KERATOLYTIC"]}, "_참고": {}}, ensure_ascii=False)
    row = not_found_row(search, ingredient(effect_basis=basis), functions)
    assert row["공식 기능 자료"] == "각질: CosIng KERATOLYTIC"


def test_link_review_follows_the_sentence_not_the_line_number():
    evidence = {**dict.fromkeys(table_cols("evidence"), ""), "ingredient_id": "ING1"}
    evidence.update(paper_id="PMC1", evidence_type="efficacy", effect_code="미백", sentence=TEXT)
    fix = {**review(), "evidence_type": "efficacy", "inci_name_b": "", "column": "ingredient_id"}
    fix.update(action="성분 바꾸기", inci_to="B", reason="", confidence="높음")
    people = {"A": ingredient(), "B": ingredient(ingredient_id="ING2", inci_name="B")}
    other = {**evidence, "sentence": "Other."}
    rows, marked, unmatched = link_rows([fix], [other, evidence], people, IDS)
    assert (rows[0]["evidence_행번호"], rows[0]["제안 성분 ID"]) == ("3", "ING2")
    assert (marked, unmatched) == (0, 0)
    assert link_rows([fix], [other], people, IDS) == ([], 0, 1)

    mark = {**fix, "action": "이름 확인 필요로 표시", "inci_to": ""}
    assert len(link_rows([mark], [evidence], people, IDS)[0]) == 1
    done = {**evidence, "relation": "이름 확인 필요"}
    assert link_rows([mark], [done], people, IDS) == ([], 1, 0)
    assert len(link_rows([fix], [done], people, IDS)[0]) == 1  # 표시만 되고 성분은 그대로인 행


# ── 붙이기 ──
def test_reference_effect_does_not_reach_recommendation():
    row = ingredient(effect_codes='{"보습"}', effect_basis='{"보습": {"근거": ["CosIng"]}}')
    add_effect(row, {"효능": "미백", "단계": REFERENCE, "논문 수": "1"})
    assert row["effect_codes"] == '{"보습"}'
    assert json.loads(row["effect_basis"])["_참고"]["미백"]["논문 수"] == 1
    add_effect(row, {"효능": "진정", "단계": RECOMMENDED, "논문 수": "3"})
    assert row["effect_codes"] == '{"보습","진정"}'
    assert json.loads(row["effect_basis"])["보습"] == {"근거": ["CosIng"]}


def save(path, columns, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, columns, restval="")
        writer.writeheader()
        writer.writerows(rows)


def test_applying_twice_gives_the_same_files(tmp_path, monkeypatch):
    out, added = tmp_path / "out", tmp_path / "added"
    out.mkdir()
    added.mkdir()
    evidence = evidence_rows([review()], {("PMC1", sentence_key(TEXT)): TEXT}, IDS)
    aliases = alias_rows([{"inci_name": "A", "alias": "에이"}], IDS, {})
    for table, name, rows in (
        ("papers", "papers_추가분.csv", [{"paper_id": "PMC1"}]),
        ("evidence", "evidence_추가분.csv", evidence),
        ("ingredient_aliases", "별칭_추가분.csv", aliases),
    ):
        save(out / f"{table}.csv", table_cols(table), [])
        save(added / name, table_cols(table), rows)

    monkeypatch.setattr(apply_ingredient_additions, "paths", lambda: {"OUT": str(out)})
    monkeypatch.setattr(sys, "argv", ["apply", "--result-dir", str(added)])
    results = []
    for _ in range(2):
        apply_ingredient_additions.main()
        results.append({p.name: p.read_bytes() for p in out.iterdir()})
    assert results[0] == results[1]
    assert sorted(results[0]) == ["evidence.csv", "ingredient_aliases.csv", "papers.csv"]


# ── 본문에서 문장 찾기와 판단 표 ──
def test_each_body_is_read_once_and_missing_sentence_stops(tmp_path, monkeypatch):
    path = tmp_path / "PMC1.xml"
    path.write_text(
        f"<body><p>{TEXT.replace('<', '&lt;')} Second one.</p></body>", encoding="utf-8"
    )
    opened = []
    real_open = open
    monkeypatch.setattr(
        build_ingredient_additions,
        "open",
        lambda name, **kw: opened.append(name) or real_open(name, **kw),
        raising=False,
    )
    second = review(sentence_key=sentence_key("Second one."))
    find = build_ingredient_additions.find_sentences
    found = find([review(), second], [], {"PMC1": path}, {"PMC1": "T"})
    assert sorted(found.values()) == [TEXT, "Second one."]
    assert opened == [path]
    with pytest.raises(CheckError):
        find([review(sentence_key="없는 키")], [], {"PMC1": path}, {"PMC1": "T"})


def test_paper_must_have_allowed_license():
    columns = ("paper_id", "title", "year", "doi", "authors", "license")
    paper = {**dict.fromkeys(columns, ""), "paper_id": "PMC1", "year": "2024", "license": "CC BY"}
    rows = build_ingredient_additions.paper_rows({"PMC1": paper}, {"PMC1"}, {"PMC1": "x"})
    assert rows[0]["has_fulltext"] == "true"
    for wrong in ({"license": "CC BY-NC"}, {"year": "2022"}):
        with pytest.raises(CheckError):
            build_ingredient_additions.paper_rows({"PMC1": {**paper, **wrong}}, {"PMC1"}, {})


def test_added_paper_with_doi_number_links_to_doi():
    columns = ("title", "year", "authors", "license")
    paper = {**dict.fromkeys(columns, ""), "paper_id": "DOI009e2538901c", "doi": "10.3390/x"}
    assert paper_row(paper, False)["url"] == "https://doi.org/10.3390/x"


def test_rejected_sentences_are_not_in_the_accepted_table():
    folder = os.path.dirname(os.path.abspath(build_ingredient_additions.__file__))

    def keys(name):
        with open(os.path.join(folder, name), encoding="utf-8", newline="") as f:
            columns = ("paper_id", "inci_name", "effect_code", "sentence_key")
            return {tuple(r[c] for c in columns) for r in csv.DictReader(f)}

    accepted = keys("effect_review.csv")
    assert accepted and not accepted & keys("effect_review_rejected.csv")
