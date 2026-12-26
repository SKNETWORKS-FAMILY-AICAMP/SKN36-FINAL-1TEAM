"""sLLM 서버 보강(12/25 아키텍처): 인증 키 · JSON 1회 복구 · 전체 기한.

실제 모델 없이 가짜 백엔드 · 가짜 시계로 시험한다. 서버 시험은 빈 포트(0)에 띄운다.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from sllm import backends
from sllm import server as srv
from sllm.backends import (
    INPUT_TOO_LONG,
    BackendError,
    Deadline,
    Generation,
    HFBackend,
    HFConfig,
    RemoteBackend,
    RemoteConfig,
)
from sllm.generate import run
from sllm.prompts import (
    PROMPT_VERSION,
    REPAIR_MAX_PROBLEM_CHARS,
    REPAIR_MAX_PROBLEMS,
    REPAIR_VERSION,
    build_messages,
    build_repair_messages,
    messages_digest,
    repair_instruction,
)
from sllm.schema import (
    CONTENT,
    FORMAT,
    RESPONSE_KEYS,
    UNDERSTAND,
    VALUE,
    SllmError,
    adapt_context,
    understanding_problems,
    validate_understanding,
)

KEY = "S3cr3t-test-key-0123456789abcdef"  # 시험용 키. 어디에도 새어 나오면 안 된다
CANDIDATES = [
    {"ingredient_id": "ING-1", "name": "성분A"},
    {"ingredient_id": "ING-2", "name": "성분B"},
]
CONTEXT = {
    "project": {"market_country": "US", "product_type": "세럼"},
    "ingredient_candidates": CANDIDATES,
    "recent_ingredients": [],
}
ALLOWED = ["ING-1", "ING-2"]
FACTS = {
    "items": [{"fact_id": "F-1", "kind": "ingredient_property", "value": "보습", "source_ids": []}]
}
GOOD = {
    "intent": "ingredient_info",
    "ingredient_ids": ["ING-1"],
    "country": "US",
    "concentrations": [{"ingredient_id": "ING-1", "value": 2, "unit": "%"}],
    "needs_clarification": False,
    "clarifying_question": None,
}
REPAIR_SNAPSHOT_SHA = (
    "6216cb868af85dd6575a9833af61180224fe27f177722eb0e497b2daa6567fa2"  # prompt-v3 + repair-v1
)
QUESTION = "비밀질문-XYZ 성분A 넣어도 돼?"  # 로그에 나오면 안 되는 질문


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Scripted:
    """정해진 답을 차례로 돌려주는 가짜 모델. 받은 messages · deadline을 기록한다.

    답 항목: 문자열 / (문자열, 종료 사유) / 예외. step(deadline)은 생성 중 일을 흉내 낸다.
    """

    def __init__(self, answers, step=None, name="scripted", mode="base"):
        self.answers = list(answers)
        self.step = step
        self.name, self.mode = name, mode
        self.calls: list[dict] = []

    def generate(self, task, messages, ctx, items, *, deadline=None):
        self.calls.append({"task": task, "messages": messages, "deadline": deadline})
        if self.step:
            self.step(deadline)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text, finish = answer if isinstance(answer, tuple) else (answer, "stop")
        return Generation(text=text, finish_reason=finish, model="scripted", revision=None)


def uq(backend, **kwargs):
    return run(UNDERSTAND, QUESTION, context=CONTEXT, backend=backend, **kwargs)


def error_of(fn) -> SllmError:
    with pytest.raises(SllmError) as info:
        fn()
    return info.value


# --- 형식 · 값 · 내용 분류 ----------------------------------------------------


def conc(value=2, unit="%"):
    return {"ingredient_id": "ING-1", "value": value, "unit": unit}


@pytest.mark.parametrize(
    ("bad", "kind"),
    [
        ([], FORMAT),
        ({**GOOD, "reason": "x"}, FORMAT),
        ({k: v for k, v in GOOD.items() if k != "country"}, FORMAT),
        ({**GOOD, "intent": 3}, FORMAT),
        ({**GOOD, "ingredient_ids": "ING-1"}, FORMAT),
        ({**GOOD, "country": 3}, FORMAT),
        ({**GOOD, "needs_clarification": "false"}, FORMAT),
        ({**GOOD, "clarifying_question": 3}, FORMAT),
        (
            {**GOOD, "concentrations": [{"ingredient_id": "ING-1", "value": "2", "unit": "%"}]},
            FORMAT,
        ),
        ({**GOOD, "intent": "buy"}, VALUE),
        ({**GOOD, "country": "USA"}, VALUE),
        (
            {**GOOD, "concentrations": [{"ingredient_id": "ING-1", "value": 101, "unit": "%"}]},
            VALUE,
        ),
        ({**GOOD, "concentrations": [{"ingredient_id": "ING-1", "value": 2, "unit": "mg"}]}, VALUE),
        ({**GOOD, "ingredient_ids": ["ING-404"], "concentrations": []}, CONTENT),
        ({**GOOD, "ingredient_ids": ["ING-1", "ING-1"]}, CONTENT),
        ({**GOOD, "needs_clarification": True, "clarifying_question": None}, CONTENT),
    ],
)
def test_problem_kinds(bad, kind):
    found = understanding_problems(bad, ALLOWED)
    assert {k for k, _, _ in found} == {kind}
    assert validate_understanding(bad, ALLOWED) == [msg for _, _, msg in found]


def test_good_has_no_problems():
    assert understanding_problems(GOOD, ALLOWED) == []


# --- JSON 1회 복구 ------------------------------------------------------------


def test_json_parse_failure_is_repaired_once():
    backend = Scripted(["{intent: 틀린 JSON", json.dumps(GOOD)])
    rec = uq(backend, repair=True)
    assert rec.response["data"] == GOOD and len(backend.calls) == 2
    # 응답에는 복구 정보를 넣지 않는다. prompt_version은 처음 프롬프트 버전 그대로
    assert set(rec.response) == {*RESPONSE_KEYS, "prompt_version"}
    assert rec.response["prompt_version"] == PROMPT_VERSION
    assert rec.repair_version == REPAIR_VERSION == "repair-v1"
    assert rec.repair_attempted and rec.repair_result == "ok"
    assert rec.repair_check == "unverifiable"  # 처음 답을 읽지 못해 값 보존은 확인 못 함
    assert rec.first_error_code == "json_parse" and rec.error_code is None
    assert rec.raw_text == "{intent: 틀린 JSON" and rec.repair_raw_text == json.dumps(GOOD)
    first, second = backend.calls[0]["messages"], backend.calls[1]["messages"]
    assert second[: len(first)] == first
    assert second[len(first)] == {"role": "assistant", "content": "{intent: 틀린 JSON"}
    instruction = second[-1]["content"]
    assert second[-1]["role"] == "user" and "형식 검사를 통과하지 못했습니다" in instruction
    assert "줄 1" in instruction and QUESTION not in instruction
    assert rec.repair_messages_sha == messages_digest(second)


def test_extra_key_is_repaired_and_values_preserved():
    backend = Scripted([json.dumps({**GOOD, "reason": "설명"}), json.dumps(GOOD)])
    rec = uq(backend, repair=True)
    assert rec.repair_result == "ok" and rec.repair_check == "preserved"
    assert rec.repair_new_fields == []


def test_missing_key_is_filled_and_recorded():
    missing = {k: v for k, v in GOOD.items() if k != "clarifying_question"}
    rec = uq(Scripted([json.dumps(missing), json.dumps(GOOD)]), repair=True)
    assert rec.repair_result == "ok" and rec.repair_new_fields == ["clarifying_question"]


def test_repair_that_changes_a_valid_value_fails():
    backend = Scripted([json.dumps({**GOOD, "reason": "x"}), json.dumps({**GOOD, "country": "JP"})])
    err = error_of(lambda: uq(backend, repair=True))
    assert err.code == "schema_validation" and err.http_status == 502
    assert err.run.repair_result == "changed_value" and "country" in err.problems[0]


def test_repair_failure_returns_502_after_exactly_two_calls():
    backend = Scripted(["틀림", "또 틀림"])
    err = error_of(lambda: uq(backend, repair=True))
    assert err.code == "json_parse" and err.http_status == 502 and len(backend.calls) == 2
    assert err.run.repair_result == "failed" and err.run.first_error_code == "json_parse"
    assert err.run.raw_text == "틀림" and err.run.repair_raw_text == "또 틀림"


@pytest.mark.parametrize(
    "bad",
    [
        {**GOOD, "ingredient_ids": ["ING-404"], "concentrations": []},  # 내용만
        {**GOOD, "reason": "x", "ingredient_ids": ["ING-404"], "concentrations": []},  # 섞임
        {**GOOD, "intent": "buy"},  # 값
        {**GOOD, "reason": "x", "country": "USA"},  # 형식 + 값
    ],
)
def test_value_or_content_problems_are_not_repaired(bad):
    backend = Scripted([json.dumps(bad), json.dumps(GOOD)])
    err = error_of(lambda: uq(backend, repair=True))
    assert err.code == "schema_validation" and len(backend.calls) == 1
    assert err.run.repair_attempted is False and err.run.repair_result is None


def test_generation_citation_errors_are_not_repaired():
    backend = Scripted(["답 [F-404]", "답 [F-1]"])
    err = error_of(
        lambda: run("ingredient_consult", "q", facts=FACTS, backend=backend, repair=True)
    )
    assert err.code == "unknown_citation" and len(backend.calls) == 1


@pytest.mark.parametrize(
    ("answer", "code"), [("", "empty_output"), (('{"intent"', "length"), "incomplete_output")]
)
def test_empty_or_cut_output_is_not_repaired(answer, code):
    backend = Scripted([answer, json.dumps(GOOD)])
    assert error_of(lambda: uq(backend, repair=True)).code == code
    assert len(backend.calls) == 1


def test_repair_is_off_by_default():
    backend = Scripted(["틀림", json.dumps(GOOD)])
    err = error_of(lambda: uq(backend))
    assert err.code == "json_parse" and len(backend.calls) == 1
    assert err.run.repair_version is None and err.run.repair_result is None


def test_too_long_repair_input_keeps_first_error():
    backend = Scripted(["틀림", BackendError(INPUT_TOO_LONG, "5000 > 4096")])
    err = error_of(lambda: uq(backend, repair=True))
    assert err.code == "json_parse" and err.http_status == 502  # 422로 바뀌지 않는다
    assert err.run.repair_result == "skipped_too_long"


def test_repair_messages_are_fixed_and_backend_independent():
    ctx = adapt_context(CONTEXT)
    messages = build_messages(UNDERSTAND, "질문", context=ctx)
    repaired = build_repair_messages(messages, "틀림", ["문제 하나"])
    assert messages_digest(repaired) == REPAIR_SNAPSHOT_SHA  # 바뀌면 repair-v2로 올린다
    assert repair_instruction(["문제 하나"]) == (
        "앞 답은 형식 검사를 통과하지 못했습니다.\n"
        "문제:\n· 문제 하나\n\n"
        "같은 답을 JSON 객체 하나로만 다시 쓰세요. 설명 문장과 코드 블록 없이 JSON만 씁니다.\n"
        "키는 intent, ingredient_ids, country, concentrations, needs_clarification, "
        "clarifying_question 6개만 씁니다.\n"
        "형식만 고칩니다. 앞 답에 이미 있는 값은 바꾸지 않고, "
        "앞 답에 없던 내용을 새로 만들지 않습니다."
    )
    shas = set()
    for name, mode in [("hf", "base"), ("remote", "base"), ("hf", "finetuned")]:
        rec = uq(Scripted(["틀림", json.dumps(GOOD)], name=name, mode=mode), repair=True)
        shas.add(rec.repair_messages_sha)
    assert len(shas) == 1


def test_repair_instruction_limits_problem_lines():
    text = repair_instruction(["가" * 500] * 9)
    lines = [line for line in text.splitlines() if line.startswith("· ")]
    assert len(lines) == REPAIR_MAX_PROBLEMS
    assert all(len(line) == REPAIR_MAX_PROBLEM_CHARS + 2 for line in lines)


# --- 기한 (가짜 시계) ---------------------------------------------------------


def advance(clock, seconds):
    def step(deadline):
        clock.now += seconds

    return step


def test_first_generation_over_deadline_is_504():
    clock = FakeClock()
    backend = Scripted([json.dumps(GOOD)], step=advance(clock, 16))
    err = error_of(lambda: uq(backend, repair=True, deadline=Deadline(15, clock)))
    assert err.code == "timeout" and err.http_status == 504  # 기한 뒤 정상 답도 버린다


def test_late_success_on_generation_task_is_504():
    clock = FakeClock()
    backend = Scripted(["답 [F-1]"], step=advance(clock, 15.01))
    err = error_of(
        lambda: run(
            "ingredient_consult", "q", facts=FACTS, backend=backend, deadline=Deadline(15, clock)
        )
    )
    assert err.code == "timeout"


def test_time_finish_reason_is_timeout_only_with_deadline():
    clock = FakeClock()
    cut = ('{"intent"', "time")
    assert error_of(lambda: uq(Scripted([cut]), deadline=Deadline(15, clock))).code == "timeout"
    assert error_of(lambda: uq(Scripted([cut]))).code == "incomplete_output"


def test_short_remaining_time_skips_repair():
    clock = FakeClock()
    backend = Scripted(["틀림", json.dumps(GOOD)], step=advance(clock, 13))  # 남은 2초 < 3초
    err = error_of(lambda: uq(backend, repair=True, deadline=Deadline(15, clock)))
    assert err.code == "json_parse" and err.http_status == 502 and len(backend.calls) == 1
    assert err.run.repair_result == "skipped_time" and err.run.repair_attempted is False


def test_expired_deadline_does_not_call_backend():
    clock = FakeClock()
    backend = Scripted([json.dumps(GOOD)])
    err = error_of(lambda: uq(backend, deadline=Deadline(0, clock)))
    assert err.code == "timeout" and backend.calls == [] and err.run.model_invoked is False


def test_deadline_is_passed_to_backend_only_when_given():
    clock = FakeClock()
    deadline = Deadline(15, clock)
    backend = Scripted([json.dumps(GOOD), json.dumps(GOOD)])
    uq(backend, deadline=deadline)
    uq(backend)
    assert backend.calls[0]["deadline"] is deadline and backend.calls[1]["deadline"] is None


# --- hf · remote 백엔드의 기한 ------------------------------------------------


class FakeInputs(dict):
    def to(self, device):
        return self


class FakeTokenizer:
    eos_token_id = 99

    def apply_chat_template(self, messages, **kwargs):
        return "prompt"

    def __call__(self, prompt, return_tensors):
        return FakeInputs(input_ids=SimpleNamespace(shape=(1, 3)))

    def decode(self, ids, skip_special_tokens):
        return json.dumps(GOOD)


class Row(list):
    def __getitem__(self, index):
        item = list.__getitem__(self, index)
        return Row(item) if isinstance(index, slice) else item

    def tolist(self):
        return list(self)


class TimedHF(HFBackend):
    def __init__(self):
        model = SimpleNamespace(generation_config=SimpleNamespace(eos_token_id=[99]))
        super().__init__(HFConfig(), loader=lambda cfg: (FakeTokenizer(), model))
        self.max_times: list[float] = []

    def _call_model(self, model, inputs, max_time=None):
        self.max_times.append(max_time)
        return [Row([0, 0, 0, 5, 99])]  # 입력 3토큰 + 생성 [5, eos]


@pytest.fixture(autouse=True)
def clear_hf_cache():
    backends._HF_CACHE.clear()
    yield
    backends._HF_CACHE.clear()


def test_hf_max_time_is_remaining_time():
    clock = FakeClock()
    deadline = Deadline(15, clock)
    clock.now += 8
    backend = TimedHF()
    backend.generate(UNDERSTAND, [], deadline=deadline)
    backend.generate(UNDERSTAND, [])
    assert backend.max_times == [pytest.approx(7.0), 300.0]  # 기한 없으면 설정값


def test_hf_lock_wait_counts_toward_deadline():
    backend = TimedHF()
    backend.preload()
    backends._GENERATE_LOCK.acquire()  # 다른 요청이 생성 중인 상황
    try:
        start = time.monotonic()
        err = error_of(lambda: uq(backend, deadline=Deadline(0.3)))
        assert err.code == "timeout" and err.http_status == 504
        assert time.monotonic() - start < 2
    finally:
        backends._GENERATE_LOCK.release()
    assert backend.max_times == []  # 모델은 부르지 않았다


def test_remote_timeout_is_remaining_time():
    clock = FakeClock()
    seen = []

    def opener(request, timeout):
        seen.append(timeout)
        raise TimeoutError

    backend = RemoteBackend(RemoteConfig(base_url="http://x/v1", model="m"), opener=opener)
    deadline = Deadline(15, clock)
    clock.now += 5
    with pytest.raises(BackendError):
        backend.generate(UNDERSTAND, [], deadline=deadline)
    assert seen == [pytest.approx(10.0)]
    clock.now += 11
    with pytest.raises(BackendError) as info:
        backend.generate(UNDERSTAND, [], deadline=deadline)
    assert info.value.code == "timeout" and len(seen) == 1  # 기한이 지나면 부르지 않는다


# --- 서버: 인증 ---------------------------------------------------------------


@contextmanager
def live(backend="mock", api_key=KEY, **kwargs):
    server = srv.make_server("127.0.0.1", 0, backend, api_key=api_key, **kwargs)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def call(url, body=None, auth=f"Bearer {KEY}", method=None, timeout=10):
    """(상태, 헤더, 본문 JSON). HTTP 오류도 같은 모양으로 돌려준다."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if auth is not None:
        headers["Authorization"] = auth
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), json.loads(exc.read())


