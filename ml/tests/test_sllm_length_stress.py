"""length_stress(입력 길이 스트레스) 시험. 모두 가짜 소형 자료다(실제 문장을 넣지 않는다)."""

import json
import zipfile
from pathlib import Path

import pytest

from sllm import base_real as br
from sllm import length_stress as ls
from sllm.prompts import PROMPT_V4, build_messages
from sllm.schema import adapt_facts

TASK = br.TASK
SMALL_BINS = (("L0", None), ("L1", 400), ("L2", 600), ("L3", 800), ("L4", 1000))


def _paper(ing: str, k: int) -> dict:
    return {
        "fact_id": f"paper:{ing}:P{ing}{k}:abc{k}",
        "kind": "literature",
        "value": f"가짜{ing}(FAKE-{ing}) 관련 논문: Fake result changed TEWL in a fake model. "
        "(2024)",
        "source_ids": [f"P{ing}{k}"],
    }


def _rec(n: int, split: str, behavior: str) -> dict:
    ing = f"I{split[:2]}{n}"  # tr · va · te (train과 test 첫 글자가 같다)
    facts = {
        "items": [
            {
                "fact_id": f"ingredient:{ing}",
                "kind": "ingredient_profile",
                "value": f"가짜{ing}(보습)",
                "source_ids": ["S1"],
            },
            _paper(ing, 1),
            _paper(ing, 2),
        ]
    }
    if behavior == "consult_insufficient":
        used, allowed, status = [], [], "insufficient_evidence"
    else:
        used = [f["fact_id"] for f in facts["items"][1:]]
        allowed, status = [f["fact_id"] for f in facts["items"]], "ok"
    evidence = [
        {
            "fact_id": f["fact_id"],
            "ingredient_id": ing,
            "role": "target",
            "labels": {"보습": {"subject": "세포·시험관", "direction": "좋음"}},
            "flags": {},
        }
        for f in facts["items"][1:]
    ]
    question = f"가짜{ing}의 보습 효과 근거를 알려 줘."
    return {
        "id": f"real-v0.1-{split}-{n:05d}",
        "split": split,
        "task": TASK,
        "behavior": behavior,
        "template_id": "real-effect-1",
        "prompt_version": PROMPT_V4,
        "messages": build_messages(
            TASK, question, context={}, facts=adapt_facts(facts), prompt_version=PROMPT_V4
        ),
        "gold": None,
        "draft_only": True,
        "meta": {
            "question": question,
            "facts": facts,
            "expected": {"status": status, "used_fact_ids": used, "allowed_fact_ids": allowed},
            "evidence": evidence,
            "ingredient_ids": [ing],
            "question_ingredient": ing,
            "needs_conditions": False,
        },
    }


BEHAVIORS = ["consult_ok", "consult_ok", "consult_distractor", "consult_insufficient"]


@pytest.fixture
def data(tmp_path) -> Path:
    root = tmp_path / "data"
    root.mkdir()
    for split in br.SPLITS:
        with (root / f"{split}.jsonl").open("w", encoding="utf-8") as f:
            for n in range(1, 9):
                rec = _rec(n, split, BEHAVIORS[(n - 1) % 4])
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return root


def count(messages) -> int:
    """가짜 토큰 수(글자 수 / 4)."""
    return sum(len(m["content"]) for m in messages) // 4


def _build(data, tmp_path, ids=None):
    items = br.load_items(data)
    ids = ids or [it["item_id"] for it in items][:3]
    variants, info = ls.build_variants(items, count, bins=SMALL_BINS, ids=ids)
    path = ls.write_variants(tmp_path / "v", variants, info)
    return items, variants, info, path


