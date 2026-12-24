"""13_paper_effects.py: 작은 결과 폴더로 실제 실행해 확인"""

import csv
import json
import os
import subprocess
import sys

SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "13_paper_effects.py"
)
ING = ["ingredient_id", "name_ko", "inci_name", "cas_no", "aliases", "kcia_names", "search_text"]
ING += ["effect_codes", "effect_basis", "kr_functional", "group_ids", "is_core", "source_id"]
EV = ["evidence_type", "ingredient_id", "effect_code", "paper_id", "sentence", "relation"]
EV += ["review_status"]
NEO = [*EV, "finding_type", "test_route", "evidence_rank", "exclude_reason", "in_evidence_csv"]
HUMAN, LAB, MIXED, CITED, UNUSED = "1", "2", "3", "4", "9"
OFFICIAL = '{"보습": {"근거": ["CosIng HUMECTANT"], "논문 수": null, "검수": "자동 매핑"}}'


def save(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols, restval="", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def execute(tmp_path):
    cmd = [sys.executable, "-X", "utf8", SCRIPT, "--data-dir", str(tmp_path)]
    cmd += ["--out-dir", str(tmp_path / "out")]
    return subprocess.run(cmd, capture_output=True, encoding="utf-8")


def run(tmp_path, evidence, official=False, more=(), stale=False):
    out = tmp_path / "out"
    (tmp_path / "원본데이터").mkdir(exist_ok=True)
    (out / "Neo4j용").mkdir(parents=True, exist_ok=True)
    first = {"ingredient_id": "ING00001", "name_ko": "판테놀", "inci_name": "PANTHENOL"}
    if official:
        first.update({"effect_codes": '{"보습"}', "effect_basis": OFFICIAL})
    names = [("ING00002", "아젤라익애씨드", "AZELAIC ACID"), ("ING00003", "카페인", "CAFFEINE")]
    others = [{"ingredient_id": i, "name_ko": k, "inci_name": n} for i, k, n in [*names, *more]]
    save(out / "ingredients.csv", ING, [first, *others])
    banned = {"ingredient_id": "ING00002", "jurisdiction_code": "KR", "status": "prohibited"}
    save(out / "regulations.csv", list(banned), [banned])
    base = {"evidence_type": "efficacy", "review_status": "자동 추출", "in_evidence_csv": "true"}
    full = [{**base, **e} for e in evidence]
    save(out / "evidence.csv", EV, full[1:] if stale else full)
    save(out / "Neo4j용" / "evidence_neo4j.csv", NEO, full)
    if stale:
        return execute(tmp_path)
    result = []
    for _ in range(2):  # 두 번 돌려도 같아야 함
        done = execute(tmp_path)
        assert done.returncode == 0, done.stderr
        result.append((out / "ingredients.csv").read_bytes())
    assert result[0] == result[1]
    with open(out / "ingredients.csv", encoding="utf-8-sig", newline="") as f:
        return {r["name_ko"]: r for r in csv.DictReader(f)}


def papers(iid, effect, n, rank, tag="", **more):
    row = {"ingredient_id": iid, "effect_code": effect, "sentence": "s", "evidence_rank": rank}
    return [{**row, "paper_id": f"PMC{effect}{rank}{tag}{i}", **more} for i in range(n)]


def against(iid, effect, n):
    more = {"finding_type": "직접 결과", "test_route": "바름", "exclude_reason": "효과 없음·나빠짐"}
    return papers(iid, effect, n, UNUSED, "no", **more)


def grade(row, effect):
    basis = json.loads(row["effect_basis"])
    return basis.get(effect, basis.get("_참고", {}).get(effect, {})).get("등급")


def test_grades_and_where_they_go(tmp_path):
    ev = papers("ING00001", "보습", 2, HUMAN) + papers("ING00001", "장벽", 1, HUMAN)
    ev += papers("ING00001", "진정", 2, LAB) + papers("ING00001", "미백", 3, CITED)
    ev += papers("ING00001", "주름", 2, MIXED) + papers("ING00001", "피지", 5, UNUSED)
    got = run(tmp_path, ev)["판테놀"]
    assert got["effect_codes"] == '{"보습","진정","장벽","미백"}'
    effects = ("보습", "장벽", "진정", "미백", "주름", "피지")
    assert [grade(got, e) for e in effects] == ["A", "B", "B", "C", "D", None]
    basis = json.loads(got["effect_basis"])
    assert basis["미백"]["표시"] == "주로 인용 근거"
    assert list(basis["_참고"]) == ["주름"]  # 1~2편은 추천에 쓰는 칸에 넣지 않음


def test_opposite_results_lower_the_grade(tmp_path):
    ev = papers("ING00001", "보습", 2, HUMAN) + against("ING00001", "보습", 2)
    got = run(tmp_path, ev)["판테놀"]
    assert grade(got, "보습") == "B"
    assert json.loads(got["effect_basis"])["보습"]["효과 없음 논문 수"] == 2


def same_paper(rows, paper_id):
    return [{**row, "paper_id": paper_id} for row in rows]


def test_paper_with_good_direct_result_is_not_counted_against(tmp_path):
    good = papers("ING00001", "보습", 2, HUMAN)
    bad = against("ING00001", "보습", 2)
    both = [{**b, "paper_id": g["paper_id"]} for b, g in zip(bad, good, strict=True)]
    got = run(tmp_path, good + both)["판테놀"]
    assert grade(got, "보습") == "A"
    assert json.loads(got["effect_basis"])["보습"]["효과 없음 논문 수"] == 0


def test_cited_support_does_not_cancel_a_bad_direct_result(tmp_path):
    cited = papers("ING00001", "미백", 3, CITED)
    bad = same_paper(against("ING00001", "미백", 1), cited[0]["paper_id"])
    got = run(tmp_path, cited + bad)["판테놀"]
    item = json.loads(got["effect_basis"])["_참고"]["미백"]
    assert (item["등급"], item["논문 수"], item["효과 없음 논문 수"]) == ("D", 2, 1)


def test_sentence_that_is_not_evidence_is_not_counted_against(tmp_path):
    other = {"finding_type": "효능 근거 아님", "exclude_reason": "그 성분의 효능을 말하지 않음"}
    safe = [{**row, **other} for row in against("ING00001", "장벽", 2)]
    got = run(tmp_path, papers("ING00001", "장벽", 2, HUMAN) + safe)["판테놀"]
    assert grade(got, "장벽") == "A"


def test_banned_and_sun_go_to_reference_only(tmp_path):
    ev = papers("ING00002", "각질", 3, HUMAN) + papers("ING00001", "자외선", 3, HUMAN)
    got = run(tmp_path, ev)
    for name, effect, note in (
        ("아젤라익애씨드", "각질", "한국 금지"),
        ("판테놀", "자외선", "자외선은"),
    ):
        assert got[name]["effect_codes"] == ""
        assert json.loads(got[name]["effect_basis"])["_참고"][effect]["설명"].startswith(note)


def test_official_effect_is_kept_and_graded(tmp_path):
    got = run(tmp_path, papers("ING00001", "보습", 1, LAB), official=True)["판테놀"]
    item = json.loads(got["effect_basis"])["보습"]
    assert got["effect_codes"] == '{"보습"}'
    assert (item["근거"], item["등급"], item["표시"]) == (["CosIng HUMECTANT"], "D", "근거 부족")


def test_official_effect_without_papers_is_unchanged(tmp_path):
    got = run(tmp_path, papers("ING00001", "보습", 1, UNUSED), official=True)["판테놀"]
    assert got["effect_basis"] == OFFICIAL


def test_read_out_papers_are_not_counted(tmp_path):
    ev = papers("ING00003", "주름", 2, CITED)
    ids = ("PMC13830184", "PMC13530080")
    ev += [{**papers("ING00003", "주름", 1, HUMAN)[0], "paper_id": p} for p in ids]
    got = run(tmp_path, ev)["카페인"]
    assert got["effect_codes"] == "" and grade(got, "주름") == "D"


def test_extra_note_is_added_to_few_papers(tmp_path):
    ev = [{**papers("ING00004", "각질", 1, LAB)[0], "paper_id": "PMC13260817"}]
    got = run(tmp_path, ev, more=[("ING00004", "파파인", "PAPAIN")])["파파인"]
    item = json.loads(got["effect_basis"])["_참고"]["각질"]
    assert got["effect_codes"] == "" and item["근거"] == ["논문 적음(읽고 정함)"] and item["설명"]


def test_stops_when_labels_are_older_than_evidence(tmp_path):
    done = run(tmp_path, papers("ING00001", "보습", 3, HUMAN), stale=True)
    assert done.returncode != 0 and "27" in done.stderr
