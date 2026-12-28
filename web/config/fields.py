from rest_framework import serializers


class StoredChoiceField(serializers.ChoiceField):
    """API 값과 DB(ERD) 값이 다른 선택 항목. stored는 {API 값: DB 값}이다."""

    def __init__(self, stored, **kwargs):
        self.stored = stored
        self.shown = {db_value: api_value for api_value, db_value in stored.items()}
        super().__init__(choices=list(stored), **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        return self.stored.get(value, value)

    def to_representation(self, value):
        return self.shown.get(value, value)
