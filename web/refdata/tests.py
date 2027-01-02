"""참조 데이터 스키마 검사. 실제 PostgreSQL(pgvector)에서만 돈다.

python manage.py test refdata --settings=config.settings_schema
"""

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import skipUnless
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, DataError, IntegrityError, connection, transaction
from django.test import TestCase
from workspace.models import AiRun, BenchItem, Document, LabAbTest, LabNote, Project, SavedDocument

LATEST_FORECAST_SQL = (
    Path(__file__).parent / "sql" / "queries" / "latest_export_forecast.sql"
).read_text(encoding="utf-8")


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

    def test_paper_card(self):
        # 카드 규칙만 확인한다. 논문, 원본 파일, 적재 실행 행은 만들지 않는다.
        query("ALTER TABLE paper_chunk DROP CONSTRAINT paper_chunk_paper_id_fkey")
        query("ALTER TABLE paper_chunk DROP CONSTRAINT paper_chunk_load_run_id_fkey")
        query("ALTER TABLE paper_card DROP CONSTRAINT paper_card_load_run_id_fkey")
        query("ALTER TABLE ingredient DROP CONSTRAINT ingredient_source_file_id_fkey")
        query("ALTER TABLE ingredient DROP CONSTRAINT ingredient_load_run_id_fkey")
        query(
            "INSERT INTO ingredient (ingredient_id, name_ko, source_file_id, load_run_id) "
            "VALUES ('FC-ING-000001', '세라마이드', 1, 1)"
        )
        query(
            "INSERT INTO paper_chunk (paper_id, chunk_no, label, text_ko, text_en, source_sha256, "
            "load_run_id) VALUES ('p1', 0, 'results', '가', 'a', repeat('0', 64), 1)"
        )

        def add(**changes):
            row = {
                "card_no": "p1-3",
                "paper_id": "p1",
                "chunk_no": 0,
                "ingredient_id": "FC-ING-000001",
                "ingredient_name": "세라마이드",
                "subject": "사람(성인 30명)",
                "dose": "1% 크림",
                "duration": "4주",
                "result": "수분이 늘어남",
                "direction": "좋아짐",
                "effects": ["보습", "장벽"],
                "reviewed_by": "사람",
                "reviewed_on": "2027-01-01",
                "load_run_id": 1,
            } | changes
            marks = ", ".join(["%s"] * len(row))
            query(f"INSERT INTO paper_card ({', '.join(row)}) VALUES ({marks})", [*row.values()])

        # 논문 하나에 카드가 여러 장일 수 있다
        directions = ["좋아짐", "일부 좋아짐", "엇갈림", "차이 없음", "일부 나빠짐", "나빠짐"]
        for number, direction in enumerate(directions, start=10):
            add(card_no=f"p1-{number}", direction=direction)
        add(card_no="p1-1", effects=["자외선"], reviewed_by="AI")
        for changes in [
            {"card_no": "p1-1"},
            {"card_no": "3"},
            {"card_no": "p1-"},
            {"card_no": "-1"},
            {"chunk_no": 9},
            {"ingredient_id": "FC-ING-999999"},
            {"ingredient_id": None},
            {"subject": ""},
            {"direction": "모름"},
            {"direction": "뚜렷한 차이 없음"},
            {"effects": []},
            {"effects": ["탄력"]},
            {"effects": ["보습", None]},
            {"reviewed_by": ""},
            {"reviewed_by": "검수자"},
            {"reviewed_by": None},
            {"reviewed_on": None},
        ]:
            with (
                self.subTest(changes=changes),
                self.assertRaises((IntegrityError, DataError)),
                transaction.atomic(),
            ):
                add(**changes)
        self.assertEqual(self.as_role("fitch_reader", "SELECT count(*) FROM paper_card"), [(7,)])
        with self.assertRaises(DatabaseError):
            self.as_role("fitch_reader", "DELETE FROM paper_card")
        # 조각을 지우면 그 조각의 카드도 지워진다
        query("DELETE FROM paper_chunk")
        self.assertEqual(query("SELECT count(*) FROM paper_card"), [(0,)])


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


def input_sha256(rows):
    """23번 문서의 해시 규칙. rows는 (작성국, 상대국, HS 코드, 월, 수출 USD)."""
    lines = ["reporter_country_code,partner_country_code,hs_code,trade_month,export_usd"]
    for reporter, partner, hs_code, month, usd in sorted(rows, key=lambda r: r[:4]):
        if usd != int(usd):
            raise ValueError("달러 단위 정수가 아닙니다")
        lines.append(f"{reporter},{partner},{hs_code},{month:%Y-%m},{int(usd)}")
    return hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()


