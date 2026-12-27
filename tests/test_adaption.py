from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from forklab.adaption import (
    AdaptionApiError,
    AdaptionChatPolicy,
    estimate_credits,
    read_env_key,
    validate_action,
)


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeAgent:
    agent_id = "agent_01"
    name = "Coordinator"
    role = "coordinator"
    goal = "Help produce a valid shift schedule."
    private_notes = []
    inbox = []


class AdaptionAdapterTests(unittest.TestCase):
    def test_reads_key_from_env_file_without_printing_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text('ADAPTION_API_KEY="secret-test-key"\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(read_env_key(path), "secret-test-key")

    def test_validates_supported_action_shapes(self):
        self.assertEqual(validate_action({"type": "pass"}), {"type": "pass"})
        self.assertEqual(
            validate_action({"type": "message", "message": " hi "}),
            {"type": "message", "message": "hi"},
        )
        self.assertEqual(
            validate_action(
                {"type": "message", "sender": "agent_01", "message": " hello "},
                expected_agent_id="agent_01",
            ),
            {"type": "message", "message": "hello"},
        )
        self.assertEqual(
            validate_action({"type": "assign", "slot": "Mon-morning", "worker_id": "worker_01"}),
            {"type": "assign", "slot": "Mon-morning", "worker_id": "worker_01"},
        )

    def test_rejects_unknown_actions_and_extra_fields(self):
        with self.assertRaises(AdaptionApiError):
            validate_action({"type": "delete_everything"})
        with self.assertRaises(AdaptionApiError):
            validate_action({"type": "pass", "extra": "no"})
        with self.assertRaisesRegex(AdaptionApiError, "sender"):
            validate_action(
                {"type": "message", "sender": "agent_02", "message": "hello"},
                expected_agent_id="agent_01",
            )

    def test_estimates_credits_from_reported_usage(self):
        usage = {"prompt_tokens": 1000, "completion_tokens": 100}
        self.assertEqual(estimate_credits(usage), 0.0002)

    def test_one_completion_returns_validated_action_and_metadata(self):
        payload = {
            "id": "chatcmpl-test",
            "model": "glm-5.3-flash",
            "system_fingerprint": "fingerprint-test",
            "choices": [{"finish_reason": "stop", "message": {"content": '{"type":"pass"}'}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 8, "total_tokens": 128},
        }
        policy = AdaptionChatPolicy(api_key="test-key")
        with patch("forklab.adaption.urlopen", return_value=FakeResponse(payload)) as mocked:
            action, metadata = policy.act_with_metadata(
                FakeAgent(), {"round": 1, "task_rules": {}, "schedule": {}, "inbox": []}
            )
        self.assertEqual(action, {"type": "pass"})
        self.assertEqual(metadata["http_status"], 200)
        self.assertEqual(metadata["system_fingerprint"], "fingerprint-test")
        self.assertEqual(len(metadata["request_payload_sha256"]), 64)
        self.assertEqual(len(metadata["system_prompt_sha256"]), 64)
        self.assertEqual(metadata["temperature"], 0)
        self.assertEqual(policy.request_count, 1)
        self.assertEqual(mocked.call_count, 1)
        request = mocked.call_args.args[0]
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["model"], "glm-5.3-flash")
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_each_agent_role_gets_a_distinct_system_prompt(self):
        payload = {
            "id": "chatcmpl-role-test",
            "model": "glm-5.3-flash",
            "choices": [{"finish_reason": "stop", "message": {"content": '{"type":"pass"}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        }
        roles = ["coordinator", "constraint_analyst", "scheduler", "verifier"]
        policy = AdaptionChatPolicy(api_key="test-key")
        system_messages = []
        role_hashes = []
        with patch("forklab.adaption.urlopen", side_effect=[FakeResponse(payload) for _ in roles]) as mocked:
            for index, role in enumerate(roles, start=1):
                agent = FakeAgent()
                agent.agent_id = f"agent_{index:02d}"
                agent.role = role
                _, metadata = policy.act_with_metadata(agent, {"round": 1})
                role_hashes.append(metadata["system_prompt_sha256"])
                self.assertEqual(metadata["agent_role"], role)
            for call in mocked.call_args_list:
                body = json.loads(call.args[0].data.decode("utf-8"))
                system_messages.append(body["messages"][0]["content"])
        self.assertEqual(len(set(role_hashes)), 4)
        self.assertEqual(len(set(system_messages)), 4)
        self.assertIn("Coordinate the team", system_messages[0])
        self.assertIn("hard constraints", system_messages[1])
        self.assertIn("unassigned slots", system_messages[2])
        self.assertIn("Independently inspect", system_messages[3])

    def test_message_sender_from_model_is_stripped_and_runner_identity_is_preserved(self):
        payload = {
            "id": "chatcmpl-message-sender",
            "model": "glm-5.3-flash",
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": json.dumps({
                    "type": "message", "sender": "agent_01", "message": "Plan the remaining shifts."
                })},
            }],
            "usage": {"prompt_tokens": 30, "completion_tokens": 12, "total_tokens": 42},
        }
        policy = AdaptionChatPolicy(api_key="test-key")
        with patch("forklab.adaption.urlopen", return_value=FakeResponse(payload)):
            action, metadata = policy.act_with_metadata(FakeAgent(), {"round": 1})
        self.assertEqual(action, {"type": "message", "message": "Plan the remaining shifts."})
        self.assertEqual(metadata["usage"]["total_tokens"], 42)

    def test_rejected_action_preserves_provider_usage_metadata(self):
        payload = {
            "id": "chatcmpl-rejected-action",
            "model": "glm-5.3-flash",
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": json.dumps({
                    "type": "message", "sender": "agent_02", "message": "Impersonation attempt"
                })},
            }],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }
        policy = AdaptionChatPolicy(api_key="test-key")
        with patch("forklab.adaption.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaises(AdaptionApiError) as caught:
                policy.act_with_metadata(FakeAgent(), {"round": 1})
        self.assertEqual(caught.exception.metadata["usage"]["total_tokens"], 120)
        self.assertEqual(caught.exception.metadata["http_status"], 200)
        self.assertIsNotNone(caught.exception.metadata["estimated_adaption_credits"])

    def test_invalid_model_action_is_rejected(self):
        payload = {
            "choices": [{"finish_reason": "stop", "message": {"content": '{"type":"invented"}'}}],
            "usage": {},
        }
        policy = AdaptionChatPolicy(api_key="test-key")
        with patch("forklab.adaption.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaises(AdaptionApiError):
                policy.act_with_metadata(FakeAgent(), {})


if __name__ == "__main__":
    unittest.main()
