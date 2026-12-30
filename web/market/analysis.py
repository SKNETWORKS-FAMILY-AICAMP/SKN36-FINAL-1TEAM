"""시장 화면에 그릴 지도 위치, 문구, 그래프 좌표를 만든다. 자료를 읽거나 저장하지 않는다."""

from .catalog import COUNTRIES

# 지도 표시 위치: 경도, 위도, 깃발을 옮길 거리(x, y)
MAP_POSITIONS = {
    "US": (-98, 38, 0, 0),
    "MX": (-102, 23, 0, 4),
    "GB": (-2, 54, -20, -18),
    "FR": (2, 46, -22, 6),
    "ES": (-4, 40, -27, 28),
    "DE": (10, 51, 20, -12),
    "IT": (12, 42, 24, 17),
    "KR": (128, 36, -14, -18),
    "JP": (138, 37, 15, -1),
    "TH": (101, 15, -24, -9),
    "VN": (108, 16, 8, -24),
    "PH": (122, 12, 27, 3),
    "MY": (102, 4, -27, 12),
    "SG": (104, 1, 0, 36),
    "ID": (116, -3, 23, 19),
}


def _round(value):
    return int(value + 0.5)


def money(thousand_usd, unit=" 달러"):
    man = _round(thousand_usd / 10)
    if man < 10000:
        return f"{man:,}만{unit}"
    return f"{man / 10000:.2f}".rstrip("0").rstrip(".") + f"억{unit}"


def percent(value):
    return f"{'+' if value >= 0 else '−'}{abs(value):.1f}%"


def points(value):
    return "1점 미만" if value < 1 else f"{_round(value)}점"


def flag(code):
    return f"img/flags/{code.lower() or 'all'}.svg"


def _marker(code):
    lon, lat, dx, dy = MAP_POSITIONS[code]
    x, y = (lon + 180) * 1000 / 360, (84 - lat) * 415 / 143
    px, py = x + dx, y + dy
    names = ("x", "y", "px", "py", "left", "top")
    values = (x, y, px, py, px - 15.5, py - 15.5)
    # 숫자를 문자열로 바꿔 두면 언어 설정과 상관없이 SVG 좌표로 쓸 수 있다.
    position = {name: f"{value:.1f}" for name, value in zip(names, values, strict=True)}
    return position | {"code": code, "name": COUNTRIES[code], "flag": flag(code)}


def dashboard():
    """국가 목록과 지도 위치만 담는다. 수치는 새 시장 자료를 연결할 때 이 함수에서 채운다."""
    return {
        "countries": [
            {"code": code, "name": name, "flag": flag(code)} for code, name in COUNTRIES.items()
        ],
        "total": {"code": "", "name": "전체 국가"},
        "markers": [_marker(code) for code in MAP_POSITIONS],
    }


def chart(labels, values, forecast, top, tick_label, tips):
    """꺾은선 그래프의 SVG 좌표. 가로 1000, 세로 300 안에 그린다."""
    left, right, high, low = 46, 982, 40, 254
    step = (right - left) / (len(labels) - 1)
    dots = [
        (left + i * step, low - value / top * (low - high))
        for i, value in enumerate([*values, *forecast])
    ]

    def curve(start, end):
        parts = [f"M{dots[start][0]:.1f} {dots[start][1]:.1f}"]
        for i in range(start, end):
            before, a, b, after = (
                dots[max(i - 1, start)],
                dots[i],
                dots[i + 1],
                dots[min(i + 2, end)],
            )
            control = [
                a[0] + (b[0] - before[0]) / 6,
                a[1] + (b[1] - before[1]) / 6,
                b[0] - (after[0] - a[0]) / 6,
                b[1] - (after[1] - a[1]) / 6,
                *b,
            ]
            parts.append("C" + " ".join(f"{n:.1f}" for n in control))
        return " ".join(parts)

    last = len(values) - 1
    line = curve(0, last)
    return {
        "line": line,
        "area": f"{line} L{dots[last][0]:.1f} {low} L{left} {low}Z",
        "forecast": curve(last, len(dots) - 1) if forecast else "",
        "ticks": [
            {
                "y": f"{low - i / 4 * (low - high):.1f}",
                "text_y": f"{low - i / 4 * (low - high) + 4:.1f}",
                "label": tick_label(top * i / 4),
            }
            for i in range(5)
        ],
        "points": [
            {"x": f"{x:.1f}", "y": f"{y:.1f}", "label": label, "tip": tip, "current": i == last}
            for i, ((x, y), label, tip) in enumerate(zip(dots, labels, tips, strict=True))
        ],
    }


def nice_top(values):
    """눈금 네 칸이 읽기 쉬운 숫자가 되도록 그래프의 최댓값을 정한다."""
    unit = 1
    while True:
        for base in (1, 2, 2.5, 5):
            if base * unit * 4 >= max(values):
                return base * unit * 4
        unit *= 10