def test_build_nested_and_under_target(data, tmp_path):
    items, variants, info, _ = _build(data, tmp_path)
    by_item = {}
    for v in variants:
        by_item.setdefault(v["base_item_id"], {})[v["bin"]] = v
    targets = dict(SMALL_BINS)
    for bins in by_item.values():
        prev: list[str] = []
        for name in ("L0", "L1", "L2", "L3", "L4"):
            if name not in bins:
                continue
            v = bins[name]
            assert v["filler_ids"][: len(prev)] == prev  # 중첩
            assert len(v["filler_ids"]) > len(prev) or name == "L0"
            if targets[name]:
                assert v["prompt_tokens"] <= targets[name]
                assert v["prompt_tokens"] == count(br._messages(v))
            prev = v["filler_ids"]
    assert info["per_bin"]["L0"] == 3
    # 보조 위치 변형: L4와 같은 채움을 앞에, 원래 근거를 뒤에
    for bins in by_item.values():
        p4, l4 = bins["L4P"], bins["L4"]
        assert p4["filler_ids"] == l4["filler_ids"] and p4["filler_position"] == "front"
        ids = [f["fact_id"] for f in p4["facts"]["items"]]
        assert ids[: len(p4["filler_ids"])] == p4["filler_ids"]
        assert p4["prompt_tokens"] == count(br._messages(p4))


def test_filler_excludes_name_mentions(data):
    items = br.load_items(data)
    item = items[0]
    names = ls.item_names(item)
    assert any("가짜" in n for n in names)
    korean = item["facts"]["items"][0]["value"].split("(")[0]
    sneaky = {
        "fact_id": "paper:OTHER9:POTHER91:x1",
        "kind": "literature",
        "value": f"다른성분(OTHER) 관련 논문: compared with {korean} in a fake test. (2020)",
        "source_ids": ["POTHER91"],
    }
    order = ls.filler_order(item, [*ls.filler_pool(items), sneaky])
    assert sneaky["fact_id"] not in {f["fact_id"] for f in order}


def test_filler_excludes_related_ingredients_and_test(data, tmp_path):
    items, variants, _, _ = _build(data, tmp_path)
    by_id = {it["item_id"]: it for it in items}
    test_ings = {f"Ite{n}" for n in range(1, 9)}
    for v in variants:
        skip = ls.item_ingredients(by_id[v["base_item_id"]])
        fill_ings = {ls._ingredient(f) for f in v["filler_ids"]}
        assert not fill_ings & skip
        assert not fill_ings & test_ings  # test 분할은 읽지 않는다
        assert v["expected"] == by_id[v["base_item_id"]]["expected"]  # 기대값 그대로


def test_filler_uses_table_names_for_insufficient_question(data):
    """근거 부족 문항은 질문 성분 근거가 문항에 없다 → 성분 표의 이름 · 별칭으로 거른다(S18)."""
    items = br.load_items(data)
    item = next(it for it in items if it["behavior"] == "consult_insufficient")
    q_ing = item["question_ingredient"]
    sneaky = {
        "fact_id": "paper:OTHER9:POTHER91:x1",
        "kind": "literature",
        "value": "다른성분(OTHER) 관련 논문: compared with Secret Alias Oil in a test. (2020)",
        "source_ids": ["POTHER91"],
    }
    pool = [*ls.filler_pool(items), sneaky]
    assert sneaky["fact_id"] in {f["fact_id"] for f in ls.filler_order(item, pool)}
    table = {q_ing: {"secret alias oil"}}
    order = ls.filler_order(item, pool, table)
    assert sneaky["fact_id"] not in {f["fact_id"] for f in order}


def test_table_name_sets_rule():
    from sllm.real_evidence import IngredientInfo

    ing = IngredientInfo("X1", "가나다라", "AB", (), "", "S", ("별칭이름", "CD"))
    assert ls.table_name_sets({"X1": ing}) == {"X1": {"가나다라", "별칭이름"}}


def test_build_is_deterministic(data, tmp_path):
    a = _build(data, tmp_path / "a")[1]
    b = _build(data, tmp_path / "b")[1]
    assert [v["filler_ids"] for v in a] == [v["filler_ids"] for v in b]


