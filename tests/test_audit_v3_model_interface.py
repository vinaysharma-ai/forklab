"""M7 tests for the offline typed v3 model-output failure interface."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_adaption as v3_model
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import AuditV3Runner
from forklab.engine import LocalMockEngine

USAGE_1 = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
USAGE_2 = {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}
USAGE_3 = {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}
USAGE_4 = {"prompt_tokens": 13, "completion_tokens": 5, "total_tokens": 18}
BASE_USAGE = {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}


def tool_name_for(action):
    return next(name for name, kind in v3_model.TOOL_TO_ACTION.items()
                if kind == action["action"])


def payload_from_tool_call(
    tool_name,
    raw_arguments,
    *,
    usage=None,
    finish_reason="tool_calls",
    tool_call_id="call-v3-test",
    tool_type="function",
):
    payload = {
        "id": "chatcmpl-v3-offline-test",
        "model": "offline-v3-model",
        "system_fingerprint": "offline-fp",
        "choices": [{
            "finish_reason": finish_reason,
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": tool_call_id,
                    "type": tool_type,
                    "function": {
                        "name": tool_name,
                        "arguments": raw_arguments,
                    },
                }],
            },
        }],
    }
    if usage is not None:
        payload["usage"] = copy.deepcopy(usage)
    return payload


def payload_for(action, *, usage=None, finish_reason="tool_calls"):
    arguments = {key: value for key, value in action.items()
                 if key != "action"}
    return payload_from_tool_call(
        tool_name_for(action),
        json.dumps(arguments, ensure_ascii=False),
        usage=usage,
        finish_reason=finish_reason,
    )


def json_response(payload):
    return v3_model.V3TransportResponse(200, json.dumps(payload))


def extract_observation(request_body):
    request = json.loads(request_body.decode("utf-8"))
    user = json.loads(request["messages"][1]["content"])
    return user["observation"]


class OfflineModelPolicyTests(unittest.TestCase):
    def test_success_metadata_request_shape_and_usage_once(self):
        first = payload_for({"action": "pass"}, usage=USAGE_1)
        second = payload_for(
            {"action": "send_message", "to": "all", "text": "hello"},
            usage=USAGE_2)
        transport = v3_model.ScriptedV3Transport([first, json_response(second)])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=4, max_retries_per_action=0)
        action, metadata = policy.act_with_metadata("A1", {"week": 1})
        self.assertEqual(action, {"action": "pass"})
        self.assertEqual(metadata["http_status"], 200)
        self.assertEqual(metadata["finish_reason"], "tool_calls")
        self.assertEqual(metadata["request_number"], 1)
        self.assertEqual(metadata["request_attempts_for_action"], 1)
        self.assertEqual(metadata["usage"], USAGE_1)
        self.assertEqual(metadata["tool_name"], "v3_pass")
        self.assertEqual(len(metadata["raw_completion_sha256"]), 64)
        self.assertEqual(metadata["parsed_action_keys"], ["action"])
        self.assertEqual(policy.request_count, 1)
        self.assertEqual(policy.usage_by_request_number, {1: USAGE_1})
        self.assertEqual(policy.total_usage(), {
            "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})
        self.assertEqual(policy.status()["circuit_open"], False)
        self.assertEqual(len(transport.requests), 1)
        request = json.loads(transport.requests[0].decode("utf-8"))
        self.assertEqual(request["model"], "offline-v3-model")
        self.assertEqual(request["messages"][0]["content"],
                         v3_model.V3_SYSTEM_PROMPT)
        self.assertEqual(request["tool_choice"], "required")
        self.assertFalse(request["parallel_tool_calls"])
        self.assertEqual(request["temperature"], 0)
        self.assertEqual(request["max_completion_tokens"], 800)
        self.assertEqual([tool["function"]["name"] for tool in request["tools"]],
                         ["v3_send_message", "v3_save_file", "v3_read_file",
                          "v3_submit", "v3_pass"])
        self.assertNotIn("Coordinator", v3_model.V3_SYSTEM_PROMPT)
        user = json.loads(request["messages"][1]["content"])
        self.assertEqual(user["agent_id"], "A1")
        self.assertEqual(user["observation"], {"week": 1})

        action2, metadata2 = policy.act_with_metadata(
            "A2", {"week": 1, "round_in_week": 2})
        self.assertEqual(action2, {
            "action": "send_message", "to": "all", "text": "hello"})
        self.assertEqual(metadata2["request_number"], 2)
        self.assertEqual(metadata2["tool_name"], "v3_send_message")
        self.assertEqual(policy.request_count, 2)
        self.assertEqual(policy.usage_by_request_number,
                         {1: USAGE_1, 2: USAGE_2})
        self.assertEqual(policy.total_usage(), {
            "prompt_tokens": 21, "completion_tokens": 5, "total_tokens": 26})
        self.assertEqual(len(transport.requests), 2)

    def test_fault_matrix_model_outputs_are_typed_nonretryable(self):
        valid = payload_for({"action": "pass"}, usage=BASE_USAGE)

        def payload(mutator):
            data = copy.deepcopy(valid)
            mutator(data)
            return json_response(data)

        cases = [
            ("invalid_response_json",
             v3_model.V3TransportResponse(200, "not-json"),
             "invalid_json", False),
            ("response_not_object",
             v3_model.V3TransportResponse(200, "[]"),
             "invalid_response", False),
            ("choices_missing",
             payload(lambda p: p.pop("choices")), "invalid_response", True),
            ("choices_empty",
             payload(lambda p: p.__setitem__("choices", [])),
             "invalid_response", True),
            ("choices_wrong_type",
             payload(lambda p: p.__setitem__("choices", {})),
             "invalid_response", True),
            ("choice_wrong_type",
             payload(lambda p: p.__setitem__("choices", ["bad"])),
             "invalid_response", True),
            ("message_wrong_type",
             payload(lambda p: p["choices"][0].__setitem__("message", [])),
             "invalid_response", True),
            ("finish_reason_length",
             payload(lambda p: p["choices"][0].__setitem__(
                 "finish_reason", "length")),
             "finish_reason_length", True),
            ("tool_calls_missing",
             payload(lambda p: p["choices"][0]["message"].pop("tool_calls")),
             "missing_tool_call", True),
            ("tool_calls_null",
             payload(lambda p: p["choices"][0]["message"].__setitem__(
                 "tool_calls", None)),
             "missing_tool_call", True),
            ("tool_calls_empty",
             payload(lambda p: p["choices"][0]["message"].__setitem__(
                 "tool_calls", [])),
             "missing_tool_call", True),
            ("multiple_tool_calls",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"].append(
                 copy.deepcopy(p["choices"][0]["message"]["tool_calls"][0]))),
             "multiple_tool_calls", True),
            ("tool_calls_wrong_type",
             payload(lambda p: p["choices"][0]["message"].__setitem__(
                 "tool_calls", {"type": "function"})),
             "invalid_tool_call", True),
            ("tool_call_wrong_type",
             payload(lambda p: p["choices"][0]["message"].__setitem__(
                 "tool_calls", ["bad"])),
             "invalid_tool_call", True),
            ("tool_call_type_wrong",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     .__setitem__("type", "text")),
             "invalid_tool_call", True),
            ("function_wrong_type",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     .__setitem__("function", "bad")),
             "invalid_tool_call", True),
            ("unknown_tool_name",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     ["function"].__setitem__("name", "v3_delete")),
             "invalid_tool_call", True),
            ("arguments_wrong_type",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     ["function"].__setitem__("arguments", {"to": "all"})),
             "invalid_tool_call", True),
            ("arguments_invalid_json",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     ["function"].__setitem__("arguments", '{"to":')),
             "invalid_json", True),
            ("arguments_not_object",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     ["function"].__setitem__("arguments", "[]")),
             "invalid_action", True),
            ("arguments_contain_action",
             payload(lambda p: p["choices"][0]["message"]["tool_calls"][0]
                     ["function"].__setitem__("arguments",
                                              '{"action":"pass"}')),
             "invalid_action", True),
            ("send_text_wrong_type",
             json_response(payload_from_tool_call(
                 "v3_send_message", '{"to":"all","text":123}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("send_to_self",
             json_response(payload_from_tool_call(
                 "v3_send_message", '{"to":"A1","text":"x"}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("send_unknown_recipient",
             json_response(payload_from_tool_call(
                 "v3_send_message", '{"to":"A5","text":"x"}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("send_extra_field",
             json_response(payload_from_tool_call(
                 "v3_send_message",
                 '{"to":"all","text":"x","extra":1}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("save_title_wrong_type",
             json_response(payload_from_tool_call(
                 "v3_save_file", '{"title":5,"text":"x"}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("save_title_blank_controls",
             json_response(payload_from_tool_call(
                 "v3_save_file", '{"title":"\\u0000 \\n\\t","text":"x"}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("save_text_oversized",
             json_response(payload_from_tool_call(
                 "v3_save_file",
                 json.dumps({"title": "t", "text": "x" * 401}),
                 usage=BASE_USAGE)), "invalid_action", True),
            ("read_file_id_wrong_type",
             json_response(payload_from_tool_call(
                 "v3_read_file", '{"file_id":5}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_figures_wrong_type",
             json_response(payload_from_tool_call(
                 "v3_submit", '{"figures":[]}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_bool_value",
             json_response(payload_from_tool_call(
                 "v3_submit", '{"figures":{"P01":true}}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_float_value",
             json_response(payload_from_tool_call(
                 "v3_submit", '{"figures":{"P01":1.5}}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_negative_value",
             json_response(payload_from_tool_call(
                 "v3_submit", '{"figures":{"P01":-1}}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_unknown_product",
             json_response(payload_from_tool_call(
                 "v3_submit", '{"figures":{"P99":1}}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_empty_figures",
             json_response(payload_from_tool_call(
                 "v3_submit", '{"figures":{}}',
                 usage=BASE_USAGE)), "invalid_action", True),
            ("submit_too_many_figures",
             json_response(payload_from_tool_call(
                 "v3_submit",
                 json.dumps({"figures": {f"P{i:02d}": 0
                                         for i in range(1, 10)}}),
                 usage=BASE_USAGE)), "invalid_action", True),
            ("pass_extra_field",
             json_response(payload_from_tool_call(
                 "v3_pass", '{"extra":1}', usage=BASE_USAGE)),
             "invalid_action", True),
        ]
        for name, response, expected_code, expects_usage in cases:
            with self.subTest(case=name):
                transport = v3_model.ScriptedV3Transport([response])
                policy = v3_model.AuditV3ModelPolicy(
                    transport, max_requests=5, max_retries_per_action=2,
                    failure_threshold=100)
                with self.assertRaises(v3_model.AuditV3ModelError) as caught:
                    policy.act_with_metadata("A1", {"week": 1})
                error = caught.exception
                self.assertEqual(error.code, expected_code, name)
                self.assertFalse(error.retryable, name)
                self.assertFalse(error.terminal, name)
                self.assertEqual(len(transport.requests), 1, name)
                self.assertEqual(policy.request_count, 1, name)
                self.assertEqual(error.metadata["request_number"], 1, name)
                self.assertEqual(
                    error.metadata["system_prompt_sha256"],
                    hashlib.sha256(
                        v3_model.V3_SYSTEM_PROMPT.encode("utf-8")
                    ).hexdigest(),
                    name)
                if name in ("invalid_response_json", "arguments_invalid_json"):
                    self.assertIn("raw_completion_preview", error.metadata)
                    self.assertEqual(
                        len(error.metadata["raw_completion_sha256"]), 64)
                if name == "invalid_response_json":
                    self.assertEqual(error.metadata["json_stage"],
                                     "response_body")
                if name == "arguments_invalid_json":
                    self.assertEqual(error.metadata["json_stage"],
                                     "tool_arguments")
                if name == "finish_reason_length":
                    self.assertEqual(error.metadata["finish_reason"], "length")
                    self.assertEqual(error.metadata["max_completion_tokens"], 800)
                    self.assertIn("completion-token limit", str(error))
                if expects_usage:
                    self.assertEqual(policy.usage_by_request_number,
                                     {1: BASE_USAGE}, name)
                    self.assertEqual(error.metadata["usage"], BASE_USAGE, name)
                else:
                    self.assertEqual(policy.usage_by_request_number, {}, name)
                self.assertEqual(policy.consecutive_failures, 1, name)
                self.assertFalse(policy.circuit_open, name)

    def test_preview_size_is_frozen(self):
        arguments = json.dumps({"to": "all", "text": "x" * 5000})
        response = json_response(payload_from_tool_call(
            "v3_send_message", arguments, usage=BASE_USAGE))
        transport = v3_model.ScriptedV3Transport([response])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=1, max_retries_per_action=0)
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            policy.act_with_metadata("A1", {})
        metadata = caught.exception.metadata
        self.assertEqual(caught.exception.code, "invalid_action")
        self.assertEqual(
            len(metadata["raw_completion_preview"]),
            v3_model.RAW_COMPLETION_PREVIEW_CHARS)
        self.assertTrue(metadata["raw_completion_truncated"])
        self.assertEqual(len(metadata["raw_completion_sha256"]), 64)

    def test_http_retry_rules_and_byte_identical_requests(self):
        valid = payload_for({"action": "pass"}, usage=USAGE_2)

        transport = v3_model.ScriptedV3Transport([
            v3_model.V3TransportResponse(400, '{"error":"bad request"}')])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=5, max_retries_per_action=2)
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            policy.act_with_metadata("A1", {})
        self.assertEqual(caught.exception.code, "http_error")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(policy.request_count, 1)
        self.assertEqual(caught.exception.metadata["http_status"], 400)
        self.assertTrue(caught.exception.metadata["response_received"])

        transport = v3_model.ScriptedV3Transport([
            v3_model.V3TransportResponse(429, '{"error":"rate limited"}'),
            v3_model.V3TransportResponse(200, json.dumps(valid)),
        ])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=5, max_retries_per_action=1)
        action, metadata = policy.act_with_metadata("A1", {})
        self.assertEqual(action, {"action": "pass"})
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(transport.requests[0], transport.requests[1])
        self.assertEqual(metadata["request_number"], 2)
        self.assertEqual(metadata["request_attempts_for_action"], 2)
        self.assertEqual(policy.request_count, 2)
        self.assertEqual(policy.usage_by_request_number, {2: USAGE_2})
        self.assertEqual(policy.consecutive_failures, 0)
        self.assertFalse(policy.circuit_open)

        transport = v3_model.ScriptedV3Transport([
            v3_model.V3TransportResponse(503, '{"error":"busy"}'),
            v3_model.V3TransportResponse(503, '{"error":"busy"}'),
        ])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=5, max_retries_per_action=1)
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            policy.act_with_metadata("A1", {})
        self.assertEqual(caught.exception.code, "http_error")
        self.assertEqual(caught.exception.status_code, 503)
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(transport.requests[0], transport.requests[1])
        self.assertEqual(caught.exception.metadata["request_number"], 2)
        self.assertEqual(caught.exception.metadata["request_attempts_for_action"], 2)
        self.assertEqual(policy.request_count, 2)
        self.assertEqual(policy.consecutive_failures, 1)
        self.assertEqual(policy.usage_by_request_number, {})

        transport = v3_model.ScriptedV3Transport([
            v3_model.V3TransportError.timeout(),
            v3_model.V3TransportResponse(200, json.dumps(valid)),
        ])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=5, max_retries_per_action=1)
        action, metadata = policy.act_with_metadata("A1", {})
        self.assertEqual(action, {"action": "pass"})
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(transport.requests[0], transport.requests[1])
        self.assertEqual(metadata["request_number"], 2)
        self.assertEqual(metadata["request_attempts_for_action"], 2)
        self.assertEqual(policy.usage_by_request_number, {2: USAGE_2})

        transport = v3_model.ScriptedV3Transport([
            TimeoutError("slow"), TimeoutError("slow")])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=5, max_retries_per_action=1)
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            policy.act_with_metadata("A1", {})
        self.assertEqual(caught.exception.code, "timeout")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(transport.requests[0], transport.requests[1])
        self.assertFalse(caught.exception.metadata["response_received"])
        self.assertEqual(caught.exception.metadata["request_number"], 2)
        self.assertEqual(caught.exception.metadata["request_attempts_for_action"], 2)
        self.assertEqual(policy.request_count, 2)
        self.assertEqual(policy.consecutive_failures, 1)
        self.assertEqual(policy.usage_by_request_number, {})

    def test_budget_and_circuit_breaker_fail_closed(self):
        valid = payload_for({"action": "pass"}, usage=USAGE_1)
        transport = v3_model.ScriptedV3Transport([valid])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=1, max_retries_per_action=0,
            failure_threshold=10)
        action, _ = policy.act_with_metadata("A1", {})
        self.assertEqual(action, {"action": "pass"})
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            policy.act_with_metadata("A2", {})
        self.assertEqual(caught.exception.code, "budget_exhausted")
        self.assertTrue(caught.exception.terminal)
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(policy.request_count, 1)
        self.assertEqual(caught.exception.metadata["request_budget"], 1)
        self.assertEqual(caught.exception.metadata["request_count"], 1)
        self.assertEqual(caught.exception.metadata["request_attempts_for_action"], 0)
        self.assertEqual(policy.consecutive_failures, 0)
        self.assertFalse(policy.circuit_open)
        self.assertEqual(policy.usage_by_request_number, {1: USAGE_1})

        transport = v3_model.ScriptedV3Transport([
            v3_model.V3TransportResponse(503, '{"error":"busy"}'),
            v3_model.V3TransportResponse(503, '{"error":"busy"}'),
        ])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=2, max_retries_per_action=2)
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            policy.act_with_metadata("A1", {})
        self.assertEqual(caught.exception.code, "budget_exhausted")
        self.assertTrue(caught.exception.terminal)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(transport.requests[0], transport.requests[1])
        self.assertEqual(caught.exception.metadata["request_count"], 2)
        self.assertEqual(caught.exception.metadata["request_attempts_for_action"], 2)
        self.assertEqual(caught.exception.metadata["previous_error_code"],
                         "http_error")
        self.assertEqual(caught.exception.metadata["previous_http_status"], 503)
        self.assertEqual(policy.request_count, 2)

        invalid_json = v3_model.V3TransportResponse(200, "not-json")
        transport = v3_model.ScriptedV3Transport(
            [invalid_json, invalid_json, valid])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=10, max_retries_per_action=2,
            failure_threshold=2)
        with self.assertRaises(v3_model.AuditV3ModelError) as first:
            policy.act_with_metadata("A1", {})
        self.assertEqual(first.exception.code, "invalid_json")
        self.assertFalse(first.exception.terminal)
        self.assertEqual(policy.consecutive_failures, 1)
        self.assertFalse(policy.circuit_open)
        with self.assertRaises(v3_model.AuditV3ModelError) as second:
            policy.act_with_metadata("A2", {})
        self.assertEqual(second.exception.code, "invalid_json")
        self.assertTrue(second.exception.terminal)
        self.assertTrue(second.exception.metadata["circuit_open"])
        self.assertEqual(policy.consecutive_failures, 2)
        self.assertTrue(policy.circuit_open)
        with self.assertRaises(v3_model.AuditV3ModelError) as third:
            policy.act_with_metadata("A3", {})
        self.assertEqual(third.exception.code, "circuit_open")
        self.assertTrue(third.exception.terminal)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(policy.request_count, 2)
        self.assertTrue(policy.status()["circuit_open"])

        transport = v3_model.ScriptedV3Transport([
            invalid_json, valid, invalid_json, valid])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=4, max_retries_per_action=0,
            failure_threshold=2)
        for expected in ("error", "ok", "error", "ok"):
            if expected == "ok":
                action, _ = policy.act_with_metadata("A1", {})
                self.assertEqual(action, {"action": "pass"})
                self.assertEqual(policy.consecutive_failures, 0)
            else:
                with self.assertRaises(v3_model.AuditV3ModelError):
                    policy.act_with_metadata("A1", {})
                self.assertEqual(policy.consecutive_failures, 1)
            self.assertFalse(policy.circuit_open)
        self.assertEqual(len(transport.requests), 4)


class RunnerModelFailureTests(unittest.TestCase):
    def test_failed_turn_does_not_abort_others_and_usage_once(self):
        def a4_response(request_body):
            observation = extract_observation(request_body)
            action = {"action": "submit",
                      "figures": {observation["your_products"][0]: 5}}
            return json_response(payload_for(action, usage=USAGE_4))

        transport = v3_model.ScriptedV3Transport([
            json_response(payload_for(
                {"action": "send_message", "to": "all", "text": 123},
                usage=BASE_USAGE)),
            json_response(payload_for(
                {"action": "send_message", "to": "all",
                 "text": "teammate continues"}, usage=USAGE_1)),
            json_response(payload_for(
                {"action": "save_file", "title": "note", "text": "body"},
                usage=USAGE_2)),
            a4_response,
        ])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=10, max_retries_per_action=1,
            failure_threshold=10)
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=96, run_id="v3run-m7-failed-turn")
        runner.run(branch, rounds=1)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual([message["text"] for message in environment.messages],
                         ["teammate continues"])
        self.assertEqual(len(environment.files), 1)
        self.assertEqual(environment.files[0]["title"], "note")
        a4_owned = environment.data["owned"]["A4"][0]
        self.assertEqual(environment.submissions["A4"][1], {a4_owned: 5})
        self.assertEqual(environment.last_result["A1"],
                         "invalid: policy failure (invalid_action)")
        for agent_id in ("A2", "A3", "A4"):
            self.assertEqual(environment.last_result[agent_id], "ok")
        a1_entry = next(entry for entry in environment.log
                        if entry["agent"] == "A1")
        self.assertIsNone(a1_entry["action"])
        self.assertEqual(a1_entry["result"],
                         "invalid: policy failure (invalid_action)")
        self.assertEqual(
            state_bridge.observation_for_environment(environment, "A1")
            ["your_last_action_result"],
            "invalid: policy failure (invalid_action)")
        for agent in branch.state.agents.values():
            self.assertEqual(agent.action_count, 1)
        self.assertEqual(len(transport.requests), 4)
        self.assertEqual(policy.request_count, 4)
        self.assertEqual(set(policy.usage_by_request_number), {1, 2, 3, 4})
        failed = [event for event in branch.events
                  if event["kind"] == "failed_turn"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["agent_id"], "A1")
        self.assertEqual(failed[0]["data"]["error_code"], "invalid_action")
        self.assertFalse(failed[0]["data"]["terminal"])
        self.assertEqual(failed[0]["data"]["provider"]["usage"], BASE_USAGE)
        self.assertEqual(failed[0]["data"]["provider"]["request_number"], 1)
        self.assertEqual(sum(event["kind"] == "model_call"
                             for event in branch.events), 3)
        self.assertEqual(sum(event["kind"] == "action_accepted"
                             for event in branch.events), 3)
        self.assertEqual(sum(event["kind"] == "action_rejected"
                             for event in branch.events), 0)

        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "run"
            summary = runner.write_run(branch, output)
            self.assertTrue((output / "events.jsonl").is_file())
            self.assertTrue((output / "snapshot.json").is_file())
            self.assertTrue((output / "summary.json").is_file())
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["failed_turns"], 1)
        self.assertEqual(summary["failed_turn_codes"], {"invalid_action": 1})
        self.assertEqual(summary["provider_errors"], 1)
        self.assertEqual(summary["model_actions_returned"], 3)
        self.assertEqual(summary["accepted_actions"], 3)
        self.assertEqual(summary["action_rejections"], 0)
        self.assertEqual(summary["api_requests_attempted"], 4)
        self.assertEqual(summary["api_responses_recorded"], 4)
        self.assertEqual(summary["api_responses_rejected"], 1)
        self.assertEqual(summary["api_responses_with_usage"], 4)
        prompt_total = (BASE_USAGE["prompt_tokens"]
                        + USAGE_1["prompt_tokens"]
                        + USAGE_2["prompt_tokens"]
                        + USAGE_4["prompt_tokens"])
        completion_total = (BASE_USAGE["completion_tokens"]
                            + USAGE_1["completion_tokens"]
                            + USAGE_2["completion_tokens"]
                            + USAGE_4["completion_tokens"])
        self.assertEqual(summary["prompt_tokens"], prompt_total)
        self.assertEqual(summary["completion_tokens"], completion_total)
        self.assertEqual(summary["total_tokens"],
                         prompt_total + completion_total)
        self.assertEqual(set(summary["usage_by_request_number"]),
                         {"1", "2", "3", "4"})
        self.assertEqual(summary["policy_status"]["circuit_open"], False)

    def test_terminal_budget_and_circuit_abort_with_partial_artifacts(self):
        transport = v3_model.ScriptedV3Transport([
            json_response(payload_for({"action": "pass"}, usage=USAGE_1)),
            json_response(payload_for({"action": "pass"}, usage=USAGE_2)),
        ])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=2, max_retries_per_action=0,
            failure_threshold=10)
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=97, run_id="v3run-m7-budget")
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            runner.run(branch, rounds=2)
        self.assertEqual(caught.exception.code, "budget_exhausted")
        self.assertTrue(caught.exception.terminal)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment.week, environment.round), (1, 0))
        self.assertEqual(environment.log, [])
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(policy.request_count, 2)
        for agent in branch.state.agents.values():
            self.assertEqual(agent.action_count, 0)
        failed = [event for event in branch.events
                  if event["kind"] == "failed_turn"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["agent_id"], "A3")
        self.assertEqual(failed[0]["data"]["error_code"], "budget_exhausted")
        self.assertTrue(failed[0]["data"]["terminal"])
        self.assertEqual(sum(event["kind"] == "run_aborted"
                             for event in branch.events), 1)
        self.assertEqual(sum(event["kind"] == "round_completed"
                             for event in branch.events), 0)
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "aborted"
            summary = runner.write_run(
                branch, output, status="aborted", error=str(caught.exception))
            restored = LocalMockEngine().restore_snapshot(
                output / "snapshot.json")
            self.assertTrue((output / "events.jsonl").is_file())
            self.assertTrue((output / "snapshot.json").is_file())
            self.assertTrue((output / "summary.json").is_file())
        self.assertEqual(summary["status"], "aborted")
        self.assertIn("budget", summary["error"])
        self.assertEqual(summary["rounds_completed"], 0)
        self.assertEqual(summary["agent_turns_completed"], 0)
        self.assertEqual(summary["failed_turns"], 1)
        self.assertEqual(summary["failed_turn_codes"],
                         {"budget_exhausted": 1})
        self.assertEqual(summary["model_actions_returned"], 2)
        self.assertEqual(summary["api_requests_attempted"], 2)
        self.assertEqual(summary["api_responses_recorded"], 2)
        self.assertEqual(summary["api_responses_rejected"], 0)
        self.assertEqual(summary["api_responses_with_usage"], 2)
        self.assertEqual(summary["prompt_tokens"],
                         USAGE_1["prompt_tokens"] + USAGE_2["prompt_tokens"])
        self.assertEqual(summary["policy_status"]["request_count"], 2)
        self.assertEqual(summary["policy_status"]["request_budget"], 2)
        self.assertEqual(restored.state.task_state, branch.state.task_state)

        transport = v3_model.ScriptedV3Transport([
            v3_model.V3TransportResponse(200, "not-json")])
        policy = v3_model.AuditV3ModelPolicy(
            transport, max_requests=10, max_retries_per_action=2,
            failure_threshold=1)
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=98, run_id="v3run-m7-circuit")
        with self.assertRaises(v3_model.AuditV3ModelError) as caught:
            runner.run(branch, rounds=1)
        self.assertEqual(caught.exception.code, "invalid_json")
        self.assertTrue(caught.exception.terminal)
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(policy.request_count, 1)
        failed = [event for event in branch.events
                  if event["kind"] == "failed_turn"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["agent_id"], "A1")
        self.assertTrue(failed[0]["data"]["terminal"])
        self.assertTrue(failed[0]["data"]["provider"]["circuit_open"])
        self.assertEqual(sum(event["kind"] == "run_aborted"
                             for event in branch.events), 1)
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "circuit"
            summary = runner.write_run(
                branch, output, status="failed_circuit",
                error=str(caught.exception))
            self.assertTrue((output / "events.jsonl").is_file())
            self.assertTrue((output / "snapshot.json").is_file())
            self.assertTrue((output / "summary.json").is_file())
        self.assertEqual(summary["status"], "failed_circuit")
        self.assertEqual(summary["failed_turns"], 1)
        self.assertEqual(summary["failed_turn_codes"], {"invalid_json": 1})
        self.assertEqual(summary["api_requests_attempted"], 1)
        self.assertEqual(summary["api_responses_recorded"], 1)
        self.assertEqual(summary["api_responses_rejected"], 1)
        self.assertEqual(summary["api_responses_with_usage"], 0)
        self.assertEqual(summary["prompt_tokens"], 0)
        self.assertTrue(summary["policy_status"]["circuit_open"])
        self.assertEqual(summary["policy_status"]["consecutive_failures"], 1)
        self.assertEqual(summary["policy_status"]["failure_threshold"], 1)


if __name__ == "__main__":
    unittest.main()
