from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse

from .analysis import dashboard
from .catalog import COUNTRIES, PRODUCTS


def home(request):
    country, product = request.GET.get("country"), request.GET.get("product")
    if country in COUNTRIES and product in PRODUCTS:
        url = reverse("market:detail", args=[country.lower(), product])
        return redirect(f"{url}#result")
    return render(request, "market/home.html", {"products": PRODUCTS, "market": dashboard()})


def detail(request, country, product):
    """국가 · 제품마다 주소를 나눠 검색 엔진이 따로 읽을 수 있게 한다."""
    code = country.upper()
    if country != country.lower() or code not in COUNTRIES or product not in PRODUCTS:
        raise Http404
    return render(
        request,
        "market/detail.html",
        {
            "products": PRODUCTS,
            "market": dashboard(),
            "result": {},  # 새 시장 자료를 연결하면 채운다. 비어 있으면 안내가 나온다.
            "country": code,
            "country_name": COUNTRIES[code],
            "product": product,
            "product_name": PRODUCTS[product],
            "canonical": request.build_absolute_uri(
                reverse("market:detail", args=[country, product])
            ),
        },
    )
