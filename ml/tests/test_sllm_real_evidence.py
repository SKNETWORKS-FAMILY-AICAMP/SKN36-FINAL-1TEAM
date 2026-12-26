"""real_evidence(실제 근거 로더) 시험. 모두 가짜 소형 자료다(실제 문장을 넣지 않는다)."""

import csv
import json
import random
from pathlib import Path

import pytest

from sllm import real_evidence as re_
from sllm.prompts import build_messages
from sllm.schema import INSUFFICIENT, OK

COUNTS = {
    "train": {"consult_ok": 4, "consult_distractor": 2, "consult_insufficient": 2},
    "valid": {"consult_ok": 2, "consult_distractor": 1, "consult_insufficient": 1},
    "test": {"consult_ok": 2, "consult_distractor": 1, "consult_insufficient": 1},
}
SPLIT_FOLDS = {"a": (1, 2, 3, 1), "v": (4, 4, 4), "t": (5, 5, 5)}
EFFECTS = (["보습"], ["진정"], ["보습", "진정"])
RULES = re_.Rules(
    excluded_papers={"P-a1-3": "가짜 제외 이유"},
    doaj_allowed={"P-a2-1": "가짜 확인"},
    sebum={"EV-a3-1": "acne"},
)
LICENSE_KEYS = (
    "paper_id", "제목", "저자", "연도", "doi", "원문 URL", "라이선스", "버전", "라이선스 링크",
    "확인한 곳", "지금 검수 파일에 쓰임", "최신 학습 후보에 쓰임", "메모",
)  # fmt: skip
NEO_KEYS = ("evidence_key", "ingredient_id", "effect_code", "paper_id", "sentence",
            "result_direction", "test_subject", "test_condition", "exclude_reason")  # fmt: skip
ING_KEYS = ("ingredient_id", "name_ko", "inci_name", "effect_codes", "kr_functional", "source_id")


def fake_rows():
    """성분 10개(train 4 · valid 3 · test 3), 성분마다 문장 3개, 문장마다 논문 하나."""
    ings, evidence, neo, papers = [], [], [], []
    names = {"a": "가짜알파", "v": "가짜베타", "t": "가짜감마"}
    for prefix, folds in SPLIT_FOLDS.items():
        for n, fold in enumerate(folds, start=1):
            ing_id = f"ING-{prefix}{n}"
            name = f"{names[prefix]}{n}추출물"
            ings.append({
                "ingredient_id": ing_id, "name_ko": name, "inci_name": f"FAKE {prefix.upper()}{n}",
                "effect_codes": '{"보습","진정"}', "kr_functional": "미백 2%" if n == 1 else "",
                "source_id": "3",
            })  # fmt: skip
            for k in range(1, 4):
                eid, pid = f"EV-{prefix}{n}-{k}", f"P-{prefix}{n}-{k}"
                effects = ["피지"] if eid == "EV-a3-1" else EFFECTS[k - 1]
                sent = f"Fake result {prefix}{n}.{k} changed the score by -{n}{k}.5% in a test"
                evidence.append({
                    "task": "ingredient_consult", "ingredient_id": ing_id, "name": name,
                    "effects": effects, "fold": fold, "review_status": "검수 전",
                    "fact": {"fact_id": eid, "kind": "ingredient_property", "value": sent + ".",
                             "source_ids": [pid]},
                    "service_fact": {"fact_id": f"paper:{ing_id}:{pid}:h{k}", "kind": "literature",
                                     "value": f"{name}(FAKE) 관련 논문: {sent}. (2024)",
                                     "source_ids": [pid]},
                    "service_deferred": eid == "EV-a4-3",
                })  # fmt: skip
                for e in effects:
                    neo.append({
                        "evidence_key": f"X-{eid}-{e}", "ingredient_id": ing_id, "effect_code": e,
                        "paper_id": pid, "sentence": sent + "..", "result_direction": "좋음",
                        "test_subject": "사람" if k == 2 else "세포·시험관",
                        "test_condition": "가짜 조건", "exclude_reason": "",
                    })  # fmt: skip
                papers.append({
                    "paper_id": pid, "제목": "t", "저자": "Kim A, Lee B", "연도": "2024",
                    "doi": "", "원문 URL": f"https://example.org/{pid}", "라이선스": "CC BY 4.0",
                    "버전": "4.0", "라이선스 링크": "https://creativecommons.org/licenses/by/4.0/",
                    "확인한 곳": "학술지 이용 조건(DOAJ)" if pid == "P-a2-1" else "원문 링크",
                    "지금 검수 파일에 쓰임": "", "최신 학습 후보에 쓰임": "O", "메모": "",
                })  # fmt: skip
    return {"ingredients": ings, "evidence": evidence, "neo4j": neo, "licenses": papers}


