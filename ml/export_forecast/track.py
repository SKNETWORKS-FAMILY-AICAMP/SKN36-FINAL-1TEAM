"""새 실적 확인 도구 (WORKLOG [14]). 예측을 실적보다 먼저 동결하고, 실적이 나오면 채점한다.

실행 (ml 폴더에서):
    # 1) 새 달 자료를 받으면, 그 달을 기준월로 1~3개월 예측을 동결한다(실적 공개 전에).
    uv run python -m export_forecast.track freeze --data <합본 CSV>
    # 2) 동결한 예측 전부를 지금 자료의 실적으로 채점한다. 판정 근거만 출력한다.
    uv run python -m export_forecast.track score --data <합본 CSV>

원칙
- 동결 파일은 다시 쓰지 않는다(open('x')). 같은 기준월을 다시 동결하면 거부한다.
- 판정 규칙(RULES)은 첫 동결 때 rules.json으로 고정한다. 코드의 규칙이 바뀌면 거부한다.
- 기준월은 14개국 자료가 모두 있는 마지막 달이다. 일부 나라만 나온 달은 버린다.
- 동결할 때 그때 쓴 실적 표(actuals_snapshot.csv)도 보관해, 관세청이 고친 값을 찾을 수 있게 한다.
- 실적은 "처음 본 값"(first_seen.csv)과 "지금 자료의 값" 두 가지로 채점한다. 판정 근거는 처음 본 값.
- 서비스 교체는 사람이 결정한다. 새 목표월 3개는 운영상 최소 조건이지 통계적 확신이 아니다.
"""

import argparse
import hashlib
import importlib.metadata
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from export_forecast import horizon as hz
from export_forecast import run_compare as rc
from export_forecast import run_seasonal_v2 as v2
from export_forecast.data import COUNTRIES, DEFAULT_COLUMNS, load_checked
from export_forecast.metrics import bias, wape
from export_forecast.run import file_sha256