UQ_BODY = {"task": UNDERSTAND, "question": QUESTION, "context": CONTEXT}


def test_correct_key_passes():
    with live() as (_, base):
        status, _, body = call(base + "/generate", UQ_BODY)
        assert status == 200 and set(body) == set(RESPONSE_KEYS)
        status, _, _ = call(base + "/generate", UQ_BODY, auth=f"bearer {KEY}")
        assert status == 200  # scheme 대소문자는 가리지 않는다


@pytest.mark.parametrize(
    "auth", [None, "Bearer wrong-key-0000000000000000", f"Basic {KEY}", KEY, ""]
)
def test_missing_or_wrong_key_is_401_without_calling_backend(auth):
    backend = Scripted([json.dumps(GOOD)])
    with live(backend) as (_, base):
        status, headers, body = call(base + "/generate", UQ_BODY, auth=auth)
    assert status == 401 and body == {"error": {"code": "unauthorized", "message": "인증 실패"}}
    assert headers["WWW-Authenticate"] == "Bearer" and headers["Connection"] == "close"
    assert backend.calls == []


def test_health_is_public_but_minimal():
    with live() as (_, base):
        assert call(base + "/health", auth=None)[2] == {"status": "ok"}
        assert call(base + "/health", auth="Bearer wrong")[2] == {"status": "ok"}
        full = call(base + "/health")[2]
        assert full == {"status": "ok", "backend": "mock", "mode": "mock"}
        assert call(base + "/other", auth=None)[0] == 401
        assert call(base + "/other")[0] == 404


