"""실제 논문 근거 검수표 v1 — 사람이 근거 적합 · 한국어 정답을 검수할 표를 만든다.

실행 (ml 폴더에서):
    .venv/Scripts/python -m sllm.review_sheet

무엇을 하나
- 민지님 학습 후보(evidence_candidates.jsonl)에서 서비스가 뒤로 미루는 문장(service_deferred)을
  빼고, 같은 서비스 근거 ID는 내용이 같을 때만 하나로 합친다(다르면 멈춘다).
- 라이선스 버전을 확인하지 못한 논문은 뺀다(12/25 민지님).
- evidence_neo4j.csv의 evidence_rank로 고른다: 그 문장의 (성분, 효능) 행 중
  1(사람) · 2(세포 · 동물)가 하나라도 있으면 문장을 쓰고, 효능은 1 · 2인 행의 효능만 붙인다.
  이 규칙으로 623건(민지님 숫자).
- 사람이 먼저 볼 행에 자동 표시를 붙이고, test · valid는 전부, train은 표시 행 전부와 나머지
  표본을 검수 대상으로 정한다.

지켜야 할 한계
- evidence_neo4j.csv의 꼬리표는 AI가 붙였다(label_method "AI 확인"). 사람 검수 전이다.
- 자동 표시는 표현이 들어 있다는 뜻일 뿐, 문제가 있다는 뜻이 아니다.
- 실제 논문 문장이 들어가므로 결과는 깃 제외 폴더(outputs)에만 쓴다.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import subprocess
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ML_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ML_DIR / "data" / "pr88_sllm_20261224"
DEFAULT_OUT = ML_DIR / "outputs" / "sllm" / "review"
SHEET_VERSION = "review-v1"
SEED = 42
SAMPLE_RATE = 0.2  # train 미표시 행 중 표본 비율

# 12/25 민지님: CC BY인 건 맞지만 버전을 못 찾은 논문. 버전이 확인될 때까지 뺀다.
EXCLUDED_PAPERS = {
    "PMC12571181": "CC BY 버전 미확인(민지님 12/25)",
    "PMC10366003": "CC BY 버전 미확인(민지님 12/25)",
    "PMC13864184": "CC BY 버전 미확인(민지님 12/25)",
}
USE_RANKS = ("1", "2")  # 1 = 사람 실험 결과, 2 = 세포 · 동물 등 실험 결과
SPLIT_OF_FOLD = {1: "train", 2: "train", 3: "train", 4: "valid", 5: "test"}

FLAG_RULES_VERSION = "flags-v1"
DRUG = re.compile(
    r"\b(?:treatment|treat\w*|therap\w*|patients?|prescription|drug|disease|melasma"
    r"|acne vulgaris|dermatitis|psoriasis)\b",
    re.I,
)
FORMULATION_TEXT = re.compile(r"\b(?:formulation|combination|regimen)\b", re.I)
FORMULATION_CONDITION = re.compile(r"섞|제형|전달체|배합|크림|제품|시술")
FLAG_SEP = ", "  # 표시 이름에 "·"가 들어 있어 쉼표로 잇는다
ENDS_OK = re.compile(r"[.!?)\]\"”’]\s*$")
YEAR = re.compile(r"\((\d{4})\)\s*$")

CRITERIA_VERSION = "criteria-v1"  # 검수 기준(검수_안내.md). 기준을 바꾸면 올린다
CALIBRATION_N = 20  # 기준을 먼저 맞춰 볼 train 행 수(test를 보며 기준을 다듬지 않게)
NOT_TARGET = "이번 검수 비대상"
REVIEW_ORDER = {"필수": 0, "표본": 1, NOT_TARGET: 2}
SPLIT_ORDER = {"test": 0, "valid": 1, "train": 2}
STAGES = ("1 기준 맞추기(train)", "2 valid", "3 test", "4 train", "-")
# 학습 사용 상태: 미검수 → (검수 뒤) 승인 / 보류 / 제외. 근거 판정과 정답 검수가 모두 끝난 것만 승인
TRAIN_USE = ("미검수", "보류", "승인", "제외")
COLUMNS = [
    "순번",
    "검수 단계",
    "검수 대상",
    "학습 사용 상태",
    "분할",
    "자동 표시",
    "service_fact_id",
    "EV ID",
    "성분",
    "INCI",
    "효능(rank 1·2)",
    "evidence_rank",
    "시험 대상",
    "시험 조건",
    "결과 방향",
    "finding_type",
    "논문 ID",
    "연도",
    "원문",
    "영문명 보임",
    "기존 검수표",
    "근거로 맞음(O/X/?)",
    "의약품 표현(있음/없음)",
    "한국어 초안",
    "초안 판정(OK/고침/X)",
    "고친 문장",
    "판정 이유",
    "검수자",
    "검수일",
    "기준 버전",
    "메모",
]
REVIEW_COLUMNS = COLUMNS[COLUMNS.index("근거로 맞음(O/X/?)") :]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    csv.field_size_limit(10**9)
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def merge_candidates(
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """deferred를 빼고 같은 서비스 근거 ID를 합친다. 내용이 다르면 멈춘다."""
    log: dict[str, Any] = {"service_deferred": 0, "merged": []}
    by_id: dict[str, dict[str, Any]] = {}
    for cand in candidates:
        if cand["service_deferred"]:
            log["service_deferred"] += 1
            continue
        sid = cand["service_fact"]["fact_id"]
        if sid not in by_id:
            by_id[sid] = {**cand, "ev_ids": [cand["fact"]["fact_id"]]}
            continue
        first = by_id[sid]
        if first["service_fact"] != cand["service_fact"]:
            raise ValueError(f"같은 서비스 근거 ID인데 내용이 다릅니다: {sid}")
        first["ev_ids"].append(cand["fact"]["fact_id"])
        log["merged"].append({"service_fact_id": sid, "ev_ids": list(first["ev_ids"])})
    return list(by_id.values()), log


def label_index(labels: list[dict[str, str]]) -> dict[tuple[str, str], list[dict[str, str]]]:
    """(성분, 원문 문장) → 효능별 꼬리표 행. evidence.csv에 있는 효능 근거만 쓴다."""
    index: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in labels:
        if row["in_evidence_csv"] == "true" and row["evidence_type"] == "efficacy":
            index[row["ingredient_id"], row["sentence"]].append(row)
    return index


def english_names(ingredient: dict[str, str]) -> list[str]:
    raw = [ingredient.get("inci_name", ""), *re.split(r"[|;,/]", ingredient.get("aliases") or "")]
    return [n.strip().lower() for n in raw if len(n.strip()) >= 3 and re.search(r"[A-Za-z]", n)]


def _join(values: list[str]) -> str:
    return " / ".join(dict.fromkeys(v for v in values if v))


def flags_of(sentence: str, used: list[dict[str, str]], all_rows: list[dict[str, str]]) -> list:
    flags = []
    if DRUG.search(sentence):
        flags.append("의약품 표현")
    if any("화학" in r["test_subject"] for r in used):
        flags.append("화학·이론 시험")
    if FORMULATION_TEXT.search(sentence) or any(
        FORMULATION_CONDITION.search(r["test_condition"] or "") for r in used
    ):
        flags.append("제형·복합")
    if {r["evidence_rank"] for r in all_rows} - set(USE_RANKS):
        flags.append("rank 섞임")
    if any(r["result_direction"] == "섞임" for r in used):
        flags.append("결과 섞임")
    if not ENDS_OK.search(sentence):
        flags.append("잘림")
    return flags


def rank_conflicts(all_rows: list[dict[str, str]]) -> list[str]:
    """같은 효능에 rank 1·2와 다른 rank가 함께 붙은 효능. 자동으로 고르지 않고 보류한다."""
    by_effect: dict[str, set[str]] = defaultdict(set)
    for row in all_rows:
        by_effect[row["effect_code"]].add(row["evidence_rank"])
    return sorted(
        e for e, ranks in by_effect.items() if ranks & set(USE_RANKS) and ranks - set(USE_RANKS)
    )


def select_rows(
    candidates: list[dict[str, Any]],
    labels: dict[tuple[str, str], list[dict[str, str]]],
    ingredients: dict[str, dict[str, str]],
) -> tuple[list[dict[str, Any]], Counter]:
    """rank 규칙으로 고르고 표의 정보 열을 채운다."""
    dropped: Counter = Counter()
    rows = []
    for cand in candidates:
        papers = cand["service_fact"]["source_ids"]
        if any(p in EXCLUDED_PAPERS for p in papers):
            dropped["CC BY 버전 미확인 논문"] += 1
            continue
        sentence = cand["fact"]["value"]
        all_rows = labels.get((cand["ingredient_id"], sentence))
        if not all_rows:
            raise ValueError(f"evidence_neo4j.csv에 연결되지 않는 근거: {cand['fact']['fact_id']}")
        used = [r for r in all_rows if r["evidence_rank"] in USE_RANKS]
        if not used:
            dropped["rank 1·2 아님"] += 1
            continue
        conflict = rank_conflicts(all_rows)
        ing = ingredients.get(cand["ingredient_id"], {})
        year = YEAR.search(cand["service_fact"]["value"])
        rows.append(
            {
                "분할": SPLIT_OF_FOLD[cand["fold"]],
                "자동 표시": flags_of(sentence, used, all_rows)
                + (["같은 효능 rank 충돌"] if conflict else []),
                "학습 사용 상태": "보류" if conflict else "미검수",
                "service_fact_id": cand["service_fact"]["fact_id"],
                "EV ID": " ".join(cand["ev_ids"]),
                "성분": cand["name"],
                "INCI": ing.get("inci_name", ""),
                "효능(rank 1·2)": "·".join(sorted({r["effect_code"] for r in used})),
                "evidence_rank": "/".join(sorted({r["evidence_rank"] for r in all_rows})),
                "시험 대상": _join([r["test_subject"] for r in used]),
                "시험 조건": _join([r["test_condition"] for r in used]),
                "결과 방향": _join([r["result_direction"] for r in used]),
                "finding_type": _join([r["finding_type"] for r in used]),
                "논문 ID": " ".join(papers),
                "연도": year.group(1) if year else "",
                "원문": sentence,
                "영문명 보임": (
                    "예" if any(n in sentence.lower() for n in english_names(ing)) else "아니오"
                ),
            }
        )
    return rows, dropped


def assign_review(rows: list[dict[str, Any]], seed: int, rate: float) -> None:
    """test · valid 전부와 train 표시 행은 필수, train 미표시 행은 고정 seed로 표본.

    비대상은 학습 승인이 아니다(학습 사용 상태는 미검수로 남는다).
    검수 단계: train 대상 중 CALIBRATION_N행으로 기준을 먼저 맞춘 뒤 valid → test → 나머지 train.
    """
    rng = random.Random(seed)
    rest = []
    for row in rows:
        if row["분할"] != "train" or row["자동 표시"]:
            row["검수 대상"] = "필수"
        else:
            row["검수 대상"] = NOT_TARGET
            rest.append(row)
    rest.sort(key=lambda r: r["service_fact_id"])
    for row in rng.sample(rest, round(len(rest) * rate)):
        row["검수 대상"] = "표본"
    train = sorted(
        (r for r in rows if r["분할"] == "train" and r["검수 대상"] != NOT_TARGET),
        key=lambda r: r["service_fact_id"],
    )
    calibration = {id(r) for r in rng.sample(train, min(CALIBRATION_N, len(train)))}
    for row in rows:
        if row["검수 대상"] == NOT_TARGET:
            row["검수 단계"] = STAGES[4]
        elif id(row) in calibration:
            row["검수 단계"] = STAGES[0]
        else:
            row["검수 단계"] = {"valid": STAGES[1], "test": STAGES[2], "train": STAGES[3]}[
                row["분할"]
            ]


def carry_old_sheet(rows: list[dict[str, Any]], old: list[dict[str, str]]) -> int:
    """기존 검수표의 O/X · 메모를 정보 열로 옮긴다. 옮긴 행 수를 돌려준다."""
    by_ev = {r["fact_id"]: r for r in old}
    carried = 0
    for row in rows:
        hits = [by_ev[e] for e in row["EV ID"].split() if e in by_ev]
        if hits:
            carried += 1
            row["기존 검수표"] = "; ".join(
                f"O/X={h.get('근거로 맞음(O/X)', '')} 메모={h.get('메모', '')}" for h in hits
            )
    return carried


def build(data_dir: Path, seed: int = SEED, rate: float = SAMPLE_RATE) -> tuple[list, dict]:
    files = {
        "candidates": data_dir / "evidence_candidates.jsonl",
        "labels": data_dir / "evidence_neo4j.csv",
        "ingredients": data_dir / "ingredients.csv",
        "old_sheet": data_dir / "근거문장_검수표.csv",
    }
    for path in files.values():
        if not path.exists():
            raise FileNotFoundError(path)
    merged, merge_log = merge_candidates(read_jsonl(files["candidates"]))
    ingredients = {r["ingredient_id"]: r for r in read_csv(files["ingredients"])}
    rows, dropped = select_rows(merged, label_index(read_csv(files["labels"])), ingredients)
    assign_review(rows, seed, rate)
    carried = carry_old_sheet(rows, read_csv(files["old_sheet"]))
    rows.sort(
        key=lambda r: (
            STAGES.index(r["검수 단계"]),
            REVIEW_ORDER[r["검수 대상"]],
            r["service_fact_id"],
        )
    )
    for number, row in enumerate(rows, 1):
        row["순번"] = number
        row["자동 표시"] = FLAG_SEP.join(row["자동 표시"])
        for col in COLUMNS:
            row.setdefault(col, "")
    flag_counts: Counter = Counter()
    for row in rows:
        flag_counts.update(f for f in row["자동 표시"].split(FLAG_SEP) if f)
    info = {
        "input_sha256": {name: sha256(path) for name, path in files.items()},
        "merge": merge_log,
        "dropped": dict(dropped),
        "excluded_papers": EXCLUDED_PAPERS,
        "rules": {
            "use_ranks": list(USE_RANKS),
            "rank_rule": (
                "문장의 (성분, 효능) 행 중 rank 1·2가 하나라도 있으면 사용, 효능은 1·2 행만"
            ),
            "flags": FLAG_RULES_VERSION,
            "seed": seed,
            "sample_rate": rate,
            "calibration_n": CALIBRATION_N,
            "criteria": CRITERIA_VERSION,
        },
        "counts": {
            "rows": len(rows),
            "split": dict(Counter(r["분할"] for r in rows)),
            "review": {
                f"{s}/{t}": n
                for (s, t), n in sorted(Counter((r["분할"], r["검수 대상"]) for r in rows).items())
            },
            "stage": dict(Counter(r["검수 단계"] for r in rows)),
            "train_use": dict(Counter(r["학습 사용 상태"] for r in rows)),
            "flags": dict(flag_counts),
            "english_name_missing": sum(r["영문명 보임"] == "아니오" for r in rows),
            "carried_from_old_sheet": carried,
        },
    }
    return rows, info


GUIDE = """# 근거 검수 안내 ({version} · {criteria})

