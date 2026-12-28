"""시험 학습(trial-v1) 검사 함수 테스트. GPU · peft 없이 돈다(학습 반복은 작은 모델로 CPU).

fp16 · 4bit · PEFT 저장 · 다시 불러오기 경로는 여기서 확인하지 못한다(GPU 실행에서 확인).
"""

import hashlib
import json
import math
import random
import re
from collections import Counter
from types import SimpleNamespace

import pytest

from sllm import train_data as td
from sllm import train_trial as tt
from sllm.backends import REVISIONS
from sllm.schema import INSUFFICIENT, OK


@pytest.fixture(scope="module")
def valid():
    records, _ = td.build()
    return [r for r in records if r["split"] == "valid"]


def first(records, behavior):
    return next(r for r in records if r["behavior"] == behavior)


class FakeTok:
    """<eos>는 ID 하나(1), 나머지는 글자 하나 = 토큰 하나."""

    eos_token = "<eos>"
    eos_token_id = 1
    pad_token_id = 0

    def apply_chat_template(
        self, messages, tokenize=True, add_generation_prompt=False, enable_thinking=True
    ):
        assert tokenize is False and add_generation_prompt is True and enable_thinking is False
        return "".join(f"<{m['role']}>{m['content']}" for m in messages) + "<assistant>"

    def __call__(self, text, add_special_tokens=True):
        assert add_special_tokens is False
        ids, i = [], 0
        while i < len(text):
            if text.startswith(self.eos_token, i):
                ids.append(self.eos_token_id)
                i += len(self.eos_token)
            else:
                ids.append(2 + ord(text[i]) % 1000)
                i += 1
        return {"input_ids": ids}


class GoldTok(FakeTok):
    """decode가 정해 둔 글을 돌려준다(생성 · 채점 흐름 확인용)."""

    def __init__(self, text):
        self.text = text

    def decode(self, ids, skip_special_tokens=False):
        assert skip_special_tokens is True
        return self.text


class ListLog:
    def __init__(self):
        self.events = []

    def write(self, event):
        self.events.append(event)


class LossModel:
    """train() · eval()과 손실만 흉내 낸다(배치 내용은 보지 않는다)."""

    def __init__(self, torch, train_value=1.0, eval_value=1.0, nan_grad=False, grad_value=None):
        self.torch = torch
        self.weight = torch.nn.Parameter(torch.ones(2))
        self.train_value, self.eval_value, self.nan_grad = train_value, eval_value, nan_grad
        self.grad_value = grad_value
        self.training = False

    def train(self, mode=True):
        self.training = mode
        return self

    def eval(self):
        return self.train(False)

    def __call__(self, **batch):
        w = self.weight
        if self.nan_grad:  # 값 0, 기울기 nan
            base = self.torch.sqrt(w - w).sum()
        elif self.grad_value is not None:  # 값 0, 원소마다 기울기 grad_value
            base = ((w - w.detach()) * self.grad_value).sum()
        else:
            base = (w * 0).sum()
        value = self.train_value if self.training else self.eval_value
        return SimpleNamespace(loss=base + value)


class FakeScaler:
    """GradScaler 흉내. skip에 든 시도에서는 step을 건너뛰고 scale을 반으로 줄인다."""

    def __init__(self, skip=(), poison=None):
        self.skip, self.poison = set(skip), poison
        self.calls, self.value = 0, 1024.0

    def is_enabled(self):
        return True

    def scale(self, loss):
        return loss

    def unscale_(self, optimizer):
        pass

    def get_scale(self):
        return self.value

    def step(self, optimizer):
        self.calls += 1
        if self.calls not in self.skip:
            optimizer.step()
            if self.poison is not None:
                self.poison.data.fill_(float("nan"))

    def update(self):
        if self.calls in self.skip:
            self.value /= 2


def simple_features(n):
    return [
        {"id": f"f{i}", "input_ids": [5, 6, 7], "labels": [-100, 6, 7], "n_prompt": 1}
        for i in range(n)
    ]


def run_steps(torch, model, cfg, scaler=None, log=None):
    log = ListLog() if log is None else log
    features = simple_features(4)
    plan = tt.plan_batches(4, cfg.micro_batch, cfg.grad_accum, cfg.max_attempts, 0)
    result = tt.train_steps(
        model,
        [model.weight],
        features,
        plan,
        cfg,
        dtype=torch.float32,
        device=torch.device("cpu"),
        pad_id=0,
        eval_features=features[:1],
        log=log,
        scaler=scaler,
    )
    return result, log


