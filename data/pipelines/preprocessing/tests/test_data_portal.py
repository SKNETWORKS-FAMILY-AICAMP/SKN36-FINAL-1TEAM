"""공공데이터포털 인증키 읽기와, 실패했을 때 키를 보이지 않는지"""

import _data_portal
import pytest
from _common import CheckError
from _paper_api import ApiClient, RequestFailed

SECRET = "ab+c/d=="


def test_failed_get_does_not_show_the_key():
    client = ApiClient("example.test", 0)
    sent = []
    client._send = lambda path, body: sent.append((path, body)) or (403, b"")
    with pytest.raises(RequestFailed) as error:
        client.get("/x", {"serviceKey": SECRET})
    assert str(error.value) == "HTTP 403"
    assert sent == [("/x?serviceKey=ab%2Bc%2Fd%3D%3D", None)]


def test_key_from_file_or_variable(tmp_path, monkeypatch):
    monkeypatch.delenv(_data_portal.KEY_VARIABLE, raising=False)
    with pytest.raises(CheckError, match="인증키가 없습니다"):
        _data_portal.service_key(str(tmp_path))
    (tmp_path / "_keys").mkdir()
    (tmp_path / "_keys" / "data_go_kr.txt").write_text("ab%2Bc%2Fd%3D%3D\n", encoding="utf-8")
    assert _data_portal.service_key(str(tmp_path)) == SECRET
    monkeypatch.setenv(_data_portal.KEY_VARIABLE, "other")
    assert _data_portal.service_key(str(tmp_path)) == "other"