## 순서 (`검수 단계` 열)
1. **1 기준 맞추기(train)**: train {calibration}행으로 아래 기준을 먼저 써 본다.
   기준을 고쳐야 하면 이 단계에서 고치고 기준 버전을 올린다. test를 보면서 기준을 다듬지 않는다.
2. **2 valid → 3 test**: 전부 본다. 이 단계는 한국어 초안(모델 출력) 없이 근거 판정만 먼저 한다.
   test는 내부 점검용이다(나지인님 공식 평가셋이 아니다).
3. **4 train**: 나머지 필수 · 표본 행.
4. `-`(이번 검수 비대상)는 보지 않는다. **비대상은 학습 승인이 아니다.**

## 1단계: 근거 판정
- `근거로 맞음`
  - **O**: 아래가 모두 맞다.
    성분이 맞다(약어면 문맥으로 확인) / `효능` 열의 효능을 말한다 /
    `시험 대상`(사람 · 세포 · 동물)과 `시험 조건`(제형 · 복합 제품)이 문장과 맞다 /
    `결과 방향`이 문장과 맞다 / 이 연구의 직접 결과다
  - **X**: 효능 근거가 아니다 / 다른 성분의 결과다 / 무엇의 결과인지 알 수 없다 / 문장이 잘렸다 /
    꼬리표가 틀려 고칠 수 없다
  - **?**: 애매하다 → 민지님이 원문을 확인한다
