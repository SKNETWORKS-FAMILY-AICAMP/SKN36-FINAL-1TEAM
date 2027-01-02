"""실험 노트 API의 요청 · 응답 모양.

snapshot · 실험 번호 · 버전 · 조건 버전 · 노트 종류 · run은 서버가 정한다.
요청에 넣어도 쓰지 않는다. 새 노트의 condition_version은 화면이 보던 조건 버전을 확인하는 데만 쓴다.
"""

from rest_framework import serializers
from workspace.models import LabAbTest, LabNote, NoteFolder

MEMO_KEYS = ("strength", "limit", "todo")
# 화면에 보이는 이름과 조사. 받침에 따라 은 · 는이 다르다
MEMO_NAMES = {"strength": "장점은", "limit": "한계는", "todo": "검토 사항은"}
MEMO_MAX = 500
TITLE_MAX = 60  # 화면 입력 제한과 같다. 모델은 100자
CONDITION_MISSING = "보고 있던 개발 조건의 버전을 함께 보내 주세요."
FOLDER_NAME_MAX = 30  # 화면 입력 제한과 같다. 모델은 60자


class StrictCharField(serializers.CharField):
    """숫자 · 참거짓을 글자로 바꿔 받지 않는다."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictIntegerField(serializers.IntegerField):
    """JSON 정수만 받는다. 글자 · 참거짓 · 실수(1.0 포함)는 숫자로 바꿔 받지 않는다."""

    def to_internal_value(self, data):
        if not isinstance(data, int) or isinstance(data, bool):
            self.fail("invalid")
        return super().to_internal_value(data)


def id_list():
    """출처 번호 · 근거 번호 목록. 글자만, null은 받지 않는다. 칸마다 새 객체를 만든다."""
    return serializers.ListField(
        child=StrictCharField(max_length=200), required=False, max_length=500
    )


class MemoField(serializers.Field):
    """strength · limit · todo 세 칸만 받는다. 각각 글자 500자까지, 없으면 빈 글자."""

    default_error_messages = {
        "not_object": "장점(strength) · 한계(limit) · 검토 사항(todo)을 담은 객체여야 해요.",
        "unknown": "받을 수 없는 항목이 있어요: {keys}",
        "not_text": "{name} 글자여야 해요.",
        "too_long": "{name} {max}자까지 쓸 수 있어요.",
    }

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            self.fail("not_object")
        unknown = sorted(set(data) - set(MEMO_KEYS))
        if unknown:
            self.fail("unknown", keys=", ".join(unknown))
        memo = {}
        for key in MEMO_KEYS:
            value = data.get(key, "")
            if not isinstance(value, str):
                self.fail("not_text", name=MEMO_NAMES[key])
            if len(value) > MEMO_MAX:
                self.fail("too_long", name=MEMO_NAMES[key], max=MEMO_MAX)
            memo[key] = value
        return memo

    def to_representation(self, value):
        return value


class NoteWriteSerializer(serializers.Serializer):
    """노트 저장 요청. experiment_id · experiment_version을 함께 보내면 그 실험을 고친다.

    experiment_version은 화면이 고친 노트의 버전이다. 그 사이 다른 저장이 먼저 새 버전을
    만들었으면 409로 거절한다. 고칠 때 folder_id · source_ids · used_fact_ids를 보내지 않으면
    이전 버전 값을 그대로 둔다(title · content는 고칠 때도 꼭 보낸다).

    새 노트는 condition_version(화면이 보던 조건 버전)을 꼭 보낸다. 서버의 현재 조건 버전과
    다르면 저장하지 않는다. 고치기는 원래 조건 버전을 유지하므로 보내도 읽지 않는다.
    """

    title = StrictCharField(
        max_length=TITLE_MAX,
        error_messages={"max_length": f"실험 이름은 {TITLE_MAX}자까지 쓸 수 있어요."},
    )
    content = MemoField()
    folder_id = serializers.IntegerField(required=False, allow_null=True)
    source_ids = id_list()
    used_fact_ids = id_list()
    experiment_id = serializers.UUIDField(required=False, allow_null=True)
    experiment_version = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    condition_version = StrictIntegerField(required=False, allow_null=True, min_value=1)

    def to_internal_value(self, data):
        if isinstance(data, dict) and data.get("experiment_id") is not None:
            data = {key: value for key, value in data.items() if key != "condition_version"}
        return super().to_internal_value(data)

    def validate(self, attrs):
        has_id = attrs.get("experiment_id") is not None
        has_version = attrs.get("experiment_version") is not None
        if not has_id and not has_version and attrs.get("condition_version") is None:
            raise serializers.ValidationError({"condition_version": [CONDITION_MISSING]})
        if has_version and not has_id:
            raise serializers.ValidationError({"experiment_id": ["고칠 실험을 함께 알려 주세요."]})
        if has_id and not has_version:
            raise serializers.ValidationError(
                {"experiment_version": ["고친 노트의 실험 버전을 함께 보내 주세요."]}
            )
        return attrs


class NoteSerializer(serializers.ModelSerializer):
    folder_id = serializers.IntegerField(allow_null=True, read_only=True)
    run_id = serializers.UUIDField(allow_null=True, read_only=True)

    class Meta:
        model = LabNote
        fields = [
            "note_id",
            "folder_id",
            "title",
            "note_kind",
            "experiment_id",
            "experiment_no",
            "experiment_version",
            "condition_version",
            "snapshot",
            "content",
            "source_ids",
            "used_fact_ids",
            "run_id",
            "created_at",
        ]
        read_only_fields = fields


class FolderWriteSerializer(serializers.Serializer):
    """노트 폴더 만들기. 이름은 앞뒤 공백을 지우고 1~{FOLDER_NAME_MAX}자, 색은 선택."""

    name = StrictCharField(
        max_length=FOLDER_NAME_MAX,
        error_messages={
            "blank": "폴더 이름을 입력해 주세요.",
            "max_length": f"폴더 이름은 {FOLDER_NAME_MAX}자까지 쓸 수 있어요.",
        },
    )
    color = StrictCharField(max_length=20, required=False, allow_blank=True, default="")


class AbTestSerializer(serializers.ModelSerializer):
    note_a_id = serializers.UUIDField(read_only=True)
    note_b_id = serializers.UUIDField(read_only=True)
    c_note_id = serializers.UUIDField(allow_null=True, read_only=True)

    class Meta:
        model = LabAbTest
        fields = [
            "ab_id",
            "note_a_id",
            "note_b_id",
            "eval_total_a",
            "positive_a",
            "eval_total_b",
            "positive_b",
            "is_demo",
            "result",
            "c_note_id",
            "created_at",
        ]
        read_only_fields = fields


class FolderSerializer(serializers.ModelSerializer):
    class Meta:
        model = NoteFolder
        fields = ["folder_id", "name", "color", "created_at"]
        read_only_fields = fields