def test_no_auth_is_only_for_loopback(monkeypatch):
    assert srv.is_loopback("127.0.0.1") and srv.is_loopback("::1")
    assert not srv.is_loopback("0.0.0.0") and not srv.is_loopback("10.0.0.1")
    assert not srv.is_loopback("localhost")  # 이름이 아니라 실제로 묶인 주소로 판단한다
    with live(api_key=None) as (server, base):
        assert call(base + "/generate", UQ_BODY, auth=None)[0] == 200
    # 실제로 묶인 주소(server_address)를 본다: 루프백이 아니면 거부
    monkeypatch.setattr(srv, "is_loopback", lambda address: False)
    with pytest.raises(ValueError, match="루프백"):
        srv.make_server("127.0.0.1", 0, "mock", api_key=None)


@pytest.mark.parametrize("key", ["short-key", "has space in the key 12345"])
def test_weak_key_is_rejected_without_echoing_it(key):
    with pytest.raises(ValueError) as info:
        srv.make_server("127.0.0.1", 0, "mock", api_key=key)
    assert key not in str(info.value)


def test_main_refuses_to_start_without_key(monkeypatch, capsys):
    monkeypatch.delenv(srv.KEY_ENV, raising=False)
    with pytest.raises(SystemExit) as info:
        srv.main(["--backend", "mock", "--port", "0"])
    assert info.value.code == 2 and srv.KEY_ENV in capsys.readouterr().err
    monkeypatch.setenv(srv.KEY_ENV, "short")
    with pytest.raises(SystemExit):
        srv.main(["--backend", "mock", "--port", "0"])
    assert "short" not in capsys.readouterr().err.replace("너무 짧", "")


