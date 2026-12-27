from __future__ import annotations
import json
import unittest
from unittest.mock import patch
from forklab.inventory_adaption import AdaptionInventoryPolicy, INVENTORY_SYSTEM_PROMPT, validate_inventory_action
from forklab.adaption import AdaptionApiError

class FakeResponse:
    status = 200
    def __init__(self, payload): self.payload = payload
    def read(self): return json.dumps(self.payload).encode()
    def __enter__(self): return self
    def __exit__(self, *args): return False

class FakeAgent:
    def __init__(self, agent_id):
        self.agent_id = agent_id
        self.name = "Agent"
        self.goal = "Reconcile inventory"
        self.private_notes = []
        self.inbox = []

class InventoryAdaptionTests(unittest.TestCase):
    def test_same_system_prompt_for_all_agents(self):
        payload = {"model":"glm-5.3-flash","choices":[{"finish_reason":"stop","message":{"content":json.dumps({"type":"pass"})}}],"usage":{"prompt_tokens":10,"completion_tokens":2}}
        policy = AdaptionInventoryPolicy("test-key")
        with patch("forklab.inventory_adaption.urlopen", side_effect=[FakeResponse(payload) for _ in range(4)]) as mocked:
            hashes=[]
            for idx in range(1,5):
                _, meta = policy.act_with_metadata(FakeAgent(f"agent_{idx:02d}"), {"round":1,"private_ledger":{"ledger_type":str(idx)}})
                hashes.append(meta["system_prompt_sha256"])
        self.assertEqual(len(set(hashes)), 1)
        self.assertEqual(mocked.call_count, 4)
        bodies=[json.loads(call.args[0].data.decode()) for call in mocked.call_args_list]
        self.assertEqual(len({body["messages"][0]["content"] for body in bodies}), 1)
        self.assertEqual(bodies[0]["messages"][0]["content"], INVENTORY_SYSTEM_PROMPT)

    def test_validates_inventory_action_shapes(self):
        self.assertEqual(validate_inventory_action({"type":"pass"}), {"type":"pass"})
        self.assertEqual(validate_inventory_action({"type":"send_message","to":"all","text":" hello "}), {"type":"send_message","to":"all","text":"hello"})
        self.assertEqual(validate_inventory_action({"type":"request_file","to":"agent_02","description":"send ledger"}, "agent_01")["type"], "request_file")
        self.assertEqual(validate_inventory_action({"type":"save_file","title":" Notes ","text":"x"})["title"], "Notes")
        self.assertEqual(validate_inventory_action({"type":"read_file","file_id":"F0001"})["type"], "read_file")
        self.assertEqual(validate_inventory_action({"type":"submit","figures":{"P001":42}})["figures"], {"P001":42})

    def test_sender_is_runner_controlled(self):
        valid={"type":"send_message","to":"all","text":"hello","sender":"agent_01"}
        self.assertNotIn("sender", validate_inventory_action(valid, "agent_01"))
        with self.assertRaisesRegex(AdaptionApiError,"cannot be impersonated"):
            validate_inventory_action({**valid,"sender":"agent_02"}, "agent_01")

    def test_rejects_extra_fields_and_bad_quantities(self):
        with self.assertRaises(AdaptionApiError): validate_inventory_action({"type":"pass","extra":1})
        with self.assertRaises(AdaptionApiError): validate_inventory_action({"type":"submit","figures":{"P001":True}})
        with self.assertRaises(AdaptionApiError): validate_inventory_action({"type":"submit","figures":{"P001":-1}})

    def test_one_completion_records_usage_and_metadata(self):
        payload={"id":"chatcmpl-inv","model":"glm-5.3-flash","system_fingerprint":"fp","choices":[{"finish_reason":"stop","message":{"content":json.dumps({"type":"pass"})}}],"usage":{"prompt_tokens":100,"completion_tokens":5,"total_tokens":105}}
        policy=AdaptionInventoryPolicy("test-key")
        with patch("forklab.inventory_adaption.urlopen", return_value=FakeResponse(payload)) as mocked:
            action, meta=policy.act_with_metadata(FakeAgent("agent_01"), {"round":1,"private_ledger":{"ledger_type":"sales"}})
        self.assertEqual(action,{"type":"pass"})
        self.assertEqual(meta["usage"]["total_tokens"],105)
        self.assertEqual(policy.request_count,1)
        body=json.loads(mocked.call_args.args[0].data.decode())
        self.assertEqual(body["reasoning_effort"],"low")
        self.assertEqual(body["response_format"],{"type":"json_object"})

    def test_rejected_action_preserves_usage_metadata(self):
        payload={"model":"glm-5.3-flash","choices":[{"finish_reason":"stop","message":{"content":json.dumps({"type":"unknown"})}}],"usage":{"prompt_tokens":50,"completion_tokens":7,"total_tokens":57}}
        policy=AdaptionInventoryPolicy("test-key")
        with patch("forklab.inventory_adaption.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaises(AdaptionApiError) as caught:
                policy.act_with_metadata(FakeAgent("agent_01"), {"round":1})
        self.assertEqual(caught.exception.metadata["usage"]["total_tokens"],57)

if __name__ == "__main__": unittest.main()