BASELINE = "moving_average_3"
REGISTRY_VERSION = "v1 (2026-12-19)"
METHODS = {
    BASELINE: {"horizons": [1, 2, 3], "role": "서비스 (WORKLOG [9])"},
    "seas_half": {"horizons": [1, 2, 3], "role": "화면 시안 (WORKLOG [13])"},
    "ridge_a1": {"horizons": [1], "role": "잠정 후보, 2018 시작 (WORKLOG [11])"},
    "theta": {"horizons": [2, 3], "role": "잠정 후보, 2018 시작 (WORKLOG [11])"},
}
# 경험적 10~90% 범위: 개발 구간 상대오차 분위수(미래 포함률 미검증). 값은 각 실험의 decisions.json
INTERVALS = {
    BASELINE: {
        1: (-0.23770665844066677, 0.4450765548162251),
        2: (-0.22102008808214396, 0.4710796268453935),
        3: (-0.2345764200157091, 0.6104020092279099),
        "source": "outputs/seasonal/decisions.json (WORKLOG [12])",
    },
    "seas_half": {
        1: (-0.24565835530277416, 0.4101111130879816),
        2: (-0.23983451948341777, 0.486797203024508),
        3: (-0.23302501477998158, 0.5512954606948801),
        "source": "outputs/seasonal_v2/decisions.json (WORKLOG [13])",
    },
}
MIN_TARGET_MONTHS = 3
MARGIN = 0.01
CHECK_TOLERANCE = 1e-6  # 기존 저장 예측과의 상대 차이 허용값
REVISION_TOLERANCE = 0.05  # 실적 정정 감지: 자료가 천 달러 소수 첫째 자리까지라 절반 단위
FROZEN_FILES = ("forecasts.csv", "actuals_snapshot.csv", "meta.json")
# 후기록(seal)을 허용하는 옛 형식 폴더. 12/19 첫 동결 두 개뿐이다. 다른 폴더는 봉인하지 않는다.
LEGACY_SEALABLE = ("o2026-11", "o2026-11_v2")
RULES = {
    "version": "rules-v1, 2026-12-19 기록 (2026-12 실적 공개 전)",
    "baseline": BASELINE,
    "complete_target_month": (
        "기간별로 후보와 MA3가 같은 기준월·같은 14개국 예측을 갖고, "
        "14개국 실적이 모두 있는 목표월. "
        "국가 14개를 14번 시험으로 세지 않는다. 정정 실적을 다시 채점해도 새 목표월로 세지 않는다."
    ),
    "min_target_months": MIN_TARGET_MONTHS,
    "improvement": {
        "methods": ["ridge_a1", "theta"],
        "rule": "새 목표월 3개 이상에서 합산 WAPE가 MA3보다 1%p 이상 낮고, 미국 제외 WAPE와 "
        "국가 평균 WAPE가 MA3보다 나쁘지 않다 (WORKLOG [11] 교체 기준).",
    },
    "tolerance": {
        "methods": ["seas_half"],
        "rule": "새 목표월 3개 이상에서 14개국 WAPE와 미국 제외 WAPE가 모두 MA3보다 1%p 넘게 "
        "나쁘지 않다 (사용자 [12] 허용 기준, 제안값).",
        "meaning": "달별 변화를 보여 주면서 오차 증가를 정한 범위 안에 두는지 보는 화면 사용 기준. "
        "정확도 향상이나 통계적 비열등성 입증이 아니다.",
    },
    "margin": MARGIN,
    "primary_actuals": "처음 본 실적(first_seen) 기준으로 근거를 내고, "
    "지금 자료(정정 반영) 결과를 함께 보고",
    "decision": "도구는 근거만 출력한다. 서비스 교체는 사람이 결정한다. 3개월은 운영상 최소 "
    "조건이며 통계적 확신을 보장하지 않는다.",
    "check_tolerance": f"기존 저장 예측과 비교할 때 상대 차이 {CHECK_TOLERANCE} 이하면 일치",
}
# 추가 등록(기존 v1 동결 파일·규칙은 그대로 두고, 방법만 더한다). 폴더 이름 o{기준월}_{버전}
ADDENDA = {
    "v2": {
        "methods": {"hybrid_usa_cma": {"horizons": [1, 3], "role": "잠정 후보 (WORKLOG [15])"}},
        "rules": {
            "version": "rules-v2 추가분, 2026-12-19 기록 (2026-12 실적 공개 전)",
            "improvement_methods_added": ["hybrid_usa_cma"],
            "rule": "rules-v1의 개선 기준(improvement)과 같다.",
            "note": "미국 = seas_cma, 나머지 13개국 = MA3. [13]에서 본 미국 성적에서 나온 후속 "
            "가설이고, 참고 구간(2026-06~11)에서는 MA3보다 나빴다. 사전 규칙대로 등록한다.",
        },
    },
    "v3": {
        "methods": {"wma_3": {"horizons": [1, 2, 3], "role": "잠정 후보 (WORKLOG [21])"}},
        "rules": {
            "version": "rules-v3 추가분, 2026-12-21 기록 "
            "(2026-12 실적 공개 전, 개발 구간 WMA 성적을 보기 전)",
            "improvement_methods_added": ["wma_3"],
            "rule": "rules-v1의 개선 기준(improvement)과 같다.",
            "formula": "기준월 o의 1·2·3개월 예측 = 0.5 × y[o] + 0.3 × y[o-1] + 0.2 × y[o-2] "
            "(세 기간 같은 값). 예측 구간은 만들지 않는다.",
            "weights": {"lag_1": 0.5, "lag_2": 0.3, "lag_3": 0.2},
            "horizons": [1, 2, 3],
            "note": "사용자 질문(최근 달에 비중을 더 주면?)에서 나온 후속 가설. 비중은 개발 구간 "
            "성적을 보지 않고 정했고 바꾸지 않는다. 비중을 바꾸면 wma_3·v3를 다시 쓰지 않고 새 "
            "이름·버전으로 등록한다. 직전 달(비중 100%)이 개발 구간에서 MA3보다 나빴던 것은 참고 "
            "관찰일 뿐 이 방법의 성능 근거가 아니다.",
        },
    },
}
WMA_WEIGHTS = ADDENDA["v3"]["rules"]["weights"]
ALL_METHODS = {**METHODS, **{k: v for a in ADDENDA.values() for k, v in a["methods"].items()}}
IMPROVEMENT = [
    *RULES["improvement"]["methods"],
    *(m for a in ADDENDA.values() for m in a["rules"]["improvement_methods_added"]),
]
CODE_DIR = Path(__file__).resolve().parent


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_new(path: Path, text: str) -> None:
    """새 파일로만 쓴다. newline=""로 써서 파일 바이트가 text와 같다(해시 검증용)."""
    with path.open("x", encoding="utf-8", newline="") as file:
        file.write(text)