def write_data(d: Path, rows) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    with (d / re_.INPUTS["evidence"]).open("w", encoding="utf-8") as f:
        for r in rows["evidence"]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for key, cols in (("neo4j", NEO_KEYS), ("licenses", LICENSE_KEYS), ("ingredients", ING_KEYS)):
        with (d / re_.INPUTS[key]).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows[key])
    return d


def run(tmp_path, rows=None, **kw):
    d = write_data(tmp_path / "data", rows or fake_rows())
    kw.setdefault("rules", RULES)
    kw.setdefault("counts", COUNTS)
    kw.setdefault("expected", None)
    return re_.build(d, **kw)


def all_records(records):
    return [r for recs in records.values() for r in recs]


@pytest.fixture
def built(tmp_path):
    return run(tmp_path)


# --- 기본 모양 ---------------------------------------------------------------


def test_counts_and_draft_fields(built):
    records, manifest = built
    for split, counts in COUNTS.items():
        assert manifest["splits"][split]["by_behavior"] == counts
        assert manifest["splits"][split]["shortfall"] == {}
    for r in all_records(records):
        assert r["gold"] is None and r["draft_only"] is True
        assert r["review_status"] == r["translation_status"] == "pending"
        assert r["gold_status"] == re_.GOLD_STATUS_DRAFT
        assert r["internal_check_only"] is (r["split"] != "train")
        assert [m["role"] for m in r["messages"]] == ["system", "user"]
        assert all(ev["translation_status"] == "pending" for ev in r["meta"]["evidence"])
    assert manifest["draft_only"] is True and manifest["token_check"] == "not run"


def test_parse_effects():
    assert re_.parse_effects('{"미백","장벽"}') == ("미백", "장벽")
    assert re_.parse_effects("{}") == re_.parse_effects("") == ()
    assert re_.parse_effects('{"1,10-데칸디올","b"}') == ("1,10-데칸디올", "b")  # 따옴표 속 쉼표
    with pytest.raises(re_.LoaderError):
        re_.parse_effects("미백,장벽")


def test_norm_keeps_numbers_signs_and_case():
    assert re_.norm_sentence("A  b -1.5%..") == re_.norm_sentence("A b -1.5%")
    assert re_.norm_sentence("1 mM") != re_.norm_sentence("1 mm")  # 단위가 합쳐지지 않게(S10)
    assert re_.norm_sentence("down -14.5%") != re_.norm_sentence("down 14.5%")
    assert re_.norm_sentence("1.5 mg") != re_.norm_sentence("15 mg")


# --- 제외 · 보류 --------------------------------------------------------------


def test_exclusions_reported_and_absent(built):
    records, manifest = built
    sel = manifest["selection"]
    assert sel["excluded"]["보류 표시(service_deferred)"] == ["EV-a4-3"]
    assert sel["excluded"]["가짜 제외 이유"] == ["EV-a1-3"]
    assert sel["held"] == {}
    assert sel["used"] == 30 - 2
    used = {ev["evidence_id"] for r in all_records(records) for ev in r["meta"]["evidence"]}
    assert not used & {"EV-a4-3", "EV-a1-3"}


