# 전처리 테스트 공통: 스크립트 폴더(data/pipelines/preprocessing)를 import 경로에 넣는다.
# 테스트는 원본 데이터 없이 돈다(_matching·rules_definitions·_common의 순수 함수만 씀).
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