def test_main_refuses_no_auth_on_public_address(monkeypatch):
    monkeypatch.delenv(srv.KEY_ENV, raising=False)
    monkeypatch.setattr(srv, "is_loopback", lambda address: False)
    with pytest.raises(SystemExit) as info:
        srv.main(["--backend", "mock", "--port", "0", "--allow-no-auth"])
    assert info.value.code == 2


def test_key_never_leaks(capsys):
    backend = Scripted(["틀림", json.dumps(GOOD), "틀림", "또 틀림"])
    seen = []
    with live(backend) as (server, base):
        seen.append(repr(vars(server.RequestHandlerClass)))
        seen.append(repr(server))
        for auth in [f"Bearer {KEY}", f"Bearer {KEY}x", None]:
            status, headers, body = call(base + "/generate", UQ_BODY, auth=auth)
            seen += [json.dumps(body, ensure_ascii=False), json.dumps(headers)]
        status, headers, body = call(base + "/generate", UQ_BODY)  # 복구도 실패 → 502
        assert status == 502
        seen += [json.dumps(body, ensure_ascii=False), json.dumps(headers)]
        seen.append(json.dumps(call(base + "/health")[2]))
    with pytest.raises(ValueError) as info:
        srv.check_key(KEY[:10])
    seen.append(str(info.value))
    logs = capsys.readouterr()
    seen += [logs.out, logs.err]
    assert all(KEY not in text and KEY[:12] not in text for text in seen)
    assert QUESTION not in logs.err  # 질문도 로그에 남지 않는다
    assert "repair=ok" in logs.err and "repair=failed" in logs.err


