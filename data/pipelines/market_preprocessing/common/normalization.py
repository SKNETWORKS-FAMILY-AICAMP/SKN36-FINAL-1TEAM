import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "config"
COUNTRIES = json.loads((CONFIG / "countries.json").read_text(encoding="utf-8"))
PRODUCT_NAMES = json.loads((CONFIG / "product_types.json").read_text(encoding="utf-8"))
POLICY = json.loads((CONFIG / "datasets.json").read_text(encoding="utf-8"))
COUNTRY_MAP = {
    unicodedata.normalize("NFKC", v).strip().casefold(): row["iso2"]
    for row in COUNTRIES
    for v in [row["iso2"], row["iso3"], row["ko"], row["en"], *row["aliases"]]
}


def country(value) -> str | None:
    return COUNTRY_MAP.get(unicodedata.normalize("NFKC", str(value or "")).strip().casefold())


def number(value) -> Decimal | None:
    if value is None or str(value).strip().lower() in {"", "null", "none", "nan", "n/a"}:
        return None
    try:
        result = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal") from exc
    if not result.is_finite():
        raise ValueError("Non-finite decimal")
    return result


def identifier(value) -> str | None:
    value = str(value or "").strip()
    return value if re.fullmatch(r"[0-9]+", value) else None


def business_number(value) -> str | None:
    """Ten digits. A run of one repeated digit is a placeholder, not a company."""
    value = identifier(value)
    return value if value and len(value) == 10 and len(set(value)) > 1 else None


def displayed_price(value: str, currency: str, raw_floor=None) -> Decimal | None:
    """Parse one explicitly displayed amount; do not infer a divisor from currency.

    IDR and VND use "." for thousands. That reading is accepted only when the API's own number,
    which is given in thousands for these two currencies, says the same amount.
    """
    if not value or re.search(r"\d\s*[-~–]\s*\d|[kKmMbB]$", value.strip()):
        return None
    nums = re.findall(r"\d[\d.,\s]*", value)
    if len(nums) != 1:
        return None
    v = nums[0].strip().replace(" ", "").replace("\u202f", "")
    if currency == "EUR":
        if "," in v:
            v = v.replace(".", "").replace(",", ".")
        elif "." in v and len(v.rsplit(".", 1)[1]) != 2:
            return None
    elif currency in {"USD", "GBP", "SGD", "MYR", "PHP", "THB", "MXN"}:
        if "," in v and "." not in v:
            return None  # decimal comma vs thousands is not established by the source.
        v = v.replace(",", "")
    elif currency == "JPY":
        if re.search(r"[.,]\d{1,2}$", v):
            return None
        v = v.replace(",", "").replace(".", "")
    elif currency in {"IDR", "VND"}:
        if raw_floor is None or not re.fullmatch(r"\d{1,3}(\.\d{3})*", v):
            return None
        amount = number(v.replace(".", ""))
        # The API rounds to 0.01 thousand, so the two may differ by at most 10.
        return amount if abs(amount - number(raw_floor) * 1000) <= 10 else None
    else:
        return None
    return number(v)


def displayed_price_ends(value: str, currency: str, raw_floor=None):
    """(low, high) of a listing. Listings with options show "low - high"."""
    parts = re.split(r"\s+[-–~]\s+", (value or "").strip())
    if len(parts) == 1:
        amount = displayed_price(value, currency, raw_floor)
        return amount, amount
    if len(parts) != 2:
        return None, None
    low = displayed_price(parts[0], currency, raw_floor)
    high = displayed_price(parts[1], currency)
    if low is not None and currency in {"IDR", "VND"}:
        # Only the low end has an API number. Once it is confirmed, the notation is established.
        digits = re.fullmatch(r"\D*(\d{1,3}(?:\.\d{3})+)\D*", parts[1])
        high = number(digits[1].replace(".", "")) if digits else None
    return (low, high) if None not in (low, high) and low <= high else (None, None)


def convert_trade_units(amount, weight, amount_unit, weight_unit):
    """Only use units explicitly established by source evidence; never infer magnitudes."""
    amount_factors = {"USD": Decimal(1), "thousand_USD": Decimal(1000)}
    weight_factors = {"kg": Decimal(1), "tonne": Decimal(1000)}
    if amount_unit not in amount_factors or weight_unit not in weight_factors:
        raise ValueError("Source unit evidence required")
    return number(amount) * amount_factors[amount_unit], number(weight) * weight_factors[
        weight_unit
    ]


def volume_claim(title):
    """Extract one explicit ml/g label as an unverified title claim, never an inferred size."""
    if re.search(r"\b\d+\s*[x×]|\d+\s*(?:pcs?|packs?|pieces)\b", title, re.I):
        return None, None
    labels = re.findall(r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(ml|g)\b", title, re.I)
    if len(labels) != 1:
        return None, None
    value = number(labels[0][0].replace(",", "."))
    return (value, labels[0][1].lower()) if value and value > 0 else (None, None)
