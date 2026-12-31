# ruff: noqa: E501  (긴 한국어 안내 문구)
"""SerpApi로 Google Trends를 받아 원본 JSON 그대로 저장한다.

python -m data.pipelines.ingredient_preprocessing.collectors.trends --plan   호출 목록만 보여 준다 (검색 횟수를 쓰지 않음)
python -m data.pipelines.ingredient_preprocessing.collectors.trends          실제 수집. 이미 받은 파일은 건너뛴다
"""

import datetime
import json
import os
import sys
import urllib.parse
import urllib.request

from ..common.files import env, record
from ..common.paths import CONFIG as CONFIG_DIR
from ..common.paths import INCOMPLETE, ROOT

CONFIG = json.loads((CONFIG_DIR / "collection_targets.json").read_text(encoding="utf-8"))
# 정기 수집은 FITCH_TRENDS_END 로 끝 날짜를 옮긴다. 없으면 설정 파일의 날짜
END = os.environ.get("FITCH_TRENDS_END") or CONFIG["google_trends"]["end"]
PERIOD = f"{CONFIG['google_trends']['start']} {END}"
# 나라별 비교용 피부 고민은 전 세계에 같은 영어 검색어를 쓴다
CONCERNS = {
    "acne": "acne",
    "whitening": "skin whitening",
    "wrinkle": "wrinkles",
    "moisturizer": "moisturizer",
    "sunscreen": "sunscreen",
    "oily": "oily skin",
    "sensitive": "sensitive skin",
    "pigmentation": "hyperpigmentation",
}


def plan():
    jobs = []
    for code, country in CONFIG["countries"].items():
        for kind in ("en", "local"):
            terms = country[f"trends_terms_{kind}"]
            if terms:
                jobs.append(
                    (
                        f"timeseries_{code}_{kind}",
                        {"data_type": "TIMESERIES", "geo": code, "q": ",".join(terms)},
                    )
                )
    for name, term in CONCERNS.items():
        jobs.append((f"region_{name}", {"data_type": "GEO_MAP_0", "q": term}))
    return jobs


def log(name, params, path, count):
    now = datetime.datetime.now().isoformat(timespec="seconds")
    query = urllib.parse.urlencode(params)  # 키를 넣기 전의 조건만 남긴다
    record(
        [
            "Google Trends",
            params.get("geo", "전 세계"),
            path,
            "https://serpapi.com/search.json",
            query,
            now,
            PERIOD,
            count,
            "",
            "SerpApi 이용약관",
            name,
        ]
    )


def main():
    jobs = plan()
    if "--plan" in sys.argv:
        for name, params in jobs:
            print(f"{name}: {params['q']}")
        print(f"총 {len(jobs)}회, 기간 {PERIOD}")
        return
    key = env("SERPAPI_KEY")
    if not key:
        raise SystemExit(".env에 SERPAPI_KEY가 없습니다")
    today = datetime.date.today().isoformat()
    folder = ROOT / "GoogleTrends" / today
    folder.mkdir(parents=True, exist_ok=True)
    (folder / INCOMPLETE).touch()
    failed = []
    for index, (name, job) in enumerate(jobs, 1):
        target = folder / f"{name}.json"
        if target.exists():
            continue
        params = {"engine": "google_trends", "date": PERIOD, "hl": "en", **job}
        url = "https://serpapi.com/search.json?" + urllib.parse.urlencode(
            {**params, "api_key": key}
        )
        try:
            with urllib.request.urlopen(url, timeout=90) as response:
                raw = response.read()
            data = json.loads(raw)
        except (OSError, ValueError) as error:
            failed.append(name)
            print(
                f"[{index}/{len(jobs)}] {name}: 실패 {type(error).__name__} {getattr(error, 'code', '')}"
            )
            continue
        rows = data.get("interest_over_time", {}).get("timeline_data") or data.get(
            "interest_by_region"
        )
        if not rows:
            failed.append(name)
            print(f"[{index}/{len(jobs)}] {name}: 결과 없음 ({data.get('error', '')})")
            continue
        # 응답의 주소 항목에 키가 섞여 있으면 가린 뒤 저장한다
        target.write_bytes(raw.replace(key.encode(), b"***"))
        log(name, params, f"GoogleTrends/{today}/{target.name}", len(rows))
        print(f"[{index}/{len(jobs)}] {name}: {len(rows)}행")
    if failed:
        raise SystemExit(f"실패 {len(failed)}건: {', '.join(failed)}")
    (folder / INCOMPLETE).unlink()
    print("끝.")


if __name__ == "__main__":
    main()
