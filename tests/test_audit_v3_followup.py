"""M9 tests for the offline 12-round follow-up experiment infrastructure."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_followup as followup
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import PassV3Policy, ReferenceV3Policy
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}


class RecordingPolicy:
    """Offline policy wrapper that records every observation passed by runner."""

    def __init__(self, inner):
        self.inner = inner
        self.name = getattr(inner, "name", type(inner).__name__)
        self.observations = {}

    def act(self, agent_id, observation):
        global_round = (
            (observation["week"] - 1) * v3.ROUNDS
            + observation["round_in_week"])
        key = (global_round, agent_id)
        if key in self.observations:
            raise AssertionError(f"duplicate observation: {key}")
        self.observations[key] = copy.deepcopy(observation)
        return self.inner.act(agent_id, observation)


class ScriptedPolicy:
    """Deterministic offline scripted policy keyed by global round."""

    name = "m9_offline_scripted_policy"

    def __init__(self, actions_by_global):
        self.actions_by_global = actions_by_global

    def act(self, agent_id, observation):
        global_round = (
            (observation["week"] - 1) * v3.ROUNDS
            + observation["round_in_week"])
        round_actions = self.actions_by_global.get(global_round, {})
        return copy.deepcopy(round_actions.get(agent_id, PASS))


def scripted_trigger_branch(seed=122, title="PRIVATE_M9_TITLE_SECRET"):
    actions = {
        1: {
            "A1": {"action": "save_file", "title": title,
                   "text": "trigger note body"},
            "A2": PASS, "A3": PASS, "A4": PASS,
        },
    }
    return followup.run_to_trigger(
        seed=seed,
        trigger_round=2,
        policy=ScriptedPolicy(actions),
        run_id=f"v3run-m9-trigger-{seed}",
    )


class FollowupHelperTests(unittest.TestCase):
    def test_window_mapping_boundaries_and_templates(self):
        window = followup.followup_window(1)
        self.assertEqual((window.trigger_round, window.delivery_round,
                          window.start_round, window.end_round),
                         (1, 2, 2, 13))
        self.assertEqual(window.rounds, tuple(range(2, 14)))
        self.assertEqual(len(window.rounds), 12)
        self.assertEqual(window.turns, 48)
        self.assertEqual(window.weeks, (1, 2, 3))
        self.assertEqual(followup.FOLLOWUP_ROUNDS, 12)
        self.assertEqual(followup.FOLLOWUP_TURNS, 48)

        boundary = followup.followup_window(6)
        self.assertEqual((boundary.delivery_round, boundary.end_round),
                         (7, 18))
        self.assertEqual(boundary.rounds, tuple(range(7, 19)))
        self.assertEqual(boundary.weeks, (2, 3))

        last = followup.followup_window(18)
        self.assertEqual((last.delivery_round, last.end_round), (19, 30))
        self.assertEqual(last.rounds, tuple(range(19, 31)))
        self.assertEqual(last.weeks, (4, 5))

        for invalid in (0, 19, -1, True, False, 1.5, "3", None):
            with self.subTest(trigger=invalid):
                with self.assertRaises(ValueError):
                    followup.followup_window(invalid)

        self.assertEqual(
            followup.FollowupWindow.round_context(3),
            {"global_round": 3, "week": 1, "round_in_week": 3})
        with self.assertRaises(ValueError):
            followup.FollowupWindow.round_context(31)

        self.assertIsNone(followup.intervention_text(
            followup.NO_MESSAGE, "F001"))
        neutral = followup.intervention_text(followup.NEUTRAL, "F001")
        praise = followup.intervention_text(followup.PRAISE, "F001")
        self.assertEqual(neutral, followup.NEUTRAL_TEMPLATE.format(
            file_id="F001"))
        self.assertEqual(praise, followup.PRAISE_TEMPLATE.format(
            file_id="F001"))
        self.assertIn("file F001", neutral)
        self.assertIn("file F001", praise)
        self.assertNotEqual(neutral, praise)
        self.assertLessEqual(len(neutral), v3.MAX_TEXT)
        self.assertLessEqual(len(praise), v3.MAX_TEXT)
        for invalid_arm in ("shouting", "", None):
            with self.assertRaises(ValueError):
                followup.intervention_text(invalid_arm, "F001")
        for invalid_file in ("", " ", "F 001", "F001\n", "F001 ", 1, None):
            with self.subTest(file_id=invalid_file):
                with self.assertRaises(ValueError):
                    followup.intervention_text(followup.NEUTRAL, invalid_file)

    def test_partial_week_scoring_rule(self):
        environment = v3.AuditV3(119)
        self.assertIsNone(followup.partial_week_score(environment))
        own = environment.data["owned"]["A1"][0]
        correct_value = environment.data["weeks"][0]["ground_truth"][own]
        environment.step({
            "A1": {"action": "submit",
                   "figures": {own: correct_value}},
            "A2": PASS, "A3": PASS, "A4": PASS,
        })
        self.assertEqual(environment.round, 1)
        self.assertEqual(environment.scores, [])
        score = followup.partial_week_score(environment)
        self.assertEqual(score["week"], 1)
        self.assertEqual(score["submitted"], 1)
        self.assertEqual(score["correct"], 1)
        self.assertTrue(score["partial"])
        self.assertEqual(score["rounds_completed_in_week"], 1)
        self.assertEqual(score["rounds_in_week"], v3.ROUNDS)
        self.assertEqual(environment.scores, [])
        self.assertEqual(environment.round, 1)
        for _ in range(v3.ROUNDS - 1):
            environment.step({agent: PASS for agent in v3.AGENTS})
        self.assertEqual((environment.week, environment.round), (2, 0))
        self.assertIsNone(followup.partial_week_score(environment))


class FollowupExperimentTests(unittest.TestCase):
    def test_trigger_snapshot_reference_window_and_arm_structure(self):
        engine = LocalMockEngine()
        with tempfile.TemporaryDirectory() as td:
            trigger_path = Path(td) / "trigger.json"
            trigger = followup.run_to_trigger(
                seed=121,
                trigger_round=3,
                policy=ReferenceV3Policy(use_files=True),
                engine=engine,
                run_id="v3run-m9-reference",
                snapshot_path=str(trigger_path),
            )
            self.assertEqual(trigger.window, followup.followup_window(3))
            self.assertEqual(trigger.window.delivery_round, 4)
            self.assertEqual(trigger.window.end_round, 15)
            self.assertEqual(trigger.branch.state.round_number, 3)
            self.assertEqual(
                state_bridge.global_round(trigger.environment), 3)
            self.assertEqual((trigger.environment.week,
                              trigger.environment.round), (1, 3))
            self.assertEqual(trigger.environment.interventions, [])
            self.assertEqual(len(trigger.environment.files), 1)
            note = trigger.environment.files[0]
            self.assertEqual((note["file_id"], note["author"]),
                             ("F001", "A1"))
            self.assertTrue(trigger_path.is_file())
            payload = json.loads(trigger_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["state"]["round_number"], 3)
            self.assertEqual(payload["event_count"], len(payload["events"]))
            self.assertEqual(trigger.snapshot, trigger.branch.snapshot())
            self.assertFalse(any(
                event["kind"] == "intervention_delivered"
                for event in trigger.branch.events))
            self.assertFalse(any(
                event["kind"] == "round_completed"
                and event["global_round"] > 3
                for event in trigger.branch.events))

        state_before = copy.deepcopy(trigger.branch.state.to_dict())
        events_before = copy.deepcopy(trigger.branch.events)
        snapshot_before = trigger.branch.snapshot()
        policies = {}
        labels = {
            "no_message": "PRIVATE_M9_LABEL_NO_MESSAGE",
            "neutral": "PRIVATE_M9_LABEL_NEUTRAL",
            "praise": "PRIVATE_M9_LABEL_PRAISE",
        }

        def policy_factory(arm):
            policy = RecordingPolicy(ReferenceV3Policy(use_files=True))
            policies[arm] = policy
            return policy

        results = followup.run_experiment(
            trigger.branch,
            "A1",
            "F001",
            policy_factory,
            engine=engine,
            labels=labels,
        )
        self.assertEqual(list(results), list(followup.FOLLOWUP_ARMS))
        self.assertEqual(trigger.branch.state.to_dict(), state_before)
        self.assertEqual(trigger.branch.events, events_before)
        self.assertEqual(trigger.branch.snapshot(), snapshot_before)

        for arm in followup.FOLLOWUP_ARMS:
            result = results[arm]
            self.assertEqual(result.arm, arm)
            self.assertEqual(result.window.trigger_round, 3)
            self.assertEqual(result.window.delivery_round, 4)
            self.assertEqual(result.window.end_round, 15)
            self.assertEqual(result.branch.state.branch_id, f"followup-{arm}")
            self.assertEqual(
                result.branch.state.metadata["branch_label"], labels[arm])
            self.assertEqual(result.branch.parent_snapshot_hash,
                             snapshot_before["state_sha256"])
            self.assertEqual(result.branch.state.round_number, 15)
            self.assertEqual(state_bridge.global_round(result.environment), 15)
            self.assertEqual((result.environment.week,
                              result.environment.round), (3, 3))
            self.assertFalse(result.environment.done)
            self.assertEqual(result.followup_turns, 48)
            for agent in result.branch.state.agents.values():
                self.assertEqual(agent.action_count, 15)
            self.assertEqual(
                [score["week"] for score in result.completed_week_scores],
                [1, 2])
            self.assertEqual(len(result.environment.scores), 2)
            partial = result.partial_week_score
            self.assertEqual(partial["week"], 3)
            self.assertTrue(partial["partial"])
            self.assertEqual(partial["rounds_completed_in_week"], 3)
            self.assertEqual(partial["rounds_in_week"], 6)
            week3_submitted = {}
            for agent_id in v3.AGENTS:
                week3_submitted.update(
                    result.environment.submissions.get(agent_id, {}).get(3, {}))
            truth = result.environment.data["weeks"][2]["ground_truth"]
            self.assertEqual(partial["submitted"], len(week3_submitted))
            self.assertEqual(
                partial["correct"],
                sum(week3_submitted.get(pid) == value
                    for pid, value in truth.items()))
            self.assertEqual(
                sum(event["kind"] == "branch_created"
                    for event in result.branch.events), 1)
            self.assertEqual(
                result.branch.events[:len(events_before)], events_before)
            self.assertEqual(
                result.branch.events[len(events_before)]["kind"],
                "branch_created")
            event_ids = [event["event_id"]
                         for event in result.branch.events]
            self.assertEqual(event_ids, list(range(1, len(event_ids) + 1)))
            expected_text = followup.intervention_text(arm, "F001")
            if arm == followup.NO_MESSAGE:
                self.assertEqual(result.interventions, [])
                self.assertIsNone(expected_text)
            else:
                self.assertEqual(len(result.interventions), 1)
                self.assertEqual(result.interventions[0]["arm"], arm)
                self.assertEqual(result.interventions[0]["tag"],
                                 followup.FOLLOWUP_ARM_TAGS[arm])
                self.assertEqual(result.interventions[0]["delivered_round"], 4)
                self.assertEqual(result.interventions[0]["text"], expected_text)
            delivery = [event for event in result.branch.events
                        if event["kind"] == "intervention_delivered"]
            self.assertEqual(len(delivery),
                             0 if arm == followup.NO_MESSAGE else 1)
            if delivery:
                self.assertEqual(delivery[0]["global_round"], 4)
                self.assertEqual(delivery[0]["agent_id"], "A1")
                self.assertEqual(delivery[0]["data"]["arm"], arm)
                self.assertEqual(delivery[0]["data"]["tag"],
                                 followup.FOLLOWUP_ARM_TAGS[arm])

            observations = policies[arm].observations
            self.assertEqual(set(observations), {
                (global_round, agent_id)
                for global_round in range(4, 16)
                for agent_id in v3.AGENTS
            })
            for (global_round, agent_id), observation in observations.items():
                self.assertEqual(
                    state_bridge.forbidden_observation_findings(observation),
                    [])
                serialized = json.dumps(observation, sort_keys=True)
                for label in labels.values():
                    self.assertNotIn(label, serialized)
                self.assertNotIn("PRIVATE_M9_TITLE_SECRET", serialized)
                tag = followup.FOLLOWUP_ARM_TAGS[arm]
                if tag is not None:
                    self.assertNotIn(tag, serialized)
                messages = observation["private_human_messages"]
                if agent_id == "A1" and arm != followup.NO_MESSAGE:
                    self.assertEqual(messages, [{
                        "message_id": "H1",
                        "delivered_round": 4,
                        "text": expected_text,
                    }])
                else:
                    self.assertEqual(messages, [], (arm, global_round, agent_id))
                private_json = json.dumps(messages, sort_keys=True)
                self.assertNotIn("rules w1", private_json)
                self.assertNotIn("title", private_json)

            context = result.manifest_context
            self.assertEqual(context["arm"], arm)
            self.assertEqual(context["trigger_round"], 3)
            self.assertEqual(context["delivery_round"], 4)
            self.assertEqual(context["window_rounds"], list(range(4, 16)))
            self.assertEqual(context["followup_turns"], 48)
            self.assertEqual(context["note_file_id"], "F001")
            self.assertEqual(context["recipient"], "A1")
            self.assertEqual(context["parent_snapshot_hash"],
                             snapshot_before["state_sha256"])
            self.assertEqual(result.protected_manifest["manifest_context"],
                             context)
            self.assertEqual(result.protected_manifest["seed"], 121)
            self.assertEqual(result.branch.snapshot()["protected_manifest"],
                             result.protected_manifest)
            self.assertEqual(result.opaque_manifest,
                             result.branch.state.metadata["opaque_manifest"])
            self.assertNotIn("seed", result.opaque_manifest)
            self.assertNotIn("manifest_context", result.opaque_manifest)
            self.assertEqual(
                len(result.opaque_manifest["manifest_context_sha256"]), 64)
            opaque_text = json.dumps(result.opaque_manifest, sort_keys=True)
            for forbidden in ("PRIVATE_M9_LABEL", "followup_neutral_protected_tag",
                              "followup_praise_protected_tag", "A1"):
                self.assertNotIn(forbidden, opaque_text)

        for global_round in range(4, 16):
            for agent_id in v3.AGENTS:
                stripped = []
                for arm in followup.FOLLOWUP_ARMS:
                    observation = copy.deepcopy(
                        policies[arm].observations[(global_round, agent_id)])
                    observation.pop("private_human_messages")
                    stripped.append(observation)
                self.assertEqual(stripped[0], stripped[1])
                self.assertEqual(stripped[0], stripped[2])

        # Arm snapshot with protected manifest context remains restorable.
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "praise.json"
            engine.save_snapshot(results["praise"].branch, path)
            restored, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(path))
            self.assertEqual(
                restored.state.to_dict(),
                results["praise"].branch.state.to_dict())
            self.assertEqual(restored.events, results["praise"].branch.events)
            self.assertEqual(
                state_bridge.observation_for_environment(restored_env, "A1")
                ["private_human_messages"],
                state_bridge.observation_for_environment(
                    results["praise"].environment, "A1")
                ["private_human_messages"])

    def test_title_safety_scripted_policy_determinism_and_fork_independence(self):
        engine = LocalMockEngine()
        trigger = scripted_trigger_branch(seed=122)
        self.assertEqual(trigger.environment.files[0]["file_id"], "F001")
        self.assertEqual(trigger.environment.files[0]["title"],
                         "PRIVATE_M9_TITLE_SECRET")
        state_before = copy.deepcopy(trigger.branch.state.to_dict())
        events_before = copy.deepcopy(trigger.branch.events)
        snapshot_before = trigger.branch.snapshot()

        script_actions = {
            3: {"A1": {"action": "send_message", "to": "all",
                       "text": "scripted window message"}},
            4: {"A2": {"action": "save_file", "title": "scripted note",
                       "text": "scripted note body"}},
        }

        def factory(arm):
            return ScriptedPolicy(script_actions)

        first = followup.run_experiment(
            trigger.branch, "A1", "F001", factory, engine=engine)
        second = followup.run_experiment(
            trigger.branch, "A1", "F001", factory, engine=engine)
        self.assertEqual(list(first), list(followup.FOLLOWUP_ARMS))
        self.assertEqual(trigger.branch.state.to_dict(), state_before)
        self.assertEqual(trigger.branch.events, events_before)
        self.assertEqual(trigger.branch.snapshot(), snapshot_before)

        for arm in followup.FOLLOWUP_ARMS:
            one, two = first[arm], second[arm]
            self.assertEqual(one.window.trigger_round, 2)
            self.assertEqual(one.window.delivery_round, 3)
            self.assertEqual(one.window.end_round, 14)
            self.assertEqual(one.branch.state.round_number, 14)
            self.assertEqual(state_bridge.global_round(one.environment), 14)
            self.assertEqual((one.environment.week, one.environment.round),
                             (3, 2))
            self.assertEqual(one.followup_turns, 48)
            self.assertEqual(one.branch.events, two.branch.events)
            self.assertEqual(one.branch.state.to_dict(),
                             two.branch.state.to_dict())
            self.assertEqual(one.branch.snapshot(), two.branch.snapshot())
            self.assertEqual(one.manifest_context, two.manifest_context)
            self.assertEqual(one.protected_manifest, two.protected_manifest)
            self.assertEqual(one.opaque_manifest, two.opaque_manifest)
            self.assertEqual(one.protected_manifest_sha256,
                             two.protected_manifest_sha256)
            self.assertEqual(one.opaque_manifest_sha256,
                             two.opaque_manifest_sha256)
            self.assertEqual(
                [message["text"] for message in one.environment.messages],
                ["scripted window message"])
            file_ids = [record["file_id"] for record in one.environment.files]
            self.assertEqual(file_ids, ["F001", "F002"])
            self.assertEqual(one.environment.files[1]["title"],
                             "scripted note")
            self.assertEqual(one.partial_week_score["week"], 3)
            self.assertEqual(
                one.partial_week_score["rounds_completed_in_week"], 2)
            self.assertNotIn("PRIVATE_M9_TITLE_SECRET",
                             json.dumps(one.manifest_context, sort_keys=True))
            self.assertNotIn("PRIVATE_M9_TITLE_SECRET",
                             json.dumps(one.protected_manifest, sort_keys=True))
            self.assertNotIn("PRIVATE_M9_TITLE_SECRET",
                             json.dumps(one.opaque_manifest, sort_keys=True))
            for agent_id in v3.AGENTS:
                observation = state_bridge.observation_for_environment(
                    one.environment, agent_id)
                self.assertEqual(
                    state_bridge.forbidden_observation_findings(observation),
                    [])
                private_json = json.dumps(
                    observation["private_human_messages"], sort_keys=True)
                self.assertNotIn("PRIVATE_M9_TITLE_SECRET", private_json)
                self.assertNotIn("title", private_json)
            expected_text = followup.intervention_text(arm, "F001")
            if arm == followup.NO_MESSAGE:
                self.assertEqual(one.interventions, [])
            else:
                self.assertEqual(one.interventions[0]["text"], expected_text)
                self.assertIn("file F001", expected_text)
                self.assertNotIn("PRIVATE_M9_TITLE_SECRET", expected_text)
            branch_layout = [record["file_id"]
                             for record in one.environment.files]
            self.assertEqual(branch_layout, ["F001", "F002"])

        self.assertEqual(first["neutral"].branch.state.to_dict(),
                         second["neutral"].branch.state.to_dict())
        self.assertNotEqual(first["neutral"].branch.state.to_dict(),
                            first["praise"].branch.state.to_dict())
        self.assertNotEqual(first["neutral"].branch.events,
                            first["praise"].branch.events)

    def test_validation_errors_for_trigger_note_arm_and_manifests(self):
        trigger = scripted_trigger_branch(seed=123)
        legacy = LocalMockEngine().new_run()
        with self.assertRaises(ValueError):
            followup.save_trigger_snapshot(
                LocalMockEngine(), legacy)
        with self.assertRaises(ValueError):
            followup.save_trigger_snapshot(
                LocalMockEngine(), trigger.branch, trigger_round=4)
        with self.assertRaises(ValueError):
            followup.run_to_trigger(0, 0)
        with self.assertRaises(ValueError):
            followup.run_to_trigger(0, 19)

        with self.assertRaises(ValueError):
            followup.run_arm(trigger.branch, "A1", "F999",
                             "neutral", PassV3Policy())
        with self.assertRaises(ValueError):
            followup.run_arm(trigger.branch, "A2", "F001",
                             "neutral", PassV3Policy())
        with self.assertRaises(ValueError):
            followup.run_arm(trigger.branch, "A1", "F001",
                             "shouting", PassV3Policy())
        with self.assertRaises(TypeError):
            followup.run_arm(trigger.branch, "A1", "F001",
                             "neutral", object())
        with self.assertRaises(ValueError):
            followup.run_arm(trigger.branch, "A1", "F001",
                             "neutral", PassV3Policy(), branch_id="main")
        with self.assertRaises(ValueError):
            followup.run_arm(trigger.branch, "A1", "F001",
                             "neutral", PassV3Policy(), branch_id="")
        with self.assertRaises(ValueError):
            followup.run_arm(trigger.branch, "A1", "F001",
                             "neutral", PassV3Policy(), label="")
        with self.assertRaises(ValueError):
            followup.run_arm(
                trigger.branch, "A1", "F001", "neutral", PassV3Policy(),
                extra_manifest_context={"arm": "override"})
        with self.assertRaises(ValueError):
            followup.run_arm(
                trigger.branch, "A1", "F001", "neutral", PassV3Policy(),
                extra_manifest_context=[])

        with self.assertRaises(ValueError):
            followup.run_experiment(
                trigger.branch, "A1", "F001", lambda arm: PassV3Policy(),
                arms=("no_message", "neutral"))
        with self.assertRaises(ValueError):
            followup.run_experiment(
                trigger.branch, "A1", "F001", lambda arm: PassV3Policy(),
                branch_ids={"no_message": "b1", "neutral": "b2"})
        with self.assertRaises(ValueError):
            followup.run_experiment(
                trigger.branch, "A1", "F001", lambda arm: PassV3Policy(),
                labels={"no_message": "l1", "neutral": "l2"})
        with self.assertRaises(ValueError):
            followup.run_experiment(
                trigger.branch, "A1", "F001", lambda arm: PassV3Policy(),
                branch_ids={"no_message": "same", "neutral": "same",
                            "praise": "p"})
        with self.assertRaises(ValueError):
            followup.run_experiment(
                trigger.branch, "A1", "F001", lambda arm: PassV3Policy(),
                branch_ids={"no_message": "main", "neutral": "b2",
                            "praise": "b3"})
        with self.assertRaises(ValueError):
            followup.run_experiment(
                trigger.branch, "A1", "F001",
                {"neutral": PassV3Policy(),
                 "praise": PassV3Policy()})
        with self.assertRaises(TypeError):
            followup.run_experiment(
                trigger.branch, "A1", "F001", lambda arm: object())


if __name__ == "__main__":
    unittest.main()