@skipUnless(apps.is_installed("refdata"), "config.settings_schema로 실행하는 테스트")
class ExportForecastTests(TestCase):
    """저장 계약(23번 문서)을 표와 조회 SQL이 지키는지 본다. 예측 계산은 하지 않는다."""

    HS, MODEL = "3304991000", "moving_average_3"
    BASE = date(2026, 11, 1)
    NOW = datetime(2026, 12, 31, 3, 0, tzinfo=UTC)
    INPUT_A, INPUT_B = "a" * 64, "b" * 64

    def setUp(self):
        self.countries = [
            row[0]
            for row in query("SELECT country_code FROM country WHERE is_sales_market ORDER BY 1")
        ]
        self.customs_run = self.add_run(dataset="customs")

    def add_run(self, dataset="export_forecast", status="success", batch=None):
        return query(
            "INSERT INTO pipeline_run (batch_id, dataset_code, stage, status, finished_at) "
            "VALUES (%s, %s, 'load', %s, now()) RETURNING pipeline_run_id",
            [batch or uuid4(), dataset, status],
        )[0][0]

    def rows(self, run, **changes):
        """14개국 × 3개월. value는 묶음을 구분하려고 그대로 넣는다."""
        base = changes.get("base_period", self.BASE)
        return [
            {
                "forecast_run_id": run,
                "country_code": country,
                "hs_code": self.HS,
                "base_period": base,
                "horizon": horizon,
                "period": self.month_after(base, horizon),
                "value": 1000,
                "lower_value": None,
                "upper_value": None,
                "unit": "USD",
                "model_version": self.MODEL,
                "input_load_run_id": self.customs_run,
                "input_sha256": self.INPUT_A,
                "created_at": self.NOW,
                **changes,
            }
            for country in self.countries
            for horizon in (1, 2, 3)
        ]

    @staticmethod
    def month_after(base, months):
        year, month = divmod(base.year * 12 + base.month - 1 + months, 12)
        return date(year, month + 1, 1)

    def insert(self, rows):
        columns = list(rows[0])
        marks = ", ".join(["%s"] * len(columns))
        with connection.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO market_indicators ({', '.join(columns)}) VALUES ({marks})",
                [list(row.values()) for row in rows],
            )

    def save(self, status="success", batch=None, **changes):
        """계약대로 실행 이력과 42행을 한 트랜잭션으로 넣는다."""
        with transaction.atomic():
            run = self.add_run(status=status, batch=batch)
            self.insert(self.rows(run, **changes))
        return run

    def latest(self, country=None):
        with connection.cursor() as cursor:
            cursor.execute(
                LATEST_FORECAST_SQL,
                {"model_version": self.MODEL, "hs_code": self.HS, "country_code": country},
            )
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def assert_latest(self, run, rows=42):
        found = self.latest()
        self.assertEqual({row["forecast_run_id"] for row in found}, {run})
        self.assertEqual(len(found), rows)

    def assert_rejected(self, **changes):
        run = self.add_run()
        row = {**self.rows(run)[0], **changes}
        with self.assertRaises(DatabaseError), transaction.atomic():
            self.insert([row])

    def test_saves_42_rows_without_bounds(self):
        run = self.save()
        found = self.latest()
        self.assert_latest(run)
        self.assertEqual(
            {(row["country_code"], row["horizon"]) for row in found},
            {(country, horizon) for country in self.countries for horizon in (1, 2, 3)},
        )
        self.assertEqual(len(self.countries), 14)
        self.assertNotIn("KR", self.countries)
        self.assertEqual(
            {(row["lower_value"], row["upper_value"]) for row in found}, {(None, None)}
        )

    def test_wrong_values_are_rejected(self):
        for changes in [
            {"country_code": "ZZ"},
            {"hs_code": "33049910"},
            {"horizon": 0},
            {"horizon": 4, "period": date(2027, 3, 1)},
            {"base_period": date(2026, 11, 2)},
            {"period": date(2027, 1, 1)},
            {"period": date(2026, 12, 2)},
            {"value": -1},
            {"value": Decimal("NaN")},
            {"value": Decimal("Infinity")},
            {"value": None},
            {"unit": "usd_k"},
            {"model_version": ""},
            {"input_sha256": "a" * 63},
            {"input_sha256": "A" * 64},
            {"input_load_run_id": -1},
            {"forecast_run_id": -1},
            {"created_at": None},
        ]:
            with self.subTest(changes=changes):
                self.assert_rejected(**changes)
        run = self.add_run()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.insert([{**self.rows(run)[0], "input_load_run_id": run}])

    def test_bounds_must_come_together_and_contain_the_value(self):
        for lower, upper in [(900, None), (None, 1100), (1100, 1200), (800, 900), (-1, 1100)]:
            with self.subTest(lower=lower, upper=upper):
                self.assert_rejected(lower_value=lower, upper_value=upper)
        self.assert_rejected(lower_value=900, upper_value=Decimal("NaN"))
        self.save(lower_value=900, upper_value=1100)

    def test_same_country_and_month_once_per_run(self):
        run = self.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.insert([self.rows(run)[0]])

    def test_failure_leaves_nothing(self):
        before = query("SELECT count(*) FROM pipeline_run")
        with self.assertRaises(IntegrityError), transaction.atomic():
            run = self.add_run()
            rows = self.rows(run)
            rows[41]["value"] = -1
            self.insert(rows)
        self.assertEqual(query("SELECT count(*) FROM market_indicators"), [(0,)])
        self.assertEqual(query("SELECT count(*) FROM pipeline_run"), before)

    def test_corrected_input_adds_a_new_bundle(self):
        first = self.save(value=1000)
        second = self.save(
            value=2000, input_sha256=self.INPUT_B, created_at=self.NOW + timedelta(days=1)
        )
        self.assertEqual(
            query(
                "SELECT forecast_run_id, count(*), min(value) FROM market_indicators "
                "GROUP BY 1 ORDER BY 1"
            ),
            [(first, 42, 1000), (second, 42, 2000)],
        )
        self.assert_latest(second)

    def test_same_request_is_saved_once(self):
        """재시도는 같은 batch_id를 쓴다. 새 batch_id면 입력이 같아도 새 묶음이 된다."""
        batch = uuid4()
        run = self.save(batch=batch)
        with self.assertRaisesMessage(IntegrityError, "pipeline_run_batch_id"):
            self.save(batch=batch)
        self.assert_latest(run)
        self.assertEqual(query("SELECT count(*) FROM market_indicators"), [(42,)])
        self.assert_latest(self.save())
        self.assertEqual(query("SELECT count(*) FROM market_indicators"), [(84,)])

    def test_latest_base_period_wins_over_later_rerun(self):
        december = self.save(base_period=date(2026, 12, 1))
        self.save(created_at=self.NOW + timedelta(days=9))
        self.assert_latest(december)

    def test_same_time_uses_the_larger_run_number(self):
        self.save()
        self.assert_latest(self.save())

    def test_failed_and_running_runs_are_hidden(self):
        good = self.save()
        later = {"base_period": date(2026, 12, 1)}
        self.save(status="failed", **later)
        self.save(status="running", **later)
        self.assert_latest(good)

    def test_incomplete_or_mixed_runs_are_hidden(self):
        good = self.save()
        base = date(2026, 12, 1)

        def bundle(change):
            run = self.add_run()
            self.insert(change(self.rows(run, base_period=base)))

        def replace(row, **changes):
            return lambda rows: [{**r, **changes} if i == row else r for i, r in enumerate(rows)]

        for name, change in {
            "41행": lambda rows: rows[:41],
            "한 국가 빠짐": lambda rows: rows[3:],
            "한국이 섞임": replace(0, country_code="KR"),
            "43행": lambda rows: [*rows, {**rows[0], "country_code": "KR"}],
            "입력 해시가 다름": replace(0, input_sha256=self.INPUT_B),
            "만든 시각이 다름": replace(0, created_at=self.NOW + timedelta(seconds=1)),
            "모델이 다름": replace(0, model_version="ridge_a1"),
            "HS 코드가 다름": replace(0, hs_code="3401300000"),
            "기준월이 다름": replace(
                0, base_period=self.BASE, period=self.month_after(self.BASE, 1)
            ),
        }.items():
            with self.subTest(name):
                bundle(change)
                self.assert_latest(good)

    def test_other_models_and_datasets_are_kept_but_not_served(self):
        good = self.save()
        later = {"base_period": date(2026, 12, 1)}
        self.save(model_version="ridge_a1", **later)
        self.insert(self.rows(self.add_run(dataset="customs"), **later))
        self.assert_latest(good)
        self.assertEqual(query("SELECT count(*) FROM market_indicators"), [(126,)])

    def test_one_country_comes_from_the_same_bundle(self):
        self.save(value=1000)
        run = self.save(value=2000, created_at=self.NOW + timedelta(days=1))
        found = self.latest("US")
        self.assertEqual(
            [(r["forecast_run_id"], r["horizon"], r["value"]) for r in found],
            [(run, 1, 2000), (run, 2, 2000), (run, 3, 2000)],
        )

    def test_nothing_saved_returns_nothing(self):
        self.assertEqual(self.latest(), [])

    def test_forecaster_can_only_add(self):
        def as_forecaster(action):
            with transaction.atomic():
                query("SET LOCAL ROLE fitch_forecaster")
                action()
                query("RESET ROLE")

        as_forecaster(self.save)
        as_forecaster(lambda: self.assertEqual(len(self.latest()), 42))
        as_forecaster(lambda: query("SELECT count(*) FROM trade_monthly"))
        for sql in [
            "UPDATE market_indicators SET value = 0",
            "DELETE FROM market_indicators",
            "TRUNCATE market_indicators",
            "UPDATE pipeline_run SET status = 'failed'",
            "DELETE FROM trade_monthly",
            "INSERT INTO country SELECT * FROM country",
            "SELECT count(*) FROM users",
            "SELECT count(*) FROM product",
        ]:
            with (
                self.subTest(sql=sql),
                self.assertRaisesMessage(DatabaseError, "permission denied"),
            ):
                as_forecaster(lambda sql=sql: query(sql))

    def test_other_roles_only_read_forecasts(self):
        self.save()
        for role in ["fitch_reader", "fitch_service", "fitch_loader"]:
            with transaction.atomic():
                query(f"SET LOCAL ROLE {role}")
                self.assertEqual(len(self.latest()), 42)
                query("RESET ROLE")
            for sql in [
                "DELETE FROM market_indicators",
                "UPDATE market_indicators SET value = 0",
                "INSERT INTO market_indicators OVERRIDING USER VALUE "
                "SELECT * FROM market_indicators",
            ]:
                with (
                    self.subTest(role=role, sql=sql),
                    self.assertRaisesMessage(DatabaseError, "permission denied"),
                    transaction.atomic(),
                ):
                    query(f"SET LOCAL ROLE {role}")
                    query(sql)

    def test_model_reads_the_table(self):
        run = self.save()
        model = apps.get_model("refdata", "MarketIndicator")
        row = model.objects.get(forecast_run_id=run, country_code="US", horizon=2)
        self.assertEqual((row.period, row.value, row.unit), (date(2027, 1, 1), 1000, "USD"))
        columns = query(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'market_indicators'"
        )
        self.assertEqual({c[0] for c in columns}, {f.column for f in model._meta.fields})

    def test_input_hash_rule(self):
        rows = [
            ("KR", "US", self.HS, date(2026, 11, 1), Decimal("135245000")),
            ("KR", "JP", self.HS, date(2026, 11, 1), Decimal("36418000")),
        ]
        expected = "3b93f99e77aff6e68fc861978c4f006e06befe38c10601f64cb7fda7ed7da7ff"
        self.assertEqual(input_sha256(rows), expected)
        self.assertEqual(input_sha256(rows[::-1]), expected)
        self.assertEqual(input_sha256([(*rows[0][:4], Decimal("135245000.00")), rows[1]]), expected)
        self.assertNotEqual(input_sha256([(*rows[0][:4], Decimal("135245001")), rows[1]]), expected)

    def test_old_ml_output_maps_to_usd_rows(self):
        """예전 CSV: ISO3, YYYY-MM, 천 달러(소수 1자리), 기간이 붙은 모델 이름."""
        old = {
            "country_code": "USA",
            "period": "2026-12",
            "value": "125599.0",
            "unit": "usd_k",
            "model_version": "moving_average_3_h1_o2026-11",
        }
        code = query("SELECT country_code FROM country WHERE iso3 = %s", [old["country_code"]])
        run = self.add_run()
        self.insert(
            [
                {
                    **self.rows(run)[0],
                    "country_code": code[0][0],
                    "period": date.fromisoformat(old["period"] + "-01"),
                    "value": Decimal(old["value"]) * 1000,
                    "model_version": old["model_version"].split("_h")[0],
                }
            ]
        )
        self.assertEqual(
            query("SELECT country_code, value, model_version FROM market_indicators"),
            [("US", 125599000, self.MODEL)],
        )
