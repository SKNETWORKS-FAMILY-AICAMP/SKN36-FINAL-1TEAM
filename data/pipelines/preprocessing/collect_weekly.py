"""주 1회 자동 수집을 차례로 돌린다. 하나가 실패해도 나머지는 계속한다. DB는 고치지 않는다.

  python -X utf8 collect_weekly.py --data-dir <데이터 폴더>

결과는 <데이터 폴더>/전처리데이터/_기록/주간수집_기록.txt 끝에 붙인다.
"""

import os
import subprocess
import sys
from datetime import datetime

from _common import HERE, paths

# 수출 자료는 받은 뒤 확인할 목록까지 만든다. 승인한 것을 반영하는 일(--apply)은 사람이 직접 한다
STEPS = ("collect_customs.py", "refresh_export_tables.py", "find_new_papers.py")
LOG_FILE = "주간수집_기록.txt"
STEP_TIMEOUT_SECONDS = 1800


def run_step(script: str, options: list[str]) -> tuple[bool, str]:
    command = [sys.executable, "-X", "utf8", os.path.join(HERE, script), *options]
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=STEP_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, f"{STEP_TIMEOUT_SECONDS // 60}분 안에 끝나지 않아 멈췄습니다"
    if done.returncode == 0:
        return True, done.stdout.strip()
    lines = done.stderr.strip().splitlines() or [f"종료 코드 {done.returncode}"]
    return False, lines[-1]


def main() -> int:
    folders = paths()
    options = ["--data-dir", folders["BASE"], "--out-dir", folders["OUT"]]
    failed = 0
    with open(os.path.join(folders["LOG"], LOG_FILE), "a", encoding="utf-8") as log:
        for script in STEPS:
            ok, text = run_step(script, options)
            failed += not ok
            when = datetime.now().astimezone().isoformat(timespec="seconds")
            line = f"[{when}] {script} {'성공' if ok else '실패'}\n{text}\n"
            print(line, flush=True)
            log.write(line + "\n")
            log.flush()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
