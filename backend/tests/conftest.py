import pytest

from backend.app.api import reference


@pytest.fixture(autouse=True)
def common_app_without_reference_data(request, monkeypatch):
    """공통 앱을 켜는 테스트가 개발자 PC의 DB 설정에 따라 달라지거나 느려지지 않게 한다."""
    if request.node.get_closest_marker("reference_data") is None:
        monkeypatch.setattr(reference, "is_set", lambda _name: False)


def pytest_configure(config):
    config.addinivalue_line("markers", "reference_data: 공통 앱이 참조 자료를 읽는 테스트")