def test_skip_when_original_longer(data, tmp_path):
    items = br.load_items(data)
    ids = [items[0]["item_id"]]
    variants, info = ls.build_variants(items, count, bins=(("L0", None), ("L1", 10)), ids=ids)
    assert [v["bin"] for v in variants] == ["L0"]
    assert info["skipped"][0]["reason"] == "원래가 목표보다 김"


def test_load_variants_rejects_tampering(data, tmp_path):
    _, variants, _, path = _build(data, tmp_path)
    rows = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    bad = [dict(r) for r in rows]
    bad[1]["facts"] = {"items": bad[1]["facts"]["items"][:-1]}
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in bad), "utf-8")
    with pytest.raises(ls.StressError, match="메시지 해시"):
        ls.load_variants(path)
    moved = [dict(r) for r in rows]
    p4 = next(r for r in moved if r["bin"] == "L4P")
    p4["filler_position"] = "end"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in moved), "utf-8")
    with pytest.raises(ls.StressError, match="채움 위치"):
        ls.load_variants(path)
    bad = [dict(r) for r in rows]
    bad[1]["facts"] = {"items": bad[1]["facts"]["items"][:-1]}
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in bad), "utf-8")
    with pytest.raises(ls.StressError, match="메시지 해시"):
        ls.load_variants(path)
    leak = [dict(r) for r in rows]
    v = next(r for r in leak if r["filler_ids"])
    v["expected"] = {**v["expected"], "allowed_fact_ids": v["filler_ids"][:1]}
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in leak), "utf-8")
    with pytest.raises(ls.StressError, match="기대값"):
        ls.load_variants(path)


def _run(path, out, **kw):
    variants = ls.load_variants(path)
    config = ls.make_config(path, variants, "mock")
    return variants, ls.run_stress(variants, out, "mock", config, **kw)


def test_run_resume_and_plan_order(data, tmp_path):
    _, _, _, path = _build(data, tmp_path)
    out = tmp_path / "res"
    variants, res = _run(path, out, limit=4)
    assert res["ran"] == 4 and res["remaining"] == len(variants) - 4
    rows = [json.loads(x) for x in (out / "runs.jsonl").read_text("utf-8").splitlines()]
    assert len({r["base_item_id"] for r in rows[:2]}) == 1  # 한 문항의 L0 → L1 순서
    assert rows[0]["bin"] == "L0" and rows[0]["gpu_peak_alloc_mib"] is None
    assert rows[0]["call_sec"] is not None
    _, res = _run(path, out)
    assert res["done_before"] == 4 and res["remaining"] == 0
    exp = json.loads((out / "exposure.json").read_text("utf-8"))
    fill_papers = {f"P{ls._ingredient(f)}{f.split(':')[2][-1]}" for v in variants
                   for f in v["filler_ids"]}  # fmt: skip
    assert fill_papers <= set(exp["paper_ids"])


def test_run_refuses_changed_variants(data, tmp_path):
    items, _, _, path = _build(data, tmp_path)
    out = tmp_path / "res"
    _run(path, out, limit=2)
    other = [it["item_id"] for it in items][3:6]
    variants, info = ls.build_variants(items, count, bins=SMALL_BINS, ids=other)
    path2 = ls.write_variants(tmp_path / "v2", variants, info)
    with pytest.raises(br.DiagError, match="설정이 달라"):
        _run(path2, out)


def test_score_pairs_with_l0_and_one_line(data, tmp_path):
    _, _, _, path = _build(data, tmp_path)
    out = tmp_path / "res"
    variants, _ = _run(path, out)
    s = ls.score(out, variants)
    assert s["done"] == s["planned"]
    assert s["bins"]["L0"]["stats"]["n"] == 3
    l1 = s["bins"]["L1"]
    assert l1["same_answer_as_l0"].endswith("/3") and "verdict" in l1
    assert l1["verdict"]["l0_gate"] and l1["verdict"]["quality_pass"]  # mock은 채움 인용 안 함
    assert l1["verdict"]["time_pass"]  # mock 호출 시간 아주 짧음
    assert not any(l1["changes_vs_l0"].values())
    assert l1["base_item_ids"] and s["bins"]["L4P"]["done"] == 3
    assert "사전 진단 기준" in s["one_line"] and "재확인" in s["one_line"]
    assert "L4P" not in s["one_line"]  # 위치 변형은 판정 사슬에 넣지 않는다
    md = (out / "summary.md").read_text("utf-8")
    assert md.startswith("# 무관한 근거 추가 견고성")


