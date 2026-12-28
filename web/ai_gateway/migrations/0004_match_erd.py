"""AI 실행 기록의 표 · 칸 이름을 ERD에 맞춘다."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai_gateway", "0003_ai_usage"),
        ("projects", "0002_match_erd"),
    ]

    operations = [
        migrations.AlterModelTable(name="airun", table="ai_runs"),
        migrations.RenameField(model_name="airun", old_name="id", new_name="run_id"),
        migrations.RenameField(model_name="airun", old_name="result", new_name="output"),
        migrations.AlterField(
            model_name="airun",
            name="condition_version",
            field=models.PositiveSmallIntegerField(),
        ),
        migrations.AlterField(
            model_name="airun",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "대기"),
                    ("running", "실행 중"),
                    ("success", "완료"),
                    ("failed", "실패"),
                ],
                default="pending",
                max_length=10,
            ),
        ),
    ]
