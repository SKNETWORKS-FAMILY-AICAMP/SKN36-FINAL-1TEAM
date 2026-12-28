"""회원 번호를 숫자에서 ERD의 UUID로 바꾼다. 되돌릴 수 없다.

회원 번호를 가리키는 표(프로젝트, 권한, 관리자 기록 등)도 함께 바꿔 연결을 유지한다.
로그인 정보에는 예전 번호가 들어 있으므로 비운다. 모두 다시 로그인해야 한다.
"""

import uuid

from django.db import migrations, models


def convert_user_id(apps, schema_editor):
    quote = schema_editor.quote_name

    def to_uuid(column):
        # 1번 회원은 00000000-0000-0000-0000-000000000001이 된다.
        return f"TYPE uuid USING lpad(to_hex({quote(column)}), 32, '0')::uuid"

    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT c.conrelid::regclass::text, a.attname, c.conname, pg_get_constraintdef(c.oid)
            FROM pg_constraint c
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
            WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
            """
        )
        links = cursor.fetchall()
        for table, _, name, _ in links:
            cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {quote(name)}")
        cursor.execute("ALTER TABLE users ALTER COLUMN user_id DROP IDENTITY IF EXISTS")
        cursor.execute(f"ALTER TABLE users ALTER COLUMN user_id {to_uuid('user_id')}")
        for table, column, name, definition in links:
            cursor.execute(f"ALTER TABLE {table} ALTER COLUMN {quote(column)} {to_uuid(column)}")
            cursor.execute(f"ALTER TABLE {table} ADD CONSTRAINT {quote(name)} {definition}")

        cursor.execute("SELECT to_regclass('django_session')")
        if cursor.fetchone()[0]:
            cursor.execute("DELETE FROM django_session")


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_match_erd")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(convert_user_id)],
            state_operations=[
                migrations.AlterField(
                    model_name="user",
                    name="user_id",
                    field=models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                )
            ],
        )
    ]