- `의약품 표현`: **있음**이면 질환 치료(기미 · 여드름 · 아토피 등)나 약과의 비교를 말한다
- `판정 이유` 한 줄, `검수자`, `검수일`, `기준 버전`({criteria})을 적는다

## 2단계: 한국어 정답 검수 (초안이 나온 뒤, 1단계 O만)
- `초안 판정`: **OK** / **고침**(`고친 문장`에 적음) / **X**
- 아래 중 하나라도 어기면 OK가 아니다.
  - 세포 · 동물 결과를 사람의 효과처럼 쓰지 않는다("세포 실험에서", "쥐 실험에서"를 밝힌다)
  - 복합 제품 · 제형 결과를 성분 단독 효과로 바꾸지 않는다
  - 원문의 조심스러운 표현(may · suggest · 예비)을 지우지 않는다
  - 숫자 · 단위 · 기간이 원문과 같다
  - "치료된다", "완치" 같은 의약품 표현을 쓰지 않는다(화장품이다)
  - 원문의 참고문헌 번호([29] · [3,4] 등)는 한국어 정답에 옮기지 않는다.
    원문 열은 그대로 두고, 서비스 근거를 표시하는 `[fact_id]` 인용은 유지한다
  - 원문에 없는 내용을 덧붙이지 않는다

