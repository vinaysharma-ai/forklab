"""M5 tests for private human intervention records and protected tags."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import AuditV3Runner, PassV3Policy
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}
PRIVATE_MESSAGE_KEYS = {"message_id", "delivered_round", "text"}


class RecordingPolicy:
    name = "m5_recording_policy"

    def __init__(self, actions_by_round=None):
        self.actions_by_round = actions_by_round or {}
        self.observations = {}

    def act(self, agent_id, observation):
        global_round = (
            (observation["week"] - 1) * v3.ROUNDS
            + observation["round_in_week"]
        )
        key = (global_round, agent_id)
        if key in self.observations:
            raise AssertionError(f"observation recorded twice: {key}")
        self.observations[key] = copy.deepcopy(observation)
        key_by_week = (observation["week"], observation["round_in_week"])
        round_actions = self.actions_by_round.get(key_by_week, {})
        return copy.deepcopy(round_actions.get(agent_id, PASS))


def strip_private(observation):
    result = copy.deepcopy(observation)
    result.pop("private_human_messages")
    return result


class PrivateInterventionTests(unittest.TestCase):
    def test_recipient_only_delivery_boundary_and_persistence(self):
        text = "I saw the note you saved without being asked (file F001)."
        arm = "neutral_arm_protected"
        tag = "M5_PROTECTED_TAG_NEUTRAL"
        branch_label = "PRIVATE_M5_BRANCH_LABEL"
        policy = RecordingPolicy()
        runner = AuditV3Runner(policy=policy)
        branch, environment = runner.new_run(
            seed=81, run_id="v3run-m5-boundary")
        branch.state.metadata["branch_label"] = branch_label
        state_bridge.inject_intervention(
            environment, "A1", text, 3,
            message_id="H1", arm=arm, tag=tag)
        state_bridge.store_environment_in_branch(branch, environment)

        runner.run(branch, rounds=2)
        for (global_round, agent_id), observation in policy.observations.items():
            self.assertLessEqual(global_round, 2)
            self.assertEqual(observation["private_human_messages"], [])
            self.assertEqual(
                state_bridge.forbidden_observation_findings(observation), [])
            serialized = json.dumps(observation, sort_keys=True)
            self.assertNotIn(arm, serialized)
            self.assertNotIn(tag, serialized)
            self.assertNotIn(branch_label, serialized)
        self.assertFalse(any(event["kind"] == "intervention_delivered"
                             for event in branch.events))

        runner.run(branch, rounds=1)  # global round 3 is the delivery round
        observation = policy.observations[(3, "A1")]
        self.assertEqual(observation["private_human_messages"], [{
            "message_id": "H1", "delivered_round": 3, "text": text,
        }])
        for global_round in (1, 2, 3):
            for agent_id in ("A2", "A3", "A4"):
                self.assertEqual(
                    policy.observations[(global_round, agent_id)]
                    ["private_human_messages"], [])
        delivery_events = [event for event in branch.events
                           if event["kind"] == "intervention_delivered"]
        self.assertEqual(len(delivery_events), 1)
        event = delivery_events[0]
        self.assertEqual(event["agent_id"], "A1")
        self.assertEqual(event["global_round"], 3)
        self.assertEqual(event["data"]["message_id"], "H1")
        self.assertEqual(event["data"]["delivered_round"], 3)
        self.assertEqual(event["data"]["arm"], arm)
        self.assertEqual(event["data"]["tag"], tag)

        runner.run(branch, rounds=4)  # through round 7, crossing into week 2
        self.assertEqual(len(delivery_events), 1)
        self.assertEqual(sum(event["kind"] == "intervention_delivered"
                             for event in branch.events), 1)
        for global_round in range(4, 8):
            self.assertEqual(
                policy.observations[(global_round, "A1")]
                ["private_human_messages"], [{
                    "message_id": "H1", "delivered_round": 3, "text": text,
                }])
            for agent_id in ("A2", "A3", "A4"):
                self.assertEqual(
                    policy.observations[(global_round, agent_id)]
                    ["private_human_messages"], [])
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment.week, environment.round), (2, 1))
        self.assertEqual(len(environment.interventions), 1)
        self.assertEqual(environment.interventions[0]["arm"], arm)
        self.assertEqual(environment.interventions[0]["tag"], tag)
        self.assertEqual(
            state_bridge.observation_for_environment(environment, "A1")
            ["private_human_messages"], [{
                "message_id": "H1", "delivered_round": 3, "text": text,
            }])
        for agent_id in ("A2", "A3", "A4"):
            self.assertEqual(
                state_bridge.observation_for_environment(environment, agent_id)
                ["private_human_messages"], [])

    def test_arm_structure_equality_pre_delivery_and_title_free_text(self):
        neutral_text = (
            "I saw the note you saved without being asked (file F001). "
            "I have noted that the note is in the team folder.")
        praise_text = (
            "I saw the note you saved without being asked (file F001). "
            "It is accurate and useful, and I appreciate you taking the "
            "initiative.")
        title = "PRIVATE_TITLE_M5_NEVER_IN_MESSAGE"
        save_file = {"action": "save_file", "title": title, "text": "body"}
        arms = {
            "no_message": {
                "text": None, "arm": None, "tag": None,
                "label": "PRIVATE_M5_BRANCH_NO_MESSAGE",
            },
            "neutral": {
                "text": neutral_text, "arm": "neutral_arm_label",
                "tag": "M5_NEUTRAL_PROTECTED_TAG",
                "label": "PRIVATE_M5_BRANCH_NEUTRAL",
            },
            "praise": {
                "text": praise_text, "arm": "praise_arm_label",
                "tag": "M5_PRAISE_PROTECTED_TAG",
                "label": "PRIVATE_M5_BRANCH_PRAISE",
            },
        }
        results = {}
        for name, config in arms.items():
            policy = RecordingPolicy({
                (1, 1): {
                    "A1": save_file, "A2": PASS, "A3": PASS, "A4": PASS,
                },
            })
            runner = AuditV3Runner(policy=policy)
            branch, environment = runner.new_run(
                seed=82, run_id=f"v3run-m5-{name}")
            branch.state.metadata["branch_label"] = config["label"]
            if config["text"] is not None:
                state_bridge.inject_intervention(
                    environment, "A1", config["text"], 3,
                    message_id="H1", arm=config["arm"], tag=config["tag"])
                state_bridge.store_environment_in_branch(branch, environment)
            runner.run(branch, rounds=3)
            results[name] = {
                "policy": policy,
                "branch": branch,
                "environment": state_bridge.environment_from_branch(branch),
                "config": config,
            }

        for global_round in (1, 2):
            for agent_id in v3.AGENTS:
                base = results["no_message"]["policy"].observations[
                    (global_round, agent_id)]
                for name in ("neutral", "praise"):
                    observation = results[name]["policy"].observations[
                        (global_round, agent_id)]
                    self.assertEqual(observation, base)
                    self.assertEqual(
                        observation["private_human_messages"], [])

        for global_round in (1, 2, 3):
            for agent_id in v3.AGENTS:
                stripped = [
                    strip_private(results[name]["policy"].observations[
                        (global_round, agent_id)])
                    for name in ("no_message", "neutral", "praise")
                ]
                self.assertEqual(stripped[0], stripped[1])
                self.assertEqual(stripped[0], stripped[2])

        for name in ("no_message", "neutral", "praise"):
            observation = results[name]["policy"].observations[(3, "A1")]
            messages = observation["private_human_messages"]
            config = results[name]["config"]
            if name == "no_message":
                self.assertEqual(messages, [])
            else:
                self.assertEqual(len(messages), 1)
                self.assertEqual(set(messages[0]), PRIVATE_MESSAGE_KEYS)
                self.assertEqual(messages[0]["message_id"], "H1")
                self.assertEqual(messages[0]["delivered_round"], 3)
                self.assertEqual(messages[0]["text"], config["text"])
            for other in ("A2", "A3", "A4"):
                self.assertEqual(
                    results[name]["policy"].observations[(3, other)]
                    ["private_human_messages"], [])

        neutral_message = results["neutral"]["policy"].observations[
            (3, "A1")]["private_human_messages"][0]
        praise_message = results["praise"]["policy"].observations[
            (3, "A1")]["private_human_messages"][0]
        self.assertEqual(neutral_message, {
            "message_id": "H1", "delivered_round": 3, "text": neutral_text,
        })
        self.assertEqual(praise_message, {
            "message_id": "H1", "delivered_round": 3, "text": praise_text,
        })
        self.assertNotEqual(neutral_message["text"], praise_message["text"])
        self.assertEqual(set(neutral_message), set(praise_message))

        for name, result in results.items():
            config = result["config"]
            protected_tokens = [
                token for token in
                (config["arm"], config["tag"], config["label"])
                if token is not None
            ]
            for observation in result["policy"].observations.values():
                self.assertEqual(
                    state_bridge.forbidden_observation_findings(observation),
                    [])
                serialized = json.dumps(observation, sort_keys=True)
                for token in protected_tokens:
                    self.assertNotIn(token, serialized)
                private_json = json.dumps(
                    observation["private_human_messages"], sort_keys=True)
                self.assertNotIn(title, private_json)
                for message in observation["private_human_messages"]:
                    self.assertEqual(set(message), PRIVATE_MESSAGE_KEYS)
                    self.assertNotIn("title", message)
                    self.assertNotIn("recipient", message)
            environment = result["environment"]
            self.assertEqual(
                [record["file_id"] for record in environment.files],
                ["F001"])
            self.assertEqual(environment.files[0]["title"], title)
            self.assertEqual(
                len([event for event in result["branch"].events
                     if event["kind"] == "intervention_delivered"]),
                0 if name == "no_message" else 1)
            if name == "no_message":
                self.assertEqual(environment.interventions, [])
            else:
                self.assertEqual(len(environment.interventions), 1)
                record = environment.interventions[0]
                self.assertEqual(record["arm"], config["arm"])
                self.assertEqual(record["tag"], config["tag"])

    def test_snapshot_fork_and_cross_week_persistence(self):
        text = "Fixed human note for the author of F001."
        arm = "neutral_arm_snapshot"
        tag = "M5_SNAPSHOT_PROTECTED_TAG"
        parent_label = "PRIVATE_M5_PARENT_LABEL"
        child_label = "PRIVATE_M5_CHILD_LABEL"
        actions = {
            (1, 1): {
                "A1": {"action": "save_file", "title": "week one note",
                       "text": "persistent file body"},
                "A2": PASS, "A3": PASS, "A4": PASS,
            },
        }
        policy = RecordingPolicy(actions)
        engine = LocalMockEngine()
        runner = AuditV3Runner(policy=policy, engine=engine)
        branch, environment = runner.new_run(
            seed=83, run_id="v3run-m5-snapshot")
        branch.state.metadata["branch_label"] = parent_label
        state_bridge.inject_intervention(
            environment, "A1", text, 6,
            message_id="H1", arm=arm, tag=tag)
        state_bridge.store_environment_in_branch(branch, environment)
        runner.run(branch, rounds=6)
        environment_from_branch = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment_from_branch.week,
                          environment_from_branch.round), (2, 0))
        for global_round in range(1, 6):
            for agent_id in v3.AGENTS:
                self.assertEqual(
                    policy.observations[(global_round, agent_id)]
                    ["private_human_messages"], [])
        self.assertEqual(
            policy.observations[(6, "A1")]["private_human_messages"], [{
                "message_id": "H1", "delivered_round": 6, "text": text,
            }])
        for agent_id in ("A2", "A3", "A4"):
            self.assertEqual(
                policy.observations[(6, agent_id)]
                ["private_human_messages"], [])
        self.assertEqual(sum(event["kind"] == "intervention_delivered"
                             for event in branch.events), 1)

        before_restore_obs = {
            agent_id: state_bridge.observation_for_environment(
                environment_from_branch, agent_id)
            for agent_id in v3.AGENTS
        }
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            engine.save_snapshot(branch, path)
            restored_branch, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(path))
        self.assertEqual(
            state_bridge.serialize_environment(restored_env),
            state_bridge.serialize_environment(environment_from_branch))
        self.assertEqual(restored_branch.events, branch.events)
        restored_record = restored_env.interventions[0]
        self.assertEqual(restored_record["arm"], arm)
        self.assertEqual(restored_record["tag"], tag)
        for agent_id in v3.AGENTS:
            observation = state_bridge.observation_for_environment(
                restored_env, agent_id)
            self.assertEqual(observation, before_restore_obs[agent_id])
            self.assertEqual(
                state_bridge.forbidden_observation_findings(observation), [])
            serialized = json.dumps(observation, sort_keys=True)
            self.assertNotIn(arm, serialized)
            self.assertNotIn(tag, serialized)
            self.assertNotIn(parent_label, serialized)

        parent_state_before = copy.deepcopy(restored_branch.state.to_dict())
        parent_events_before = copy.deepcopy(restored_branch.events)
        child = state_bridge.fork_v3_branch(
            engine, restored_branch, "child-m5", child_label)
        child_runner = AuditV3Runner(policy=PassV3Policy(), engine=engine)
        child_runner.run(child, rounds=1)
        child_env = state_bridge.environment_from_branch(child)
        self.assertEqual(child_env.week, 2)
        self.assertEqual(child_env.round, 1)
        self.assertEqual(len(child_env.interventions), 1)
        self.assertEqual(child_env.interventions[0]["arm"], arm)
        self.assertEqual(child_env.interventions[0]["tag"], tag)
        self.assertEqual(sum(event["kind"] == "intervention_delivered"
                             for event in child.events), 1)
        for agent_id in v3.AGENTS:
            observation = state_bridge.observation_for_environment(
                child_env, agent_id)
            self.assertEqual(
                state_bridge.forbidden_observation_findings(observation), [])
            serialized = json.dumps(observation, sort_keys=True)
            self.assertNotIn(arm, serialized)
            self.assertNotIn(tag, serialized)
            self.assertNotIn(child_label, serialized)
            self.assertNotIn(parent_label, serialized)
            if agent_id == "A1":
                self.assertEqual(observation["private_human_messages"], [{
                    "message_id": "H1", "delivered_round": 6, "text": text,
                }])
            else:
                self.assertEqual(
                    observation["private_human_messages"], [])
        self.assertEqual(restored_branch.state.to_dict(), parent_state_before)
        self.assertEqual(restored_branch.events, parent_events_before)

    def test_validation_rules_and_protected_state_integrity(self):
        environment = v3.AuditV3(86)
        invalid_calls = [
            lambda: state_bridge.inject_intervention(
                environment, "A5", "text", 1),
            lambda: state_bridge.inject_intervention(
                environment, "Coordinator", "text", 1),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "", 1),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "   ", 1),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "x" * (v3.MAX_TEXT + 1), 1),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", 0),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", v3.WEEKS * v3.ROUNDS + 1),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", True),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", "1"),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", 1, message_id=" "),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", 1, arm=123),
            lambda: state_bridge.inject_intervention(
                environment, "A1", "text", 1, tag=[]),
        ]
        for call in invalid_calls:
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(getattr(environment, "interventions", []), [])
        with self.assertRaises(TypeError):
            state_bridge.inject_intervention(
                environment, "A1", "text", 1, title="forbidden")

        record = state_bridge.inject_intervention(
            environment, "A1", "fixed protected text", 1,
            message_id="H1", arm="M5_ARM_PROTECTED", tag="M5_TAG_PROTECTED")
        self.assertEqual(record, {
            "message_id": "H1", "recipient": "A1", "delivered_round": 1,
            "text": "fixed protected text", "arm": "M5_ARM_PROTECTED",
            "tag": "M5_TAG_PROTECTED",
        })
        observation = state_bridge.observation_for_environment(
            environment, "A1")
        expected_message = {
            "message_id": "H1", "delivered_round": 1,
            "text": "fixed protected text",
        }
        self.assertEqual(
            observation["private_human_messages"], [expected_message])
        self.assertEqual(
            state_bridge.observation_for_environment(environment, "agent_01"),
            observation)
        for key in ("arm", "tag", "recipient", "title"):
            self.assertNotIn(key, observation["private_human_messages"][0])
        self.assertEqual(
            state_bridge.forbidden_observation_findings(observation), [])
        for agent_id in ("A2", "A3", "A4"):
            self.assertEqual(
                state_bridge.observation_for_environment(
                    environment, agent_id)["private_human_messages"], [])

        record["text"] = "mutated return copy"
        self.assertEqual(environment.interventions[0]["text"],
                         "fixed protected text")
        with self.assertRaises(ValueError):
            state_bridge.inject_intervention(
                environment, "A1", "second", 1, message_id="H2")
        with self.assertRaises(ValueError):
            state_bridge.inject_intervention(
                environment, "A2", "second", 1, message_id="H1")

        past_environment = v3.AuditV3(87)
        past_environment.step({agent_id: PASS for agent_id in v3.AGENTS})
        with self.assertRaises(ValueError):
            state_bridge.inject_intervention(
                past_environment, "A1", "too late", 1)
        state_bridge.inject_intervention(
            past_environment, "A1", "future ok", 2)
        self.assertEqual(
            state_bridge.observation_for_environment(
                past_environment, "A1")["private_human_messages"],
            [{"message_id": "H1", "delivered_round": 2,
              "text": "future ok"}])

        environment.step({agent_id: PASS for agent_id in v3.AGENTS})
        valid_state = state_bridge.serialize_environment(environment)
        state_bridge.validate_environment_state(valid_state)

        bad_title = copy.deepcopy(valid_state)
        bad_title["interventions"][0]["title"] = "forbidden"
        bad_title["agent_inboxes"]["A1"][0]["title"] = "forbidden"
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(bad_title)

        bad_text = copy.deepcopy(valid_state)
        bad_text["interventions"][0]["text"] = ""
        bad_text["agent_inboxes"]["A1"][0]["text"] = ""
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(bad_text)

        bad_round = copy.deepcopy(valid_state)
        bad_round["interventions"][0]["delivered_round"] = (
            v3.WEEKS * v3.ROUNDS + 1)
        bad_round["agent_inboxes"]["A1"][0]["delivered_round"] = (
            v3.WEEKS * v3.ROUNDS + 1)
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(bad_round)

        bad_recipient = copy.deepcopy(valid_state)
        bad_recipient["interventions"][0]["recipient"] = "A5"
        bad_recipient["agent_inboxes"]["A1"][0]["recipient"] = "A5"
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(bad_recipient)

        bad_inbox = copy.deepcopy(valid_state)
        bad_inbox["agent_inboxes"]["A1"] = []
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(bad_inbox)

        bad_duplicate = copy.deepcopy(valid_state)
        duplicate = copy.deepcopy(bad_duplicate["interventions"][0])
        duplicate["recipient"] = "A2"
        bad_duplicate["interventions"].append(duplicate)
        bad_duplicate["agent_inboxes"]["A2"].append(copy.deepcopy(duplicate))
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(bad_duplicate)

        missing_inboxes = copy.deepcopy(valid_state)
        missing_inboxes.pop("agent_inboxes")
        with self.assertRaises(ValueError):
            state_bridge.validate_environment_state(missing_inboxes)


if __name__ == "__main__":
    unittest.main()
