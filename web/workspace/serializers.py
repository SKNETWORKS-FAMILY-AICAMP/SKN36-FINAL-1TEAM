"""화면이 쓰는 이름과 DB 칸을 서로 바꾸고 입력값을 확인한다.

화면은 product_name, conditions.market_country, 제품 유형의 한글 이름을 쓰고
DB는 title, target_country, 영문 코드를 쓴다.
"""

from market.catalog import COUNTRIES, PRODUCTS
from rest_framework import serializers

PRODUCT_CODES = {label: code for code, label in PRODUCTS.items()}
SMALL_INT_MAX = 2147483647


def optional_count():
    return serializers.IntegerField(
        min_value=1, max_value=SMALL_INT_MAX, required=False, allow_null=True, default=None
    )


class ConditionsSerializer(serializers.Serializer):
    market_country = serializers.ChoiceField(choices=list(COUNTRIES))
    product_type = serializers.ChoiceField(choices=list(PRODUCT_CODES))
    quantity = optional_count()
    budget = optional_count()  # 만 원
    volume_ml = optional_count()
    launch_date = serializers.DateField(required=False, allow_null=True, default=None)


class ProjectCreateSerializer(serializers.Serializer):
    product_name = serializers.CharField(max_length=100)
    conditions = ConditionsSerializer()


class ConditionsUpdateSerializer(serializers.Serializer):
    condition_version = serializers.IntegerField(min_value=1)
    conditions = ConditionsSerializer()


class AiRunSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    # 성분 상담(랩실)과 마케팅(기획서 화면)을 연결했다.
    feature = serializers.ChoiceField(choices=["ingredient", "marketing"])
    # 버튼이면 값이 있고, 직접 입력한 질문이면 비운다.
    action = serializers.ChoiceField(
        choices=["add", "remove", "review"], required=False, allow_null=True, default=None
    )
    message = serializers.CharField(max_length=2000)


class BenchItemSerializer(serializers.Serializer):
    ingredient_id = serializers.RegexField(r"^FC-ING-\d{6}$")
    concentration_percent = serializers.DecimalField(
        max_digits=7,
        decimal_places=4,
        min_value=0,
        max_value=100,
        required=False,
        allow_null=True,
    )


class BenchSerializer(serializers.Serializer):
    """보낸 항목만 바꾼다. bench를 보내면 실험대 전체를 그 목록으로 맞춘다."""

    bench = BenchItemSerializer(many=True, required=False)
    bench_ph = serializers.DecimalField(
        max_digits=4,
        decimal_places=2,
        min_value=0,
        max_value=14,
        required=False,
        allow_null=True,
    )

    def validate_bench(self, items):
        ids = [item["ingredient_id"] for item in items]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("같은 성분이 두 번 들어 있어요.")
        return items


def number(value):
    return None if value is None else float(value)


def bench_data(project):
    items = sorted(project.bench_items.all(), key=lambda item: (item.added_at, item.pk))
    return {
        "bench": [
            {"ingredient_id": i.ingredient_id, "concentration_percent": number(i.conc_pct)}
            for i in items
        ],
        "bench_ph": number(project.bench_ph),
    }


def project_data(project):
    version = next(v for v in project.versions.all() if v.version == project.current_version)
    return {
        "project_id": str(project.project_id),
        "product_name": project.title,
        "condition_version": project.current_version,
        "conditions": {
            "market_country": project.target_country,
            "product_type": PRODUCTS[project.product_type],
            "quantity": version.target_qty,
            "budget": version.budget_10k_krw,
            "volume_ml": version.volume_ml,
            "launch_date": version.launch_date,
        },
        **bench_data(project),
    }


def message_data(message):
    return {
        "message_id": message.message_id,
        "role": message.role,
        "content": message.content,
        "sources": message.sources,
        "answer_status": message.answer_status or None,
        "used_fact_ids": message.used_fact_ids,
        "condition_version": message.condition_version,
        "created_at": message.created_at,
    }
