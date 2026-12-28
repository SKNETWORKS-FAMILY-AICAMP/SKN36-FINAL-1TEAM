from contextlib import suppress

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse

from .analysis import analyze, dashboard
from .catalog import COUNTRIES, PRODUCTS
from .source import MarketUnavailable, load_market


def home(request):
    country, product = request.GET.get("country"), request.GET.get("product")
    if country in COUNTRIES and product in PRODUCTS:
        url = reverse("market:detail", args=[country.lower(), product])
        return redirect(f"{url}#result")
    context = {"products": PRODUCTS}
    # 시장 자료를 못 받아도 첫 화면은 연다. 다른 숫자로 채우지 않고 안내를 보여 준다.
    with suppress(MarketUnavailable):
        context["market"] = dashboard(load_market())
    return render(request, "market/home.html", context)


def detail(request, country, product):
    """국가 · 제품마다 주소를 나눠 검색 엔진이 따로 읽을 수 있게 한다."""
    code = country.upper()
    if country != country.lower() or code not in COUNTRIES or product not in PRODUCTS:
        raise Http404
    context = {
        "products": PRODUCTS,
        "country": code,
        "country_name": COUNTRIES[code],
        "product": product,
        "product_name": PRODUCTS[product],
        "canonical": request.build_absolute_uri(reverse("market:detail", args=[country, product])),
    }
    try:
        data = load_market()
    except MarketUnavailable:
        # 검색 엔진이 빈 화면을 저장하지 않게 잠시 안 된다고 알린다.
        return render(request, "market/detail.html", context, status=503)
    context |= {"market": dashboard(data), "result": analyze(data, code, product)}
    return render(request, "market/detail.html", context)
