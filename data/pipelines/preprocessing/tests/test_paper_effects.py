"""13_paper_effects.py: 작은 결과 폴더로 실제 실행해 확인"""

import csv
import json
import os
import subprocess
import sys

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "13_paper_effects.py")
ING = ["ingredient_id", "name_ko", "inci_name", "cas_no", "aliases", "kcia_names", "search_text",
       "effect_codes", "effect_basis", "kr_functional", "group_ids", "is_core", "source_id"]


def save(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols, restval="")
        w.writeheader()
        w.writerows(rows)


def run(tmp_path, evidence, codes="", more=()):
    out = tmp_path / "out"
    (tmp_path / "원본데이터").mkdir(exist_ok=True)
    out.mkdir(exist_ok=True)
    basis = '{"보습": {"근거": ["CosIng HUMECTANT"]}}' if codes else ""
    save(out / "ingredients.csv", ING, [
        {"ingredient_id": "ING00001", "name_ko": "판테놀", "inci_name": "PANTHENOL", "is_core": "true",
         "effect_codes": codes, "effect_basis": basis},
        {"ingredient_id": "ING00002", "name_ko": "아젤라익애씨드", "inci_name": "AZELAIC ACID", "is_core": "true"},
        {"ingredient_id": "ING00003", "name_ko": "카페인", "inci_name": "CAFFEINE", "is_core": "true"},
        *more,
    ])
    save(out / "regulations.csv", ["ingredient_id", "jurisdiction_code", "status"],
         [{"ingredient_id": "ING00002", "jurisdiction_code": "KR", "status": "prohibited"}])
    save(out / "evidence.csv", ["evidence_type", "ingredient_id", "effect_code", "paper_id", "sentence", "relation", "review_status"],
         [{"evidence_type": "efficacy", "review_status": "자동 추출", **e} for e in evidence])
    result = []
    for _ in range(2):   # 두 번 돌려도 같아야 함
        subprocess.run([sys.executable, "-X", "utf8", SCRIPT, "--data-dir", str(tmp_path), "--out-dir", str(out)],
                       check=True, capture_output=True)
        result.append((out / "ingredients.csv").read_bytes())
    assert result[0] == result[1]
    with open(out / "ingredients.csv", encoding="utf-8-sig", newline="") as f:
        return {r["name_ko"]: r for r in csv.DictReader(f)}


def rows(iid, effect, n, text):
    return [{"ingredient_id": iid, "effect_code": effect, "paper_id": f"PMC{effect}{i}", "sentence": text} for i in range(n)]


def test_fills_only_well_supported_effects(tmp_path):
    ev = rows("ING00001", "보습", 12, "Panthenol improves hydration.") + rows("ING00001", "항산화", 5, "Panthenol is antioxidant.")
    ev += rows("ING00001", "장벽", 9, "Another substance repairs the barrier.")   # 이름이 없는 문장은 세지 않음
    ev += rows("ING00002", "각질", 9, "Azelaic acid is keratolytic.")
    got = run(tmp_path, ev)
    assert got["판테놀"]["effect_codes"] == '{"보습"}'
    assert json.loads(got["판테놀"]["effect_basis"])["보습"] == {
        "근거": ["논문 문장 자동 추출"], "논문 수": 12, "검수": "자동 추출·검수 전"}
    banned = got["아젤라익애씨드"]
    assert banned["effect_codes"] == ""   # 한국 금지 성분은 추천에 쓰는 칸이 아니라 참고에만
    assert json.loads(banned["effect_basis"])["_참고"]["각질"]["설명"].startswith("한국 금지 성분")


def test_read_out_papers_are_not_counted(tmp_path):
    ev = rows("ING00003", "주름", 2, "Caffeine has antiaging effects.") + rows("ING00003", "항산화", 5, "Caffeine is antioxidant.")
    ev += [{"ingredient_id": "ING00003", "effect_code": "주름", "paper_id": p, "sentence": "Caffeine reduced photoaging."}
           for p in ("PMC13830184", "PMC13530080")]
    assert run(tmp_path, ev)["카페인"]["effect_codes"] == '{"항산화"}'   # 주름은 2편만 남아 비움


def test_marked_sentences_are_not_counted(tmp_path):
    """'이름 확인 필요'·'본문 아님' 표시가 붙은 문장은 논문 수에 넣지 않음"""
    ev = rows("ING00001", "보습", 3, "Panthenol improves hydration.") + rows("ING00001", "진정", 2, "Panthenol soothes skin.")
    ev += [{"ingredient_id": "ING00001", "effect_code": "진정", "paper_id": f"PMCx{i}", "sentence": "Panthenol soothes skin.", "relation": m}
           for i, m in enumerate(("이름 확인 필요", "본문 아님"))]
    assert run(tmp_path, ev)["판테놀"]["effect_codes"] == '{"보습"}'


def test_three_papers_are_enough_but_two_are_not(tmp_path):
    ev = rows("ING00001", "보습", 3, "Panthenol improves hydration.") + rows("ING00001", "진정", 2, "Panthenol soothes skin.")
    assert run(tmp_path, ev)["판테놀"]["effect_codes"] == '{"보습"}'


def test_keeps_existing_effects(tmp_path):
    got = run(tmp_path, rows("ING00001", "진정", 9, "Panthenol soothes skin."), codes='{"보습"}')
    assert got["판테놀"]["effect_codes"] == '{"보습"}'


def test_few_papers_go_to_reference_only(tmp_path):
    ev = [{"ingredient_id": "ING00004", "effect_code": "각질", "paper_id": "PMC13260817", "sentence": "Papain exfoliates."}]
    got = run(tmp_path, ev, more=[{"ingredient_id": "ING00004", "name_ko": "파파인", "inci_name": "PAPAIN"}])["파파인"]
    basis = json.loads(got["effect_basis"])
    assert got["effect_codes"] == "" and list(basis) == ["_참고"]   # 추천에 쓰는 칸은 비움
    assert basis["_참고"]["각질"]["근거"] == ["논문 적음(읽고 정함)"]