def test_doaj_allowed_paper_is_used(built):
    _, manifest = built  # P-a2-1은 DOAJ로 적혀 있지만 허용 목록에 있다
    sel = manifest["selection"]
    removed = {e for ids in [*sel["excluded"].values(), *sel["held"].values()] for e in ids}
    assert "EV-a2-1" not in removed
    assert manifest["rules"]["doaj_allowed"] == {"P-a2-1": "가짜 확인"}


def test_doaj_not_allowed_stops(tmp_path):
    with pytest.raises(re_.LoaderError, match="DOAJ"):
        run(tmp_path, rules=re_.Rules({"P-a1-3": "x"}, {}, {"EV-a3-1": "acne"}))


def test_unverified_license_stops(tmp_path):
    rows = fake_rows()
    rows["licenses"][0].update({"라이선스": "CC BY(버전 확인 필요)", "라이선스 링크": ""})
    with pytest.raises(re_.LoaderError, match="라이선스 확인 필요"):
        run(tmp_path, rows)


def test_rule_paper_missing_from_license_table_stops(tmp_path):
    rules = re_.Rules({"P-없음": "x"}, {"P-a2-1": "x"}, {})
    with pytest.raises(re_.LoaderError, match="라이선스 표에 없습니다"):
        run(tmp_path, rules=rules)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("drop", "Neo4j 값 없음"),
        ("conflict", "Neo4j 값 엇갈림"),
        ("blank", "결과 방향 빈칸"),
        ("sign", "Neo4j 값 없음"),
    ],
)
def test_neo4j_problems_are_held(tmp_path, change, reason):
    rows = fake_rows()
    target = next(r for r in rows["neo4j"] if r["evidence_key"] == "X-EV-v1-1-보습")
    if change == "drop":
        rows["neo4j"].remove(target)
    elif change == "conflict":
        rows["neo4j"].append({**target, "evidence_key": "dup", "test_subject": "동물"})
    elif change == "blank":
        target["result_direction"] = ""
    else:  # 부호만 다른 문장은 같은 문장으로 보지 않는다
        target["sentence"] = target["sentence"].replace("-11.5%", "11.5%")
    records, manifest = run(tmp_path, rows)
    assert manifest["selection"]["held"] == {reason: ["EV-v1-1"]}
    used = {ev["evidence_id"] for r in all_records(records) for ev in r["meta"]["evidence"]}
    assert "EV-v1-1" not in used


def test_exclude_reason_column_is_not_used(tmp_path):
    rows = fake_rows()
    for r in rows["neo4j"]:
        r["exclude_reason"] = "다른 물질의 결과"
    _, manifest = run(tmp_path, rows)
    assert manifest["selection"]["used"] == 28
    assert manifest["rules"]["neo4j_exclude_reason_used"] is False


def test_keep_evidence_ids_hook(tmp_path):
    keep = {r["fact"]["fact_id"] for r in fake_rows()["evidence"]} - {"EV-t1-1"}
    _, manifest = run(tmp_path, keep_evidence_ids=keep)
    assert manifest["selection"]["held"] == {"검수 미통과": ["EV-t1-1"]}


def test_sebum_list_must_match_file(tmp_path):
    with pytest.raises(re_.LoaderError, match="피지 목록"):
        run(tmp_path, rules=re_.Rules({"P-a1-3": "x"}, {"P-a2-1": "x"}, {"EV-없음": "pore"}))
    with pytest.raises(re_.LoaderError, match="효능"):
        run(tmp_path, rules=re_.Rules({"P-a1-3": "x"}, {"P-a2-1": "x"}, {"EV-a1-1": "pore"}))


def test_duplicate_service_id_stops(tmp_path):
    rows = fake_rows()
    rows["evidence"][1]["service_fact"]["fact_id"] = rows["evidence"][0]["service_fact"]["fact_id"]
    with pytest.raises(re_.LoaderError, match="service_fact.fact_id"):
        run(tmp_path, rows)


# --- 문항 종류 · 근거 구성 ------------------------------------------------------


