from config.fields import StoredChoiceField
from django.db import transaction
from market.catalog import COUNTRY_ISO3, PRODUCTS
from rest_framework import serializers

from .models import Project, ProjectVersion


class ConditionsSerializer(serializers.ModelSerializer):
    """API와 FastAPI가 쓰는 이름 · 값을 DB(ERD)의 이름 · 값으로 바꾼다."""

    market_country = StoredChoiceField(COUNTRY_ISO3, source="target_country")
    product_type = StoredChoiceField({name: code for code, name in PRODUCTS.items()})

    class Meta:
        model = ProjectVersion
        fields = [
            "market_country",
            "product_type",
            "quantity",
            "budget",
            "volume_ml",
            "launch_date",
        ]
        extra_kwargs = {
            "quantity": {"source": "target_qty"},
            "budget": {"source": "budget_10k_krw"},
        }


class ProjectSerializer(serializers.ModelSerializer):
    """backend/app/domains/projects/models.py의 Project와 같은 모양으로 주고받는다."""

    condition_version = serializers.IntegerField(source="current_condition.version", read_only=True)
    conditions = ConditionsSerializer(source="current_condition")

    class Meta:
        model = Project
        fields = ["project_id", "product_name", "created_at", "condition_version", "conditions"]
        extra_kwargs = {"product_name": {"source": "title"}}

    @transaction.atomic
    def create(self, validated_data):
        conditions = validated_data.pop("current_condition")
        project = Project.objects.create(**validated_data)
        ProjectVersion.objects.create(project=project, version=1, **conditions)
        return project


class ProjectRenameSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ["product_name"]
        extra_kwargs = {"product_name": {"source": "title"}}


class ConditionUpdateSerializer(serializers.Serializer):
    """화면이 보고 있던 버전과 바꿀 조건 전체를 함께 받는다."""

    condition_version = serializers.IntegerField(min_value=1)
    conditions = ConditionsSerializer()


class ConditionHistorySerializer(serializers.ModelSerializer):
    condition_version = serializers.IntegerField(source="version")
    conditions = ConditionsSerializer(source="*")

    class Meta:
        model = ProjectVersion
        fields = ["condition_version", "conditions", "created_at"]