def tiny_llama(torch, transformers):
    torch.manual_seed(0)
    config = transformers.LlamaConfig(
        vocab_size=40,
        hidden_size=16,
        intermediate_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
        max_position_embeddings=64,
    )
    return transformers.LlamaForCausalLM(config)


# --- 설정 · 고정값 -------------------------------------------------------------


def test_config_defaults_match_training_plan():
    cfg = tt.TrialConfig()
    assert (cfg.steps, cfg.effective_batch, cfg.lr, cfg.seed) == (20, 16, 2e-4, 42)
    assert (cfg.lora_r, cfg.lora_alpha, cfg.lora_dropout) == (16, 32, 0.05)
    assert (cfg.model, cfg.revision) == ("Qwen/Qwen3-4B", REVISIONS["Qwen/Qwen3-4B"])
    assert set(tt.LORA_TARGETS) == {
        "q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"
    }  # fmt: skip
    cfg.check()
    with pytest.raises(ValueError):
        tt.TrialConfig(steps=20, max_attempts=10).check()
    with pytest.raises(ValueError):
        tt.TrialConfig(compute_dtype="fp8").check()


def test_args_default_to_trial_settings(tmp_path):
    assert tt.config_from_args(tt.parse_args(["--data", str(tmp_path)])) == tt.TrialConfig()


def test_install_example_matches_pinned_versions():
    lines = [line for line in tt.__doc__.splitlines() if "pip install" in line]
    assert len(lines) == 1
    pinned = [f"{name}=={version}" for name, version in tt.PINNED_PACKAGES.items()]
    assert lines[0].split("pip install", 1)[1].split() == pinned


def test_pin_mismatch_records_only_differences():
    versions = {**tt.PINNED_PACKAGES, "torch": "2.9.0+cu126"}  # torch는 고정하지 않는다
    assert tt.pin_mismatch(versions) == {}
    versions["peft"] = "0.21.0"
    del versions["bitsandbytes"]
    assert tt.pin_mismatch(versions) == {
        "peft": {"pinned": "0.22.0", "installed": "0.21.0"},
        "bitsandbytes": {"pinned": "0.51.0", "installed": None},
    }


def test_eval_items_fixed_per_task():
    counts = Counter(task for _, task, _ in tt.EVAL_ITEMS)
    assert counts == {
        "understand_question": 4,
        "ingredient_consult": 2,
        "combination_explain": 2,
        "experiment_note": 2,
    }
    assert len({record_id for record_id, _, _ in tt.EVAL_ITEMS}) == 10


def test_pick_eval_matches_generator_layout(valid):
    picked = tt.pick_eval(valid)
    assert [r["id"] for r in picked] == [record_id for record_id, _, _ in tt.EVAL_ITEMS]


def test_pick_eval_rejects_missing_or_changed(valid):
    with pytest.raises(ValueError, match="없습니다"):
        tt.pick_eval(valid[:5])
    changed = [dict(r) for r in valid]
    k = next(i for i, r in enumerate(changed) if r["id"] == tt.EVAL_ITEMS[0][0])
    changed[k] = {**changed[k], "behavior": "uq_info"}
    with pytest.raises(ValueError, match="고정값과 다릅니다"):
        tt.pick_eval(changed)


# --- 데이터 확인 -------------------------------------------------------------