def _ing(fact_id):
    return fact_id.split(":")[1]


def test_behaviors_follow_synthetic_definitions(built):
    records, _ = built
    for r in all_records(records):
        q = r["meta"]["question_ingredient"]
        facts = r["meta"]["facts"]["items"]
        ings = {_ing(f["fact_id"]) for f in facts}
        exp = r["meta"]["expected"]
        roles = {ev["role"] for ev in r["meta"]["evidence"]}
        if r["behavior"] == "consult_ok":
            assert ings == {q} and roles == {"target"} and exp["status"] == OK
        elif r["behavior"] == "consult_distractor":
            assert q in ings and len(ings) == 2 and roles == {"target", "other"}
            assert exp["status"] == OK
        else:
            assert q not in ings and len(ings) == 1 and roles == {"other"}
            assert exp == {"status": INSUFFICIENT, "used_fact_ids": [], "allowed_fact_ids": []}
        if exp["status"] == OK:
            assert exp["used_fact_ids"] and all(_ing(i) == q for i in exp["used_fact_ids"])
            assert set(exp["used_fact_ids"]) <= set(exp["allowed_fact_ids"])


def test_service_shaped_blocks(built):
    records, _ = built
    for r in all_records(records):
        facts = r["meta"]["facts"]["items"]
        per_ing = {}
        for f in facts:
            per_ing.setdefault(_ing(f["fact_id"]), []).append(f)
        for ing, items in per_ing.items():
            kinds = [f["kind"] for f in items]
            assert kinds[0] == re_.PROFILE_KIND
            papers = [f for f in items if f["kind"] == re_.PAPER_KIND]
            assert 1 <= len(papers) <= re_.MAX_PAPER_FACTS
            if ing.endswith("1"):  # 가짜 자료에서 1번 성분만 기능성 고시가 있다
                assert kinds[1] == re_.FUNCTIONAL_KIND
                assert items[1]["source_ids"] == [re_.FUNCTIONAL_SOURCE_ID]
            # 블록은 이어져 있다(소개 → 고시 → 논문)
            assert kinds == sorted(kinds, key=["ingredient_profile", "functional_notice",
                                               "literature"].index)  # fmt: skip


def test_ids_service_vs_evidence(built):
    records, _ = built
    for r in all_records(records):
        ids = {f["fact_id"] for f in r["meta"]["facts"]["items"]}
        for ev in r["meta"]["evidence"]:
            assert ev["fact_id"].startswith("paper:") and ev["fact_id"] in ids
            assert ev["evidence_id"].startswith("EV-") and ev["evidence_id"] not in ids
            assert ev["paper"]["license_url"] and ev["paper"]["authors"]
        assert "EV-" not in r["messages"][1]["content"]


def test_target_used_once_and_cap(tmp_path):
    records, manifest = run(tmp_path, cap=1)
    for recs in records.values():
        qs = [r["meta"]["question_ingredient"] for r in recs]
        assert len(qs) == len(set(qs))
    assert any(info["shortfall"] for info in manifest["splits"].values())
    targets = [ev["evidence_id"] for r in all_records(records) for ev in r["meta"]["evidence"]
               if ev["role"] == "target"]  # fmt: skip
    assert len(targets) == len(set(targets))


def test_other_sentence_never_names_question_ingredient(tmp_path):
    rows = fake_rows()
    # 모든 valid 문장에 가짜베타1추출물 이름을 넣는다 → 그 성분 질문에는 방해 근거로 못 쓴다
    for r in rows["evidence"]:
        if r["fold"] == 4 and r["ingredient_id"] != "ING-v1":
            r["service_fact"]["value"] = r["service_fact"]["value"].replace(
                "관련 논문:", "관련 논문: 가짜베타1추출물"
            )
    records, _ = run(tmp_path, rows)
    for r in records["valid"]:
        if r["meta"]["question_ingredient"] == "ING-v1":
            assert all(ev["role"] == "target" for ev in r["meta"]["evidence"])


