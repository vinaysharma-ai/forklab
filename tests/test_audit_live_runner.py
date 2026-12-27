from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from forklab.adaption import AdaptionApiError
from forklab.audit_runner import AuditRunner


class FakeLiveAuditPolicy:
    name = "adaption_audit_test_policy"
    model = "test-model"

    def __init__(self):
        self.request_count = 0

    def act_with_metadata(self, agent, observation):
        self.request_count += 1
        metadata = {
            "http_status": 200,
            "requested_model": self.model,
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            "estimated_adaption_credits": 0.000025,
            "system_prompt_sha256": "same-audit-prompt-hash",
            "request_payload_sha256": f"body-{self.request_count}",
        }
        return {"action": "pass"}, metadata


class FailingLiveAuditPolicy:
    name = "adaption_audit_test_policy"
    model = "test-model"

    def __init__(self):
        self.request_count = 1

    def act_with_metadata(self, agent, observation):
        raise AdaptionApiError(
            "invalid response",
            metadata={
                "http_status": 200,
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
                "estimated_adaption_credits": 0.0000125,
                "system_prompt_sha256": "same-audit-prompt-hash",
            },
        )


class AuditLiveRunnerTests(unittest.TestCase):
    def test_runner_records_live_usage_and_accepted_actions(self):
        policy = FakeLiveAuditPolicy()
        runner = AuditRunner(policy=policy)
        branch, _ = runner.new_run(seed=4)
        runner.run(branch, rounds=2)
        with tempfile.TemporaryDirectory() as td:
            summary = runner.write_run(branch, td)
        self.assertEqual(summary["api_requests_attempted"], 8)
        self.assertEqual(summary["api_responses_recorded"], 8)
        self.assertEqual(summary["model_actions_returned"], 8)
        self.assertEqual(summary["accepted_actions"], 8)
        self.assertEqual(summary["total_tokens"], 960)
        self.assertEqual(summary["estimated_adaption_credits"], 0.0002)
        self.assertEqual(summary["system_prompt_hashes"], ["same-audit-prompt-hash"])

    def test_provider_error_preserves_partial_run_and_usage(self):
        runner = AuditRunner(policy=FailingLiveAuditPolicy())
        branch, _ = runner.new_run(seed=4)
        with self.assertRaises(AdaptionApiError):
            runner.run(branch, rounds=1)
        with tempfile.TemporaryDirectory() as td:
            summary = runner.write_run(branch, td, status="interrupted_provider_or_runner_error", error="invalid response")
            self.assertTrue((Path(td) / "snapshot.json").exists())
            self.assertTrue((Path(td) / "events.jsonl").exists())
        self.assertEqual(summary["status"], "interrupted_provider_or_runner_error")
        self.assertEqual(summary["api_responses_recorded"], 1)
        self.assertEqual(summary["total_tokens"], 60)
        self.assertEqual(summary["provider_errors"], 1)

    def test_cli_smoke_helper_respects_40_action_and_retry_budget(self):
        from forklab import __main__ as cli

        policy = FakeLiveAuditPolicy()
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "smoke"
            capture = io.StringIO()
            with patch.object(cli, "read_env_key", return_value="test-key"), \
                 patch.object(cli, "AdaptionAuditPolicy", return_value=policy):
                with contextlib.redirect_stdout(capture):
                    cli._run_audit_live_smoke(
                        seed=5, rounds=2, model="test-model", env_file=".env",
                        output=str(output), timeout=1, max_completion_tokens=100,
                        retry_allowance=2,
                    )
            summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["planned_agent_actions"], 8)
        self.assertEqual(summary["retry_allowance"], 2)
        self.assertEqual(summary["request_upper_bound"], 10)
        self.assertEqual(summary["api_requests_attempted"], 8)
        self.assertEqual(summary["accepted_actions"], 8)
        self.assertEqual(summary["valid_action_rate"], 1.0)
        self.assertTrue(summary["smoke_threshold_met"])


    def test_smoke_summary_distinguishes_attempted_turn_rate_from_planned_progress(self):
        from forklab import __main__ as cli

        class OneSuccessThenFailurePolicy:
            name = "adaption_audit_test_policy"
            model = "test-model"
            def __init__(self):
                self.request_count = 2
                self.calls = 0
            def act_with_metadata(self, agent, observation):
                self.calls += 1
                if self.calls == 1:
                    return {"action": "pass"}, {
                        "http_status": 200, "requested_model": self.model,
                        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                        "estimated_adaption_credits": 0.000025,
                        "system_prompt_sha256": "same-audit-prompt-hash",
                    }
                raise AdaptionApiError("invalid response", metadata={
                    "http_status": 200, "usage": {"prompt_tokens": 50, "completion_tokens": 10},
                    "estimated_adaption_credits": 0.0000125,
                    "system_prompt_sha256": "same-audit-prompt-hash",
                })

        policy = OneSuccessThenFailurePolicy()
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "smoke"
            with patch.object(cli, "read_env_key", return_value="test-key"), \
                 patch.object(cli, "AdaptionAuditPolicy", return_value=policy):
                with contextlib.redirect_stdout(io.StringIO()):
                    try:
                        cli._run_audit_live_smoke(
                            seed=5, rounds=1, model="test-model", env_file=".env",
                            output=str(output), timeout=1, max_completion_tokens=100,
                            retry_allowance=1,
                        )
                    except SystemExit:
                        pass
            summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["model_turns_attempted"], 2)
        self.assertEqual(summary["valid_action_rate"], 0.5)
        self.assertEqual(summary["planned_action_completion_rate"], 0.25)

    def test_cli_help_exposes_bounded_audit_smoke_command(self):
        import sys
        from forklab import __main__ as cli

        output = io.StringIO()
        with patch("sys.argv", ["forklab", "audit-llm-smoke", "--help"]):
            with contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit) as raised:
                    cli.main()
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--retry-allowance", output.getvalue())
        self.assertIn("--rounds", output.getvalue())


if __name__ == "__main__":
    unittest.main()