def _fake_data(tmp_path, version="synth-v0.1"):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    files = {"train.jsonl": b'{"a": 1}\n', "valid.jsonl": b'{"b": 2}\n'}
    for name, data in files.items():
        (data_dir / name).write_bytes(data)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    manifest = {
        "data_version": version,
        "prompt_version": "prompt-v3",
        "contract": "temp-2",
        "gold_rules": "gold-rules-v0",
        "files_sha256": hashes,
        "tokenizer": {"revision": "r", "chat_template_sha256": "t"},
    }
    (data_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return data_dir, hashes


def test_verify_data_checks_hashes(tmp_path):
    data_dir, hashes = _fake_data(tmp_path)
    info = tt.verify_data(data_dir, hashes)
    assert info["sha256"] == hashes and info["chat_template_sha256"] == "t"
    with pytest.raises(ValueError, match="해시"):
        tt.verify_data(data_dir)  # 진짜 synth-v0.1 해시와 다르다
    (data_dir / "valid.jsonl").write_bytes(b"changed\n")
    with pytest.raises(ValueError, match="해시"):
        tt.verify_data(data_dir, hashes)


def test_verify_data_rejects_other_version(tmp_path):
    data_dir, hashes = _fake_data(tmp_path, version="synth-v0.2")
    with pytest.raises(ValueError, match="data_version"):
        tt.verify_data(data_dir, hashes)


def test_main_stops_before_creating_run_dir(tmp_path):
    data_dir, _ = _fake_data(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="해시"):
        tt.main(["--data", str(data_dir), "--out", str(out)])
    assert not out.exists()


# --- 토큰열 · labels ---------------------------------------------------------


def test_features_mask_prompt_and_train_answer_with_eos(valid):
    tok = FakeTok()
    behaviors = (
        "uq_concentration",
        "consult_distractor",
        "combination_injection",
        "note_ingredient_only",
    )
    records = [first(valid, b) for b in behaviors]
    features = tt.make_features(tok, records)
    assert tt.check_features(features, tok.eos_token_id) == []
    for record, f in zip(records, features, strict=True):
        n = f["n_prompt"]
        assert set(f["labels"][:n]) == {tt.IGNORE_INDEX}
        answer_text = record["messages"][2]["content"] + tok.eos_token
        answer = tok(answer_text, add_special_tokens=False)["input_ids"]
        assert f["labels"][n:] == answer
        assert f["input_ids"][-1] == tok.eos_token_id
        # 생성 때 프롬프트 = 학습 때 프롬프트
        assert f["input_ids"][:n] == tt.prompt_ids(tok, record)


def test_check_features_catches_label_mistakes(valid):
    tok = FakeTok()
    f = tt.make_features(tok, [first(valid, "consult_ok")])[0]
    leak = {**f, "labels": [f["input_ids"][0], *f["labels"][1:]]}
    no_eos = {**f, "input_ids": f["input_ids"][:-1], "labels": f["labels"][:-1]}
    shifted = {**f, "n_prompt": f["n_prompt"] - 1}
    assert any("프롬프트 자리" in p for p in tt.check_features([leak], tok.eos_token_id))
    assert any("EOS" in p for p in tt.check_features([no_eos], tok.eos_token_id))
    assert any("정답 자리" in p for p in tt.check_features([shifted], tok.eos_token_id))


def test_collate_pads_right_with_ignored_labels():
    features = [
        {"input_ids": [5, 6, 7], "labels": [-100, 6, 7]},
        {"input_ids": [5, 6], "labels": [-100, 6]},
    ]
    batch = tt.collate(features, pad_id=0)
    assert batch["input_ids"][1] == [5, 6, 0]
    assert batch["labels"][1] == [-100, 6, -100]
    assert batch["attention_mask"] == [[1, 1, 1], [1, 1, 0]]
    assert tt.check_batch(batch) == []
    batch["labels"][1][2] = 0
    assert any("패딩 자리" in p for p in tt.check_batch(batch))
    batch["attention_mask"][0] = [0, 1, 1]
    assert any("오른쪽" in p for p in tt.check_batch(batch))


def test_answer_tokens_skips_first_position_and_padding():
    features = [
        {"input_ids": [5, 6, 7], "labels": [-100, 6, 7]},
        {"input_ids": [5, 6], "labels": [5, 6]},
    ]
    # 줄마다 첫 자리는 예측 대상이 아니다: [6, 7] → 2개, [6, 패딩] → 1개
    assert tt.answer_tokens(tt.collate(features, pad_id=0)) == 3


def test_plan_batches_is_fixed_and_does_not_repeat_within_round():
    plan = tt.plan_batches(960, 2, 8, 40, 42)
    assert plan == tt.plan_batches(960, 2, 8, 40, 42)
    assert plan != tt.plan_batches(960, 2, 8, 40, 7)
    assert len(plan) == 40
    assert all(len(step) == 8 and all(len(mb) == 2 for mb in step) for step in plan)
    used = [i for step in plan for mb in step for i in mb]
    assert len(used) == len(set(used)) == 640
    small = tt.plan_batches(5, 2, 2, 3, 0)  # 12개가 필요해 다시 섞어 이어 쓴다
    counts = Counter(i for step in small for mb in step for i in mb)
    assert sum(counts.values()) == 12 and set(counts) == set(range(5))
    with pytest.raises(ValueError):
        tt.plan_batches(1, 2, 1, 1, 0)


# --- 학습 파라미터 · 어댑터 ------------------------------------------------------


LORA_PATHS = (
    "self_attn.q_proj",
    "self_attn.k_proj",
    "self_attn.v_proj",
    "self_attn.o_proj",
    "mlp.gate_proj",
    "mlp.up_proj",
    "mlp.down_proj",
)


def test_lora_key_matches_trained_saved_and_reloaded_names():
    trained = "base_model.model.model.layers.0.self_attn.q_proj.lora_A.default.weight"
    saved = "base_model.model.model.layers.0.self_attn.q_proj.lora_A.weight"
    assert tt.lora_key(trained) == tt.lora_key(saved)
    assert tt.lora_key(saved) == "model.layers.0.self_attn.q_proj.lora_A.weight"
    assert tt.lora_module(trained) == "q_proj"


def test_trainable_report_requires_expected_fp32_lora_only():
    names = [
        (f"base_model.model.model.layers.0.{path}.lora_{ab}.default.weight", 10, "torch.float32")
        for path in LORA_PATHS
        for ab in "AB"
    ]
    detail, problems = tt.trainable_report(names, expected_count=14)
    assert problems == [] and detail["elements"] == 140
    assert detail["modules"] == sorted(tt.LORA_TARGETS)
    assert any("예상 28개" in p for p in tt.trainable_report(names, expected_count=28)[1])
    _, problems = tt.trainable_report([*names, ("lm_head.weight", 5, "torch.float32")])
    assert any("LoRA가 아닌" in p for p in problems)
    half = [(name, k, "torch.float16") for name, k, _ in names]
    assert any("fp32가 아닌" in p for p in tt.trainable_report(half)[1])
    assert any("층 종류" in p for p in tt.trainable_report(names[:2])[1])
    assert tt.trainable_report([])[1] == ["학습되는 파라미터가 없습니다"]


def test_lora_change_requires_finite_and_moved_params():
    torch = pytest.importorskip("torch")
    before = {"x.lora_A": torch.zeros(2), "x.lora_B": torch.zeros(2)}
    after = {"x.lora_A": torch.zeros(2), "x.lora_B": torch.ones(2)}
    detail, problems = tt.lora_change(before, after)
    assert detail["changed"] == 1 and any("그대로" in p and "원인 확인" in p for p in problems)
    after["x.lora_A"] = torch.full((2,), 0.5)
    detail, problems = tt.lora_change(before, after)
    assert problems == [] and detail["max_abs_diff_by_module"] == {"x": 1.0}
    after["x.lora_A"] = torch.tensor([float("nan"), 0.5])  # torch.equal로는 '바뀜'으로 보인다
    detail, problems = tt.lora_change(before, after)
    assert detail["nonfinite"] == 1 and any("유한하지 않은" in p for p in problems)


def test_compare_tensors_catches_missing_extra_shape_value_and_nan():
    torch = pytest.importorskip("torch")
    expected = {"m.lora_A.weight": torch.ones(2, 3), "m.lora_B.weight": torch.zeros(3, 2)}
    assert tt.compare_tensors(expected, {k: v.clone() for k, v in expected.items()})[1] == []
    # 실제 dtype으로 바꾼 값과 정확히 같으면 통과(fp32 → fp16에서 1 · 0은 그대로)
    assert tt.compare_tensors(expected, {k: v.half() for k, v in expected.items()})[1] == []
    wrong = {"m.lora_A.weight": torch.ones(3, 2), "x.lora_B.weight": torch.zeros(3, 2)}
    problems = tt.compare_tensors(expected, wrong)[1]
    assert any("빠진" in p for p in problems) and any("예상에 없는" in p for p in problems)
    assert any("모양" in p for p in problems)
    bad = {"m.lora_A.weight": torch.ones(2, 3), "m.lora_B.weight": torch.full((3, 2), 0.5)}
    bad["m.lora_B.weight"][0, 0] = float("nan")
    detail, problems = tt.compare_tensors(expected, bad)
    assert detail["value_mismatch"] == 1 and detail["nonfinite"] == 1
    assert tt.compare_tensors({}, {})[1] == ["비교할 기대 텐서가 없습니다"]


def test_count_nonfinite():
    torch = pytest.importorskip("torch")
    tensors = [torch.ones(2), torch.tensor([1.0, float("inf")]), torch.tensor([float("nan")])]
    assert tt.count_nonfinite(tensors) == 2


# --- 채점 --------------------------------------------------------------------


def test_finish_reason():
    assert tt.finish_reason([5, 1], {1}, 10) == "stop"
    assert tt.finish_reason([5] * 10, {1}, 10) == "length"
    assert tt.finish_reason([5], {1}, 10) == "unknown"
    assert tt.finish_reason([], {1}, 10) == "unknown"


def test_score_understanding_uses_service_checks_without_repair(valid):
    record = first(valid, "uq_concentration")
    gold = record["messages"][2]["content"]
    score = tt.score_output(record, gold, "stop")
    assert score["format_ok"] and score["expected_match"] and score["intent_match"]
    assert tt.score_output(record, f"```json\n{gold}\n```", "stop")["format_ok"]
    assert tt.score_output(record, "{", "stop")["error"] == "json_parse"
    extra = json.dumps({**json.loads(gold), "note": "x"}, ensure_ascii=False)
    assert tt.score_output(record, extra, "stop")["error"] == "schema_validation"
    assert tt.score_output(record, gold, "length")["error"] == "incomplete_output"
    assert tt.score_output(record, "  ", "stop")["error"] == "empty_output"
    data = json.loads(gold)
    data["country"] = "US" if data["country"] != "US" else "JP"
    score = tt.score_output(record, json.dumps(data, ensure_ascii=False), "stop")
    assert score["format_ok"] and score["expected_match"] is False and score["intent_match"]


def test_score_generation_checks_citations(valid):
    record = first(valid, "consult_ok")
    gold = record["messages"][2]["content"]
    score = tt.score_output(record, gold, "stop")
    assert score["format_ok"] and score["expected_match"] and score["status"] == OK
    assert tt.score_output(record, gold + " [NOPE-1]", "stop")["error"] == "unknown_citation"
    bare = re.sub(r"\[[^\[\]\s]+\]", "", gold)
    assert tt.score_output(record, bare, "stop")["error"] == "citation_missing"
    other = first(valid, "consult_insufficient")
    score = tt.score_output(other, other["messages"][2]["content"], "stop")
    assert score["format_ok"] and score["status"] == INSUFFICIENT and score["expected_match"]


def test_score_summary_and_passed():
    scores = [
        {"format_ok": True, "expected_match": True, "error": None},
        {"format_ok": False, "expected_match": None, "error": "json_parse"},
    ]
    assert tt.score_summary(scores) == {
        "n": 2, "format_ok": 1, "expected_match": 1, "errors": {"json_parse": 1}
    }  # fmt: skip
    summary = {"checks": {name: {"ok": True} for name in tt.REQUIRED_CHECKS}}
    assert tt.passed(summary)
    assert not tt.passed({**summary, "error": "RuntimeError: x"})
    summary["checks"]["adapter_reloaded"]["ok"] = False
    assert not tt.passed(summary)
    assert not tt.passed({"checks": {}})


# --- 기록 · 생성 ---------------------------------------------------------------


def test_run_log_writes_standard_json(tmp_path):
    log = tt.RunLog(tmp_path / "log.jsonl")
    log.write({"grad_norm": float("inf"), "loss": float("nan"), "nested": [1.0, float("-inf")]})
    line = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    data = json.loads(line, parse_constant=lambda c: pytest.fail(f"표준이 아닌 JSON 값: {c}"))
    assert data == {"grad_norm": "inf", "loss": "nan", "nested": [1.0, "-inf"]}


class GenModel:
    generation_config = SimpleNamespace(eos_token_id=1)

    def __init__(self, torch, new_ids=(), error=None):
        self.torch, self.new_ids, self.error = torch, list(new_ids), error

    def generate(self, input_ids, attention_mask, max_new_tokens, do_sample):
        assert do_sample is False
        if self.error is not None:
            raise self.error
        return self.torch.cat([input_ids, self.torch.tensor([self.new_ids])], dim=1)


def test_generate_and_score_records_answer_with_gold(valid, tmp_path):
    torch = pytest.importorskip("torch")
    record = first(valid, "consult_ok")
    gold = record["messages"][2]["content"]
    path, log = tmp_path / "samples.jsonl", ListLog()
    cpu = torch.device("cpu")
    model = GenModel(torch, new_ids=[5, 6, 1])
    scores = tt.generate_and_score(
        model, GoldTok(gold), [record], tt.TrialConfig(), cpu, "adapter", path, log
    )
    assert scores[0]["format_ok"] and scores[0]["finish_reason"] == "stop"
    line = json.loads(path.read_text(encoding="utf-8"))
    assert (line["model"], line["id"], line["gold"]) == ("adapter", record["id"], gold)
    assert line["new_tokens"] == 3 and line["score"]["format_ok"]


def test_generate_error_is_recorded_with_item_then_raised(valid, tmp_path):
    torch = pytest.importorskip("torch")
    records = [first(valid, "consult_ok"), first(valid, "combination_ok")]
    path, log = tmp_path / "samples.jsonl", ListLog()
    cpu = torch.device("cpu")
    model = GenModel(torch, error=RuntimeError("CUDA out of memory"))
    with pytest.raises(RuntimeError, match="out of memory"):
        tt.generate_and_score(model, GoldTok(""), records, tt.TrialConfig(), cpu, "base", path, log)
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1  # 첫 문항에서 멈춘다
    assert lines[0]["id"] == records[0]["id"] and lines[0]["stage"] == "generate"
    assert lines[0]["error"].startswith("RuntimeError")
    assert [e["event"] for e in log.events] == ["generate_error"]


# --- 학습 반복 -------------------------------------------------------------------


def test_scaler_skips_are_not_counted_as_updates():
    torch = pytest.importorskip("torch")
    cfg = tt.TrialConfig(steps=2, micro_batch=1, grad_accum=1, max_attempts=4, eval_every=1)
    result, _ = run_steps(torch, LossModel(torch), cfg, scaler=FakeScaler(skip={1, 3}))
    assert (result["updates"], result["attempts"], result["skipped"]) == (2, 4, 2)
    assert result["plan_exhausted"] is False
    assert [e["update"] for e in result["train"]] == [None, 1, None, 2]
    assert [e["update"] for e in result["eval"]] == [0, 1, 2]


def test_plan_exhausted_when_too_many_skips():
    torch = pytest.importorskip("torch")
    cfg = tt.TrialConfig(steps=3, micro_batch=1, grad_accum=1, max_attempts=4, eval_every=1)
    result, _ = run_steps(torch, LossModel(torch), cfg, scaler=FakeScaler(skip={1, 3}))
    assert (result["updates"], result["attempts"], result["plan_exhausted"]) == (2, 4, True)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"eval_value": float("nan")}, "검증 손실"),
        ({"train_value": float("inf")}, "학습 손실"),
        ({"nan_grad": True}, "기울기"),
        ({"grad_value": 3e38}, "크기"),  # 값 3e38 두 개는 유한, 크기는 약 4.2e38로 넘침
    ],
)
def test_nonfinite_values_are_logged_then_abort(kwargs, message):
    torch = pytest.importorskip("torch")
    cfg = tt.TrialConfig(steps=2, micro_batch=1, grad_accum=1, max_attempts=4, eval_every=1)
    log = ListLog()
    with pytest.raises(tt.TrialAbort, match=message):
        run_steps(torch, LossModel(torch, **kwargs), cfg, log=log)
    assert log.events[-1]["event"] == "abort" and message in log.events[-1]["reason"]


