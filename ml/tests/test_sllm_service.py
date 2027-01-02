"""sLLM 호출 모듈(service). 가짜 요청과 가짜 vLLM 응답만 쓴다(실제 카드 · 어댑터 · 키 없음)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import subprocess
import sys
import threading
import urllib.error
from pathlib import Path

import pytest

from sllm import service as svc
from sllm.schema import (
    HELD,
    HELD_TEXT_EXPLAIN,
    HELD_TEXT_UNDERSTAND,
    INSUFFICIENT,
    INSUFFICIENT_TEXTS,
    RESPONSE_KEYS,
    SllmError,
)

FAKE_KEY = "test-key-not-real"
ENV = {
    "SLLM_BASE_URL": "http://fake-vllm.invalid/v1/",
    "SLLM_API_KEY": FAKE_KEY,
    "SLLM_UNDERSTAND_ADAPTER_VERSION": "fake-understand-v0",
    "SLLM_EXPLAIN_ADAPTER_VERSION": "fake-explain-v0",
}
MODEL_SENTENCE = "가짜 모델이 쓴 문장"


def card(name: str) -> str:
    return (
        f"{name} 관련 논문 정리: 시험 대상: 사람(가짜 대상 10명) / 농도 · 제형: 1% 크림 / "
        "기간: 4주 / 결과: 가짜 점수가 개선됨 / 결과 방향: 좋아짐 / 효능 분류: 보습"
    )


def consult(name: str = "가짜성분A", fact_id: str = "A1", **over) -> dict:
    req = {
        "task": "ingredient_consult",
        "question": f"{name} 보습",
        "context": {
            "project": {"market_country": "US", "product_type": "serum"},
            "ingredient_candidates": [{"ingredient_id": "FC-ING-900001", "name": name}],
            "recent_ingredients": [],
        },
        "facts": {
            "items": [
                {
                    "fact_id": fact_id,
                    "kind": "literature",
                    "value": card(name),
                    "source_ids": ["fake-paper-1"],
                }
            ]
        },
    }
    req.update(over)
    return req


def understand(question: str = "가짜성분A 미국 세럼에 넣어도 돼?") -> dict:
    return {
        "task": "understand_question",
        "question": question,
        "context": {
            "project": {"market_country": "US", "product_type": "serum"},
            "ingredient_candidates": [{"ingredient_id": "FC-ING-900001", "name": "가짜성분A"}],
            "recent_ingredients": [],
        },
        "facts": None,
    }


def data_of(body: dict) -> dict:
    """가짜 vLLM이 받은 메시지에서 <data> 블록을 읽는다."""
    user = body["messages"][-1]["content"]
    return json.loads(user.split("<data>\n", 1)[1].rsplit("\n</data>", 1)[0])


class FakeVllm:
    """OpenAI 호환 /chat/completions 흉내. 받은 요청을 기록하고 모델 이름에 맞는 답을 낸다."""

    def __init__(self, answer=None, finish_reason: str = "stop", barrier=None, on_call=None):
        self.answer = answer  # (model, body) -> 답 문자열. None이면 기본 답
        self.finish_reason = finish_reason
        self.barrier = barrier
        self.on_call = on_call
        self.calls: list[dict] = []
        self.lock = threading.Lock()

    def __call__(self, request, timeout=None):
        body = json.loads(request.data)
        with self.lock:
            self.calls.append(
                {
                    "url": request.full_url,
                    "headers": dict(request.header_items()),
                    "body": body,
                    "timeout": timeout,
                }
            )
        if self.on_call is not None:
            self.on_call(body)
        if self.barrier is not None:  # 동시 시험: 두 요청이 모두 도착할 때까지 기다린다
            self.barrier.wait()
        text = (self.answer or default_answer)(body["model"], body)
        payload = {
            "model": body["model"],
            "choices": [{"message": {"content": text}, "finish_reason": self.finish_reason}],
        }
        return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def default_answer(model: str, body: dict) -> str:
    data = data_of(body)
    if model == svc.UNDERSTAND_MODEL:
        ids = [c["ingredient_id"] for c in data["ingredient_candidates"]][:1]
        return json.dumps(
            {
                "intent": "ingredient_info",
                "ingredient_ids": ids,
                "country": data["project"]["market_country"],
                "concentrations": [],
                "needs_clarification": False,
                "clarifying_question": None,
            }
        )
    fact = data["citable_fact_ids"][0]
    return f"{model} {MODEL_SENTENCE} [{fact}]"


def make(fake: FakeVllm, **kw) -> svc.SllmService:
    return svc.SllmService(svc.ServiceConfig.from_env(ENV), opener=fake, **kw)


# --- 정상 ------------------------------------------------------------------


def test_understand_uses_understand_adapter_and_six_keys():
    fake = FakeVllm()
    out = make(fake).call(understand())
    assert tuple(out)[:6] == RESPONSE_KEYS
    assert out["model"] == "fitch-understand" and out["mode"] == "finetuned"
    assert out["adapter_version"] == "fake-understand-v0"
    assert out["prompt_version"] == "prompt-v5"
    assert out["text"] is None and out["data"]["ingredient_ids"] == ["FC-ING-900001"]
    (call,) = fake.calls
    assert call["body"]["model"] == "fitch-understand"
    # dev2 제품 코드 serum → 학습한 한국어 세럼이 모델 입력에 들어간다
    assert data_of(call["body"])["project"]["product_type"] == "세럼"


def test_consult_uses_explain_adapter_and_request_shape():
    fake = FakeVllm()
    out = make(fake).call(consult())
    assert out["model"] == "fitch-explain" and out["adapter_version"] == "fake-explain-v0"
    assert out["data"] == {"status": "ok", "used_fact_ids": ["A1"]}
    (call,) = fake.calls
    assert call["url"] == "http://fake-vllm.invalid/v1/chat/completions"
    body = call["body"]
    assert body["model"] == "fitch-explain"
    assert body["temperature"] == 0 and body["max_tokens"] == 512
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert call["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"
    assert data_of(body)["citable_fact_ids"] == ["A1"]  # prompt-v5 입력 모양
    assert FAKE_KEY not in json.dumps(out, ensure_ascii=False)


@pytest.mark.parametrize("task", ["ingredient_consult", "combination_explain", "experiment_note"])
def test_other_tasks_route_to_explain(task):
    fake = FakeVllm()
    out = make(fake).call(consult(task=task))
    assert fake.calls[0]["body"]["model"] == "fitch-explain" and out["task"] == task


def test_env_model_names_override_defaults():
    env = {**ENV, "SLLM_UNDERSTAND_MODEL": "u-name", "SLLM_EXPLAIN_MODEL": "e-name"}
    fake = FakeVllm(answer=lambda model, body: f"답 [{data_of(body)['citable_fact_ids'][0]}]")
    out = svc.SllmService(svc.ServiceConfig.from_env(env), opener=fake).call(consult())
    assert fake.calls[0]["body"]["model"] == "e-name" and out["model"] == "e-name"


# --- 근거 없음 · 입력 오류 ----------------------------------------------------


@pytest.mark.parametrize("task", sorted(INSUFFICIENT_TEXTS))
def test_empty_items_answer_without_model(task):
    fake = FakeVllm()
    out = make(fake).call(consult(task=task, facts={"items": []}))
    assert fake.calls == []
    assert out["text"] == INSUFFICIENT_TEXTS[task]
    assert out["data"] == {"status": INSUFFICIENT, "used_fact_ids": []}
    assert out["mode"] == "finetuned" and "prompt_version" not in out  # 프롬프트를 안 만듦


def test_insufficient_texts_fixed():
    assert INSUFFICIENT_TEXTS == {
        "ingredient_consult": (
            "이 성분의 해당 효능은 아직 확인된 논문 근거를 찾지 못했어요. "
            "효과가 없다는 뜻은 아니에요."
        ),
        "combination_explain": "조합 · 규제 판정 결과를 받지 못해서 설명할 수 없어요.",
        "experiment_note": "실험 노트를 만들 자료를 받지 못했어요.",
    }


@pytest.mark.parametrize("facts", ["missing", None])
def test_missing_or_null_facts_is_invalid(facts):
    req = consult()
    if facts == "missing":
        del req["facts"]
    else:
        req["facts"] = None
    fake = FakeVllm()
    with pytest.raises(SllmError) as exc:
        make(fake).call(req)
    assert exc.value.code == "invalid_request" and fake.calls == []


def test_unknown_kind_warns_and_still_calls(caplog):
    req = consult()
    req["facts"]["items"][0]["kind"] = "paper"
    fake = FakeVllm()
    with caplog.at_level(logging.WARNING, logger="sllm.service"):
        out = make(fake).call(req)
    assert out["data"]["status"] == "ok"
    assert "학습하지 않은 kind 1건" in caplog.text
    assert "paper" not in caplog.text  # 받은 값은 로그에 남기지 않는다
    assert card("가짜성분A") not in caplog.text  # 근거 글도 남기지 않는다


def test_known_kinds_do_not_warn(caplog):
    req = consult()
    req["facts"]["items"][0]["kind"] = "regulation_result"
    with caplog.at_level(logging.WARNING, logger="sllm.service"):
        make(FakeVllm()).call(req)
    assert "kind" not in caplog.text


# --- 보류 ------------------------------------------------------------------


def assert_held(out: dict, task: str, reason: str) -> None:
    assert out["task"] == task and out["data"]["status"] == HELD
    assert out["data"]["hold_reason"] == reason
    assert out["mode"] == "finetuned" and out["prompt_version"] == "prompt-v5"
    assert MODEL_SENTENCE not in json.dumps(out, ensure_ascii=False)  # 모델 글은 넣지 않음


def test_truncated_answer_is_held_not_retried():
    fake = FakeVllm(finish_reason="length")
    out = make(fake).call(consult())
    assert_held(out, "ingredient_consult", "incomplete_output")
    assert out["text"] == HELD_TEXT_EXPLAIN and out["data"]["used_fact_ids"] == []
    assert len(fake.calls) == 1  # 다시 생성하지 않는다


@pytest.mark.parametrize(
    "answer, reason",
    [
        (lambda m, b: MODEL_SENTENCE, "citation_missing"),
        (lambda m, b: f"{MODEL_SENTENCE} [Z9]", "unknown_citation"),
        (lambda m, b: "   ", "empty_output"),
    ],
)
def test_bad_explain_answers_are_held(answer, reason):
    fake = FakeVllm(answer=answer)
    out = make(fake).call(consult())
    assert_held(out, "ingredient_consult", reason)
    assert len(fake.calls) == 1


def test_bad_understand_json_is_held_without_repair():
    fake = FakeVllm(answer=lambda m, b: f"{MODEL_SENTENCE} (JSON 아님)")
    out = make(fake).call(understand())
    assert_held(out, "understand_question", "json_parse")
    assert out["text"] == HELD_TEXT_UNDERSTAND
    assert out["adapter_version"] == "fake-understand-v0"
    assert len(fake.calls) == 1  # 형식 복구(repair) 호출 없음


# --- vLLM 오류 · 시간 -------------------------------------------------------


def test_unregistered_adapter_is_error_not_fallback():
    def opener(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url,
            404,
            "Not Found",
            {},
            io.BytesIO(b'{"error": {"code": "model_not_found"}}'),
        )

    service = svc.SllmService(svc.ServiceConfig.from_env(ENV), opener=opener)
    with pytest.raises(SllmError) as exc:
        service.call(consult())
    assert exc.value.code == "remote_error"
    assert FAKE_KEY not in str(exc.value)


def test_socket_timeout_is_timeout():
    def opener(request, timeout=None):
        raise TimeoutError("fake")

    service = svc.SllmService(svc.ServiceConfig.from_env(ENV), opener=opener)
    with pytest.raises(SllmError) as exc:
        service.call(consult())
    assert exc.value.code == "timeout"


def test_deadline_is_shorter_of_task_limit_and_caller():
    fake = FakeVllm()
    make(fake).call(consult(), deadline_sec=5)
    make(fake).call(understand(), deadline_sec=20)
    assert fake.calls[0]["timeout"] <= 5
    assert 9 < fake.calls[1]["timeout"] <= 10  # 질문 이해 상한 10초


def test_no_time_left_raises_timeout_without_call():
    fake = FakeVllm()
    with pytest.raises(SllmError) as exc:
        make(fake).call(consult(), deadline_sec=0)
    assert exc.value.code == "timeout" and fake.calls == []


def test_answer_after_deadline_is_not_returned():
    now = [0.0]
    fake = FakeVllm(on_call=lambda body: now.__setitem__(0, 31.0))  # 호출 중 31초가 지남
    service = make(fake, clock=lambda: now[0])
    with pytest.raises(SllmError) as exc:
        service.call(consult())
    assert exc.value.code == "timeout"


@pytest.mark.parametrize("code", ["json_parse", "unknown_citation", "incomplete_output"])
def test_check_failure_after_deadline_is_timeout_not_held(monkeypatch, code):
    now = [0.0]

    def slow_check(*args, **kwargs):  # 모델 답을 검사하는 사이에 기한(30초)이 지남
        now[0] = 31.0
        raise SllmError(code, "가짜 검사 실패")

    monkeypatch.setattr(svc, "run", slow_check)
    with pytest.raises(SllmError) as exc:
        make(FakeVllm(), clock=lambda: now[0]).call(consult())
    assert exc.value.code == "timeout"


def test_async_thread_wait_counts_against_deadline(monkeypatch):
    now = [0.0]
    real_to_thread = asyncio.to_thread

    async def queued_to_thread(func, *args):  # 스레드 풀에서 31초 기다린 뒤에야 시작됨
        now[0] = 31.0
        return await real_to_thread(func, *args)

    fake = FakeVllm()
    service = make(fake, clock=lambda: now[0])
    monkeypatch.setattr(svc.asyncio, "to_thread", queued_to_thread)
    with pytest.raises(SllmError) as exc:
        asyncio.run(service.acall(consult()))
    assert exc.value.code == "timeout" and fake.calls == []  # 모델을 부르지 않음


def test_async_caller_stops_waiting_after_deadline(monkeypatch):
    release = threading.Event()
    fake = FakeVllm(on_call=lambda body: release.wait(5))
    monkeypatch.setattr(svc, "CALLER_GRACE_SEC", 0.05)
    # asyncio.run은 끝날 때 남은 스레드를 기다리므로, 부르는 쪽이 먼저 포기한 뒤 스레드를 푼다
    timer = threading.Timer(0.5, release.set)
    timer.start()
    try:
        with pytest.raises(SllmError) as exc:
            asyncio.run(make(fake).acall(consult(), deadline_sec=0.2))
        assert exc.value.code == "timeout"
    finally:
        release.set()
        timer.cancel()


@pytest.mark.parametrize("bad", ["10", True, float("nan")])
def test_bad_deadline_is_invalid(bad):
    with pytest.raises(SllmError) as exc:
        make(FakeVllm()).call(consult(), deadline_sec=bad)
    assert exc.value.code == "invalid_request"


def test_concurrency_slot_wait_respects_deadline():
    entered, release = threading.Event(), threading.Event()

    def on_call(body):
        entered.set()
        release.wait(5)

    service = make(FakeVllm(on_call=on_call), max_concurrency=1)
    first = threading.Thread(target=service.call, args=(consult(),))
    first.start()
    assert entered.wait(5)
    try:
        with pytest.raises(SllmError) as exc:
            service.call(consult(name="가짜성분B", fact_id="B1"), deadline_sec=0.2)
        assert exc.value.code == "timeout"
    finally:
        release.set()
        first.join(5)


# --- 동시 호출 ----------------------------------------------------------------


def test_two_ingredients_at_once_do_not_mix():
    fake = FakeVllm(barrier=threading.Barrier(2, timeout=5))
    service = make(fake)
    reqs = {"A1": consult("가짜성분A", "A1"), "B1": consult("가짜성분B", "B1")}
    results: dict[str, dict] = {}

    def go(fid: str) -> None:
        results[fid] = service.call(reqs[fid])

    threads = [threading.Thread(target=go, args=(fid,)) for fid in reqs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(fake.calls) == 2  # 장벽을 넘었으니 두 요청이 동시에 진행 중이었다
    for fid, out in results.items():
        assert out["model"] == "fitch-explain"
        assert out["data"]["used_fact_ids"] == [fid]
        assert out["text"] == f"fitch-explain {MODEL_SENTENCE} [{fid}]"


def test_understand_and_explain_at_once_keep_their_models():
    fake = FakeVllm(barrier=threading.Barrier(2, timeout=5))
    service = make(fake)

    async def both():
        return await asyncio.gather(service.acall(understand()), service.acall(consult()))

    u, e = asyncio.run(both())
    assert u["model"] == "fitch-understand" and u["adapter_version"] == "fake-understand-v0"
    assert e["model"] == "fitch-explain" and e["adapter_version"] == "fake-explain-v0"
    assert sorted(c["body"]["model"] for c in fake.calls) == ["fitch-explain", "fitch-understand"]
    assert service.backend("understand_question").config.model == "fitch-understand"
    assert service.backend("experiment_note").config.model == "fitch-explain"


# --- 설정 ------------------------------------------------------------------


def test_config_from_env_defaults_and_repr_hides_key():
    cfg = svc.ServiceConfig.from_env(ENV)
    assert cfg.base_url == "http://fake-vllm.invalid/v1"
    assert (cfg.understand.model, cfg.explain.model) == ("fitch-understand", "fitch-explain")
    assert (cfg.understand.timeout_sec, cfg.explain.timeout_sec) == (10.0, 30.0)
    assert FAKE_KEY not in repr(cfg)
    assert FAKE_KEY not in repr(make(FakeVllm()).backend("ingredient_consult").config)


def test_config_missing_names_only():
    with pytest.raises(ValueError) as exc:
        svc.ServiceConfig.from_env({"SLLM_API_KEY": FAKE_KEY})
    msg = str(exc.value)
    assert "SLLM_BASE_URL" in msg and "SLLM_EXPLAIN_ADAPTER_VERSION" in msg
    assert "SLLM_API_KEY" not in msg and FAKE_KEY not in msg


@pytest.mark.parametrize("value", ["abc", "0", "-1", "nan"])
def test_config_bad_timeout(value):
    with pytest.raises(ValueError):
        svc.ServiceConfig.from_env({**ENV, "SLLM_EXPLAIN_TIMEOUT_SEC": value})


def test_module_functions_use_env(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(svc, "_default", None)
    service = svc.default_service()
    assert service is svc.default_service()
    fake = FakeVllm()
    for backend in service._backends.values():
        backend.opener = fake
    assert svc.call_sllm(consult())["data"]["status"] == "ok"
    assert asyncio.run(svc.acall_sllm(understand()))["model"] == "fitch-understand"
    monkeypatch.setattr(svc, "_default", None)


def test_service_imports_without_torch():
    code = (
        "import sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['transformers'] = None\n"
        "import sllm.service\n"
        "print('ok')\n"
    )
    ml_dir = Path(svc.__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ml_dir, capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"
