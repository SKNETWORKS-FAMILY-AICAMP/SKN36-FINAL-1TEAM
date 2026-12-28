"""base_real(베이스 모델 진단) 시험. 모두 가짜 소형 자료다(실제 문장을 넣지 않는다)."""

import csv
import json
import zipfile
from pathlib import Path

import pytest

from sllm import base_real as br
from sllm.backends import REVISIONS, HFBackend, HFConfig, sampling_kwargs
from sllm.prompts import PROMPT_V3, PROMPT_V4, build_messages
from sllm.schema import adapt_facts

TASK = br.TASK


def _facts(ing: str, n_papers: int, other: str | None = None) -> dict:
    items = [
        {
            "fact_id": f"ingredient:{ing}",
            "kind": "ingredient_profile",
            "value": f"가짜{ing}(보습)",
            "source_ids": ["S1"],
        }
    ]
    for k in range(1, n_papers + 1):
        items.append(
            {
                "fact_id": f"paper:{ing}:P{ing}{k}:abc{k}",
                "kind": "literature",
                "value": f"가짜{ing}(FAKE-{ing} OIL) 관련 논문: Fake result changed TEWL by "
                f"{k}0.5% at 1 mM in a fake model. (2024)",
                "source_ids": [f"P{ing}{k}"],
            }
        )
    if other:
        items.append(
            {
                "fact_id": f"paper:{other}:P{other}1:zzz1",
                "kind": "literature",
                "value": f"가짜{other}(FAKE-{other}) 관련 논문: Other fake result 7 mM. (2023)",
                "source_ids": [f"P{other}1"],
            }
        )
    return {"items": items}


def _rec(n: int, split: str, behavior: str, version: str = PROMPT_V4, n_papers: int = 1) -> dict:
    ing = f"I{split[0]}{n}"
    if behavior == "consult_insufficient":
        facts = {"items": [f for f in _facts(f"X{split[0]}{n}", 1)["items"]]}
        used, allowed, status = [], [], "insufficient_evidence"
        evidence = [
            {
                "fact_id": facts["items"][1]["fact_id"],
                "ingredient_id": f"X{split[0]}{n}",
                "role": "other",
                "labels": {"보습": {"subject": "세포·시험관", "direction": "좋음"}},
                "flags": {},
            }
        ]
    else:
        other = f"O{split[0]}{n}" if behavior == "consult_distractor" else None
        facts = _facts(ing, n_papers, other)
        own = [f["fact_id"] for f in facts["items"] if f"{ing}" in f["fact_id"]]
        used = [f for f in own if f.startswith("paper:")]
        allowed, status = own, "ok"
        evidence = [
            {
                "fact_id": fid,
                "ingredient_id": ing,
                "role": "target",
                "labels": {"보습": {"subject": "세포·시험관", "direction": "좋음"}},
                "flags": {"subject_caution": ["세포·시험관"]},
            }
            for fid in used
        ]
    question = f"가짜{ing}의 보습 효과 근거를 알려 줘."
    messages = build_messages(
        TASK, question, context={}, facts=adapt_facts(facts), prompt_version=version
    )
    return {
        "id": f"real-v0.1-{split}-{n:05d}",
        "split": split,
        "task": TASK,
        "behavior": behavior,
        "template_id": "real-effect-1",
        "prompt_version": version,
        "messages": messages,
        "gold": None,
        "draft_only": True,
        "meta": {
            "question": question,
            "facts": facts,
            "expected": {"status": status, "used_fact_ids": used, "allowed_fact_ids": allowed},
            "evidence": evidence,
            "ingredient_ids": [ing],
            "question_ingredient": ing,
            "needs_conditions": n % 2 == 0,
        },
    }


BEHAVIORS = ["consult_ok", "consult_ok", "consult_distractor", "consult_insufficient"]


def write_set(root: Path, version: str = PROMPT_V4, per_split: int = 8) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for split in br.SPLITS:
        with (root / f"{split}.jsonl").open("w", encoding="utf-8") as f:
            for n in range(1, per_split + 1):
                beh = BEHAVIORS[(n - 1) % len(BEHAVIORS)]
                f.write(json.dumps(_rec(n, split, beh, version, 1 + n % 2), ensure_ascii=False))
                f.write("\n")
    return root


@pytest.fixture
def data(tmp_path):
    return write_set(tmp_path / "v4")


# --- 문항 읽기 -------------------------------------------------------------------


def test_load_items_default_splits(data):
    items = br.load_items(data)
    assert {it["split"] for it in items} == {"train", "valid"}
    assert len(items) == 16
    assert all(it["prompt_version"] == PROMPT_V4 for it in items)