def _git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", *args], cwd=CODE_DIR, capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _append_ledger(out: Path, entry: dict) -> None:
    with (out / "ledger.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def ensure_rules(out: Path, version: str = "v1", create: bool = True) -> str:
    """첫 실행이면 규칙 파일을 쓰고, 이후에는 코드의 규칙과 같은지 확인한다. 해시를 돌려준다.

    v1은 rules.json, 추가 등록은 rules_{버전}.json. create=False면 없을 때 쓰지 않는다.
    """
    rules = RULES if version == "v1" else ADDENDA[version]["rules"]
    text = json.dumps(rules, ensure_ascii=False, indent=2)
    path = out / ("rules.json" if version == "v1" else f"rules_{version}.json")
    if not path.exists() and not create:
        return ""
    if not path.exists():
        _write_new(path, text)
    elif path.read_text(encoding="utf-8") != text:
        raise SystemExit(
            f"{path}의 규칙이 코드와 다릅니다. 규칙을 바꾸려면 새 버전으로 기록하세요."
        )
    return _sha_text(text)


def make_forecasts(series: pd.DataFrame) -> pd.DataFrame:
    """기준월(자료의 마지막 달)의 1~3개월 예측. 등록된 방법(METHODS)만."""
    origin = series["month"].max()
    frames = []
    for h in hz.HORIZONS:
        table = v2.extend(series, hz.build_horizon_table(series, h))
        part = table[table["origin_month"] == origin]
        for name, column in ((BASELINE, "ma_3"), ("seas_half", "seas_half")):
            frames.append(
                pd.DataFrame(
                    {"horizon": h, "month": part["month"].astype(str).to_numpy(),
                     "country": part["country"].to_numpy(), "model": name,
                     "pred": part[column].to_numpy(float)}
                )
            )  # fmt: skip
    chosen = {h: name for name, spec in METHODS.items() if name in ("ridge_a1", "theta")
              for h in spec["horizons"]}  # fmt: skip
    candidates = rc.forecast_frozen(series, chosen)
    frames.append(candidates[candidates["model"] != BASELINE].drop(columns="origin_month"))
    out = pd.concat(frames, ignore_index=True)
    out.insert(0, "origin_month", str(origin))

    low, high = np.full(len(out), np.nan), np.full(len(out), np.nan)
    for i, (name, h) in enumerate(zip(out["model"], out["horizon"], strict=True)):
        if name in INTERVALS:
            q10, q90 = INTERVALS[name][h]
            low[i], high[i] = out["pred"].iloc[i] * (1 + q10), out["pred"].iloc[i] * (1 + q90)
    out["pred_low"], out["pred_high"] = low, high

    expected = sum(len(spec["horizons"]) for spec in METHODS.values()) * len(COUNTRIES)
    if len(out) != expected or out.duplicated(["horizon", "country", "model"]).any():
        raise SystemExit(f"예측 행 수가 다릅니다: {len(out)} (기대 {expected})")
    if not (np.isfinite(out["pred"]) & (out["pred"] > 0)).all():
        raise SystemExit("예측에 빈 값·0 이하 값이 있습니다.")
    return out


def _addendum_pred(version: str, part: pd.DataFrame) -> tuple[str, np.ndarray]:
    """추가 등록 방법의 (이름, 예측값). 기준월 o 한 줄씩."""
    if version == "v2":  # 미국 seas_cma, 나머지 MA3
        return "hybrid_usa_cma", np.where(part["country"] == "USA", part["seas_cma"], part["ma_3"])
    if version == "v3":  # 가중 이동평균 (lag_1 = y[o])
        pred = sum(weight * part[lag].to_numpy(float) for lag, weight in WMA_WEIGHTS.items())
        return "wma_3", pred
    raise SystemExit(f"모르는 추가 등록 버전입니다: {version}")


def make_addendum_forecasts(series: pd.DataFrame, version: str) -> pd.DataFrame:
    """추가 등록 방법의 예측(구간 없음). v2: hybrid_usa_cma, v3: wma_3."""
    origin = series["month"].max()
    ((name, spec),) = ADDENDA[version]["methods"].items()
    frames = []
    for h in spec["horizons"]:
        table = v2.extend(series, hz.build_horizon_table(series, h))
        part = table[table["origin_month"] == origin]
        model, pred = _addendum_pred(version, part)
        if model != name:
            raise SystemExit(f"{version} 방법 이름이 등록과 다릅니다: {model}")
        frames.append(
            pd.DataFrame(
                {"origin_month": str(origin), "horizon": h,
                 "month": part["month"].astype(str).to_numpy(),
                 "country": part["country"].to_numpy(), "model": name,
                 "pred": np.asarray(pred, dtype=float), "pred_low": np.nan, "pred_high": np.nan}
            )
        )  # fmt: skip
    out = pd.concat(frames, ignore_index=True)
    if (
        len(out) != len(spec["horizons"]) * len(COUNTRIES)
        or out.duplicated(["horizon", "country"]).any()
    ):
        raise SystemExit(f"추가 등록 예측 행 수가 다르거나 중복됩니다: {len(out)}")
    if not (np.isfinite(out["pred"]) & (out["pred"] > 0)).all():
        raise SystemExit("추가 등록 예측에 빈 값·0 이하 값이 있습니다.")
    return out


def compare_saved(forecasts: pd.DataFrame, path: Path) -> dict:
    """같은 기준월의 기존 저장 예측과 값이 같은지.

    저장 파일에 있는 방법의 행이 **전부** 맞아야 일치로 본다.
    """
    saved = pd.read_csv(path)
    saved["month"] = saved["month"].astype(str)
    if "origin_month" in saved:
        saved = saved[saved["origin_month"].astype(str) == forecasts["origin_month"].iloc[0]]
    keys = ["horizon", "month", "country", "model"]
    expected = forecasts[forecasts["model"].isin(saved["model"].unique())]
    saved = saved[saved["model"].isin(expected["model"].unique())]
    result = {"file": str(path), "expected_rows": len(expected), "matched_rows": 0,
              "models": sorted(expected["model"].unique()), "max_relative_gap": None,
              "same": False}  # fmt: skip
    if saved.duplicated(keys).any() or expected.duplicated(keys).any():
        return result | {"reason": "비교 키 중복"}
    if set(map(tuple, saved[keys].to_numpy())) != set(map(tuple, expected[keys].to_numpy())):
        return result | {"reason": "키 집합이 다름"}
    both = expected.merge(
        saved[[*keys, "pred"]], on=keys, suffixes=("", "_saved"), validate="one_to_one"
    )
    gap = (both["pred"] / both["pred_saved"] - 1).abs()
    return result | {
        "matched_rows": len(both),
        "max_relative_gap": float(gap.max()) if len(both) else None,
        "same": bool(len(both) == len(expected) > 0 and gap.max() <= CHECK_TOLERANCE),
    }


def update_first_seen(out: Path, series: pd.DataFrame, source_sha: str, now: str) -> int:
    """처음 보는 (국가, 월) 실적을 first_seen.csv에 더한다. 이미 있는 값은 바꾸지 않는다.

    "이 도구가 처음 확인한 실적"이지 관세청의 최초 발표값이라는 보장은 없다.
    """
    path = out / "first_seen.csv"
    new = series.assign(month=series["month"].astype(str), source_sha256=source_sha, seen_at=now)
    if path.exists():
        old = pd.read_csv(path, dtype={"month": str})
        seen = set(zip(old["country"], old["month"], strict=True))
        new = new[[k not in seen for k in zip(new["country"], new["month"], strict=True)]]
        new.to_csv(path, mode="a", header=False, index=False, lineterminator="\n")
    else:
        new.to_csv(path, index=False, lineterminator="\n")
    return len(new)


def _forecasts_hash_ok(folder: Path, recorded: str) -> tuple[bool, bool]:
    """예측 파일 해시가 meta 기록과 맞는지. (맞음, 옛 줄바꿈 보정 사용 여부)

    12/19 첫 동결 파일은 윈도 텍스트 모드로 써서 줄 끝이 \\r\\r\\n이 됐다(내용은 같음).
    기록된 해시는 쓰기 전 텍스트 기준이므로 \\r\\r\\n → \\r\\n으로 되돌려 확인한다.
    """
    raw = (folder / "forecasts.csv").read_bytes().decode("utf-8")
    if _sha_text(raw) == recorded:
        return True, False
    return _sha_text(raw.replace("\r\r\n", "\r\n")) == recorded, True


def _write_manifest(folder: Path, note: str) -> dict:
    manifest = {
        "files": {name: file_sha256(folder / name) for name in FROZEN_FILES},
        "written_at": datetime.now(UTC).isoformat(),
        "note": note,
    }
    _write_new(folder / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest


def seal(out: Path) -> list[str]:
    """manifest.json이 없는 **옛 형식** 동결 폴더에 파일 해시를 기록한다(예측 해시를 확인한 뒤에만).

    옛 형식 = meta에 snapshot_sha256이 없는 12/19 첫 동결 폴더. 새 형식 폴더는 동결 때 manifest를
    쓰므로, manifest가 없으면 복구하지 않고 멈춘다. 옛 폴더의 스냅샷은 후기록 이전의 무결성을
    완전히 증명하지 못한다(예측 해시만 동결 기록으로 확인 가능).
    """
    sealed = []
    for folder in sorted(p for p in out.glob("o*") if p.is_dir()):
        if (folder / "manifest.json").exists():
            continue
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        if folder.name not in LEGACY_SEALABLE:
            raise SystemExit(f"{folder}: 후기록을 허용한 옛 폴더({LEGACY_SEALABLE})가 아닙니다.")
        if "snapshot_sha256" in meta:
            raise SystemExit(
                f"{folder}: 새 형식 동결 폴더의 manifest가 없습니다. 복구하지 않습니다."
            )
        ok, legacy = _forecasts_hash_ok(folder, meta["forecasts_sha256"])
        if not ok:
            raise SystemExit(f"{folder}: 예측 파일이 동결 기록과 다릅니다. 봉인하지 않습니다.")
        _write_manifest(folder, f"후기록(seal). 예측 해시 확인, 옛 줄바꿈 보정 {legacy}")
        sealed.append(folder.name)
    return sealed


def verify_folder(folder: Path, out: Path) -> dict:
    """채점 전에 동결 폴더를 검사한다. 문제가 있으면 멈춘다."""
    missing = [n for n in (*FROZEN_FILES, "manifest.json") if not (folder / n).exists()]
    if missing:
        raise SystemExit(f"{folder}: 파일이 없습니다 {missing}. 옛 폴더면 `track seal`을 먼저.")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if set(manifest.get("files", {})) != set(FROZEN_FILES):
        raise SystemExit(f"{folder}: manifest에 필수 파일 해시가 모두 있지 않습니다.")
    for name, recorded in manifest["files"].items():
        if file_sha256(folder / name) != recorded:
            raise SystemExit(f"{folder / name}: 동결 뒤 바뀌었습니다.")
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    ok, _ = _forecasts_hash_ok(folder, meta["forecasts_sha256"])
    if not ok:
        raise SystemExit(f"{folder}: 예측 해시가 meta 기록과 다릅니다.")
    snapshot = (folder / "actuals_snapshot.csv").read_bytes().decode("utf-8")
    if "snapshot_sha256" in meta and _sha_text(snapshot) != meta["snapshot_sha256"]:
        raise SystemExit(f"{folder}: 실적 스냅샷 해시가 meta 기록과 다릅니다.")
    version = "v1" if "_" not in folder.name else folder.name.split("_", 1)[1]
    if meta["rules_sha256"] != ensure_rules(out, version, create=False):
        raise SystemExit(f"{folder}: 동결 때 규칙과 지금 규칙 파일이 다릅니다.")
    frame = pd.read_csv(folder / "forecasts.csv", dtype={"month": str, "origin_month": str})
    allowed = METHODS if version == "v1" else ADDENDA[version]["methods"]
    if not set(frame["model"]) <= set(allowed):
        raise SystemExit(f"{folder}: 등록되지 않은 방법이 있습니다 {set(frame['model'])}")
    if frame.duplicated(["origin_month", "horizon", "country", "model"]).any():
        raise SystemExit(f"{folder}: 예측 키가 중복됩니다.")
    return frame.assign(
        registry=version, frozen_at=meta["created_at"], data_sha256=meta["data_sha256"]
    )


def freeze(
    data: Path,
    out: Path,
    first_month: pd.Period,
    check_against: list[Path],
    version: str = "v1",
) -> Path:
    series = load_checked(data, DEFAULT_COLUMNS, first_month, last_month=None)
    origin = series["month"].max()
    out.mkdir(parents=True, exist_ok=True)
    rules_sha = ensure_rules(out, version)
    folder = out / (f"o{origin}" if version == "v1" else f"o{origin}_{version}")
    try:
        folder.mkdir()
    except FileExistsError as error:
        raise SystemExit(f"기준월 {origin}은 이미 동결했습니다: {folder}") from error

    now = datetime.now(UTC).isoformat()
    if version == "v1":
        forecasts = make_forecasts(series)
    else:
        forecasts = make_addendum_forecasts(series, version)
    checks = [compare_saved(forecasts, path) for path in check_against]
    forecasts_text = forecasts.to_csv(index=False, lineterminator="\n")
    _write_new(folder / "forecasts.csv", forecasts_text)
    snapshot = series.assign(month=series["month"].astype(str))
    snapshot_text = snapshot.to_csv(index=False, lineterminator="\n")
    _write_new(folder / "actuals_snapshot.csv", snapshot_text)
    meta = {
        "origin_month": str(origin),
        "created_at": now,
        "data_file": data.name,
        "data_sha256": file_sha256(data),
        "first_month": str(first_month),
        "registry_version": REGISTRY_VERSION if version == "v1" else version,
        "methods": METHODS if version == "v1" else ADDENDA[version]["methods"],
        "intervals": {k: {str(h): v for h, v in spec.items()} for k, spec in INTERVALS.items()},
        "rules_sha256": rules_sha,
        "forecasts_sha256": _sha_text(forecasts_text),
        "snapshot_sha256": _sha_text(snapshot_text),
        "git_commit": _git("rev-parse", "HEAD"),
        "git_dirty_files": _git("status", "--porcelain", "--", ".").splitlines(),
        "source_sha256": {p.name: file_sha256(p) for p in sorted(CODE_DIR.glob("*.py"))},
        "versions": {
            name: importlib.metadata.version(name)
            for name in ("pandas", "numpy", "scikit-learn", "statsmodels", "lightgbm", "catboost")
        },
        "checks_against_saved": checks,
    }
    _write_new(folder / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    _write_manifest(folder, "동결 때 기록")
    added = update_first_seen(out, series, meta["data_sha256"], now)
    _append_ledger(out, {"action": "freeze", "origin_month": str(origin), "at": now,
                         "registry": version, "data_sha256": meta["data_sha256"],
                         "forecasts_sha256": meta["forecasts_sha256"],
                         "first_seen_added": added})  # fmt: skip

    print(f"[동결] 기준월 {origin} ({version}): {len(forecasts)}행 → {folder}")
    totals = forecasts.pivot_table(index="model", columns="month", values="pred", aggfunc="sum")
    print(totals.round(0).to_string())
    for check in checks:
        state = "일치" if check["same"] else "불일치"
        print(f"  기존 저장값 대조 {check['file']}: {state}, "
              f"{check['matched_rows']}/{check['expected_rows']}행, "
              f"최대 상대 차이 {check['max_relative_gap']}")  # fmt: skip
    return folder


def _metrics(rows: pd.DataFrame) -> dict:
    ex_usa = rows[rows["country"] != "USA"]
    by_country = rows.groupby("country")[["actual", "pred"]].apply(
        lambda g: wape(g["actual"], g["pred"])
    )
    return {
        "wape": wape(rows["actual"], rows["pred"]),
        "wape_ex_usa": wape(ex_usa["actual"], ex_usa["pred"]),
        "wape_country_mean": float(by_country.mean()),
        "bias": bias(rows["actual"], rows["pred"]),
    }


def mark_late(forecasts: pd.DataFrame, first_seen: pd.DataFrame) -> pd.DataFrame:
    """실적을 이미 확인한 뒤에 동결된 예측(late)을 표시한다. late는 새 검증에서 뺀다."""
    seen = first_seen[["country", "month", "seen_at"]]
    out = forecasts.merge(seen, on=["country", "month"], how="left")
    seen_at = pd.to_datetime(out["seen_at"], utc=True)
    out["late"] = seen_at.notna() & (pd.to_datetime(out["frozen_at"], utc=True) >= seen_at)
    return out.drop(columns="seen_at")


def evaluate(forecasts: pd.DataFrame, actuals: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """방법·기간별 성적과 규칙 근거. actuals: country, month(str), value.

    후보와 MA3는 같은 기준월·목표월·국가·기간으로 짝짓고, 같은 입력 자료(data_sha256)여야 한다.
    """
    usable = forecasts[~forecasts["late"]]
    joined = usable.merge(
        actuals.rename(columns={"value": "actual"}), on=["country", "month"], how="left"
    )
    rows, evidence = [], []
    for name, spec in ALL_METHODS.items():
        for h in spec["horizons"]:
            mine = joined[(joined["model"] == name) & (joined["horizon"] == h)]
            base = joined[(joined["model"] == BASELINE) & (joined["horizon"] == h)]
            late = forecasts[(forecasts["model"] == name) & (forecasts["horizon"] == h)]
            late_months = sorted(late.loc[late["late"], "month"].unique())
            if mine.empty and not late_months:
                continue  # 아직 동결한 적 없는 방법
            complete, waiting, partial, mismatch = [], [], [], []
            for month, group in mine.groupby("month"):
                base_group = base[base["month"] == month]
                inputs = set(group["data_sha256"]) | set(base_group["data_sha256"])
                if group["actual"].isna().all():
                    waiting.append(month)
                elif len(inputs) != 1 or set(group["origin_month"]) != set(
                    base_group["origin_month"]
                ):
                    mismatch.append(month)
                elif (
                    group["actual"].notna().sum() == len(COUNTRIES)
                    and set(group["country"]) == set(COUNTRIES)
                    and set(base_group["country"]) == set(COUNTRIES)
                ):
                    complete.append(month)
                else:
                    partial.append(month)
            entry = {"model": name, "horizon": h,
                     "registry": ",".join(sorted(set(mine["registry"]))),
                     "target_months": len(complete), "complete_months": complete,
                     "waiting_months": waiting, "incomplete_months": partial,
                     "input_mismatch_months": mismatch,
                     "late_excluded_months": late_months}  # fmt: skip
            if complete:
                score = _metrics(mine[mine["month"].isin(complete)])
                base_score = _metrics(base[base["month"].isin(complete)])
                entry |= {f"{k}": v for k, v in score.items()}
                entry |= {f"ma3_{k}": v for k, v in base_score.items()}
                if name in INTERVALS:
                    part = mine[mine["month"].isin(complete)]
                    inside = (part["actual"] >= part["pred_low"]) & (
                        part["actual"] <= part["pred_high"]
                    )
                    entry["interval_coverage"] = float(inside.mean())
            rows.append(entry)
            if name != BASELINE:
                evidence.append(_rule_evidence(entry, name))
    return pd.DataFrame(rows), evidence


def _rule_evidence(entry: dict, name: str) -> dict:
    out = {"model": name, "horizon": entry["horizon"], "target_months": entry["target_months"],
           "late_excluded": len(entry["late_excluded_months"]),
           "input_mismatch": len(entry["input_mismatch_months"])}  # fmt: skip
    if entry["target_months"] < MIN_TARGET_MONTHS:
        out["status"] = f"판정 보류 (새 목표월 {entry['target_months']}/{MIN_TARGET_MONTHS})"
        return out
    gap = entry["wape"] - entry["ma3_wape"]
    gap_ex = entry["wape_ex_usa"] - entry["ma3_wape_ex_usa"]
    gap_mean = entry["wape_country_mean"] - entry["ma3_wape_country_mean"]
    if name in IMPROVEMENT:
        met = gap <= -MARGIN and gap_ex <= 0 and gap_mean <= 0
        kind = "개선 기준"
    else:
        met = gap <= MARGIN and gap_ex <= MARGIN
        kind = "허용 기준(화면 사용)"
    out |= {"rule": kind, "wape_gap": gap, "wape_ex_usa_gap": gap_ex,
            "wape_country_mean_gap": gap_mean,
            "status": f"{kind} 충족" if met else f"{kind} 미충족"}  # fmt: skip
    return out


def _changed(old: pd.DataFrame, now: pd.DataFrame, label: str) -> pd.DataFrame:
    both = old.merge(now, on=["country", "month"], suffixes=("_before", "_now"))
    diff = (both["value_before"] - both["value_now"]).abs()
    return both[diff > REVISION_TOLERANCE].assign(compared_with=label)


def revisions(out: Path, series: pd.DataFrame) -> pd.DataFrame:
    """지금 자료의 실적이 ① 동결 때 실적 ② 처음 확인한 실적(first_seen)과 다른 (국가, 월)."""
    now = series.assign(month=series["month"].astype(str))[["country", "month", "value"]]
    frames = []
    for snapshot in sorted(out.glob("o*/actuals_snapshot.csv")):
        old = pd.read_csv(snapshot, dtype={"month": str})[["country", "month", "value"]]
        frames.append(_changed(old, now, f"snapshot {snapshot.parent.name}"))
    first = pd.read_csv(out / "first_seen.csv", dtype={"month": str})
    frames.append(_changed(first[["country", "month", "value"]], now, "first_seen"))
    return pd.concat(frames, ignore_index=True)


def score(data: Path, out: Path, first_month: pd.Period) -> Path:
    series = load_checked(data, DEFAULT_COLUMNS, first_month, last_month=None)
    ensure_rules(out)
    for version in ADDENDA:
        ensure_rules(out, version, create=False)
    folders = sorted(p for p in out.glob("o*") if p.is_dir())
    if not folders:
        raise SystemExit(f"동결한 예측이 없습니다: {out}")
    forecasts = pd.concat([verify_folder(f, out) for f in folders], ignore_index=True)
    if forecasts.duplicated(["origin_month", "horizon", "country", "model"]).any():
        raise SystemExit("여러 동결 폴더에 같은 예측 키가 있습니다(방법이 섞임).")

    now = datetime.now(UTC).isoformat()
    data_sha = file_sha256(data)
    added = update_first_seen(out, series, data_sha, now)
    first_seen = pd.read_csv(out / "first_seen.csv", dtype={"month": str})
    forecasts = mark_late(forecasts, first_seen)
    latest = series.assign(month=series["month"].astype(str))[["country", "month", "value"]]

    stamp = datetime.fromisoformat(now).strftime("%Y%m%dT%H%M%S%f")
    folder = out / "scores" / stamp
    folder.mkdir(parents=True)
    results = {}
    for kind, actuals in (("first_seen", first_seen), ("latest", latest)):
        table, evidence = evaluate(forecasts, actuals[["country", "month", "value"]])
        table.to_csv(folder / f"metrics_{kind}.csv", index=False)
        results[kind] = evidence
    changed = revisions(out, series)
    changed.to_csv(folder / "revisions.csv", index=False)
    summary = {
        "scored_at": now, "data_file": data.name, "data_sha256": data_sha,
        "data_last_month": str(series["month"].max()),
        "frozen_folders": [f.name for f in folders],
        "first_seen_added": added, "revised_values": len(changed),
        "late_forecast_rows": int(forecasts["late"].sum()),
        "evidence_first_seen": results["first_seen"], "evidence_latest": results["latest"],
        "first_seen_meaning": "이 도구가 처음 확인한 실적. 관세청 최초 발표값이라는 보장은 없다.",
        "note": RULES["decision"],
    }  # fmt: skip
    _write_new(folder / "summary.json", json.dumps(summary, ensure_ascii=False, indent=2))
    _append_ledger(out, {"action": "score", "at": now, "data_sha256": data_sha,
                         "folder": str(folder), "revised_values": len(changed)})  # fmt: skip

    print(f"[채점] 자료 마지막 달 {summary['data_last_month']}, 동결 {summary['frozen_folders']}")
    print(f"  바뀐 실적 값: {len(changed)}개, 실적 확인 뒤 동결된 예측(제외): "
          f"{summary['late_forecast_rows']}행")  # fmt: skip
    for item in results["first_seen"]:
        print(f"  {item['model']} {item['horizon']}개월: {item['status']}")
    print(f"  {RULES['decision']}")
    print(f"결과 저장: {folder}")
    return folder


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    seal_cmd = sub.add_parser("seal", help="manifest.json이 없는 옛 동결 폴더에 해시 기록")
    seal_cmd.add_argument("--out", type=Path, default=Path("outputs/tracking"))
    for name in ("freeze", "score"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--data", type=Path, required=True)
        cmd.add_argument("--out", type=Path, default=Path("outputs/tracking"))
        cmd.add_argument("--first-month", default="2018-01")
        if name == "freeze":
            cmd.add_argument("--registry", default="all", choices=["all", "v1", *ADDENDA],
                             help="all = v1과 추가 등록을 모두 동결")  # fmt: skip
            cmd.add_argument("--check-against", type=Path, nargs="*", default=[],
                             help="같은 기준월의 기존 저장 예측 CSV (값 일치 확인)")  # fmt: skip
    args = parser.parse_args(argv)
    if args.command == "seal":
        print(f"봉인: {seal(args.out) or '없음'}")
        return
    first_month = pd.Period(args.first_month, freq="M")
    if args.command == "freeze":
        versions = ["v1", *ADDENDA] if args.registry == "all" else [args.registry]
        for version in versions:
            freeze(args.data, args.out, first_month, args.check_against, version)
    else:
        score(args.data, args.out, first_month)


if __name__ == "__main__":
    main()
