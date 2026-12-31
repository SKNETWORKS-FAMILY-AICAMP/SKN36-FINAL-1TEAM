"""참조 데이터 스키마 검사. 실제 PostgreSQL(pgvector)에서만 돈다.

python manage.py test refdata --settings=config.settings_schema
"""

from io import StringIO
from unittest import skipUnless
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase
from workspace.models import AiRun, BenchItem, Document, LabAbTest, LabNote, Project, SavedDocument


def query(sql, params=None):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall() if cursor.description else []


@skipUnless(apps.is_installed("refdata"), "config.settings_schema로 실행하는 테스트")
class SchemaTests(TestCase):
    def test_tables_and_views(self):
        rows = query(
            "SELECT table_schema || '.' || table_name FROM information_schema.tables "
            "WHERE table_schema IN ('public', 'mock') AND table_type = 'BASE TABLE'"
        )
        names = {row[0] for row in rows}
        service = {
            f"public.{m._meta.db_table}" for m in apps.get_app_config("workspace").get_models()
        }
        service.add("public.users")
        self.assertEqual(len(service), 13)
        self.assertLessEqual(service, names)
        self.assertIn("public.paper_chunk", names)
        views = query("SELECT count(*) FROM information_schema.views WHERE table_schema = 'public'")
        self.assertEqual(views, [(6,)])

    def test_common_rows(self):
        self.assertEqual(query("SELECT count(*) FROM jurisdiction"), [(16,)])
        self.assertEqual(
            query("SELECT count(*), count(*) FILTER (WHERE is_sales_market) FROM country"),
            [(15, 14)],
        )
        self.assertEqual(query("SELECT count(*) FROM product_type"), [(3,)])

    def test_migrate_again_does_nothing(self):
        out = StringIO()
        call_command("migrate", stdout=out)
        self.assertIn("No migrations to apply", out.getvalue())

    def test_check_and_foreign_key(self):
        for sql in [
            "INSERT INTO jurisdiction VALUES ('XX', '시험', 'planet')",
            "INSERT INTO paper_chunk (paper_id, chunk_no, label, text_ko, text_en, "
            "source_sha256, load_run_id) VALUES ('none', 0, 'abstract', '가', 'a', "
            "repeat('0', 64), 1)",
        ]:
            with self.subTest(sql=sql), self.assertRaises(IntegrityError), transaction.atomic():
                query(sql)
                query("SET CONSTRAINTS ALL IMMEDIATE")

    def as_role(self, role, sql):
        with transaction.atomic():
            query(f"SET LOCAL ROLE {role}")
            try:
                return query(sql)
            finally:
                query("RESET ROLE")

    def test_permissions(self):
        self.as_role("fitch_reader", "SELECT count(*) FROM paper_chunk")
        self.as_role("fitch_reader", "SELECT count(*) FROM v_regulation_by_country")
        self.as_role("fitch_mock_reader", "SELECT count(*) FROM mock.radar_week")
        self.as_role("fitch_loader", "INSERT INTO jurisdiction VALUES ('XX', '시험', 'bloc')")
        for role, sql in [
            ("fitch_reader", "DELETE FROM jurisdiction"),
            ("fitch_reader", "SELECT count(*) FROM mock.radar_week"),
            ("fitch_loader", "CREATE TABLE public.not_allowed (a int)"),
        ]:
            with self.subTest(role=role, sql=sql), self.assertRaises(DatabaseError):
                self.as_role(role, sql)

    def test_chunk_columns_and_vector_order(self):
        # 부모 행 없이 조각 표만 확인한다. 테스트가 끝나면 함께 되돌려진다.
        query(
            "ALTER TABLE paper_chunk DROP CONSTRAINT paper_chunk_paper_id_fkey, "
            "DROP CONSTRAINT paper_chunk_load_run_id_fkey"
        )

        def add(no, label, vector):
            model = "NULL" if vector == "NULL" else "'m'"
            query(
                "INSERT INTO paper_chunk (paper_id, chunk_no, label, text_ko, text_en, "
                "embedding, embed_model, source_sha256, load_run_id) VALUES "
                f"('p', {no}, '{label}', '가', 'a', {vector}, {model}, repeat('0', 64), 1)"
            )

        add(0, "abstract", "array_fill(0.1, ARRAY[512])::halfvec")
        add(1, "results", "(array_fill(0.1, ARRAY[256]) || array_fill(0.9, ARRAY[256]))::halfvec")
        add(2, "reference", "NULL")
        rows = query(
            "SELECT chunk_no FROM paper_chunk WHERE embedding IS NOT NULL "
            "ORDER BY embedding <=> array_fill(0.2, ARRAY[512])::halfvec"
        )
        self.assertEqual(rows, [(0,), (1,)])
        for label, vector in [
            ("unknown", "NULL"),
            ("abstract", "array_fill(0.1, ARRAY[384])::halfvec"),
        ]:
            with self.subTest(label=label), self.assertRaises(DatabaseError), transaction.atomic():
                add(3, label, vector)

    def test_doi_paper_and_chunk_columns(self):
        query(
            "ALTER TABLE paper DROP CONSTRAINT paper_source_file_id_fkey, "
            "DROP CONSTRAINT paper_load_run_id_fkey"
        )
        query("ALTER TABLE paper_chunk DROP CONSTRAINT paper_chunk_load_run_id_fkey")

        def add_paper(paper_id, source):
            query(
                "INSERT INTO paper (paper_id, epmc_source, pub_year, title, abstract_sha256, "
                "source_file_id, load_run_id) VALUES (%s, %s, 2026, 't', repeat('0', 64), 1, 1)",
                [paper_id, source],
            )

        add_paper("p1", "DOI")
        with self.assertRaises(IntegrityError), transaction.atomic():
            add_paper("p2", "XXX")
        query(
            "INSERT INTO paper_chunk (paper_id, chunk_no, label, text_ko, text_en, source_sha256, "
            "load_run_id, translation_model, is_abstract_only, source_paragraphs) VALUES "
            "('p1', 0, 'abstract', '가', 'a', repeat('0', 64), 1, 'm', true, '{1,2}'), "
            "('p1', 1, 'abstract', '가', 'a', repeat('0', 64), 1, NULL, NULL, NULL)"
        )
        rows = query(
            "SELECT translation_model, is_abstract_only, source_paragraphs FROM paper_chunk "
            "ORDER BY chunk_no"
        )
        self.assertEqual(rows, [("m", True, [1, 2]), (None, None, None)])