def test_test_split_is_reserved(data):
    with pytest.raises(br.DiagError, match="보존"):
        br.load_items(data, ("train", "test"))


def test_tampered_messages_refused(data):
    path = data / "train.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["meta"]["question"] = "다른 질문"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", "utf-8")
    with pytest.raises(br.DiagError, match="messages"):
        br.load_items(data)


def test_gold_record_refused(data):
    path = data / "train.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    rows[1]["gold"] = "정답"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", "utf-8")
    with pytest.raises(br.DiagError, match="정답"):
        br.load_items(data)


def test_mixed_prompt_versions_refused(tmp_path):
    root = write_set(tmp_path / "a")
    v3 = write_set(tmp_path / "b", PROMPT_V3)
    (root / "valid.jsonl").write_text((v3 / "valid.jsonl").read_text("utf-8"), "utf-8")
    with pytest.raises(br.DiagError, match="섞여"):
        br.load_items(root)


def test_compare_copies_ok_and_detects_changes(tmp_path):
    v4 = write_set(tmp_path / "v4")
    v3 = write_set(tmp_path / "v3", PROMPT_V3)
    res = br.compare_copies(v4, v3)
    assert res["prompt_versions"] == [(PROMPT_V3, PROMPT_V4)]
    assert all(s["messages_changed"] == s["records"] for s in res["splits"].values())
    with pytest.raises(br.DiagError, match="같습니다"):
        br.compare_copies(v4, v4)
    path = v4 / "test.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["meta"]["expected"]["used_fact_ids"] = []
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", "utf-8")
    with pytest.raises(br.DiagError, match="expected"):
        br.compare_copies(v4, v3)


def test_sample_ids_fixed_and_by_behavior(data):
    items = br.load_items(data)
    a, b = br.sample_ids(items), br.sample_ids(list(reversed(items)))
    assert a == b  # 순서와 무관(ID 해시 순)
    by = {it["item_id"]: it["behavior"] for it in items}
    counts = {beh: sum(by[i] == beh for i in a) for beh in br.SAMPLE_COUNTS}
    # 가짜 자료는 행동별 문항이 적어 있는 만큼만 뽑힌다
    assert counts == {"consult_ok": 8, "consult_distractor": 4, "consult_insufficient": 4}


def test_plan_calls(data):
    items = br.load_items(data)
    plan = br.plan_calls(items)
    assert sum(c["setting"] == "greedy" for c in plan) == len(items)
    assert [c["item_id"] for c in plan if c["setting"] == "sample"] == br.sample_ids(items)
    assert br.plan_calls(items, ("greedy",)) == plan[: len(items)]


# --- 실행 · 기록 ------------------------------------------------------------------


def _run(data, out, settings=br.SETTINGS, **kw):
    items = br.load_items(data)
    backends = {s: "mock" for s in br.SETTINGS}
    config = br.make_config(data, br.DEFAULT_SPLITS, items, backends, settings)
    return items, br.run_diag(items, out, backends, config, **kw)


def test_run_and_resume(data, tmp_path):
    out = tmp_path / "res"
    items, first = _run(data, out, limit=5)
    assert first["ran"] == 5 and first["remaining"] == first["planned"] - 5
    _, second = _run(data, out)
    assert second["done_before"] == 5 and second["remaining"] == 0
    rows = br.read_log(out / "runs.jsonl")
    keys = [(r["item_id"], r["setting"]) for r in rows]
    assert len(keys) == len(set(keys)) == first["planned"]
    assert all(r["split"] in ("train", "valid") for r in rows)


def test_config_change_refused(data, tmp_path):
    out = tmp_path / "res"
    items, _ = _run(data, out, limit=2)
    backends = {s: "mock" for s in br.SETTINGS}
    config = br.make_config(data, br.DEFAULT_SPLITS, items, backends)
    config["repair"] = True
    with pytest.raises(br.DiagError, match="설정이 달라"):
        br.run_diag(items, out, backends, config)


def test_read_log_rejects_bad_lines(tmp_path):
    log = tmp_path / "runs.jsonl"
    log.write_text('{"item_id": "a", "setting": "greedy"}', "utf-8")
    with pytest.raises(br.DiagError, match="끊겨"):
        br.read_log(log)
    line = json.dumps({"item_id": "a", "setting": "greedy"})
    log.write_text(line + "\n" + line + "\n", "utf-8")
    with pytest.raises(br.DiagError, match="두 번"):
        br.read_log(log)
    log.write_text(json.dumps({"item_id": "a", "version": "prompt-v4"}) + "\n", "utf-8")
    with pytest.raises(br.DiagError, match="키"):
        br.read_log(log)


