"""회원 표와 칸 이름, 저장하는 값을 ERD에 맞춘다."""

import django.utils.timezone
from django.db import migrations, models

# 이후 코드가 바뀌어도 같은 결과가 나오도록 값을 여기에 적어 둔다.
COUNTRIES = [
    ("US", "USA", "미국"),
    ("JP", "JPN", "일본"),
    ("GB", "GBR", "영국"),
    ("FR", "FRA", "프랑스"),
    ("DE", "DEU", "독일"),
    ("IT", "ITA", "이탈리아"),
    ("ES", "ESP", "스페인"),
    ("MX", "MEX", "멕시코"),
    ("VN", "VNM", "베트남"),
    ("TH", "THA", "태국"),
    ("ID", "IDN", "인도네시아"),
    ("MY", "MYS", "말레이시아"),
    ("PH", "PHL", "필리핀"),
    ("SG", "SGP", "싱가포르"),
    ("KR", "KOR", "한국"),
]
STAGES = [
    ("planning", "예비 창업"),
    ("developing", "제품 개발 중"),
    ("operating", "브랜드 운영 중"),
]


def convert_values(apps, schema_editor):
    users = apps.get_model("accounts", "User").objects
    for old, new, _ in COUNTRIES:
        users.filter(interest_countries=old).update(interest_countries=new)
    for old, new in STAGES:
        users.filter(business_stage=old).update(business_stage=new)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]

    operations = [
        migrations.AlterModelTable(name="user", table="users"),
        migrations.RenameField(model_name="user", old_name="id", new_name="user_id"),
        migrations.RenameField(model_name="user", old_name="brand", new_name="brand_name"),
        migrations.RenameField(
            model_name="user", old_name="export_country", new_name="interest_countries"
        ),
        migrations.RenameField(model_name="user", old_name="stage", new_name="business_stage"),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(max_length=255, unique=True, verbose_name="이메일"),
        ),
        migrations.AlterField(
            model_name="user",
            name="brand_name",
            field=models.CharField(blank=True, max_length=100, verbose_name="브랜드명"),
        ),
        migrations.AlterField(
            model_name="user",
            name="interest_countries",
            field=models.CharField(
                blank=True,
                choices=[(code, name) for _, code, name in COUNTRIES],
                max_length=100,
                verbose_name="관심 수출 국가",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="business_stage",
            field=models.CharField(
                choices=[(name, name) for _, name in STAGES],
                default="예비 창업",
                max_length=20,
                verbose_name="사업 진행 단계",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="date_joined",
            field=models.DateTimeField(
                db_column="created_at",
                default=django.utils.timezone.now,
                verbose_name="가입일",
            ),
        ),
        migrations.RunPython(convert_values),
    ]
