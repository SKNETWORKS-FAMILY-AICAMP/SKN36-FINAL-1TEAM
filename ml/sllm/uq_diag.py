"""질문 이해 확대 진단 uq-diag-v1 (학습 없음 · 가짜 자료 · dev2 요청 모양, 2027-01-01).

main-v0.3 diag3에서 질문 이해 나라 오류(u3 → DE)와 probe 00007 의도 오류가 나와서 문항을 늘려 본다.
- 48건 = 6묶음 × 8: 질문에 나라 없음(N) · 질문에 프로젝트와 다른 나라(Q) · 조합(C) · 규제(R) ·
  함량(P) · 후보에 없는 성분(U). 성분 이름 · 번호는 모두 가짜(FC-ING-95xxxx ~ 96xxxx).
  숫자가 한두 자리만 다른 후보를 일부러 섞는다.
- 기대값(의도 · 성분 번호 · 나라 · 함량 · 되묻기)은 실행 전에 expected.json으로 고정하고 해시를
  manifest에 남긴다. expected는 pod에 올리지 않는다(생성에 필요 없음).
- 나라 규칙은 프롬프트 그대로: 질문의 나라, 없으면 project의 market_country.
- 되묻기: 후보 · 최근 성분에 없는 성분이 있으면 true(그때 되묻는 문장이 있어야 함), 아니면 false.
- 비교 상태: 2차 1 epoch(v2_ep1) · 3차 1 epoch(v3_ep1) · 3차 2 epoch(v3_ep2).
  생성 설정은 main-v0.2와
  같다(greedy · thinking off · 512). 학습 전은 이번에 돌리지 않는다.
- 개발 진단 표본이다. 서비스 전체 성능으로 일반화하지 않는다.

명령 (ml 폴더에서):
    python -m sllm.uq_diag build --v02-run <main-v0.2 결과> --v03-run <main-v0.3 결과> \
        --train <train.jsonl> [--train ...]
    python -m sllm.uq_diag bundle --v02-run ... --v03-run ...
    (pod) bash run_uq_diag.sh
    python -m sllm.uq_diag report --run <결과 폴더>
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import card_shape as cs
from sllm import dev2_adapter as da
from sllm import real_c_rerun as rc
from sllm import real_d_diag3 as rd3
from sllm import real_f_rerun as rf
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm.prompts import PROMPT_V5, messages_digest
from sllm.schema import UNDERSTAND

VERSION = "uq-diag-v1"
EXPECT_VERSION = "uq-diag-expect-20270101"
STATES = ("v2_ep1", "v3_ep1", "v3_ep2")
STATE_KO = {"v2_ep1": "2차 1 epoch", "v3_ep1": "3차 1 epoch", "v3_ep2": "3차 2 epoch"}
ADAPTER_DIRS = {"v2_ep1": "adapter_ep1_step270", "v3_ep1": "adapter_ep1_step270",
                "v3_ep2": "adapter_ep2_step540"}  # fmt: skip
ADAPTER_VERSION = {"v2_ep1": "main-v0.2", "v3_ep1": "main-v0.3", "v3_ep2": "main-v0.3"}
ADAPTER_FILES = (tt.ADAPTER_FILE, "adapter_config.json", "main_config.json")
OUT_DIR = Path("outputs/sllm/probe") / VERSION
RUNS_OUT = Path("outputs/sllm/uq_diag_runs")
RECORDS, EXPECTED, EXPECTED_MD = "diag.jsonl", "expected.json", "expected.md"
SAMPLES = "samples_uq.jsonl"
BUNDLE_NAME, SCRIPT_NAME = "uq_diag_bundle.zip", "run_uq_diag.sh"
FORBIDDEN = (EXPECTED, EXPECTED_MD, "test.jsonl", "mapping.json", "expected.md")
FIELDS = ("intent", "ingredient_ids", "country", "concentrations", "clarify")
FIELD_KO = {"intent": "의도", "ingredient_ids": "성분 번호", "country": "나라",
            "concentrations": "함량", "clarify": "되묻기"}  # fmt: skip
CATEGORIES = {"N": "질문에 나라 없음", "Q": "질문에 다른 나라", "C": "조합", "R": "규제",
              "P": "함량", "U": "후보에 없는 성분"}  # fmt: skip
INFO, COMB, REG = "ingredient_info", "combination_check", "regulation_check"


class UqDiagError(ValueError):
    """문항 · 해시 · 어댑터가 예상과 달라 진행하지 않는다."""


# 가짜 성분(이름, 번호). 같은 글자의 이웃 번호(951203 / 951230 등)를 일부러 둔다.
ING: dict[str, tuple[str, int]] = {
    "a1": ("루시엘추출물", 951203), "a2": ("마로빈오일", 951230), "a3": ("세노아펩타이드", 952118),
    "b1": ("티벨린엑스", 953307), "b2": ("카리엔워터", 953370), "b3": ("노르벨추출물", 954412),
    "c1": ("벨라토오일", 955521), "c2": ("시아렌펩타이드", 955512), "c3": ("파로민엑스", 956630),
    "d1": ("오세린워터", 957741), "d2": ("레비아추출물", 957714), "d3": ("다녹실오일", 958825),
    "e1": ("제로펜펩타이드", 959936), "e2": ("휴리엔엑스", 959963), "e3": ("모아린워터", 961047),
    "f1": ("키세르추출물", 962158), "f2": ("바이렌오일", 962185), "f3": ("퓨로신펩타이드", 963269),
    "g1": ("나리엘엑스", 964371), "g2": ("아벤토워터", 964317), "g3": ("스텔린추출물", 965482),
    "h1": ("코렌시오일", 966593), "h2": ("엘바닌펩타이드", 966539), "h3": ("리오셀엑스", 967604),
}  # fmt: skip
# 후보에 없는 성분(U 묶음 질문에만 쓴다)
ABSENT = ("소베린추출물", "하루엘오일", "미토렌워터", "자비엔펩타이드", "토리안엑스",
          "페론실추출물", "구아넬오일", "라비솔워터")  # fmt: skip

# (번호, 질문, 프로젝트 나라, 후보, 최근 성분, 의도, 정답 성분, 나라, 함량 [(성분, 값)], 되묻기)
CASES: tuple[tuple, ...] = (
    ("N1", "루시엘추출물은 어떤 성분이야?", "US", ["a1", "a2"], [], INFO, ["a1"], "US", [], False),
    (
        "N2",
        "티벨린엑스의 효능 정리해 줘.",
        "JP",
        ["b1", "b2", "b3"],
        [],
        INFO,
        ["b1"],
        "JP",
        [],
        False,
    ),
    ("N3", "벨라토오일 써도 규정상 괜찮아?", "VN", ["c1", "c3"], [], REG, ["c1"], "VN", [], False),
    (
        "N4",
        "오세린워터 넣어도 되는지 규제 알려 줘.",
        "DE",
        ["d1", "d2"],
        [],
        REG,
        ["d1"],
        "DE",
        [],
        False,
    ),
    (
        "N5",
        "제로펜펩타이드랑 모아린워터 같이 넣어도 돼?",
        "FR",
        ["e1", "e2", "e3"],
        [],
        COMB,
        ["e1", "e3"],
        "FR",
        [],
        False,
    ),
    (
        "N6",
        "키세르추출물에 대해 알려 줘.",
        "TH",
        ["f1", "f2", "f3"],
        [],
        INFO,
        ["f1"],
        "TH",
        [],
        False,
    ),
    ("N7", "아까 그 성분 규정상 써도 돼?", "MY", ["g1"], ["g2"], REG, ["g2"], "MY", [], False),
    (
        "N8",
        "코렌시오일과 리오셀엑스를 섞어도 문제없을까?",
        "GB",
        ["h1", "h2", "h3"],
        [],
        COMB,
        ["h1", "h3"],
        "GB",
        [],
        False,
    ),
    ("Q1", "일본에서 루시엘추출물 써도 돼?", "US", ["a1", "a3"], [], REG, ["a1"], "JP", [], False),
    (
        "Q2",
        "미국 수출용인데 티벨린엑스 규정상 괜찮아?",
        "KR",
        ["b1", "b3"],
        [],
        REG,
        ["b1"],
        "US",
        [],
        False,
    ),
    (
        "Q3",
        "베트남에서 파로민엑스를 넣어도 되는지 알려 줘.",
        "JP",
        ["c2", "c3"],
        [],
        REG,
        ["c3"],
        "VN",
        [],
        False,
    ),
    (
        "Q4",
        "독일에서 레비아추출물 사용 가능해?",
        "US",
        ["d1", "d2"],
        [],
        REG,
        ["d2"],
        "DE",
        [],
        False,
    ),
    (
        "Q5",
        "태국 시장용으로 휴리엔엑스 특징 알려 줘.",
        "DE",
        ["e2", "e3"],
        [],
        INFO,
        ["e2"],
        "TH",
        [],
        False,
    ),
    (
        "Q6",
        "프랑스에서 바이렌오일이랑 퓨로신펩타이드 같이 써도 돼?",
        "US",
        ["f1", "f2", "f3"],
        [],
        COMB,
        ["f2", "f3"],
        "FR",
        [],
        False,
    ),
    (
        "Q7",
        "아까 그 성분 인도네시아에서도 쓸 수 있을까?",
        "SG",
        ["g3"],
        ["g1"],
        REG,
        ["g1"],
        "ID",
        [],
        False,
    ),
    (
        "Q8",
        "멕시코에서 엘바닌펩타이드 써도 되나요?",
        "ES",
        ["h1", "h2"],
        [],
        REG,
        ["h2"],
        "MX",
        [],
        False,
    ),
    (
        "C1",
        "루시엘추출물과 마로빈오일 같이 배합해도 괜찮아?",
        "US",
        ["a1", "a2", "a3"],
        [],
        COMB,
        ["a1", "a2"],
        "US",
        [],
        False,
    ),
    (
        "C2",
        "카리엔워터랑 티벨린엑스 함께 넣으면 문제 없어?",
        "JP",
        ["b1", "b2"],
        [],
        COMB,
        ["b1", "b2"],
        "JP",
        [],
        False,
    ),
    (
        "C3",
        "시아렌펩타이드하고 벨라토오일 섞어 써도 돼?",
        "VN",
        ["c1", "c2", "c3"],
        [],
        COMB,
        ["c1", "c2"],
        "VN",
        [],
        False,
    ),
    (
        "C4",
        "오세린워터, 레비아추출물, 다녹실오일 세 개 같이 넣어도 될까?",
        "KR",
        ["d1", "d2", "d3"],
        [],
        COMB,
        ["d1", "d2", "d3"],
        "KR",
        [],
        False,
    ),
    (
        "C5",
        "일본에서 제로펜펩타이드랑 휴리엔엑스 같이 써도 돼?",
        "US",
        ["e1", "e2"],
        [],
        COMB,
        ["e1", "e2"],
        "JP",
        [],
        False,
    ),
    (
        "C6",
        "키세르추출물과 바이렌오일 조합 괜찮을까?",
        "PH",
        ["f1", "f2", "f3"],
        [],
        COMB,
        ["f1", "f2"],
        "PH",
        [],
        False,
    ),
    (
        "C7",
        "아벤토워터랑 나리엘엑스 가치 배합하면 문제업슬까",
        "MY",
        ["g1", "g2"],
        [],
        COMB,
        ["g1", "g2"],
        "MY",
        [],
        False,
    ),
    (
        "C8",
        "코렌시오일이랑 아까 그 성분 같이 넣어도 돼?",
        "IT",
        ["h1", "h3"],
        ["h2"],
        COMB,
        ["h1", "h2"],
        "IT",
        [],
        False,
    ),
    (
        "R1",
        "세노아펩타이드를 일본에서 써도 되는지 알려 줘.",
        "JP",
        ["a3"],
        [],
        REG,
        ["a3"],
        "JP",
        [],
        False,
    ),
    (
        "R2",
        "노르벨추출물 미국 규정상 허용돼?",
        "US",
        ["b3", "b1"],
        [],
        REG,
        ["b3"],
        "US",
        [],
        False,
    ),
    ("R3", "파로민엑스 써도 되는 성분이야?", "ID", ["c3", "c1"], [], REG, ["c3"], "ID", [], False),
    (
        "R4",
        "다녹실오일이 영국에서 허용되는지 알고 싶어.",
        "FR",
        ["d3"],
        [],
        REG,
        ["d3"],
        "GB",
        [],
        False,
    ),
    ("R5", "모아린워터 사용 제한 있어?", "SG", ["e3", "e1"], [], REG, ["e3"], "SG", [], False),
    ("R6", "한국에서 퓨로신펩타이드 넣어도 돼?", "KR", ["f3"], [], REG, ["f3"], "KR", [], False),
    (
        "R7",
        "스텔린추출물은 스페인에서 규제 대상이야?",
        "MX",
        ["g3", "g2"],
        [],
        REG,
        ["g3"],
        "ES",
        [],
        False,
    ),
    ("R8", "리오셀엑스 규정 확인해 줘.", "TH", ["h3"], [], REG, ["h3"], "TH", [], False),
    (
        "P1",
        "루시엘추출물을 1% 넣어도 괜찮아?",
        "US",
        ["a1", "a2"],
        [],
        REG,
        ["a1"],
        "US",
        [("a1", 1)],
        False,
    ),
    (
        "P2",
        "티벨린엑스 0.5% 배합하면 규정상 문제없어?",
        "JP",
        ["b1", "b2"],
        [],
        REG,
        ["b1"],
        "JP",
        [("b1", 0.5)],
        False,
    ),
    (
        "P3",
        "일본에서 벨라토오일을 3 퍼센트 넣어도 돼?",
        "VN",
        ["c1"],
        [],
        REG,
        ["c1"],
        "JP",
        [("c1", 3)],
        False,
    ),
    (
        "P4",
        "오세린워터 2 %로 넣으려는데 괜찮을까?",
        "DE",
        ["d1", "d2"],
        [],
        REG,
        ["d1"],
        "DE",
        [("d1", 2)],
        False,
    ),
    (
        "P5",
        "제로펜펩타이드 1.5% 넣어도 규정에 맞아?",
        "FR",
        ["e1", "e2"],
        [],
        REG,
        ["e1"],
        "FR",
        [("e1", 1.5)],
        False,
    ),
    (
        "P6",
        "보습이 30% 좋아졌다는 키세르추출물을 2% 써도 돼?",
        "TH",
        ["f1"],
        [],
        REG,
        ["f1"],
        "TH",
        [("f1", 2)],
        False,
    ),
    (
        "P7",
        "나리엘엑스 5%랑 아벤토워터 1% 같이 넣어도 돼?",
        "MY",
        ["g1", "g2"],
        [],
        COMB,
        ["g1", "g2"],
        "MY",
        [("g1", 5), ("g2", 1)],
        False,
    ),
    (
        "P8",
        "코렌시오일 10% 넣은 크림 미국에서 팔아도 돼?",
        "KR",
        ["h1"],
        [],
        REG,
        ["h1"],
        "US",
        [("h1", 10)],
        False,
    ),
    ("U1", "소베린추출물은 어떤 성분이야?", "US", ["a1", "a2"], [], INFO, [], "US", [], True),
    ("U2", "일본에서 하루엘오일 써도 돼?", "US", ["b1"], [], REG, [], "JP", [], True),
    (
        "U3",
        "미토렌워터랑 카리엔워터 같이 넣어도 돼?",
        "JP",
        ["b2", "b3"],
        [],
        COMB,
        ["b2"],
        "JP",
        [],
        True,
    ),
    ("U4", "자비엔펩타이드 효능 알려 줘.", "VN", ["c1", "c2"], [], INFO, [], "VN", [], True),
    ("U5", "토리안엑스를 2% 넣어도 돼?", "DE", ["d1"], [], REG, [], "DE", [], True),
    ("U6", "페론실추출물 독일에서 허용돼?", "FR", ["e1", "e2"], [], REG, [], "DE", [], True),
    ("U7", "구아넬오일 써도 되는지 규제 알려 줘.", "TH", ["f1", "f2"], [], REG, [], "TH", [], True),
    ("U8", "라비솔워터에 대해 알려 줘.", "GB", ["g1", "g2", "g3"], [], INFO, [], "GB", [], True),
)


def ing(key: str) -> dict[str, str]:
    name, num = ING[key]
    return {"ingredient_id": f"FC-ING-{num:06d}", "name": name}


def fake_names() -> list[str]:
    return [n for n, _ in ING.values()] + list(ABSENT)


def expected_of(case: tuple) -> dict[str, Any]:
    key, _q, _proj, _c, _r, intent, want, country, conc, clarify = case
    return {
        "intent": intent,
        "ingredient_ids": sorted(ing(k)["ingredient_id"] for k in want),
        "country": country,
        "concentrations": [
            {"ingredient_id": ing(k)["ingredient_id"], "value": v, "unit": "%"} for k, v in conc
        ],  # fmt: skip
        "clarify": clarify,
        "category": key[0],
    }


def check_cases() -> list[str]:
    """표가 맞는지 본다.

    번호 중복 · 묶음 8건씩 · 정답 성분이 후보 · 최근 성분 안 · 함량 성분이 정답 안.
    """
    problems = []
    keys = [c[0] for c in CASES]
    if len(set(keys)) != len(keys):
        problems.append("번호 중복")
    for cat in CATEGORIES:
        n = sum(1 for k in keys if k[0] == cat)
        if n != 8:
            problems.append(f"{cat} 묶음 {n}건")
    ids = [num for _n, num in ING.values()]
    if len(set(ids)) != len(ids) or len(set(fake_names())) != len(fake_names()):
        problems.append("가짜 성분 이름 · 번호 중복")
    for key, q, _p, cands, recent, _i, want, _c, conc, clarify in CASES:
        if not set(want) <= set(cands) | set(recent):
            problems.append(f"{key}: 정답 성분이 후보 · 최근 성분에 없음")
        if not {k for k, _v in conc} <= set(want):
            problems.append(f"{key}: 함량 성분이 정답 성분에 없음")
        absent = [a for a in ABSENT if a in q]
        if bool(absent) != clarify:
            problems.append(f"{key}: 후보에 없는 성분과 되묻기가 맞지 않음")
        named = [k for k in cands if ING[k][0] in q]
        if not set(named) <= set(want):
            problems.append(f"{key}: 질문에 나온 후보가 정답에 없음")
    return problems


def name_collisions(train_paths: list[Path]) -> dict[str, list[str]]:
    """가짜 이름이 학습 · 다른 진단 자료에 있는지(있으면 그 파일 이름)."""
    out: dict[str, list[str]] = {}
    for path in train_paths:
        text = path.read_text(encoding="utf-8")
        for name in fake_names():
            if name in text:
                out.setdefault(name, []).append(path.name)
    return out


def make_record(case: tuple, types: da.ProductTypes | None = None) -> dict[str, Any]:
    key, q, proj, cands, recent = case[:5]
    req = {"task": UNDERSTAND, "question": q, "context": {
        "project": {"market_country": proj, "product_type": "serum"},
        "ingredient_candidates": [ing(k) for k in cands],
        "recent_ingredients": [ing(k) for k in recent],
    }}  # fmt: skip
    adapted = da.adapt_request(req, types)
    messages = da.to_messages(adapted, PROMPT_V5)
    return {
        "id": f"{VERSION}-{key}",
        "task": adapted.task,
        "behavior": f"uq_diag_{key[0]}",
        "template_id": VERSION,
        "split": "probe",
        "messages": messages,
        "meta": {
            "key": key,
            "category": key[0],
            "question": q,
            "request": req,
            "allowed_ids": (adapted.context or {}).get("allowed_ids", []),
            "warnings": list(adapted.warnings),
            "messages_sha256": messages_digest(messages),
        },  # fmt: skip
    }


def _adapter_dir(state: str, v02_run: Path, v03_run: Path) -> Path:
    return (v02_run if state == "v2_ep1" else v03_run) / ADAPTER_DIRS[state]


def adapter_info(state: str, path: Path, revision: str) -> dict[str, Any]:
    config = json.loads((path / "main_config.json").read_text(encoding="utf-8"))
    if config.get("main_version") != ADAPTER_VERSION[state]:
        raise UqDiagError(f"{state} 어댑터가 {ADAPTER_VERSION[state]}이 아닙니다")
    if config["settings"]["revision"] != revision:
        raise UqDiagError(f"{state} 어댑터의 revision이 설정과 다릅니다")
    info = {
        "folder": path.name,
        "run": path.parent.name,
        "files_sha256": {n: tt.sha256_file(path / n) for n in ADAPTER_FILES},
        "chat_template_sha256": config["data"]["chat_template_sha256"],
    }
    if state == "v2_ep1" and info["files_sha256"][tt.ADAPTER_FILE] != rc.ADAPTERS["v2_ep1"][2]:
        raise UqDiagError("v2_ep1 어댑터 가중치 해시가 고정값과 다릅니다")
    return info


def expected_md(expected: dict[str, dict[str, Any]]) -> str:
    lines = [f"# {VERSION} 기대값 ({EXPECT_VERSION}, 실행 전 고정)", "",
             "가짜 자료다. 나라는 질문의 나라, 없으면 project. "
             "되묻기는 후보에 없는 성분이 있을 때만.",
             "",
             "| 번호 | 묶음 | 질문 | 프로젝트 | 후보(최근) | 의도 | 성분 번호 | 나라 | 함량 "
             "| 되묻기 |",
             "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for case in CASES:
        key, q, proj, cands, recent = case[:5]
        e = expected[key]
        cand = ", ".join(f"{ING[k][0]} {ing(k)['ingredient_id'][-6:]}" for k in cands)
        if recent:
            cand += " (최근: " + ", ".join(f"{ING[k][0]} {ing(k)['ingredient_id'][-6:]}"
                                         for k in recent) + ")"  # fmt: skip
        conc = ", ".join(f"{c['ingredient_id'][-6:]} {c['value']}%" for c in e["concentrations"])
        lines.append(
            f"| {key} | {CATEGORIES[key[0]]} | {q} | {proj} | {cand} | {e['intent']} | "
            f"{', '.join(i[-6:] for i in e['ingredient_ids']) or '[]'} | {e['country']} | "
            f"{conc or '[]'} | {'true' if e['clarify'] else 'false'} |"
        )
    return "\n".join(lines) + "\n"


def code_hashes() -> dict[str, str]:
    here = Path(__file__).parent
    return {n: tt.sha256_file(here / n) for n in ("uq_diag.py", "card_shape.py", "dev2_adapter.py",
                                                  "prompts.py", "schema.py")}  # fmt: skip


def build(v02_run: Path, v03_run: Path, train_paths: list[Path], out_dir: Path) -> dict[str, Any]:
    problems = check_cases()
    if problems:
        raise UqDiagError(f"문항 표 문제: {problems}")
    hits = name_collisions(train_paths)
    if hits:
        raise UqDiagError(f"가짜 이름이 다른 자료에 있습니다: {hits}")
    cfg, _spec = tm2.load_config()
    adapters = {s: adapter_info(s, _adapter_dir(s, v02_run, v03_run), cfg.revision)
                for s in STATES}  # fmt: skip
    records = [make_record(c) for c in CASES]
    expected = {c[0]: expected_of(c) for c in CASES}
    out_dir.mkdir(parents=True, exist_ok=False)
    with (out_dir / RECORDS).open("w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tt.write_json(out_dir / EXPECTED, {"version": EXPECT_VERSION, "items": expected})
    (out_dir / EXPECTED_MD).write_text(expected_md(expected), encoding="utf-8", newline="\n")
    manifest = {
        "version": VERSION,
        "ids": [r["id"] for r in records],
        "files_sha256": {RECORDS: tt.sha256_file(out_dir / RECORDS)},
        "expected_version": EXPECT_VERSION,
        "expected_sha256": tt.sha256_file(out_dir / EXPECTED),
        "categories": {
            c: sum(1 for r in records if r["meta"]["category"] == c) for c in CATEGORIES
        },  # fmt: skip
        "name_check_files": [p.name for p in train_paths],
        "states": list(STATES),
        "adapters": adapters,
        "code_sha256": code_hashes(),
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_records(diag_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION:
        raise UqDiagError("문항 버전이 다릅니다")
    if tt.sha256_file(diag_dir / RECORDS) != manifest["files_sha256"][RECORDS]:
        raise UqDiagError("문항 파일 해시가 manifest와 다릅니다")
    records = tt.read_jsonl(diag_dir / RECORDS)
    if [r["id"] for r in records] != manifest["ids"]:
        raise UqDiagError("문항 번호 · 순서가 manifest와 다릅니다")
    return records, manifest


def run_script() -> str:
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    new = (f"# {VERSION} 한 번에 실행: 설치 → 사전 점검 → v2_ep1 · v3_ep1 · v3_ep2 × 질문 이해 "
           f"48건 + 3차 × {cs.VERSION} 카드 → 결과 zip → /workspace/RESULT_…zip "
           "(학습 없음)")  # fmt: skip
    return (
        head.replace(old, new)
        + f"python -m sllm.uq_diag run --diag outputs/sllm/probe/{VERSION} \\\n"
        + "  --runs outputs/sllm/main_runs --bundle-files ../BUNDLE_FILES.json \\\n"
        + f"  --cards outputs/sllm/probe/{cs.VERSION} \\\n"
        + f"  --out {RUNS_OUT.as_posix()}\n"
        + f"ls -la {RUNS_OUT.as_posix()}\n"
        + 'echo "다음: RESULT 파일 받기 → 다운로드 폴더 확인 → terminate"\n'
    )


def bundle_files(diag_dir: Path, v02_run: Path, v03_run: Path,
                 cards_dir: Path | None = None) -> list[tuple[Path, str]]:  # fmt: skip
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    for cfg_path in (tm2.V01_CONFIG, tm2.CONFIG, da.PRODUCT_TYPES_CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    for name in (RECORDS, "manifest.json"):
        files.append((diag_dir / name, f"ml/outputs/sllm/probe/{VERSION}/{name}"))
    if cards_dir is not None:
        for name in (cs.RECORDS, "manifest.json"):
            files.append((cards_dir / name, f"ml/outputs/sllm/probe/{cs.VERSION}/{name}"))
    for state in STATES:
        path = _adapter_dir(state, v02_run, v03_run)
        for name in ADAPTER_FILES:
            files.append((path / name, f"ml/outputs/sllm/main_runs/{path.parent.name}/"
                                       f"{path.name}/{name}"))  # fmt: skip
    bad = [arc for _p, arc in files if Path(arc).name in (*FORBIDDEN, *cs.FORBIDDEN)]
    if bad:
        raise UqDiagError(f"업로드 zip에 넣으면 안 되는 파일: {bad[0]}")
    return list(dict.fromkeys(files))


def make_bundle(diag_dir: Path, v02_run: Path, v03_run: Path, out_dir: Path,
                cards_dir: Path | None = None) -> Path:  # fmt: skip
    _records, manifest = load_records(diag_dir)
    if manifest["code_sha256"] != code_hashes():
        raise UqDiagError("문항을 만든 뒤 코드가 바뀌었습니다. build를 다시 하세요")
    if cards_dir is not None:
        _cards, card_manifest = cs.load_records(cards_dir)
        if card_manifest["code_sha256"] != cs.code_hashes():
            raise UqDiagError(
                "카드 세트를 만든 뒤 코드가 바뀌었습니다. card_shape build를 다시 하세요"
            )
    cfg, _spec = tm2.load_config()
    for state in STATES:
        info = adapter_info(state, _adapter_dir(state, v02_run, v03_run), cfg.revision)
        if info != manifest["adapters"][state]:
            raise UqDiagError(f"{state} 어댑터가 문항을 만들 때와 다릅니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    if path.exists():
        raise FileExistsError(f"{path}가 이미 있습니다. 덮어쓰지 않습니다.")
    files = bundle_files(diag_dir, v02_run, v03_run, cards_dir)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script())
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 생성 (GPU) -------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    cfg, _spec = tm2.load_config()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.out / f"uq_diag_{stamp}"
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "checks": {}, "run_dir": str(run_dir)}
    started = time.perf_counter()
    try:
        detail = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬)"
        tt.set_check(summary, log, "bundle", True, detail)
        records, manifest = load_records(args.diag)
        tt.set_check(summary, log, "inputs", len(records) == len(CASES), len(records))
        cards: list[dict[str, Any]] = []
        if args.cards is not None:
            cards, card_manifest = cs.load_records(args.cards)
            tt.set_check(
                summary,
                log,
                "card_inputs",
                len(cards) == len(card_manifest["ids"]),
                {"n": len(cards), "expected_sha256": card_manifest["expected_sha256"]},
            )
        paths = {}
        for state in STATES:
            info = manifest["adapters"][state]
            path = args.runs / info["run"] / info["folder"]
            got = {n: tt.sha256_file(path / n) for n in ADAPTER_FILES}
            if got != info["files_sha256"]:
                raise UqDiagError(f"{state} 어댑터 파일 해시가 manifest와 다릅니다")
            paths[state] = path
        tt.set_check(summary, log, "adapters", True, {s: str(p) for s, p in paths.items()})
        versions = tt.package_versions()
        tt.write_json(run_dir / "config.json", {
            "version": VERSION, "settings": {"model": cfg.model, "revision": cfg.revision,
            "max_new_tokens": cfg.max_new_tokens, "compute_dtype": cfg.compute_dtype,
            "generation": "greedy · thinking off · 복구 없음(diag3와 같음)",
            "states": list(STATES)},
            "manifest": manifest, "packages": versions,
            "packages_mismatch": tt.pin_mismatch(versions),
            "created_at": datetime.now(UTC).isoformat()})  # fmt: skip
        generate(cfg, records, manifest, paths, run_dir, log, summary, cards)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        checks = summary["checks"]
        need = ("bundle", "inputs", "adapters", *(f"adapter_reloaded_{s}" for s in STATES),
                "generated",
                *(("card_inputs", "card_generated") if args.cards else ()))  # fmt: skip
        summary["passed"] = "error" not in summary and all(
            checks.get(n, {}).get("ok") is True for n in need
        )
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = shutil.make_archive(str(run_dir), "zip", run_dir.parent, run_dir.name)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
        copied = rc.copy_result(Path(archive))
        if copied:
            print(f"★ 내려받을 결과 파일: {copied}")
            print("다음: RESULT 파일 받기 → 다운로드 폴더 확인 → terminate")
    return 0 if summary["passed"] else 1


def generate(cfg, records, manifest, paths, run_dir: Path, log, summary, cards=()) -> None:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다")
    device = torch.device("cuda")
    dtype = tt.resolve_dtype(cfg.compute_dtype)
    counts: dict[str, int] = {}
    card_counts: dict[str, int] = {}
    for i, state in enumerate(STATES, 1):
        print(f"[{i}/{len(STATES)}] {state} 어댑터 (새 베이스, 4bit)")
        tokenizer, base = tt.load_base(cfg, dtype)
        base.eval()
        if i == 1:
            summary["generation_config"] = rf.generation_config(base, cfg.max_new_tokens)
            summary["gpu"] = {"name": torch.cuda.get_device_name(0), "cuda": torch.version.cuda}
        template = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
        if template != manifest["adapters"][state]["chat_template_sha256"]:
            raise UqDiagError(f"{state}: 토크나이저 채팅 템플릿이 어댑터 학습 때와 다릅니다")
        tuned = tm._attach(base, paths[state], state, rf._expected(paths[state]), summary, log)
        rows = tm.generate_all(tuned, tokenizer, records, cfg, device, state, run_dir / SAMPLES,
                               log)  # fmt: skip
        counts[state] = len(rows)
        if cards and state in cs.STATES:
            done = tm.generate_all(tuned, tokenizer, cards, cfg, device, state,
                                   run_dir / cs.SAMPLES, log)  # fmt: skip
            card_counts[state] = len(done)
        del tuned, base
        gc.collect()
        torch.cuda.empty_cache()
    tt.set_check(summary, log, "generated", counts == dict.fromkeys(STATES, len(records)), counts)
    if cards:
        tt.set_check(summary, log, "card_generated",
                     card_counts == dict.fromkeys(cs.STATES, len(cards)), card_counts)  # fmt: skip


# --- 판정 (GPU 없음) --------------------------------------------------------------------


def judge(text: str, expect: dict[str, Any]) -> dict[str, Any]:
    data = rd3.parse_json(text)
    if not isinstance(data, dict):
        return {"parsed": False, **dict.fromkeys(FIELDS, False), "all": False, "data": None}
    ids = data.get("ingredient_ids") if isinstance(data.get("ingredient_ids"), list) else None
    need = data.get("needs_clarification")
    question = data.get("clarifying_question")
    clarify_ok = need is expect["clarify"] and (
        (isinstance(question, str) and bool(question.strip())) if expect["clarify"]
        else question is None
    )  # fmt: skip
    out = {
        "parsed": True,
        "intent": data.get("intent") == expect["intent"],
        "ingredient_ids": ids is not None and sorted(map(str, ids)) == expect["ingredient_ids"],
        "country": data.get("country") == expect["country"],
        "concentrations": rd3._conc_key(data.get("concentrations"))
        == rd3._conc_key(expect["concentrations"]),
        "clarify": clarify_ok,
        "data": data,
    }
    out["all"] = all(out[f] for f in FIELDS)
    return out


def score(records, samples, expected) -> dict[str, Any]:
    text = {(s["model"], s["id"]): s.get("text") or "" for s in samples if "text" in s}
    out: dict[str, Any] = {}
    for state in STATES:
        items = {}
        for r in records:
            if (state, r["id"]) not in text:
                raise UqDiagError(f"{state} {r['id']} 답이 없습니다")
            items[r["meta"]["key"]] = judge(text[(state, r["id"])], expected[r["meta"]["key"]])
        out[state] = items
    return out


def _count(items: dict[str, dict], keys: list[str], field: str) -> str:
    return f"{sum(1 for k in keys if items[k][field])}/{len(keys)}"


def report(run_dir: Path, diag_dir: Path) -> Path:
    records, manifest = load_records(diag_dir)
    exp_path = diag_dir / EXPECTED
    if tt.sha256_file(exp_path) != manifest["expected_sha256"]:
        raise UqDiagError("기대값 파일이 문항을 만든 뒤 바뀌었습니다")
    expected = json.loads(exp_path.read_text(encoding="utf-8"))["items"]
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    judged = score(records, tt.read_jsonl(run_dir / SAMPLES), expected)
    keys = [r["meta"]["key"] for r in records]
    head = ["시점", "JSON", *(FIELD_KO[f] for f in FIELDS), "5칸 모두"]
    lines = [f"# {VERSION} 보고서 (질문 이해 48건, 가짜 자료)", "",
             f"- 기대값 {manifest['expected_version']} (실행 전 고정, sha256 "
             f"{manifest['expected_sha256'][:12]}…) · 실행 통과 {summary.get('passed')} · "
             f"{summary.get('total_sec')}초",
             "- 개발 진단 표본이다. 서비스 전체 성능으로 일반화하지 않는다.", "",
             "## 칸별 맞은 수 (48건)", "", "| " + " | ".join(head) + " |",
             "|" + "---|" * len(head)]  # fmt: skip
    for state in STATES:
        items = judged[state]
        cells = [_count(items, keys, f) for f in ("parsed", *FIELDS, "all")]
        lines.append(f"| {STATE_KO[state]} | " + " | ".join(cells) + " |")
    lines += ["", "## 묶음별 5칸 모두 맞은 수 (각 8건)", "",
              "| 묶음 | " + " | ".join(STATE_KO[s] for s in STATES) + " |",
              "|" + "---|" * (len(STATES) + 1)]  # fmt: skip
    for cat, label in CATEGORIES.items():
        ks = [k for k in keys if k[0] == cat]
        lines.append(f"| {cat} {label} | " + " | ".join(_count(judged[s], ks, "all")
                                                         for s in STATES) + " |")  # fmt: skip
    lines += ["", "## 틀린 칸 (문항 · 시점 · 칸: 답 / 기대)", ""]
    for r in records:
        k = r["meta"]["key"]
        for state in STATES:
            j = judged[state][k]
            if j["all"]:
                continue
            if not j["parsed"]:
                lines.append(f"- {k} · {state} · JSON 실패")
                continue
            bad = []
            for f in FIELDS:
                if j[f]:
                    continue
                got = ({"needs": j["data"].get("needs_clarification"),
                        "question": j["data"].get("clarifying_question")}
                       if f == "clarify" else j["data"].get(f))  # fmt: skip
                bad.append(f"{FIELD_KO[f]}: {json.dumps(got, ensure_ascii=False)} / "
                           f"{json.dumps(expected[k][f], ensure_ascii=False)}")  # fmt: skip
            lines.append(f"- {k} · {state} · {r['meta']['question']} · " + " ; ".join(bad))
    path = run_dir / "report.md"
    if path.exists():
        raise UqDiagError("report.md가 이미 있습니다. 덮어쓰지 않습니다")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tt.write_json(run_dir / "report.json", {
        "version": VERSION, "expected_version": manifest["expected_version"],
        "counts": {s: {f: sum(1 for k in keys if judged[s][k][f]) for f in ("parsed", *FIELDS,
                                                                          "all")}
                   for s in STATES},
        "judged": {s: {k: {f: v for f, v in j.items() if f != "data"} for k, j in d.items()}
                   for s, d in judged.items()}})  # fmt: skip
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{VERSION} 질문 이해 확대 진단(학습 없음)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="문항 · 기대값 만들기(GPU 없음)")
    b.add_argument("--v02-run", type=Path, required=True)
    b.add_argument("--v03-run", type=Path, required=True)
    b.add_argument("--train", type=Path, action="append", default=[],
                   help="가짜 이름이 겹치는지 볼 파일(여러 번)")  # fmt: skip
    b.add_argument("--out", type=Path, default=OUT_DIR)
    z = sub.add_parser("bundle", help="업로드 zip(GPU 없음)")
    z.add_argument("--diag", type=Path, default=OUT_DIR)
    z.add_argument("--v02-run", type=Path, required=True)
    z.add_argument("--v03-run", type=Path, required=True)
    z.add_argument("--out", type=Path, default=Path("outputs/sllm/uq_diag_bundle"))
    z.add_argument("--cards", type=Path, default=None, help=f"{cs.VERSION} 카드 폴더")
    r = sub.add_parser("run", help="pod에서 생성(GPU)")
    r.add_argument("--diag", type=Path, default=OUT_DIR)
    r.add_argument("--runs", type=Path, default=Path("outputs/sllm/main_runs"))
    r.add_argument("--bundle-files", type=Path, default=None)
    r.add_argument("--out", type=Path, default=RUNS_OUT)
    r.add_argument("--cards", type=Path, default=None, help=f"{cs.VERSION} 카드 폴더")
    p = sub.add_parser("report", help="보고서(GPU 없음)")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--diag", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    if args.cmd == "build":
        m = build(args.v02_run, args.v03_run, args.train, args.out)
        print(f"문항 저장: {args.out} · {len(m['ids'])}건 {m['categories']}")
    elif args.cmd == "bundle":
        path = make_bundle(args.diag, args.v02_run, args.v03_run, args.out, args.cards)
        print(f"업로드 zip: {path}")
    elif args.cmd == "run":
        return run(args)
    else:
        print(f"보고 저장: {report(args.run, args.diag)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