# --- 서버: 복구와 기한 ----------------------------------------------------------


def test_repair_over_http_keeps_six_keys():
    backend = Scripted(["```json\n{틀림\n```", json.dumps(GOOD)])
    with live(backend) as (_, base):
        status, _, body = call(base + "/generate", UQ_BODY)
    assert status == 200 and set(body) == {*RESPONSE_KEYS, "prompt_version"}
    assert body["data"] == GOOD and len(backend.calls) == 2


class Blocking:
    """release()될 때까지 생성이 끝나지 않는 가짜 모델(멈출 수 없는 계산 흉내)."""

    name, mode = "blocking", "base"

    def __init__(self):
        self.gate = threading.Event()
        self.started = 0

    def generate(self, task, messages, ctx, items, *, deadline=None):
        self.started += 1
        self.gate.wait(timeout=10)
        return Generation(text=json.dumps(GOOD), finish_reason="stop", model="b", revision=None)


def wait_until(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_unfinished_work_returns_504_holds_slot_and_late_result_is_dropped():
    backend = Blocking()
    with live(backend, deadline_sec=0.5, max_waiting=0) as (server, base):
        start = time.monotonic()
        status, _, body = call(base + "/generate", UQ_BODY)
        assert status == 504 and body["error"]["code"] == "timeout"
        assert time.monotonic() - start < 2  # 계산이 안 끝나도 기한 안에 답한다
        assert server.gate.in_flight == 1  # 끝나지 않은 작업은 자리를 차지한다
        status, _, body = call(base + "/generate", UQ_BODY)
        assert status == 503 and body["error"]["code"] == "busy"
        backend.gate.set()  # 늦게 끝난 결과는 아무에게도 보내지 않는다
        assert wait_until(lambda: server.gate.in_flight == 0)
        assert call(base + "/generate", UQ_BODY)[0] == 200


def test_queue_wait_counts_and_budgets_are_per_request():
    def slow(deadline):
        time.sleep(0.6)

    backend = Scripted([json.dumps(GOOD)] * 4, step=slow)
    with live(backend, deadline_sec=1.0, max_waiting=1) as (_, base):
        # 차례대로 보내면 요청마다 1초 예산을 새로 받는다
        assert call(base + "/generate", UQ_BODY)[0] == 200
        assert call(base + "/generate", UQ_BODY)[0] == 200
        # 동시에 보내면 두 번째는 0.6초 기다린 뒤 0.6초 생성 → 1초를 넘어 504
        results = []
        threads = [
            threading.Thread(target=lambda: results.append(call(base + "/generate", UQ_BODY)[0]))
            for _ in range(2)
        ]
        for t in threads:
            t.start()
            time.sleep(0.05)
        for t in threads:
            t.join(timeout=10)
    assert sorted(results) == [200, 504]


def test_slow_body_stops_at_deadline_not_socket_limit():
    with live(deadline_sec=0.5) as (server, _):
        port = server.server_address[1]
        sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        head = (
            "POST /generate HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n"
            f"Authorization: Bearer {KEY}\r\n\r\n"
        )
        start = time.monotonic()
        sock.sendall(head.encode() + b'{"task"')  # 나머지를 보내지 않는다
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
        sock.close()
    assert int(data.split(b" ", 2)[1]) == 408
    assert time.monotonic() - start < 5  # 30초 소켓 제한이 아니라 기한에서 끊는다
