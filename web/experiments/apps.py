from django.apps import AppConfig


class ExperimentsConfig(AppConfig):
    """실험 노트 · 폴더 · A/B 비교 API. 표(모델)는 workspace 앱이 가진다."""

    name = "experiments"
    verbose_name = "실험 노트 API"