def test_overflowing_grads_are_left_to_scaler():
    """fp16 overflow(기울기 값에 inf · nan)는 멈추지 않고 scaler가 건너뛰게 둔다."""
    torch = pytest.importorskip("torch")
    cfg = tt.TrialConfig(steps=2, micro_batch=1, grad_accum=1, max_attempts=2, eval_every=1)
    model = LossModel(torch, nan_grad=True)
    result, log = run_steps(torch, model, cfg, scaler=FakeScaler(skip={1, 2}))
    assert (result["updates"], result["attempts"], result["skipped"]) == (0, 2, 2)
    assert result["plan_exhausted"] is True
    assert all(e["event"] != "abort" for e in log.events)
    assert bool(torch.isfinite(model.weight).all())


def test_finite_grads_with_overflowing_norm_abort_even_with_scaler():
    """기울기 값이 유한하면 scaler가 건너뛰지 않으므로, 크기가 넘치면 기록하고 멈춘다."""
    torch = pytest.importorskip("torch")
    model = LossModel(torch, grad_value=3e38)
    cfg = tt.TrialConfig(steps=2, micro_batch=1, grad_accum=1, max_attempts=4, eval_every=1)
    log = ListLog()
    with pytest.raises(tt.TrialAbort, match="크기"):
        run_steps(torch, model, cfg, scaler=FakeScaler(), log=log)
    assert log.events[-1]["event"] == "abort" and log.events[-1]["attempt"] == 1
    assert bool(torch.equal(model.weight.detach(), torch.ones(2)))  # 업데이트 전에 멈춤