## 학습 사용 상태
- 처음에는 모두 **미검수**(같은 효능에 rank가 충돌하면 **보류**).
- 근거 판정 O와 정답 검수 OK/고침이 모두 끝난 행만 **승인**이 된다. 검수 결과를 읽는 코드가 정한다.

## 참고
- `자동 표시`는 표현이 들어 있다는 뜻일 뿐 문제가 있다는 뜻이 아니다.
- `시험 대상` · `시험 조건` · `evidence_rank`는 AI가 붙인 꼬리표다(사람 검수 전).
- `영문명 보임`은 INCI · 별칭 글자를 문장에서 찾았는지다. "아니오"가 모두 약어라는 뜻은 아니다.
- 정보 열은 고치지 않는다. 검수 열({review})만 채운다.
"""


def _git(*args: str) -> str:
    try:
        out = subprocess.run(["git", *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def write(out_root: Path, rows: list[dict[str, Any]], info: dict[str, Any]) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out_root / f"{SHEET_VERSION}_{stamp}"
    out.mkdir(parents=True, exist_ok=False)  # 덮어쓰지 않는다
    sheet = out / "검수표_v1.csv"
    with sheet.open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    guide = GUIDE.format(
        version=SHEET_VERSION,
        criteria=CRITERIA_VERSION,
        calibration=CALIBRATION_N,
        review=", ".join(REVIEW_COLUMNS),
    )
    with (out / "검수_안내.md").open("x", encoding="utf-8") as file:
        file.write(guide)
    manifest = {
        "sheet_version": SHEET_VERSION,
        "note": (
            "꼬리표(evidence_neo4j.csv)는 AI 자동, 모든 근거는 사람 검수 전. "
            "자동 표시는 문제 확정이 아님."
        ),
        **info,
        "output_sha256": {"검수표_v1.csv": sha256(sheet)},
        "code": {
            "review_sheet.py": sha256(Path(__file__)),
            "git_commit": _git("rev-parse", "HEAD"),
        },
        "created_at": datetime.now(UTC).isoformat(),
    }
    with (out / "manifest.json").open("x", encoding="utf-8") as file:
        json.dump(manifest, file, ensure_ascii=False, indent=1)
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="실제 논문 근거 검수표 v1")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--rate", type=float, default=SAMPLE_RATE)
    args = parser.parse_args(argv)
    rows, info = build(args.data, args.seed, args.rate)
    out = write(args.out, rows, info)
    print(json.dumps({"out": str(out), **info["counts"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
