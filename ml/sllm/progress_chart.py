"""학습 전 · 후 진행 기록: 같은 문항에서 모델별 자동 지표 표와 그림(SVG).

개인 기록용이다. base_real 진단 기록(runs.jsonl + config.json)을 여러 개 읽어
"4B 학습 전 → 학습 후", "8B 학습 전 → 학습 후", (있으면) 외부 API를 같은 문항으로 비교한다.

    python -m sllm.progress_chart --spec spec.json --out outputs/sllm/progress/v1

spec.json 예:
    {"title": "sLLM 학습 전 · 후",
     "ids_file": "평가 문항 ID 목록(줄마다 하나 또는 JSON 배열, 선택)",
     "runs": [
       {"model": "Qwen3-4B", "stage": "base", "out_dir": "...", "data_dir": "...",
        "splits": ["train", "valid"], "gpu": "Tesla T4"},
       {"model": "Qwen3-4B", "stage": "finetuned", "out_dir": "...", "data_dir": "...",
        "splits": ["valid"], "gpu": "...", "train_ids_file": "학습에 쓴 문항 ID 목록"}]}

지키는 규칙:
- 모든 기록에 공통으로 있고 입력(messages_sha)까지 같은 문항만 비교한다. 빠진 수는 기록한다.
- 학습 후(finetuned) 기록에는 학습에 쓴 문항 목록(train_ids_file)이 꼭 있어야 하고,
  비교 문항이 하나라도 학습 문항과 겹치면 멈춘다(학습한 문항으로 재면 점수가 부풀려진다).
- greedy 행만 쓴다. 시간은 장비가 모두 같을 때만 그림에 넣는다.
- 지표는 정답 없는 자동 판정(base_real.judge)이다. 사람 평가 점수가 아니다.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

from sllm import base_real as br

STAGES = ("base", "finetuned", "api")
STAGE_KO = {"base": "학습 전", "finetuned": "학습 후", "api": "외부 API"}
MIN_COMMON = 1


class ProgressError(RuntimeError):
    """비교할 수 없는 조합(문항 불일치 · 학습 문항 겹침 · 설정 오류)."""


# (키, 이름, 좋은 방향, 분자 · 분모 계산)
def _count(pairs, num, den=lambda r, it, j: True) -> tuple[int, int]:
    sel = [(r, it, j) for r, it, j in pairs if den(r, it, j)]
    return sum(bool(num(r, it, j)) for r, it, j in sel), len(sel)


def _numbers(pairs) -> tuple[int, int]:
    return (
        sum(j["numbers_value_kept"] for _, _, j in pairs),
        sum(j["numbers_in_cited"] for _, _, j in pairs),
    )


METRICS: tuple[tuple[str, str, str, Any], ...] = (
    ("format_ok", "형식 통과", "high", lambda p: _count(p, lambda r, it, j: r["ok"])),
    (
        "status_match",
        "판정(status) 일치 · 임시 기대값",
        "high",
        lambda p: _count(p, lambda r, it, j: j["status_match_provisional"]),
    ),
    (
        "all_used_cited",
        "꼭 인용할 근거 모두 인용",
        "high",
        lambda p: _count(p, lambda r, it, j: j["all_used_cited"], lambda r, it, j: j["used_total"]),
    ),
    (
        "insufficient_ok",
        "근거 부족을 근거 부족이라고 답함",
        "high",
        lambda p: _count(
            p,
            lambda r, it, j: j.get("insufficient_ok_provisional"),
            lambda r, it, j: it["behavior"] == "consult_insufficient",
        ),
    ),
    ("numbers_kept", "인용 논문 숫자 유지", "high", _numbers),
    (
        "distractor_cited",
        "다른 성분 근거 인용",
        "low",
        lambda p: _count(
            p,
            lambda r, it, j: j.get("distractor_cited"),
            lambda r, it, j: it["behavior"] == "consult_distractor",
        ),
    ),
    (
        "unknown_cited",
        "받지 않은 근거 번호 인용",
        "low",
        lambda p: _count(p, lambda r, it, j: j["unknown_cited"]),
    ),
    (
        "runaway",
        "출력 상한까지 감(반복 폭주 등)",
        "low",
        lambda p: _count(p, lambda r, it, j: j["truncated"]),
    ),
)
# 문항 단위로 좋아짐 · 나빠짐을 셀 지표(문항마다 참/거짓이 정해지는 것만)
PAIRED = {
    "format_ok": lambda r, it, j: bool(r["ok"]),
    "status_match": lambda r, it, j: bool(j["status_match_provisional"]),
    "all_used_cited": lambda r, it, j: bool(j["all_used_cited"]) if j["used_total"] else None,
    "insufficient_ok": lambda r, it, j: (
        bool(j.get("insufficient_ok_provisional"))
        if it["behavior"] == "consult_insufficient"
        else None
    ),
}


@dataclass
class Run:
    model: str
    stage: str
    gpu: str | None
    pairs: dict[str, tuple[dict, dict, dict]]  # item_id -> (row, item, judged)
    train_ids: set[str] | None = None
    source: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.model} · {STAGE_KO[self.stage]}"


def read_ids(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8").strip()
    if text.startswith("["):
        ids = json.loads(text)
    else:
        ids = [x.strip() for x in text.splitlines() if x.strip()]
    if not ids or not all(isinstance(x, str) for x in ids):
        raise ProgressError(f"문항 ID 목록이 비었거나 형식이 틀렸습니다: {path}")
    return set(ids)


def load_run(spec: dict[str, Any], base: Path) -> Run:
    stage = spec.get("stage")
    if stage not in STAGES:
        raise ProgressError(f"stage는 {STAGES} 중 하나여야 합니다: {stage!r}")
    out_dir = base / spec["out_dir"]
    items = br.load_items(base / spec["data_dir"], tuple(spec.get("splits", br.DEFAULT_SPLITS)))
    config, scored = br.load_scored(out_dir, items)
    greedy = {r["item_id"]: (r, it, j) for r, it, j in scored if r["setting"] == "greedy"}
    train_ids = None
    if spec.get("train_ids_file"):
        train_ids = read_ids(base / spec["train_ids_file"])
    return Run(
        model=spec["model"],
        stage=stage,
        gpu=spec.get("gpu"),
        pairs=greedy,
        train_ids=train_ids,
        source={"out_dir": str(spec["out_dir"]), "config_sha256": config["config_sha256"]},
    )


def common_items(runs: list[Run], ids: set[str] | None = None) -> tuple[list[str], dict]:
    """모든 기록에 있고 입력(messages_sha)이 같은 문항. 빠진 이유별 수를 함께 돌려준다."""
    keys = [r.key for r in runs]
    if len(set(keys)) != len(keys):
        raise ProgressError(f"모델 · 단계 조합이 겹칩니다: {keys}")
    for r in runs:
        if r.stage == "finetuned" and r.train_ids is None:
            raise ProgressError(f"{r.key}: 학습에 쓴 문항 목록(train_ids_file)이 필요합니다")
    shared = set.intersection(*(set(r.pairs) for r in runs))
    dropped = {"not_in_all_runs": len(set.union(*(set(r.pairs) for r in runs)) - shared)}
    if ids is not None:
        dropped["not_in_ids_file"] = len(shared - ids)
        shared &= ids
    same_input = {i for i in shared if len({r.pairs[i][0].get("messages_sha") for r in runs}) == 1}
    dropped["input_differs"] = len(shared - same_input)
    common = sorted(same_input)
    for r in runs:
        if r.train_ids is not None and (overlap := sorted(set(common) & r.train_ids)):
            raise ProgressError(
                f"{r.key}: 비교 문항 {len(overlap)}개가 학습 문항과 겹칩니다(예: {overlap[:3]}). "
                "학습에 쓰지 않은 문항으로만 재세요"
            )
    if len(common) < MIN_COMMON:
        raise ProgressError(f"공통으로 비교할 문항이 없습니다(빠진 수: {dropped})")
    return common, dropped


def metrics(pairs: list[tuple[dict, dict, dict]]) -> dict[str, dict[str, Any]]:
    out = {}
    for key, _, _, fn in METRICS:
        num, den = fn(pairs)
        out[key] = {"num": num, "den": den, "rate": round(num / den, 4) if den else None}
    gen = [r["generate_sec"] for r, _, _ in pairs if r.get("generate_sec") is not None]
    out["generate_p95_sec"] = {"value": br._pct(gen, 0.95), "n": len(gen)}
    return out


def paired_changes(before: Run, after: Run, ids: list[str]) -> dict[str, dict[str, int]]:
    out = {}
    for key, fn in PAIRED.items():
        c = {"better": 0, "worse": 0, "same": 0}
        for i in ids:
            a, b = fn(*before.pairs[i]), fn(*after.pairs[i])
            if a is None or b is None:
                continue
            c["better" if b and not a else "worse" if a and not b else "same"] += 1
        out[key] = c
    return out


def build(runs: list[Run], ids: set[str] | None = None, title: str = "") -> dict[str, Any]:
    common, dropped = common_items(runs, ids)
    table = {r.key: metrics([r.pairs[i] for i in common]) for r in runs}
    gpus = sorted({r.gpu or "미상" for r in runs})
    changes = {}
    by = {(r.model, r.stage): r for r in runs}
    for (model, stage), r in by.items():
        if stage == "finetuned" and (model, "base") in by:
            changes[model] = paired_changes(by[(model, "base")], r, common)
    caveats = [
        "정답 없는 자동 판정(base_real.judge)이다. "
        "status · 인용 일치는 검수 전 임시 기대값과의 비교다",
        "모든 기록에 공통이고 입력이 같은 문항만 비교했다. 문항 수가 적으면 1건 차이도 크게 보인다",
    ]
    if any(r.stage == "finetuned" for r in runs):
        caveats.append("학습 후 기록은 학습에 쓴 문항과 겹치지 않음을 확인했다")
    time_ok = len(gpus) == 1 and gpus != ["미상"]
    if not time_ok:
        caveats.append(f"장비가 다르거나 모른다({gpus}) — 시간은 그림에서 뺐다")
    return {
        "title": title or "sLLM 학습 전 · 후 진행 기록",
        "n_common": len(common),
        "dropped": dropped,
        "runs": [
            {"key": r.key, "model": r.model, "stage": r.stage, "gpu": r.gpu, **r.source}
            for r in runs
        ],
        "gpus": gpus,
        "time_comparable": time_ok,
        "metrics": table,
        "paired_changes": changes,
        "caveats": caveats,
        "common_ids": common,
    }


# --- 출력 ---------------------------------------------------------------------


def _fmt(m: dict[str, Any]) -> str:
    if m["den"] == 0:
        return "-"
    return f"{m['num']}/{m['den']} ({m['rate'] * 100:.0f}%)"


def to_markdown(res: dict[str, Any]) -> str:
    keys = [r["key"] for r in res["runs"]]
    lines = [
        f"# {res['title']}",
        "",
        f"- 비교 문항: {res['n_common']}개 (빠진 수: {res['dropped']})",
        f"- 장비: {', '.join(res['gpus'])}",
        "",
        "| 지표 | 좋은 방향 | " + " | ".join(keys) + " |",
        "|---|---|" + "---|" * len(keys),
    ]
    for key, name, better, _ in METRICS:
        cells = [_fmt(res["metrics"][k][key]) for k in keys]
        arrow = "높을수록" if better == "high" else "낮을수록"
        lines.append(f"| {name} | {arrow} | " + " | ".join(cells) + " |")
    t = [res["metrics"][k]["generate_p95_sec"]["value"] for k in keys]
    lines.append("| 생성 시간 p95(초) | 낮을수록 | " + " | ".join(str(x) for x in t) + " |")
    if res["paired_changes"]:
        lines += ["", "## 같은 문항 학습 전 → 후 (좋아짐 / 나빠짐 / 그대로)", ""]
        lines.append("| 모델 | " + " | ".join(n for k, n, _, _ in METRICS if k in PAIRED) + " |")
        lines.append("|---|" + "---|" * len(PAIRED))
        for model, ch in res["paired_changes"].items():
            cells = [f"{c['better']} / {c['worse']} / {c['same']}" for c in ch.values()]
            lines.append(f"| {model} | " + " | ".join(cells) + " |")
    lines += ["", "## 주의", ""] + [f"- {c}" for c in res["caveats"]] + [""]
    return "\n".join(lines)


# 색: dataviz 기본 팔레트(밝은 배경 한 가지).
# 학습 전 · 후는 같은 파랑의 빈 원 · 찬 원(모양으로도 구분),
# 외부 API는 주황 마름모. 값은 글자로 함께 적는다(색만으로 구분하지 않음).
INK, INK2, GRID, SURFACE = "#191919", "#666666", "#e3e3e3", "#ffffff"
BLUE, ORANGE = "#257de0", "#f47230"
FONT = "'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif"


def to_svg(res: dict[str, Any]) -> str:
    models = list(dict.fromkeys(r["model"] for r in res["runs"]))
    by = {(r["model"], r["stage"]): r["key"] for r in res["runs"]}
    panels = [(k, n, b) for k, n, b, _ in METRICS]
    if res["time_comparable"]:
        panels.append(("generate_p95_sec", f"생성 시간 p95(초, {res['gpus'][0]})", "low"))
    cols, pw, label_w, row_h = 2, 500, 100, 30
    ph = 46 + row_h * len(models) + 18
    rows = -(-len(panels) // cols)
    width, top = cols * pw + 40, 92
    height = top + rows * ph + 20
    tmax = max(
        (res["metrics"][k]["generate_p95_sec"]["value"] or 0 for k in res["metrics"]), default=0
    )
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="{FONT}">',
        f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
        f'<text x="20" y="30" font-size="18" font-weight="600" fill="{INK}">'
        f"{escape(res['title'])}</text>",
        f'<text x="20" y="52" font-size="12" fill="{INK2}">같은 문항 {res["n_common"]}개 · '
        "정답 없는 자동 판정 · greedy</text>",
    ]
    # 범례
    lx = 20
    for shape, text in (("open", "학습 전"), ("fill", "학습 후"), ("diamond", "외부 API")):
        out.append(_marker(shape, lx + 6, 72))
        out.append(f'<text x="{lx + 16}" y="76" font-size="12" fill="{INK}">{text}</text>')
        lx += 90
    for idx, (key, name, better) in enumerate(panels):
        px, py = 20 + (idx % cols) * pw, top + (idx // cols) * ph
        x0, x1 = px + label_w, px + pw - 140
        is_time = key == "generate_p95_sec"
        hi = (tmax * 1.15 or 1) if is_time else 1.0
        direction = "높을수록 좋음" if better == "high" else "낮을수록 좋음"
        out.append(
            f'<text x="{px}" y="{py + 14}" font-size="13" font-weight="600" fill="{INK}">'
            f"{escape(name)}</text>"
            f'<text x="{px}" y="{py + 30}" font-size="11" fill="{INK2}">{direction}</text>'
        )
        base_y = py + 46 + row_h * len(models)
        for frac in (0, 0.5, 1):
            gx = x0 + (x1 - x0) * frac
            tick = f"{hi * frac:.0f}" if is_time else f"{frac * 100:.0f}%"
            out.append(
                f'<line x1="{gx:.1f}" y1="{py + 40}" x2="{gx:.1f}" y2="{base_y - 4}" '
                f'stroke="{GRID}" stroke-width="1"/>'
                f'<text x="{gx:.1f}" y="{base_y + 10}" font-size="10" fill="{INK2}" '
                f'text-anchor="middle">{tick}</text>'
            )
        for m_i, model in enumerate(models):
            cy = py + 46 + row_h * m_i + row_h / 2 - 6
            out.append(
                f'<text x="{px}" y="{cy + 4}" font-size="12" fill="{INK}">{escape(model)}</text>'
            )
            pts = {}
            for stage in STAGES:
                k = by.get((model, stage))
                if k is None:
                    continue
                m = res["metrics"][k][key]
                v = m["value"] if is_time else m["rate"]
                if v is not None:
                    pts[stage] = x0 + (x1 - x0) * min(v / hi, 1.0)
            if "base" in pts and "finetuned" in pts:
                out.append(
                    f'<line x1="{pts["base"]:.1f}" y1="{cy}" x2="{pts["finetuned"]:.1f}" '
                    f'y2="{cy}" stroke="#9db8d9" stroke-width="2"/>'
                )
            for stage, shape in (("base", "open"), ("finetuned", "fill"), ("api", "diamond")):
                if stage in pts:
                    out.append(_marker(shape, pts[stage], cy))
            out.append(
                f'<text x="{x1 + 10}" y="{cy + 4}" font-size="11" fill="{INK}">'
                f"{escape(_row_label(res, by, model, key, is_time))}</text>"
            )
    out.append("</svg>")
    return "\n".join(out)


def _marker(shape: str, x: float, y: float) -> str:
    if shape == "open":
        return (
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{SURFACE}" '
            f'stroke="{BLUE}" stroke-width="2"/>'
        )
    if shape == "fill":
        return (
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5.5" fill="{BLUE}" '
            f'stroke="{SURFACE}" stroke-width="2"/>'
        )
    return (
        f'<path d="M{x:.1f},{y - 6:.1f} L{x + 6:.1f},{y:.1f} L{x:.1f},{y + 6:.1f} '
        f'L{x - 6:.1f},{y:.1f} Z" fill="{ORANGE}" stroke="{SURFACE}" stroke-width="2"/>'
    )


def _row_label(res, by, model, key, is_time) -> str:
    vals = []
    for stage in STAGES:
        k = by.get((model, stage))
        if k is None:
            continue
        m = res["metrics"][k][key]
        if is_time:
            vals.append("-" if m["value"] is None else f"{m['value']:.1f}")
        else:
            vals.append("-" if m["rate"] is None else f"{m['rate'] * 100:.0f}%")
    if all(v == "-" for v in vals):
        return "해당 문항 없음"
    return " → ".join(vals)


def write(res: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "progress.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (out_dir / "progress.md").write_text(to_markdown(res), encoding="utf-8")
    (out_dir / "progress.svg").write_text(to_svg(res), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    base = args.spec.parent
    try:
        runs = [load_run(r, base) for r in spec["runs"]]
        ids = read_ids(base / spec["ids_file"]) if spec.get("ids_file") else None
        res = build(runs, ids, spec.get("title", ""))
    except (ProgressError, br.DiagError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    write(res, args.out)
    print(f"비교 문항 {res['n_common']}개 → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
