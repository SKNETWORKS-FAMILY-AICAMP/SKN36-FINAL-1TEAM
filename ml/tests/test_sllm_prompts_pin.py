"""prompts.py가 학습 때 파일과 글자까지 같은지 확인한다.

main-v0.3 학습 번들(main_v03_bundle.zip)에 들어간 sllm/prompts.py와 비교한다. 번들 manifest의
값(4dc15001…)은 Windows 체크아웃의 CRLF 바이트로 잰 것이라, 여기서는 줄바꿈을 LF로 맞춘 뒤
잰 값(번들 파일에서 CR을 뺀 값 = 커밋 92beda9의 Git 저장본 값)과 비교한다.
서비스가 학습 때와 다른 프롬프트로 모델을 부르지 않게 하는 장치다. 이 값을 바꾸려면 새 학습
번들의 해시로 바꾸고, 그 어댑터로 서비스한다는 사실을 PR에 적는다.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sllm import prompts
from sllm.service import PROMPT_VERSION

# LF 기준
TRAINED_PROMPTS_SHA256 = "5986fc3dcbcccc90692d5dfd6c6c1d57f7da47be9034d90a00b7e044d62b5ccf"


def test_prompts_file_matches_training_bundle():
    raw = Path(prompts.__file__).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == TRAINED_PROMPTS_SHA256


def test_service_uses_trained_prompt_version():
    assert PROMPT_VERSION == prompts.PROMPT_V5 == "prompt-v5"
