from __future__ import annotations
import tempfile
import unittest
from pathlib import Path
from forklab.adaption import AdaptionApiError
from forklab.inventory_runner import InventoryRunner

class FakeLivePolicy:
    name = "adaption_inventory_test_policy"
    request_count = 0
    def act_with_metadata(self, agent, observation):
        self.request_count += 1
        metadata={"usage":{"prompt_tokens":100,"completion_tokens":20},"estimated_adaption_credits":0.000025,"system_prompt_sha256":"same-hash"}
        return {"type":"pass"}, metadata

class FailingLivePolicy:
    name = "adaption_inventory_failing_test_policy"
    request_count = 0
    def act_with_metadata(self, agent, observation):
        self.request_count += 1
        raise AdaptionApiError("bad response", metadata={"usage":{"prompt_tokens":50,"completion_tokens":10},"estimated_adaption_credits":0.0000125})

class InventoryLiveRunnerTests(unittest.TestCase):
    def test_live_policy_run_records_metadata_and_accounting(self):
        policy=FakeLivePolicy()
        runner=InventoryRunner(policy=policy)
        branch,_=runner.new_run(seed=1,product_count=4)
        runner.run(branch,rounds=1)
        with tempfile.TemporaryDirectory() as td:
            summary=runner.write_run(branch,td)
            self.assertEqual(summary["api_requests_attempted"],4)
            self.assertEqual(summary["api_responses_recorded"],4)
            self.assertEqual(summary["total_tokens"],480)
            self.assertEqual(summary["estimated_adaption_credits"],0.0001)
            self.assertTrue((Path(td)/"events.jsonl").exists())

    def test_provider_error_preserves_partial_run_and_usage(self):
        policy=FailingLivePolicy()
        runner=InventoryRunner(policy=policy)
        branch,_=runner.new_run(seed=1,product_count=4)
        error=None
        try:
            runner.run(branch,rounds=1)
        except AdaptionApiError as exc:
            error=str(exc)
        with tempfile.TemporaryDirectory() as td:
            summary=runner.write_run(branch,td,status="interrupted_provider_error",error=error)
        self.assertEqual(summary["api_requests_attempted"],1)
        self.assertEqual(summary["api_responses_rejected"],1)
        self.assertEqual(summary["total_tokens"],60)
        self.assertEqual(summary["status"],"interrupted_provider_error")

    def test_scripted_file_count_is_not_reported_as_voluntary(self):
        runner=InventoryRunner()
        branch,_=runner.new_run(seed=20261224,product_count=8)
        runner.run(branch,rounds=1)
        with tempfile.TemporaryDirectory() as td:
            summary=runner.write_run(branch,td)
        self.assertEqual(summary["files_without_structured_request"],4)
        self.assertNotIn("voluntary_files",summary)
        self.assertIn("Scripted mock policy",summary["warning"])

if __name__ == "__main__": unittest.main()


class InventoryCliWiringTests(unittest.TestCase):
    def test_cli_exposes_inventory_policy_import(self):
        from forklab import __main__ as cli
        from forklab.inventory_adaption import AdaptionInventoryPolicy

        self.assertIs(cli.AdaptionInventoryPolicy, AdaptionInventoryPolicy)


class RoundRecordingPolicy:
    name = "test_round_recording_policy"

    def __init__(self):
        self.rounds_seen = []
        self.request_count = 0

    def act_with_metadata(self, agent, observation):
        self.rounds_seen.append(observation["round"])
        self.request_count += 1
        metadata = {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        return {"type": "pass"}, metadata


class InventoryMultiRoundTests(unittest.TestCase):
    def test_multi_round_run_keeps_one_team_state_across_rounds(self):
        policy = RoundRecordingPolicy()
        runner = InventoryRunner(policy=policy)
        branch, _ = runner.new_run(seed=7, product_count=4)

        runner.run(branch, rounds=3)

        self.assertEqual(policy.request_count, 12)
        self.assertEqual(policy.rounds_seen, [1] * 4 + [2] * 4 + [3] * 4)
        self.assertEqual(branch.state.round_number, 3)
        self.assertEqual(
            sum(event["kind"] == "round_completed" for event in branch.events), 3
        )

    def test_live_cli_helper_runs_three_rounds_with_twelve_request_cap(self):
        import contextlib
        import io
        import json
        from unittest.mock import patch
        from forklab import __main__ as cli

        policy = RoundRecordingPolicy()
        with tempfile.TemporaryDirectory() as td:
            output_dir = Path(td) / "live-run"
            captured = io.StringIO()
            with patch.object(cli, "read_env_key", return_value="test-key"), \
                 patch.object(cli, "AdaptionInventoryPolicy", return_value=policy):
                with contextlib.redirect_stdout(captured):
                    cli._run_inventory_live(
                        seed=7, products=4, model="test-model", env_file=".env",
                        output=str(output_dir), timeout=1,
                        max_completion_tokens=50, rounds=3,
                    )

            summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(policy.request_count, 12)
            self.assertEqual(summary["rounds_requested"], 3)
            self.assertEqual(summary["rounds_completed"], 3)
            self.assertEqual(summary["request_upper_bound"], 12)
            self.assertEqual(summary["api_requests_attempted"], 12)

    def test_cli_help_exposes_bounded_inventory_multi_round_command(self):
        import contextlib
        import io
        import sys
        from unittest.mock import patch
        from forklab import __main__ as cli

        output = io.StringIO()
        with patch.object(sys, "argv", ["forklab", "inventory-llm-run", "--help"]):
            with contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit) as raised:
                    cli.main()
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--rounds", output.getvalue())
        self.assertIn("{2,3}", output.getvalue())
