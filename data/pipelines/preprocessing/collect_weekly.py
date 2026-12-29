"""주 1회 자동 수집을 차례로 돌린다. 하나가 실패해도 나머지는 계속한다. DB는 고치지 않는다.

  python -X utf8 collect_weekly.py --data-dir <데이터 폴더>

결과는 <데이터 폴더>/전처리데이터/_기록/주간수집_기록.txt 끝에 붙인다.
"""

import os
import sys
from datetime import datetime

from _common import paths
from _run_script import run_quietly, script_command

# 관세청·식약처 자료는 확인할 목록까지 만든다. 승인한 것을 반영하는 일(--apply)은 사람이 직접 한다
STEPS = (
    "collect_customs.py",
    "refresh_export_tables.py",
    "collect_mfds.py",
    "refresh_mfds_tables.py",
    "find_new_papers.py",
)
LOG_FILE = "주간수집_기록.txt"
STEP_TIMEOUT_SECONDS = 1800


def main() -> int:
    folders = paths()
    failed = 0
    with open(os.path.join(folders["LOG"], LOG_FILE), "a", encoding="utf-8") as log:
        for script in STEPS:
            command = script_command(script, folders["BASE"], folders["OUT"])
            ok, text = run_quietly(command, timeout=STEP_TIMEOUT_SECONDS)
            failed += not ok
            when = datetime.now().astimezone().isoformat(timespec="seconds")
            line = f"[{when}] {script} {'성공' if ok else '실패'}\n{text}\n"
            print(line, flush=True)
            log.write(line + "\n")
            log.flush()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
