from config.fields import StoredChoiceField
from django.contrib.auth import logout
from django.db import transaction
from market.catalog import COUNTRY_ISO3
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import User

# API 값 → DB(ERD) 값
STAGES = {
    "planning": User.Stage.PLANNING.value,
    "developing": User.Stage.DEVELOPING.value,
    "operating": User.Stage.OPERATING.value,
}


class MeSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="user_id", read_only=True)
    export_country = StoredChoiceField(
        COUNTRY_ISO3, source="interest_countries", required=False, allow_blank=True
    )
    stage = StoredChoiceField(STAGES, source="business_stage", required=False)

    class Meta:
        model = User
        fields = ["id", "email", "name", "brand", "export_country", "stage"]
        read_only_fields = ["email"]
        extra_kwargs = {"brand": {"source": "brand_name"}}


class MeView(APIView):
    """내 정보 조회 · 수정 · 탈퇴"""

    def get(self, request):
        return Response(MeSerializer(request.user).data)

    def patch(self, request):
        serializer = MeSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request):
        password = request.data.get("password")
        if not isinstance(password, str) or not request.user.check_password(password):
            raise serializers.ValidationError({"password": ["비밀번호가 맞지 않아요."]})
        user = User.objects.get(pk=request.user.pk)
        with transaction.atomic():
            logout(request)
            user.delete()  # 프로젝트와 실행 기록도 CASCADE로 함께 삭제된다.
        return Response(status=status.HTTP_204_NO_CONTENT)
