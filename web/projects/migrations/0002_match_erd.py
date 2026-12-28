"""프로젝트와 조건 버전의 표 · 칸 이름, 저장하는 값을 ERD에 맞춘다."""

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
PRODUCTS = [("serum", "세럼"), ("toner", "토너"), ("cream", "크림"), ("cleanser", "클렌저")]


def convert_values(apps, schema_editor):
    versions = apps.get_model("projects", "ProjectVersion").objects
    for old, new, _ in COUNTRIES:
        versions.filter(target_country=old).update(target_country=new)
    for code, name in PRODUCTS:
        versions.filter(product_type=name).update(product_type=code)


class Migration(migrations.Migration):
    dependencies = [
        ("projects", "0001_initial"),
        ("accounts", "0003_user_id_uuid"),
    ]

    operations = [
        migrations.AlterModelTable(name="project", table="projects"),
        migrations.RenameField(model_name="project", old_name="owner", new_name="user"),
        migrations.RenameField(model_name="project", old_name="product_name", new_name="title"),
        migrations.AlterField(
            model_name="project",
            name="title",
            field=models.CharField(max_length=100, verbose_name="제품 이름"),
        ),
        migrations.RenameModel(old_name="ProjectCondition", new_name="ProjectVersion"),
        migrations.AlterModelTable(name="projectversion", table="project_versions"),
        migrations.RenameField(
            model_name="projectversion", old_name="market_country", new_name="target_country"
        ),
        migrations.RenameField(
            model_name="projectversion", old_name="quantity", new_name="target_qty"
        ),
        migrations.RenameField(
            model_name="projectversion", old_name="budget", new_name="budget_10k_krw"
        ),
        migrations.AlterField(
            model_name="projectversion",
            name="version",
            field=models.PositiveSmallIntegerField(),
        ),
        migrations.AlterField(
            model_name="projectversion",
            name="target_country",
            field=models.CharField(
                choices=[(code, name) for _, code, name in COUNTRIES],
                max_length=3,
                verbose_name="판매 국가",
            ),
        ),
        migrations.AlterField(
            model_name="projectversion",
            name="product_type",
            field=models.CharField(choices=PRODUCTS, max_length=10, verbose_name="제품 유형"),
        ),
        migrations.RunPython(convert_values),
    ]