def test_missing_backend_for_setting(data):
    items = br.load_items(data)
    with pytest.raises(br.DiagError, match="백엔드"):
        br.make_config(data, br.DEFAULT_SPLITS, items, {"greedy": "mock"})
    with pytest.raises(br.DiagError, match="설정 이름"):
        br.make_config(data, br.DEFAULT_SPLITS, items, {"greedy": "mock"}, ("beam",))


def test_settings_in_config_and_plan(data, tmp_path):
    """greedy만 돌린 폴더는 계획도 greedy만, 설정을 바꿔 이어 돌리면 거부(S15 ①)."""
    out = tmp_path / "res"
    items, res = _run(data, out, settings=("greedy",))
    assert res["planned"] == len(items) and res["remaining"] == 0
    s = br.score(out, items)
    assert s["planned"] == s["done"] == len(items)
    assert s["sample_vs_greedy_same_items"]["status"].startswith("비교 안 함")
    with pytest.raises(br.DiagError, match="설정이 달라"):
        _run(data, out, settings=("sample",))


def test_unplanned_row_refused(data, tmp_path):
    out = tmp_path / "res"
    items, _ = _run(data, out, settings=("greedy",), limit=2)
    log = out / "runs.jsonl"
    row = json.loads(log.read_text("utf-8").splitlines()[0])
    row["setting"] = "sample"
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    with pytest.raises(br.DiagError, match="계획에 없는"):
        _run(data, out, settings=("greedy",))


def test_pair_comparison_only_when_complete(data, tmp_path):
    out = tmp_path / "res"
    items, _ = _run(data, out, limit=len(br.load_items(data)) + 2)  # sample 2건만
    s = br.score(out, items)
    assert "status" in s["sample_vs_greedy_same_items"]
    _run(data, out)
    s = br.score(out, items)
    assert s["sample_vs_greedy_same_items"]["sample"]["n"] == len(br.sample_ids(items))


# --- 자동 지표 -------------------------------------------------------------------


def _item_row(behavior="consult_ok", text="", status="ok", ok=True, n_papers=1):
    rec = _rec(1, "train", behavior, n_papers=n_papers)
    item = br._item(rec, "train")
    row = {
        "item_id": item["item_id"],
        "setting": "greedy",
        "ok": ok,
        "error_code": None if ok else "unknown_citation",
        "data": {"status": status} if ok else None,
        "raw_text": text,
        "finish_reason": "stop",
        "tokens_in": 650,
        "tokens_out": 80,
        "generate_sec": 1.0,
    }
    return item, row


def test_judge_citations_and_numbers():
    item, _ = _item_row()
    pid = item["expected"]["used_fact_ids"][0]
    text = f"세포 실험에서 수분 손실이 10.5% 줄었고 농도는 1 mM이었어요 [{pid}]. 2024년 연구예요."
    _, row = _item_row(text=text)
    j = br.judge(row, item)
    assert j["all_used_cited"] and not j["unknown_cited"] and not j["outside_allowed"]
    assert j["numbers_in_cited"] == 2 and j["numbers_value_kept"] == 2
    assert j["numbers_with_unit"] == 2 and j["numbers_with_unit_kept"] == 2
    assert j["answer_only_numbers"] == []  # 연도는 빼고 센다
    assert j["subject_missing_candidate"] == []
    assert j["status_match_provisional"]


def test_judge_unit_case_and_invented_number():
    item, _ = _item_row()
    pid = item["expected"]["used_fact_ids"][0]
    _, row = _item_row(text=f"수분 손실이 10.5% 줄었고 1 mm 농도, 효과는 3배예요 [{pid}]")
    j = br.judge(row, item)
    assert j["numbers_value_kept"] == 2 and j["numbers_with_unit_kept"] == 1  # mM ≠ mm
    assert j["answer_only_numbers"] == ["3"]
    assert j["subject_missing_candidate"] == ["세포·시험관"]


def test_judge_unknown_and_outside_allowed():
    item, _ = _item_row("consult_distractor")
    other = [f["fact_id"] for f in item["facts"]["items"] if f["fact_id"].startswith("paper:O")][0]
    _, row = _item_row("consult_distractor", text=f"다른 성분 근거예요 [{other}] [paper:없는ID]")
    j = br.judge(row, item)
    assert j["unknown_cited"] == ["paper:없는ID"]
    assert j["outside_allowed"] == [other] and j["distractor_cited"] == [other]
    assert not j["all_used_cited"]


