"""compare_experiments가 연산 서버에 보내는 모양."""

from unittest import mock

from ai_gateway.client import compare_experiments
from django.test import SimpleTestCase, override_settings


@override_settings(AI_SERVER_URL="http://ai.test", INTERNAL_API_KEY="k")
class CompareClientTests(SimpleTestCase):
    @mock.patch("ai_gateway.client.httpx.request")
    def test_sends_snapshots_and_counts(self, request):
        request.return_value.json.return_value = {"higher": "b"}

        result = compare_experiments(
            {"bench": []},
            {"bench": []},
            eval_total_a=10,
            positive_a=3,
            eval_total_b=20,
            positive_b=9,
        )

        self.assertEqual(result, {"higher": "b"})
        self.assertEqual(
            request.call_args.args, ("POST", "http://ai.test/internal/experiments/compare")
        )
        self.assertEqual(
            request.call_args.kwargs["json"],
            {
                "snapshot_a": {"bench": []},
                "snapshot_b": {"bench": []},
                "eval_total_a": 10,
                "positive_a": 3,
                "eval_total_b": 20,
                "positive_b": 9,
            },
        )
