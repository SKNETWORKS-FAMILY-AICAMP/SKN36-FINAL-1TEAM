"""수집일 폴더 고르기. 데이터 폴더를 지정하지 않아도 불러올 수 있다."""

# 수집기가 시작할 때 만들고 모두 받으면 지운다. 남아 있으면 받다 만 폴더다
INCOMPLETE = "_INCOMPLETE"


def latest(folder):
    """끝까지 받은 수집일 폴더 중 가장 최근 것."""
    return max(p for p in folder.iterdir() if p.is_dir() and not (p / INCOMPLETE).exists())