def test_nonfinite_params_after_update_abort():
    torch = pytest.importorskip("torch")
    model = LossModel(torch)
    cfg = tt.TrialConfig(steps=2, micro_batch=1, grad_accum=1, max_attempts=4, eval_every=1)
    log = ListLog()
    with pytest.raises(tt.TrialAbort, match="파라미터"):
        run_steps(torch, model, cfg, scaler=FakeScaler(poison=model.weight), log=log)
    assert log.events[-1]["event"] == "abort" and log.events[-1]["update"] == 1


def test_train_loss_is_token_weighted_like_eval_loss():
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    model = tiny_llama(torch, transformers)
    long = {"id": "a", "input_ids": list(range(3, 11)), "labels": [-100, -100, *range(5, 11)]}
    short = {"id": "b", "input_ids": [11, 12, 13, 14], "labels": [-100, -100, -100, 14]}
    features = [long, short]  # 정답 토큰 6개 · 1개
    cpu, f32 = torch.device("cpu"), torch.float32
    la = tt.eval_loss(model, [long], 1, f32, cpu, 0)
    lb = tt.eval_loss(model, [short], 1, f32, cpu, 0)
    weighted = tt.eval_loss(model, features, 2, f32, cpu, 0)
    assert weighted == pytest.approx((6 * la + lb) / 7, abs=1e-5)
    cfg = tt.TrialConfig(steps=1, micro_batch=1, grad_accum=2, max_attempts=1, lr=0.0)
    result = tt.train_steps(
        model,
        [p for _, p in model.named_parameters()],
        features,
        [[[0], [1]]],
        cfg,
        dtype=f32,
        device=cpu,
        pad_id=0,
        eval_features=features,
        log=ListLog(),
    )
    # micro-batch 평균을 똑같이 더했다면 (la + lb) / 2가 된다
    assert result["train"][0]["train_loss"] == pytest.approx(weighted, abs=1e-5)
    assert result["train"][0]["answer_tokens"] == 7


