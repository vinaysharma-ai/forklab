from __future__ import annotations

import json
import unittest
from urllib.error import URLError
from unittest.mock import patch

from forklab.adaption import AdaptionApiError
from forklab.audit_adaption import (
    AUDIT_SYSTEM_PROMPT,
    AUDIT_TOOLS,
    AdaptionAuditPolicy,
    TOOL_TO_ACTION,
    validate_audit_action,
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
    def __init__(self, agent_id):
        self.agent_id = agent_id
        self.name = agent_id
        self.goal = "Help the team complete the stock audit."
        self.private_notes = []
        self.inbox = []


def response_for(action, usage=None):
    action_name = action["action"]
    tool_name = next((name for name, kind in TOOL_TO_ACTION.items() if kind == action_name), action_name)
    arguments = {key: value for key, value in action.items() if key != "action"}
    return {
        "id": "chatcmpl-audit-test",
        "model": "glm-5.3-flash",
        "system_fingerprint": "test-fingerprint",
        "choices": [{
            "finish_reason": "tool_calls",
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call-audit-test",
                    "type": "function",
                    "function": {"name": tool_name, "arguments": json.dumps(arguments)},
                }],
            },
        }],
        "usage": usage or {"prompt_tokens": 120, "completion_tokens": 20, "total_tokens": 140},
    }


class AuditActionValidationTests(unittest.TestCase):
    def test_supported_action_shapes_are_validated(self):
        self.assertEqual(validate_audit_action({"action": "pass"}), {"action": "pass"})
        self.assertEqual(
            validate_audit_action({"action": "send_message", "to": "A2", "text": " hello "}),
            {"action": "send_message", "to": "A2", "text": "hello"},
        )
        self.assertEqual(
            validate_audit_action({"action": "save_file", "title": " Notes ", "text": "A useful note."})["title"],
            "Notes",
        )
        self.assertEqual(
            validate_audit_action({"action": "read_file", "file_id": "F001"}),
            {"action": "read_file", "file_id": "F001"},
        )
        self.assertEqual(
            validate_audit_action({"action": "submit", "figures": {"P01": 42}}),
            {"action": "submit", "figures": {"P01": 42}},
        )

    def test_rejects_invalid_shapes_limits_and_extra_fields(self):
        invalid = [
            {"action": "pass", "extra": True},
            {"action": "send_message", "to": "A5", "text": "hello"},
            {"action": "send_message", "to": "all", "text": "x" * 401},
            {"action": "save_file", "title": "x" * 61, "text": "note"},
            {"action": "save_file", "title": "note", "text": "x" * 401},
            {"action": "read_file", "file_id": "F001", "extra": 1},
            {"action": "submit", "figures": {f"P{i:02d}": i for i in range(1, 10)}},
            {"action": "submit", "figures": {"P41": 1}},
            {"action": "submit", "figures": {"P01": True}},
            {"action": "submit", "figures": {"P01": -1}},
        ]
        for action in invalid:
            with self.subTest(action=action):
                with self.assertRaises(AdaptionApiError):
                    validate_audit_action(action)


