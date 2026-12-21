# 레이더 목업 테스트 공통: 스크립트 폴더(data/pipelines/radar_mock)를 import 경로에 넣는다.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
