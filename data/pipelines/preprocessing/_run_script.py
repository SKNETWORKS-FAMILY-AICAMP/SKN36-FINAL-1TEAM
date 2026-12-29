"""전처리 코드를 따로 실행하는 공통 함수. 주간 실행, 새 논문 붙이기, 표 다시 만들기가 함께 쓴다"""

import os
import subprocess
import sys
from collections.abc import Iterable

from _common import HERE


def script_command(script: str, data_dir: str, out_dir: str, options: Iterable[str] = ()) -> list:
    command = [sys.executable, "-X", "utf8", os.path.join(HERE, script)]
    return [*command, "--data-dir", data_dir, "--out-dir", out_dir, *options]


def run_quietly(
    command: list[str], environment: dict[str, str] | None = None, timeout: float | None = None
) -> tuple[bool, str]:
    """(성공했는지, 출력). 실패하면 출력 대신 마지막 오류 줄만 돌려준다"""
    try:
        done = subprocess.run(
            command,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        return False, f"{error.timeout / 60:.0f}분 안에 끝나지 않아 멈췄습니다"
    if done.returncode == 0:
        return True, done.stdout.strip()
    lines = (done.stderr.strip() or done.stdout.strip()).splitlines()
    return False, lines[-1] if lines else f"종료 코드 {done.returncode}"
