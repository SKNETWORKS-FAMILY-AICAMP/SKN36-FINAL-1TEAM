"""성분 검토의 "규제 판정" 탭이 쓰는 조회 API. 판정은 연산 서버의 규칙 코드가 한다."""

from ai_gateway.client import AiServerError, check_regulations
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from .api import own_project

MAX_INGREDIENTS = 100  # 연산 서버의 제한과 같다


class RegulationUnavailable(APIException):
    status_code = 502
    default_code = "regulation_unavailable"
    default_detail = "규제 자료를 불러오지 못했어요. 잠시 후 다시 시도해 주세요."


class RegulationQuerySerializer(serializers.Serializer):
    ingredient_id = serializers.ListField(
        child=serializers.RegexField(r"^FC-ING-\d{6}$"), min_length=1, max_length=MAX_INGREDIENTS
    )


class RegulationView(APIView):
    """국가는 저장된 프로젝트 조건을 쓴다. 성분은 저장 중인 실험대와 어긋나지 않게 화면이 보낸다."""

    def get(self, request, project_id):
        project = own_project(request, project_id)
        query = RegulationQuerySerializer(
            data={"ingredient_id": request.query_params.getlist("ingredient_id")}
        )
        query.is_valid(raise_exception=True)
        try:
            return Response(
                check_regulations(project.target_country, query.validated_data["ingredient_id"])
            )
        except AiServerError as exc:
            raise RegulationUnavailable from exc
