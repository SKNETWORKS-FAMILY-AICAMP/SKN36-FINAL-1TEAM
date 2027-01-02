"""AI 실행 기록 · 중복 실행 방지 · 하루 횟수. DB를 켰을 때만 실행한다 (web/README.md의 테스트)."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from ai_gateway.client import AiServerError
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from workspace.models import AiRun, AiUsage, ChatMessage, Project, ProjectVersion

User = get_user_model()
ANSWER = {
    "status": "success",
    "mock": False,
    "result": {
        "answer_status": "answered",
        "answer": "설명",
        "sources": [{"fact_id": "F1"}],
        "used_fact_ids": ["F1"],
    },
    "trace": [
        {"actor": "orchestrator", "status": "success", "latency_ms": 10},
        {"actor": "ingredient", "status": "success", "latency_ms": 900},
    ],
    "usage": {"model": "qwen3-4b", "adapter_version": None, "tokens_in": 12, "tokens_out": 34},
    "error": None,
}
FAILED = {
    "status": "failed",
    "mock": False,
    "result": None,
    "trace": [],
    "usage": None,
    "error": {"code": "timeout", "message": "늦었어요"},
}


class RunMixin:
    def setUp(self):
        self.user = User.objects.create_user("a@example.com", "peach-lab-2026!", name="가")
        self.project = self.new_project(self.user)
        self.client.force_login(self.user)

    def new_project(self, user):
        project = Project.objects.create(
            user=user, title="Daily Serum", target_country="US", product_type="serum"
        )
        ProjectVersion.objects.create(project=project, version=1, target_country="US")
        return project

    def post(self, request_id=None, client=None, project=None):
        body = {
            "request_id": str(request_id or uuid4()),
            "feature": "ingredient",
            "message": "레티놀 어때?",
        }
        url = f"/api/projects/{(project or self.project).pk}/ai-runs/"
        return (client or self.client).post(url, body, content_type="application/json")

    def used(self):
        return sum(AiUsage.objects.filter(user=self.user).values_list("count", flat=True))


@skipUnless(settings.DATABASE_ENABLED, "DB를 켰을 때의 테스트")
class AiRunTests(RunMixin, TestCase):
    def setUp(self):
        super().setUp()
        patcher = patch("ai_gateway.execution.run_ai", return_value=ANSWER)
        self.run_ai = patcher.start()
        self.addCleanup(patcher.stop)

    def test_success_is_recorded_with_agent_steps(self):
        request_id = uuid4()
        body = self.post(request_id).json()
        run = AiRun.objects.get(request_id=request_id)
        self.assertEqual(str(run.pk), body["run_id"])
        self.assertEqual(self.run_ai.call_args.args[0]["run_id"], body["run_id"])
        self.assertEqual((run.status, run.user, run.condition_version), ("success", self.user, 1))
        self.assertEqual((run.model, run.adapter_version), ("qwen3-4b", ""))
        self.assertEqual((run.tokens_in, run.tokens_out), (12, 34))
        self.assertIsNotNone(run.latency_ms)
        self.assertEqual(run.input["message"], "레티놀 어때?")
        self.assertNotIn("history", run.input)
        step = AiRun.objects.get(parent_run=run)
        self.assertEqual((step.actor, step.latency_ms, step.request_id), ("ingredient", 900, None))
        self.assertEqual(set(ChatMessage.objects.values_list("run", flat=True)), {run.pk})
        self.assertEqual(self.used(), 1)

    def test_same_request_returns_the_first_result_without_running(self):
        request_id = uuid4()
        first, again = self.post(request_id), self.post(request_id)
        self.assertEqual((again.status_code, again.json()), (200, first.json()))
        self.assertEqual(self.run_ai.call_count, 1)
        self.assertEqual(ChatMessage.objects.count(), 2)
        self.assertEqual(self.used(), 1)

    def test_same_request_while_running_returns_running(self):
        request_id, seen = uuid4(), []

        def slow(payload):
            seen.append(self.post(request_id).json())
            return ANSWER

        self.run_ai.side_effect = slow
        done = self.post(request_id).json()
        self.assertEqual(seen[0]["status"], "running")
        self.assertIsNone(seen[0]["result"])
        self.assertEqual((seen[0]["run_id"], done["status"]), (done["run_id"], "success"))
        self.assertEqual(self.run_ai.call_count, 1)

    def test_same_number_in_another_project_runs(self):
        request_id = uuid4()
        self.post(request_id)
        self.post(request_id, project=self.new_project(self.user))
        self.assertEqual(self.run_ai.call_count, 2)

    def test_failures_are_recorded_and_not_counted(self):
        broken = {**ANSWER, "result": {"answer": "칸이 모자란 답"}}
        cases = [(FAILED, 200, "timeout"), (AiServerError("down"), 502, "ai_unavailable")]
        for reply, code, error in cases:
            with self.subTest(error):
                self.run_ai.side_effect = [reply]
                request_id = uuid4()
                self.assertEqual(self.post(request_id).status_code, code)
                run = AiRun.objects.get(request_id=request_id)
                self.assertEqual((run.status, run.error), ("failed", error))
                # 같은 번호는 다시 실행하지 않고 실패를 알려 준다.
                again = self.post(request_id).json()
                self.assertEqual((again["status"], again["error"]["code"]), ("failed", error))
        with self.subTest("모양이 다른 답"):
            self.run_ai.side_effect = [broken]
            request_id = uuid4()
            with self.assertRaises(KeyError):
                self.post(request_id)
            run = AiRun.objects.get(request_id=request_id)
            self.assertEqual((run.status, run.error), ("failed", "internal_error"))
            self.assertFalse(AiRun.objects.filter(parent_run=run).exists())
        self.assertEqual((self.used(), ChatMessage.objects.count()), (0, 0))

    def test_interrupted_run_is_closed_and_refunded_once(self):
        request_id = uuid4()
        self.run_ai.side_effect = SystemExit  # 서버가 꺼진 것처럼 정리하지 못하고 끝난다
        with self.assertRaises(SystemExit):
            self.post(request_id)
        self.assertEqual(self.post(request_id).json()["status"], "running")
        self.assertEqual(self.used(), 1)
        created = timezone.now() - timedelta(minutes=2)
        AiRun.objects.update(created_at=created)
        AiUsage.objects.update(day=timezone.localdate(created))
        for _ in range(2):
            self.assertEqual(self.post(request_id).json()["error"]["code"], "interrupted")
        self.assertEqual(self.used(), 0)

    @override_settings(AI_DAILY_LIMIT=2)
    def test_daily_limit(self):
        first = uuid4()
        self.post(first)
        self.post()
        response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertIn("내일", response.json()["detail"])
        self.assertEqual(
            (self.run_ai.call_count, AiRun.objects.filter(parent_run=None).count()), (2, 2)
        )
        # 이미 실행한 번호는 한도를 다 써도 결과를 볼 수 있다.
        self.assertEqual(self.post(first).status_code, 200)
        # 다른 프로젝트도 함께 세고, 다른 회원은 따로 센다.
        self.assertEqual(self.post(project=self.new_project(self.user)).status_code, 429)
        other = User.objects.create_user("b@example.com", "peach-lab-2026!", name="나")
        client = Client()
        client.force_login(other)
        self.assertEqual(self.post(client=client, project=self.new_project(other)).status_code, 200)
        # 날이 바뀌면 다시 쓸 수 있다.
        AiUsage.objects.filter(user=self.user).update(day=timezone.localdate() - timedelta(days=1))
        self.assertEqual(self.post().status_code, 200)


@skipUnless(
    settings.DATABASE_ENABLED and connection.vendor == "postgresql",
    "동시 실행은 PostgreSQL에서만 확인한다",
)
class AiRunConcurrencyTests(RunMixin, TransactionTestCase):
    def post_together(self, request_ids):
        def slow(payload):
            time.sleep(0.3)
            return ANSWER

        def call(request_id):
            client = Client()
            client.force_login(self.user)
            try:
                response = self.post(request_id, client=client)
                return response.status_code, response.json().get("status")
            finally:
                connection.close()

        with patch("ai_gateway.execution.run_ai", side_effect=slow) as run_ai:
            with ThreadPoolExecutor(len(request_ids)) as pool:
                results = list(pool.map(call, request_ids))
        return results, run_ai.call_count

    def test_same_request_at_once_runs_once(self):
        results, calls = self.post_together([uuid4()] * 6)
        self.assertEqual({code for code, _ in results}, {200})
        self.assertEqual((calls, self.used(), ChatMessage.objects.count()), (1, 1, 2))

    @override_settings(AI_DAILY_LIMIT=3)
    def test_different_requests_at_once_do_not_pass_the_limit(self):
        results, calls = self.post_together([uuid4() for _ in range(8)])
        self.assertEqual(sorted(code for code, _ in results), [200] * 3 + [429] * 5)
        self.assertEqual((calls, self.used()), (3, 3))
