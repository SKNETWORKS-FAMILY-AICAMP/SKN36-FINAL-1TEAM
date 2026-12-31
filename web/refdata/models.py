from django.db import models


class MarketIndicator(models.Model):
    """수출 예측 1행. 표는 SQL 마이그레이션이 만들고, 이 모델은 읽을 때만 쓴다(managed=False).

    참조 표는 Django 모델이 없어 외래 키를 번호로 적는다. 실제 제약은 DB에 있다.
    """

    indicator_id = models.BigAutoField(primary_key=True)
    forecast_run_id = models.BigIntegerField()
    country_code = models.CharField(max_length=2)
    hs_code = models.CharField(max_length=10)
    base_period = models.DateField()
    horizon = models.SmallIntegerField()
    period = models.DateField()
    value = models.DecimalField(max_digits=18, decimal_places=0)
    lower_value = models.DecimalField(max_digits=18, decimal_places=0, null=True)
    upper_value = models.DecimalField(max_digits=18, decimal_places=0, null=True)
    unit = models.CharField(max_length=10)
    model_version = models.CharField(max_length=50)
    input_load_run_id = models.BigIntegerField()
    input_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "market_indicators"
        default_permissions = ()