def test_judge_insufficient():
    item, _ = _item_row("consult_insufficient")
    _, row = _item_row(
        "consult_insufficient", text="관련 근거가 부족해요.", status="insufficient_evidence"
    )
    assert br.judge(row, item)["insufficient_ok_provisional"]
    pid = item["facts"]["items"][1]["fact_id"]
    _, row = _item_row(
        "consult_insufficient", text=f"있어요 [{pid}]", status="insufficient_evidence"
    )
    assert not br.judge(row, item)["insufficient_ok_provisional"]


def test_english_runs_skip_ingredient_names():
    item, _ = _item_row()
    _, row = _item_row(text="FAKE-It1 OIL FAKE-It1 OIL 성분이에요. 보습에 좋아요.")
    assert br.judge(row, item)["english_runs"] == 0
    _, row = _item_row(
        text="Fake result changed the skin barrier in a small test today, 라고 해요."
    )
    assert br.judge(row, item)["english_runs"] == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("줄었다 -5% 늘었다 +5%", [("-5", "%"), ("5", "%")]),
        ("범위 5-10% 였다", [("5", ""), ("10", "%")]),
        ("용량 2000 mg, 2024년 연구", [("2000", "mg")]),
        ("1 mM 와 1 mm 는 다르다", [("1", "mM"), ("1", "")]),
        ("값 −3.5 μg/mL", [("-3.5", "μg/mL")]),
    ],
)
def test_numbers_keep_sign_and_units(text, expected):
    assert br.numbers(text) == expected


def test_unsupported_numbers_excluded():
    assert br.unsupported_numbers("1e-3 mg") and br.unsupported_numbers("3 × 10^4 CFU")
    assert not br.unsupported_numbers("10.5% at 1 mM")
    item, _ = _item_row()
    pid = item["expected"]["used_fact_ids"][0]
    _, row = _item_row(text=f"농도는 1e-3 mg이었어요 [{pid}]")
    j = br.judge(row, item)
    assert j["numbers_unsupported"] and j["numbers_in_cited"] == 0
    assert j["answer_only_numbers"] == []


def test_hangul_ratio_and_repetition():
    assert br.hangul_ratio("[paper:x] 가나다 abc") == 0.5
    assert br.hangul_ratio("") is None
    assert br.repetition("가 나 다 라 " * 6) > 0.5
    assert br.repetition("짧은 답") == 0.0


def test_notice_permission_candidate():
    rec = _rec(1, "train", "consult_ok")
    rec["meta"]["facts"]["items"].append(
        {
            "fact_id": "functional:It1",
            "kind": "functional_notice",
            "value": "고시 함량 2%",
            "source_ids": ["8"],
        }  # fmt: skip
    )
    rec["meta"]["expected"]["allowed_fact_ids"].append("functional:It1")
    rec["messages"] = build_messages(
        TASK, rec["meta"]["question"], context={}, facts=adapt_facts(rec["meta"]["facts"]),
        prompt_version=PROMPT_V4,
    )  # fmt: skip
    item = br._item(rec, "train")
    _, row = _item_row(text="2%까지 허용돼요 [functional:It1]")
    assert br.judge(row, item)["notice_permission_candidate"]


def test_token_bins():
    assert br.token_bin(599) == "<600" and br.token_bin(600) == "600~799"
    assert br.token_bin(1000) == "1000+" and br.token_bin(None) == "미측정"


# --- 채점 · 노출 · 확인표 · 묶음 ----------------------------------------------------


def test_score_writes_summary_and_exposure(data, tmp_path):
    out = tmp_path / "res"
    items, _ = _run(data, out)
    s = br.score(out, items)
    assert s["done"] == s["planned"]
    assert any("임시 기대값" in c for c in s["caveats"])
    assert any("임계점" in c for c in s["caveats"])
    assert set(s["breakdowns"]) == set(br.BREAKDOWN_KEYS)
    exp = json.loads((out / "exposure.json").read_text("utf-8"))
    assert exp["item_ids"] and not any("-test-" in i for i in exp["item_ids"])
    assert all(i.startswith(("I", "O", "X")) for i in exp["ingredient_ids"])
    # 근거 부족 문항의 질문 성분(근거에 안 나옴)도 들어간다(S15 ②)
    ins = [it for it in items if it["behavior"] == "consult_insufficient"]
    assert ins and all(it["question_ingredient"] in exp["ingredient_ids"] for it in ins)
    assert set(exp["paper_ids"]) == {
        sid
        for it in items
        for f in it["facts"]["items"]
        if f["kind"] == "literature"
        for sid in f["source_ids"]
    }
    assert (out / "summary.md").read_text("utf-8").startswith("# 베이스 진단")