@skipUnless(apps.is_installed("refdata"), "config.settings_schema로 실행하는 테스트")
class ServiceTableTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("a@example.com", "pw-1234!x", name="시험")
        self.project = Project.objects.create(
            user=self.user, title="시험 세럼", target_country="JP", product_type="serum"
        )

    def check_now(self):
        query("SET CONSTRAINTS ALL IMMEDIATE")

    def test_unknown_reference_is_rejected(self):
        for make in [
            lambda: BenchItem.objects.create(project=self.project, ingredient_id="FC-ING-999999"),
            lambda: Project.objects.create(
                user=self.user, title="x", target_country="ZZ", product_type="serum"
            ),
        ]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                make()
                self.check_now()

    def test_same_request_runs_once_per_project(self):
        other = Project.objects.create(
            user=self.user, title="다른 세럼", target_country="JP", product_type="serum"
        )
        first = AiRun.objects.create(project=self.project, actor="orchestrator", request_id=uuid4())
        with self.assertRaises(IntegrityError), transaction.atomic():
            AiRun.objects.create(
                project=self.project, actor="orchestrator", request_id=first.request_id
            )
        # 다른 프로젝트와 번호가 없는 하위 실행은 막지 않는다.
        AiRun.objects.create(project=other, actor="orchestrator", request_id=first.request_id)
        for actor in ["ingredient", "regulation"]:
            AiRun.objects.create(project=self.project, actor=actor, parent_run=first)
        self.assertEqual(AiRun.objects.count(), 4)

    def test_leaving_member_removes_everything(self):
        note = LabNote.objects.create(
            project=self.project, title="A", experiment_no=1, condition_version=1, snapshot={}
        )
        LabAbTest.objects.create(
            project=self.project,
            note_a=note,
            note_b=note,
            snapshot={},
            eval_total_a=10,
            positive_a=5,
            eval_total_b=10,
            positive_b=4,
            result={},
        )
        doc = Document.objects.create(
            project=self.project,
            doc_type="product",
            title="기획서",
            condition_version=1,
            content={},
        )
        SavedDocument.objects.create(
            project=self.project, title="저장", condition_version=1, product_doc=doc
        )
        self.project.final_note = note
        self.project.save()
        self.user.delete()
        self.check_now()
        for model in [Project, LabNote, LabAbTest, Document, SavedDocument]:
            self.assertEqual(model.objects.count(), 0, model.__name__)

    def test_service_role(self):
        with transaction.atomic():
            query("SET LOCAL ROLE fitch_service")
            query("SELECT count(*) FROM users")
            query("UPDATE projects SET title = 'y'")
            query("SELECT count(*) FROM paper_chunk")
            query("RESET ROLE")
        with self.assertRaises(DatabaseError), transaction.atomic():
            query("SET LOCAL ROLE fitch_service")
            query("DELETE FROM country")
