"""성분 ID를 다시 만들지 않고 출처 목록만 갱신한다."""

from ..common.files import write_csv
from ..common.paths import delivery_folder
from ..common.source_catalog import source_rows


def main(*, check=False):
    rows = source_rows()
    print(f"출처 {len(rows)}개")
    if not check:
        write_csv(delivery_folder() / "source.csv", ["source_id", "name", "file_path"], rows)