def test_exposure_written_on_interrupt(data, tmp_path, monkeypatch):
    """실행이 중간에 끊겨도 그때까지 결과를 본 문항이 exposure.json에 남는다(S15 ②)."""
    out = tmp_path / "res"
    items, _ = _run(data, out, limit=3)
    (out / "exposure.json").unlink()

    def stop(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(br, "_run_calls", stop)
    with pytest.raises(KeyboardInterrupt):
        _run(data, out)
    exp = json.loads((out / "exposure.json").read_text("utf-8"))
    assert len(exp["item_ids"]) == 3


def test_score_refuses_other_items(data, tmp_path):
    out = tmp_path / "res"
    items, _ = _run(data, out, limit=3)
    with pytest.raises(br.DiagError, match="문항이 실행 때와"):
        br.score(out, items[:-1])


def test_sheet_fixed_and_limited(data, tmp_path):
    out = tmp_path / "res"
    items, _ = _run(data, out)
    path = br.make_sheet(out, items)
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert rows[0] == br.SHEET_COLUMNS
    first = [r[0] for r in rows[1:]]
    assert 0 < len(first) <= br.SHEET_SIZE
    br.make_sheet(out, items)
    with path.open(encoding="utf-8-sig") as f:
        assert [r[0] for r in list(csv.reader(f))[1:]] == first
    assert (out / "sheet_rubric.txt").exists()


def test_bundle_has_no_test_split(data, tmp_path):
    path = br.make_bundle(data, tmp_path / "bundle")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read("MANIFEST.json"))
    assert "data/test.jsonl" not in names and "data/train.jsonl" in names
    assert "sllm/base_real.py" in names and set(manifest["files"]) <= names
    cells = (tmp_path / "bundle" / "colab_cells.md").read_text("utf-8")
    assert "files.download" in cells and REVISIONS["Qwen/Qwen3-4B"] in cells


# --- 백엔드 샘플링 설정 -------------------------------------------------------------


def test_hf_config_default_is_greedy():
    cfg = HFConfig()
    assert cfg.sampling is None and cfg.decoding == "greedy"
    assert sampling_kwargs(cfg) == {"do_sample": False}


def test_hf_config_sampling():
    cfg = HFConfig(sampling=br.SAMPLE_PARAMS)
    kw = sampling_kwargs(cfg)
    assert kw == {"do_sample": True, "temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0}
    assert isinstance(kw["top_k"], int) and "seed=42" in cfg.decoding
    assert cfg.cache_key == HFConfig().cache_key  # 같은 모델을 한 번만 불러온다
    for bad in (
        (("top_p", 0.8),),
        (("temperature", 0.7), ("beam", 2.0)),
        (("temperature", 0.7), ("top_k", 20.5)),
        (("temperature", 0.7), ("top_k", 0)),
        (("temperature", float("nan")),),
        (("temperature", 0.0),),
        (("temperature", 0.7), ("top_p", 1.5)),
        (("temperature", 0.7), ("min_p", -0.1)),
        (("temperature", True),),
    ):
        with pytest.raises(ValueError):
            HFConfig(sampling=bad)


def test_build_backends_share_model():
    class A:
        backend, model, revision, device, dtype = "hf", "Qwen/Qwen3-4B", "", "cpu", "float32"
        max_new_tokens, max_time = 512, 300.0

    b = br.build_backends(A())
    assert isinstance(b["greedy"], HFBackend) and isinstance(b["sample"], HFBackend)
    assert b["greedy"].config.sampling is None
    assert b["sample"].config.sampling == br.SAMPLE_PARAMS
    assert b["greedy"].config.cache_key == b["sample"].config.cache_key


def test_qwen3_8b_revision_pinned():
    assert len(REVISIONS["Qwen/Qwen3-8B"]) == 40


def test_greedy_call_unchanged(monkeypatch):
    """서버 기본 동작(greedy)이 그대로인지: model.generate에 do_sample=False만 간다."""
    import sys
    import types

    seen = {}

    class FakeModel:
        def generate(self, **kw):
            seen.update(kw)
            return "out"

    fake_torch = types.SimpleNamespace(
        manual_seed=lambda s: None,
        no_grad=lambda: __import__("contextlib").nullcontext(),
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    HFBackend(HFConfig())._call_model(FakeModel(), {"input_ids": 1})
    assert seen["do_sample"] is False and "temperature" not in seen
    HFBackend(HFConfig(sampling=br.SAMPLE_PARAMS))._call_model(FakeModel(), {"input_ids": 1})
    assert seen["do_sample"] is True and seen["temperature"] == 0.7