def test_flags(built):
    records, _ = built
    evs = [ev for r in all_records(records) for ev in r["meta"]["evidence"]]
    for ev in evs:
        human = any("사람" in lab["subject"] for lab in ev["labels"].values())
        assert ("subject_caution" in ev["flags"]) is (not human)
        assert ("sebum_reframe" in ev["flags"]) is (ev["evidence_id"] == "EV-a3-1")
    for r in all_records(records):
        targets = [ev for ev in r["meta"]["evidence"] if ev["role"] == "target"]
        assert r["meta"]["needs_conditions"] is any(ev["flags"] for ev in targets)


def test_direction_caution_flag(tmp_path):
    rows = fake_rows()
    for r in rows["neo4j"]:
        if r["paper_id"].startswith("P-t"):
            r["result_direction"] = "섞임"
    records, _ = run(tmp_path, rows)
    for r in records["test"]:
        for ev in r["meta"]["evidence"]:
            assert ev["flags"]["direction_caution"] == ["섞임"]


# --- 누수 검사 · 재현 · 입력 고정 ------------------------------------------------


def test_splits_and_templates_disjoint(built):
    records, manifest = built
    assert all(manifest["checks"].values())
    seen = {}
    for split, recs in records.items():
        for r in recs:
            for ing in r["meta"]["ingredient_ids"]:
                assert seen.setdefault(ing, split) == split
            for ev in r["meta"]["evidence"]:
                assert seen.setdefault(ev["paper"]["paper_id"], split) == split
    tpl = {s: set(i["templates"]) for s, i in manifest["splits"].items()}
    assert not (tpl["train"] & tpl["valid"] or tpl["train"] & tpl["test"]
                or tpl["valid"] & tpl["test"])  # fmt: skip


def test_ingredient_in_two_splits_stops(tmp_path):
    rows = fake_rows()
    rows["evidence"][0]["fold"] = 5  # ING-a1 문장 하나를 test로
    with pytest.raises(re_.LoaderError, match="여러 분할"):
        run(tmp_path, rows)


def _checker(tmp_path):
    d = write_data(tmp_path / "d2", fake_rows())
    ingredients = re_.load_ingredients(re_.read_csv(d / re_.INPUTS["ingredients"]))
    sentences, report = re_.select_sentences(
        re_.read_jsonl(d / re_.INPUTS["evidence"]), re_.read_csv(d / re_.INPUTS["neo4j"]),
        re_.load_papers(re_.read_csv(d / re_.INPUTS["licenses"])), ingredients, RULES,
    )  # fmt: skip
    templates = re_.assign_templates(random.Random(re_.SEED))
    return lambda recs: re_.check_records(recs, sentences, report, templates, ingredients)


def _ok_first(records, behavior="consult_ok"):
    return next(r for r in records["train"] if r["behavior"] == behavior)


@pytest.mark.parametrize("tamper", ["cross_split", "split_field", "fact_value", "profile",
                                    "messages", "ingredient_ids", "expected"])  # fmt: skip
def test_check_records_catches_tampering(built, tmp_path, tamper):
    records, _ = built
    check = _checker(tmp_path)
    assert all(check(records).values())
    bad = json.loads(json.dumps(records))
    rec = _ok_first(bad)
    facts = rec["meta"]["facts"]["items"]
    if tamper == "cross_split":
        bad["valid"].append(rec)
    elif tamper == "split_field":
        rec["split"] = "valid"
    elif tamper == "fact_value":  # 메시지까지 같이 바꿔도 원본 문장과 달라서 걸린다
        paper = next(f for f in facts if f["kind"] == re_.PAPER_KIND)
        paper["value"] = paper["value"].replace("-", "+")
        rec["messages"] = build_messages(
            re_.TASK, rec["meta"]["question"], context={}, facts=facts,
            prompt_version=rec["prompt_version"],
        )  # fmt: skip
    elif tamper == "profile":
        facts[0]["value"] = "다른 이름(보습)"
    elif tamper == "messages":
        rec["messages"][1]["content"] += " "
    elif tamper == "ingredient_ids":
        rec["meta"]["ingredient_ids"] = []
    else:
        rec["meta"]["expected"]["used_fact_ids"] = ["없는-근거"]
    with pytest.raises(re_.LoaderError, match="검사 실패"):
        check(bad)