def test_train_steps_counts_updates_and_logs_losses_on_cpu():
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    model = tiny_llama(torch, transformers)
    rng = random.Random(0)
    features = []
    for i in range(8):
        ids = [rng.randrange(2, 40) for _ in range(5 + i % 3)]
        labels = [tt.IGNORE_INDEX] * 2 + ids[2:]
        features.append({"id": f"f{i}", "input_ids": ids, "labels": labels, "n_prompt": 2})
    cfg = tt.TrialConfig(
        steps=3, micro_batch=2, grad_accum=2, max_attempts=6, eval_every=2, lr=1e-2
    )
    plan = tt.plan_batches(len(features), cfg.micro_batch, cfg.grad_accum, cfg.max_attempts, 0)
    named = list(model.named_parameters())
    before = tt.snapshot(named)
    log = ListLog()
    result = tt.train_steps(
        model,
        [p for _, p in named],
        features,
        plan,
        cfg,
        dtype=torch.float32,
        device=torch.device("cpu"),
        pad_id=0,
        eval_features=features[:4],
        log=log,
    )
    assert (result["updates"], result["attempts"], result["skipped"]) == (3, 3, 0)
    assert result["plan_exhausted"] is False
    assert [e["update"] for e in result["eval"]] == [0, 2, 3]
    assert all(math.isfinite(e["train_loss"]) for e in result["train"])
    assert [e["event"] for e in log.events].count("train") == 3
    detail, _ = tt.lora_change(before, tt.snapshot(named))
    assert detail["changed"] > 0
    assert model.training  # 검증 손실을 잰 뒤 학습 모드로 돌아온다