def test_score_uses_saved_criteria(data, tmp_path, monkeypatch):
    _, _, _, path = _build(data, tmp_path)
    out = tmp_path / "res"
    variants, _ = _run(path, out)
    saved = dict(ls.CRITERIA)
    monkeypatch.setattr(ls, "CRITERIA", {**saved, "l0_ok_rate_min": 1.1})  # 코드 값만 바뀜
    s = ls.score(out, variants)
    assert s["criteria"] == saved and s["bins"]["L1"]["verdict"]["l0_gate"]


def test_score_partial_bin_not_judged(data, tmp_path):
    _, _, _, path = _build(data, tmp_path)
    out = tmp_path / "res"
    variants, _ = _run(path, out, limit=3)
    s = ls.score(out, variants)
    judged = [b for b in s["bins"].values() if "verdict" in b]
    assert not judged
    assert "판정을 보류" in s["one_line"]  # L0가 덜 끝남


def _changes(**kw):
    base = {k: [] for k in ("new_fail", "new_unknown_cited", "new_not_finished",
                            "new_status_worse", "new_used_missing", "filler_cited")}  # fmt: skip
    return {**base, **{k: [f"i{n}" for n in range(v)] for k, v in kw.items()}}


def _l0(**kw):
    return {"n": 24, "ok": 24, "status_match_provisional": 20, "not_finished": 0, **kw}


def _cur(p95=5.0):
    return {"ok": 24, "call_sec": {"p95": p95}, "generate_sec": {"p95": p95 - 0.5}}


@pytest.mark.parametrize(
    ("changes", "quality"),
    [
        (_changes(), True),
        (_changes(new_fail=2), True),
        (_changes(new_fail=3), False),
        (_changes(new_unknown_cited=1), False),
        (_changes(new_not_finished=1), False),
        (_changes(new_status_worse=3), False),
        (_changes(new_used_missing=3), False),
        (_changes(filler_cited=2), True),
        (_changes(filler_cited=3), False),
    ],
)
def test_verdict_criteria(changes, quality):
    assert ls.verdict(changes, _cur(), _l0())["quality_pass"] is quality


def test_verdict_l0_gate_and_time_separate():
    v = ls.verdict(_changes(), _cur(), _l0(ok=17))
    assert not v["l0_gate"] and not v["quality_pass"]
    v = ls.verdict(_changes(), _cur(), _l0(status_match_provisional=11))
    assert not v["l0_gate"]
    v = ls.verdict(_changes(), _cur(), _l0(not_finished=1))  # L0 응답이 끊김 → 보류
    assert not v["l0_gate"]
    v = ls.verdict(_changes(), _cur(p95=15.5), _l0())
    assert v["quality_pass"] and not v["time_pass"]


def test_missing_table_name_refuses_build(data):
    items = br.load_items(data)
    ids = [items[0]["item_id"]]
    with pytest.raises(ls.StressError, match="이름을 찾지 못한"):
        ls.build_variants(items, count, bins=SMALL_BINS, ids=ids, table_names={})


def test_mixed_gpus_hold_time(data, tmp_path):
    _, _, _, path = _build(data, tmp_path)
    out = tmp_path / "res"
    variants, _ = _run(path, out)
    log = out / "runs.jsonl"
    rows = [json.loads(x) for x in log.read_text("utf-8").splitlines()]
    for k, r in enumerate(rows):
        r["gpu"] = "GPU-A" if k % 2 else "GPU-B"
    log.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    s = ls.score(out, variants)
    assert "장비가 섞여" in s["one_line"] and "판정 보류" in s["one_line"]
    judged_bins = [b for b in s["bins"].values() if "verdict" in b]
    assert judged_bins and all(b["verdict"]["time_pass"] is None for b in judged_bins)
    assert ls.chain_pass(s, "time_pass")[1].endswith("보류")
    md_lines = (out / "summary.md").read_text("utf-8").splitlines()
    md_rows = {x.split("|")[1].strip(): x for x in md_lines if x.startswith("| L")}
    judged_names = [k for k, b in s["bins"].items() if "verdict" in b]
    assert all("보류" in md_rows[k] for k in judged_names)