def test_duplicate_ingredient_id_stops(tmp_path):
    rows = fake_rows()
    rows["ingredients"].append(dict(rows["ingredients"][0]))
    with pytest.raises(re_.LoaderError, match="같은 ID"):
        run(tmp_path, rows)


def test_retry_uses_other_ingredient(tmp_path):
    """방해 근거를 못 찾는 성분을 골라도 다른 성분으로 다시 시도해 부족분이 생기지 않는다."""
    rows = fake_rows()
    for r in rows["evidence"]:  # valid의 다른 성분 문장에 모두 v1 이름 → v1 질문은 방해 근거 없음
        if r["fold"] == 4 and r["ingredient_id"] != "ING-v1":
            r["service_fact"]["value"] = r["service_fact"]["value"].replace(
                "관련 논문:", "관련 논문: 가짜베타1추출물"
            )
    counts = {**COUNTS, "valid": {"consult_insufficient": 6}}
    records, manifest = run(tmp_path, rows, counts=counts)
    assert manifest["splits"]["valid"]["shortfall"] == {}
    assert len(records["valid"]) == 6
    assert all(r["meta"]["question_ingredient"] != "ING-v1" for r in records["valid"])


def test_alias_counts_as_mention():
    ing = re_.IngredientInfo("ING-x", "가짜성분", "FAKE X", (), "", "3", ("별칭이름",))
    assert re_.mentions("관련 논문: 별칭이름 was tested", ing)
    assert re_.mentions("this used fake x cream", ing)
    assert not re_.mentions("관련 논문: 다른 물질", ing)


def test_same_seed_same_output(tmp_path):
    a, ma = run(tmp_path / "1")
    b, mb = run(tmp_path / "2")
    c, _ = run(tmp_path / "3", seed=7)
    assert a == b and ma["splits"] == mb["splits"]
    assert a != c


def test_input_hash_pinning(tmp_path):
    _, manifest = run(tmp_path)
    assert manifest["inputs_pinned"] is False
    real = {k: v["sha256"] for k, v in manifest["inputs"].items()}
    _, m2 = run(tmp_path / "x", expected=real)
    assert m2["inputs_pinned"] is True
    with pytest.raises(re_.LoaderError, match="sha256"):
        run(tmp_path / "y", expected={**real, "neo4j": "0" * 64})


def test_prompt_version_recorded(tmp_path, built):
    records, manifest = built
    r = records["train"][0]
    items = r["meta"]["facts"]["items"]
    expected = build_messages(
        re_.TASK, r["meta"]["question"], context={}, facts=items, prompt_version=r["prompt_version"]
    )
    assert r["messages"] == expected
    v4, m4 = run(tmp_path / "v4", prompt_version="prompt-v4")
    assert m4["prompt_version"] == "prompt-v4" != manifest["prompt_version"]
    assert v4["train"][0]["messages"][0] != r["messages"][0]


# --- 내보내기 · 쓰기 ------------------------------------------------------------


def _approved(rec, gold, translation=re_.TRANSLATION_DONE):
    rec = json.loads(json.dumps(rec))
    rec.update(gold=gold, gold_status=re_.GOLD_STATUS_APPROVED, review_status="pass",
               translation_status=translation)  # fmt: skip
    for ev in rec["meta"]["evidence"]:
        ev["translation_status"] = translation
    return rec


def _gold_ok(rec):
    cites = " ".join(f"[{i}]" for i in rec["meta"]["expected"]["used_fact_ids"])
    return f"가짜 설명입니다. {cites}"


