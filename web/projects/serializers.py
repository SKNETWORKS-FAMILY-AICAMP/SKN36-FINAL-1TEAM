from django.db import transaction
from rest_framework import serializers

from .models import Project, ProjectCondition


class ConditionsSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectCondition
        fields = [
            "market_country",
            "product_type",
            "quantity",
            "budget",
            "volume_ml",
            "launch_date",
        ]


class ProjectSerializer(serializers.ModelSerializer):
    """backend/app/domains/projects/models.py의 Project와 같은 모양으로 주고받는다."""

    condition_version = serializers.IntegerField(source="current_condition.version", read_only=True)
    conditions = ConditionsSerializer(source="current_condition")

    class Meta:
        model = Project
        fields = ["project_id", "product_name", "created_at", "condition_version", "conditions"]

    @transaction.atomic
    def create(self, validated_data):
        conditions = validated_data.pop("current_condition")
        project = Project.objects.create(**validated_data)
        ProjectCondition.objects.create(project=project, version=1, **conditions)
        return project


class ProjectRenameSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ["product_name"]


class ConditionUpdateSerializer(serializers.Serializer):
    """화면이 보고 있던 버전과 바꿀 조건 전체를 함께 받는다."""

    condition_version = serializers.IntegerField(min_value=1)
    conditions = ConditionsSerializer()


class ConditionHistorySerializer(serializers.ModelSerializer):
    condition_version = serializers.IntegerField(source="version")
    conditions = ConditionsSerializer(source="*")

    class Meta:
        model = ProjectCondition
        fields = ["condition_version", "conditions", "created_at"]