def test_paired_changes_counts_only_new_problems():
    def j(ok=True, unk=(), fin=True, st=True, used_total=1, all_used=True, fill=()):
        return {"ok": ok, "unknown_cited": list(unk), "finished": fin,
                "status_match_provisional": st, "used_total": used_total,
                "all_used_cited": all_used, "filler_cited": list(fill)}  # fmt: skip

    pairs = [
        ("a", j(ok=False, unk=["x"]), j(ok=False, unk=["x"])),  # L0부터 실패 → 새 문제 아님
        ("b", j(), j(ok=False, fin=False)),
        ("c", j(), j(unk=["y"], st=False, all_used=False, fill=["f"])),
    ]
    ch = ls.paired_changes(pairs)
    assert ch["new_fail"] == ["b"] and ch["new_not_finished"] == ["b"]
    assert ch["new_unknown_cited"] == ["c"] and ch["new_status_worse"] == ["c"]
    assert ch["new_used_missing"] == ["c"] and ch["filler_cited"] == ["c"]


def test_gpu_probe_without_cuda():
    probe = ls.GpuProbe()
    if probe.torch is None:
        probe.start()
        assert probe.stop() == {"gpu_peak_alloc_mib": None, "gpu_peak_reserved_mib": None}


def test_bundle_has_variants_only(data, tmp_path):
    _, variants, _, path = _build(data, tmp_path)
    zpath = ls.make_bundle(path.parent, tmp_path / "bundle")
    with zipfile.ZipFile(zpath) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read("MANIFEST.json"))
    assert "data/variants.jsonl" in names and "sllm/length_stress.py" in names
    assert not any(n.endswith(("train.jsonl", "valid.jsonl", "test.jsonl")) for n in names)
    assert manifest["variants"] == len(variants)
    cells = (tmp_path / "bundle" / "colab_cells.md").read_text("utf-8")
    assert "files.download('length_stress_res.zip')" in cells and "Qwen/Qwen3-8B" in cells


def test_cli_build_needs_no_test_and_run_mock(data, tmp_path, monkeypatch):
    monkeypatch.setattr(ls, "tokenizer_counter", lambda: (count, {"model": "fake"}))
    table = tmp_path / "ingredients.csv"
    head = (
        "ingredient_id,name_ko,inci_name,effect_codes,kr_functional,source_id,aliases,kcia_names\n"
    )
    ings = [f"I{sp}{n}" for sp in ("tr", "va") for n in range(1, 9)]
    rows = "".join(f"{i},가짜{i},FAKE-{i},{{}},,S1,{{}},{{}}\n" for i in ings)
    table.write_text(head + rows, encoding="utf-8")
    vdir = tmp_path / "cli"
    args = ["build", "--data-dir", str(data), "--out", str(vdir), "--ingredients", str(table)]
    assert ls.main(args) == 0
    info = json.loads((vdir / "build_info.json").read_text("utf-8"))
    assert info["ingredients_table"]["rows"] == 16 and info["names_missing_in_table"] == []
    table.write_text(head + rows.split("\n", 1)[1], encoding="utf-8")  # 1개 빠짐 → 멈춤
    assert ls.main([*args[:4], str(tmp_path / "cli2"), *args[5:]]) == 2
    v = str(vdir / "variants.jsonl")
    out = str(tmp_path / "cli_res")
    assert ls.main(["run", "--variants", v, "--out", out, "--limit", "2"]) == 0
    assert ls.main(["score", "--variants", v, "--out", out]) == 0