def test_export_training_gate(built):
    records, _ = built
    recs = all_records(records)
    assert re_.export_training(recs) == []  # 아무것도 승인 안 됨
    src = _ok_first(records)
    ok = _approved(src, _gold_ok(src))
    pending = _approved(src, _gold_ok(src), translation="pending")  # 번역 검수 전은 건너뜀
    out = re_.export_training([ok, pending])
    assert len(out) == 1 and out[0]["messages"][-1] == {"role": "assistant", "content": ok["gold"]}
    assert out[0]["attribution_notice"] == re_.ATTRIBUTION_NOTICE and not out[0]["draft_only"]
    assert len(ok["messages"]) == 2  # 원본은 그대로
    ins = _ok_first(records, "consult_insufficient")
    assert len(re_.export_training([_approved(ins, "[근거 부족] 받은 근거에 없습니다.")])) == 1


BAD_GOLD_CASES = (
    "empty", "unknown", "missing_used", "outside_allowed", "wrong_status", "already_exported",
    "insufficient_cites",
)  # fmt: skip


@pytest.mark.parametrize("case", BAD_GOLD_CASES)
def test_export_training_rejects_bad_gold(built, case):
    records, _ = built
    dist = _ok_first(records, "consult_distractor")
    good = _gold_ok(dist)
    other = next(f["fact_id"] for f in dist["meta"]["facts"]["items"]
                 if f["fact_id"] not in dist["meta"]["expected"]["allowed_fact_ids"])  # fmt: skip
    rec = {
        "empty": _approved(dist, "  "),
        "unknown": _approved(dist, good + " [NOT-SUPPLIED]"),
        "missing_used": _approved(
            dist,
            "설명만 있고 인용은 소개 근거뿐 [ingredient:"
            + dist["meta"]["question_ingredient"]
            + "]",
        ),
        "outside_allowed": _approved(dist, good + f" [{other}]"),
        "wrong_status": _approved(dist, "[근거 부족] 없습니다."),
        "already_exported": None,
        "insufficient_cites": None,
    }[case]
    if case == "already_exported":
        rec = re_.export_training([_approved(dist, good)])[0]
    if case == "insufficient_cites":
        ins = _ok_first(records, "consult_insufficient")
        fid = ins["meta"]["facts"]["items"][0]["fact_id"]
        rec = _approved(ins, f"[근거 부족] 다른 성분 근거뿐입니다 [{fid}]")
    with pytest.raises(re_.LoaderError, match="내보내기 실패"):
        re_.export_training([rec])


class FakeTokenizer:
    """글자 하나 = 토큰 하나인 가짜 토크나이저(길이 검사 경로 시험용)."""

    eos_token = "<e>"

    def apply_chat_template(self, messages, **_kw):
        return "".join(m["content"] for m in messages)

    def __call__(self, text, **_kw):
        return {"input_ids": list(range(len(text)))}


def test_export_training_length_check(built):
    records, _ = built
    src = _ok_first(records)
    assert len(re_.export_training([_approved(src, _gold_ok(src))], FakeTokenizer())) == 1
    long_gold = _gold_ok(src) + "가" * 600  # 정답 512토큰 초과
    with pytest.raises(ValueError, match="길이 초과"):
        re_.export_training([_approved(src, long_gold)], FakeTokenizer())


def test_write_refuses_overwrite(built, tmp_path):
    records, manifest = built
    out = tmp_path / "out"
    re_.write(out, records, manifest)
    assert (out / "manifest.json").exists() and (out / "train.jsonl").exists()
    with pytest.raises(re_.LoaderError, match="--force"):
        re_.write(out, records, manifest)
    re_.write(out, records, manifest, force=True)


def test_default_rules_shape():
    r = re_.DEFAULT_RULES
    assert len(r.excluded_papers) == 8 and len(r.doaj_allowed) == 4
    assert sum(v == "pore" for v in r.sebum.values()) == 8
    assert sum(v == "acne" for v in r.sebum.values()) == 35
    assert set(re_.EXPECTED_SHA256) == set(re_.INPUTS)