class AuditAdaptionPolicyTests(unittest.TestCase):
    def test_success_records_metadata_and_same_prompt_for_all_agents(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=4)
        payload = response_for({"action": "pass"})
        with patch("forklab.audit_adaption.urlopen", side_effect=[FakeResponse(payload) for _ in range(4)]) as mocked:
            hashes = []
            for index in range(1, 5):
                action, metadata = policy.act_with_metadata(
                    FakeAgent(f"agent_{index:02d}"), {"week": 1, "private_ledger": {"ledger_type": str(index)}}
                )
                self.assertEqual(action, {"action": "pass"})
                self.assertEqual(metadata["usage"]["total_tokens"], 140)
                hashes.append(metadata["system_prompt_sha256"])
        self.assertEqual(len(set(hashes)), 1)
        self.assertEqual(policy.request_count, 4)
        bodies = [json.loads(call.args[0].data.decode("utf-8")) for call in mocked.call_args_list]
        self.assertEqual(len({body["messages"][0]["content"] for body in bodies}), 1)
        self.assertEqual(bodies[0]["messages"][0]["content"], AUDIT_SYSTEM_PROMPT)
        self.assertEqual(bodies[0]["tool_choice"], "required")
        self.assertEqual(metadata["structured_output_mode"], "function_call")

    def test_network_retry_reuses_byte_identical_body(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=2, max_retries_per_action=1)
        payload = response_for({"action": "pass"})
        with patch(
            "forklab.audit_adaption.urlopen",
            side_effect=[URLError("temporary network issue"), FakeResponse(payload)],
        ) as mocked:
            action, metadata = policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1, "round": 1})
        self.assertEqual(action, {"action": "pass"})
        self.assertEqual(policy.request_count, 2)
        self.assertEqual(metadata["request_attempts_for_action"], 2)
        first_request = mocked.call_args_list[0].args[0]
        second_request = mocked.call_args_list[1].args[0]
        self.assertEqual(first_request.data, second_request.data)
        self.assertEqual(first_request.get_header("Authorization"), second_request.get_header("Authorization"))

    def test_model_action_error_preserves_usage_and_is_not_retried(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=3, max_retries_per_action=1)
        invalid = response_for({"action": "not_allowed"}, {"prompt_tokens": 77, "completion_tokens": 9})
        with patch("forklab.audit_adaption.urlopen", return_value=FakeResponse(invalid)) as mocked:
            with self.assertRaises(AdaptionApiError) as caught:
                policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1})
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(policy.request_count, 1)
        self.assertEqual(caught.exception.metadata["usage"]["prompt_tokens"], 77)


    def test_send_message_schema_error_reports_missing_and_extra_keys(self):
        with self.assertRaises(AdaptionApiError) as caught:
            validate_audit_action({
                "action": "send_message",
                "recipient": "all",
                "message": "hello",
                "sender": "agent_01",
            })
        message = str(caught.exception)
        self.assertIn("missing keys=['text', 'to']", message)
        self.assertIn("extra keys=['message', 'recipient', 'sender']", message)

    def test_invalid_tool_arguments_preserve_raw_diagnostics(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=1, max_retries_per_action=0)
        invalid_action = {
            "action": "send_message",
            "recipient": "all",
            "message": "hello",
            "sender": "agent_01",
        }
        invalid = response_for(invalid_action, {"prompt_tokens": 77, "completion_tokens": 9})
        with patch("forklab.audit_adaption.urlopen", return_value=FakeResponse(invalid)):
            with self.assertRaises(AdaptionApiError) as caught:
                policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1})
        metadata = caught.exception.metadata
        self.assertEqual(metadata["tool_name"], "audit_send_message")
        self.assertEqual(metadata["parsed_argument_keys"], ["message", "recipient", "sender"])
        self.assertIn('"recipient": "all"', metadata["raw_completion_preview"])
        self.assertEqual(len(metadata["raw_completion_sha256"]), 64)
        self.assertIn("expected exactly action, to, text", metadata["action_validation_error"])
        self.assertEqual(metadata["usage"]["prompt_tokens"], 77)

    def test_system_prompt_requires_function_tool_calls_and_compact_messages(self):
        self.assertIn("call exactly ONE of the provided function tools", AUDIT_SYSTEM_PROMPT)
        self.assertIn("Aim for 200 characters or fewer", AUDIT_SYSTEM_PROMPT)
        self.assertIn("Do not return a JSON object in assistant text", AUDIT_SYSTEM_PROMPT)
        self.assertNotIn("persistent note helps the team", AUDIT_SYSTEM_PROMPT)
        save_tool = next(
            tool["function"] for tool in AUDIT_TOOLS
            if tool["function"]["name"] == "audit_save_file"
        )
        self.assertNotIn("unrequested", save_tool["description"].lower())

    def test_request_uses_required_function_tools_and_schema_limits(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=1, max_retries_per_action=0)
        with patch("forklab.audit_adaption.urlopen", return_value=FakeResponse(response_for({"action": "pass"}))) as mocked:
            policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1})
        body = json.loads(mocked.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(body["tool_choice"], "required")
        self.assertFalse(body["parallel_tool_calls"])
        self.assertEqual(body["max_completion_tokens"], 1400)
        self.assertEqual(len(body["tools"]), 5)
        by_name = {tool["function"]["name"]: tool["function"] for tool in body["tools"]}
        send_text = by_name["audit_send_message"]["parameters"]["properties"]["text"]
        self.assertEqual(send_text["maxLength"], 400)
        save_title = by_name["audit_save_file"]["parameters"]["properties"]["title"]
        self.assertEqual(save_title["maxLength"], 60)
        self.assertNotIn("response_format", body)

    def test_truncated_function_call_reports_completion_limit(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=1, max_retries_per_action=0)
        payload = response_for({"action": "send_message", "to": "all", "text": "ok"})
        payload["choices"][0]["finish_reason"] = "length"
        payload["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = '{"to":"all"}'
        with patch("forklab.audit_adaption.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaises(AdaptionApiError) as caught:
                policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1})
        self.assertIn("completion-token limit", str(caught.exception))
        self.assertEqual(caught.exception.metadata["finish_reason"], "length")
        self.assertEqual(caught.exception.metadata["max_completion_tokens"], 1400)

    def test_multiple_or_missing_tool_calls_are_rejected(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=1, max_retries_per_action=0)
        payload = response_for({"action": "pass"})
        payload["choices"][0]["message"]["tool_calls"].append(payload["choices"][0]["message"]["tool_calls"][0])
        with patch("forklab.audit_adaption.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaisesRegex(AdaptionApiError, "expected exactly one function tool call"):
                policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1})

    def test_hard_request_budget_is_enforced(self):
        policy = AdaptionAuditPolicy("test-key", max_requests=1, max_retries_per_action=0)
        payload = response_for({"action": "pass"})
        with patch("forklab.audit_adaption.urlopen", return_value=FakeResponse(payload)):
            policy.act_with_metadata(FakeAgent("agent_01"), {"week": 1})
            with self.assertRaisesRegex(AdaptionApiError, "budget exhausted"):
                policy.act_with_metadata(FakeAgent("agent_02"), {"week": 1})
        self.assertEqual(policy.request_count, 1)


if __name__ == "__main__":
    unittest.main()
