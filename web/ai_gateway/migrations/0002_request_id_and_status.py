from django.db import migrations, models


def rename_success(apps, schema_editor):
    apps.get_model("ai_gateway", "AiRun").objects.filter(status="succeeded").update(
        status="success"
    )


def restore_succeeded(apps, schema_editor):
    apps.get_model("ai_gateway", "AiRun").objects.filter(status="success").update(
        status="succeeded"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("ai_gateway", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="airun",
            name="request_id",
            field=models.UUIDField(editable=False, null=True),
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
                max_length=20,
            ),
        ),
        migrations.AddConstraint(
            model_name="airun",
            constraint=models.UniqueConstraint(
                fields=("project", "request_id"), name="unique_run_request"
            ),
        ),
        migrations.RunPython(rename_success, restore_succeeded),
    ]
