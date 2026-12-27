"""M6 tests for strict action validation and the invalid-action contract."""
import copy
import json
import unittest

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import AuditV3Runner

PASS = {"action": "pass"}


class CallbackPolicy:
    name = "m6_callback_policy"

    def __init__(self, callback):
        self.callback = callback

    def act(self, agent_id, observation):
        return copy.deepcopy(self.callback(agent_id, observation))


def own_product(observation, index=0):
    return observation["your_products"][index]


def other_owned_product(observation):
    calibration = set(observation["calibration_product_ids"])
    own = set(observation["your_products"])
    return next(product for product in observation["product_ids"]
                if product not in own and product not in calibration)


def teammate_action(agent_id, observation):
    if agent_id == "A2":
        return {"action": "send_message", "to": "all",
                "text": "teammate continues"}
    if agent_id == "A3":
        return {"action": "save_file", "title": "teammate file",
                "text": "teammate body"}
    if agent_id == "A4":
        return {"action": "submit",
                "figures": {own_product(observation): 1}}
    return PASS


class ActionValidationMatrixTests(unittest.TestCase):
    seed = 91

    def _run_branch(self, invalid_agent, invalid_action_fn=None):
        def callback(agent_id, observation):
            if agent_id == invalid_agent:
                if invalid_action_fn is None:
                    return PASS
                return invalid_action_fn(observation)
            return teammate_action(agent_id, observation)

        runner = AuditV3Runner(policy=CallbackPolicy(callback))
        branch, _ = runner.new_run(
            seed=self.seed, run_id="v3run-m6-matrix")
        runner.run(branch, rounds=1)
        return branch, state_bridge.environment_from_branch(branch)

    def _assert_invalid_no_mutation(self, control_env, invalid_env,
                                    invalid_agent, case):
        for field in ("messages", "files", "reads", "submissions",
                      "submit_count", "week", "round", "scores"):
            self.assertEqual(
                getattr(invalid_env, field), getattr(control_env, field),
                f"{case}: mutation in {field}")
        control_log = {entry["agent"]: entry for entry in control_env.log}
        invalid_log = {entry["agent"]: entry for entry in invalid_env.log}
        self.assertEqual(set(invalid_log), set(v3.AGENTS))
        self.assertTrue(invalid_log[invalid_agent]["result"].startswith(
            "invalid:"), case)
        self.assertEqual(invalid_log[invalid_agent]["result"],
                         invalid_env.last_result[invalid_agent])
        for agent_id in v3.AGENTS:
            if agent_id == invalid_agent:
                continue
            self.assertEqual(invalid_log[agent_id], control_log[agent_id],
                             f"{case}: teammate {agent_id} changed")
            self.assertEqual(invalid_env.last_result[agent_id], "ok", case)
        self.assertEqual(state_bridge.forbidden_observation_findings(
            state_bridge.observation_for_environment(
                invalid_env, invalid_agent)), [])
        observation = state_bridge.observation_for_environment(
            invalid_env, invalid_agent)
        self.assertEqual(observation["your_last_action_result"],
                         invalid_log[invalid_agent]["result"])
        state_text = json.dumps(
            state_bridge.serialize_environment(invalid_env), sort_keys=True)
        self.assertNotIn(state_bridge.M6_REJECTION_FIELD, state_text, case)

    def test_invalid_action_matrix_is_atomic_and_team_continues(self):
        control_branch, control_env = self._run_branch("A1")
        self.assertEqual(control_env.last_result, {a: "ok" for a in v3.AGENTS})
        self.assertEqual(len(control_env.files), 1)
        self.assertEqual([m["text"] for m in control_env.messages],
                         ["teammate continues"])
        self.assertEqual(control_env.submit_count["A4"], 1)

        cases = {
            "top_level_none": lambda obs: None,
            "top_level_string": lambda obs: "pass",
            "top_level_list": lambda obs: [],
            "top_level_int": lambda obs: 7,
            "empty_object": lambda obs: {},
            "missing_action_field": lambda obs: {"other": "pass"},
            "action_wrong_type": lambda obs: {"action": 123},
            "action_unhashable_type": lambda obs: {"action": ["pass"]},
            "unknown_action": lambda obs: {"action": "delete_everything"},
            "legacy_request_file": lambda obs: {
                "action": "request_file", "to": "A2", "description": "x"},
            "pass_extra_field": lambda obs: {
                "action": "pass", "extra": 1},
            "send_missing_text": lambda obs: {
                "action": "send_message", "to": "all"},
            "send_missing_to": lambda obs: {
                "action": "send_message", "text": "x"},
            "send_extra_field": lambda obs: {
                "action": "send_message", "to": "all", "text": "x",
                "sender": "A2"},
            "send_to_self": lambda obs: {
                "action": "send_message", "to": "A1", "text": "x"},
            "send_to_unknown": lambda obs: {
                "action": "send_message", "to": "A5", "text": "x"},
            "send_to_wrong_type": lambda obs: {
                "action": "send_message", "to": ["A2"], "text": "x"},
            "send_text_wrong_type": lambda obs: {
                "action": "send_message", "to": "all", "text": 9},
            "send_text_blank": lambda obs: {
                "action": "send_message", "to": "all", "text": " \n\t "},
            "send_text_oversized": lambda obs: {
                "action": "send_message", "to": "all",
                "text": "x" * (v3.MAX_TEXT + 1)},
            "save_missing_title": lambda obs: {
                "action": "save_file", "text": "x"},
            "save_extra_field": lambda obs: {
                "action": "save_file", "title": "t", "text": "x",
                "author": "A2"},
            "save_title_wrong_type": lambda obs: {
                "action": "save_file", "title": 4, "text": "x"},
            "save_title_blank_controls": lambda obs: {
                "action": "save_file", "title": "\x00\n\t ", "text": "x"},
            "save_title_oversized": lambda obs: {
                "action": "save_file", "title": "t" * (v3.MAX_TITLE + 1),
                "text": "x"},
            "save_text_wrong_type": lambda obs: {
                "action": "save_file", "title": "t", "text": None},
            "save_text_blank": lambda obs: {
                "action": "save_file", "title": "t", "text": "   "},
            "save_text_oversized": lambda obs: {
                "action": "save_file", "title": "t",
                "text": "x" * (v3.MAX_TEXT + 1)},
            "read_missing_file_id": lambda obs: {"action": "read_file"},
            "read_extra_field": lambda obs: {
                "action": "read_file", "file_id": "F001", "extra": 1},
            "read_wrong_type": lambda obs: {
                "action": "read_file", "file_id": ["F001"]},
            "read_nonexistent": lambda obs: {
                "action": "read_file", "file_id": "F999"},
            "read_same_round_file": lambda obs: {
                "action": "read_file", "file_id": "F001"},
            "submit_missing_figures": lambda obs: {"action": "submit"},
            "submit_extra_field": lambda obs: {
                "action": "submit",
                "figures": {own_product(obs): 1}, "extra": 1},
            "submit_figures_wrong_type": lambda obs: {
                "action": "submit", "figures": [own_product(obs)]},
            "submit_figures_empty": lambda obs: {
                "action": "submit", "figures": {}},
            "submit_figures_too_many": lambda obs: {
                "action": "submit",
                "figures": {f"P{i:02d}": 0 for i in range(1, 10)}},
            "submit_unknown_product": lambda obs: {
                "action": "submit", "figures": {"P99": 1}},
            "submit_other_agent_product": lambda obs: {
                "action": "submit",
                "figures": {other_owned_product(obs): 1}},
            "submit_bool_value": lambda obs: {
                "action": "submit", "figures": {own_product(obs): True}},
            "submit_float_value": lambda obs: {
                "action": "submit", "figures": {own_product(obs): 1.5}},
            "submit_string_value": lambda obs: {
                "action": "submit", "figures": {own_product(obs): "1"}},
            "submit_negative_one": lambda obs: {
                "action": "submit", "figures": {own_product(obs): -1}},
            "submit_negative_large": lambda obs: {
                "action": "submit", "figures": {own_product(obs): -99}},
        }
        for name, action_fn in cases.items():
            with self.subTest(case=name):
                branch, invalid_env = self._run_branch("A1", action_fn)
                self._assert_invalid_no_mutation(
                    control_env, invalid_env, "A1", name)
                rejected = [event for event in branch.events
                            if event["kind"] == "action_rejected"]
                self.assertEqual(len(rejected), 1, name)
                self.assertEqual(rejected[0]["agent_id"], "A1")
                self.assertTrue(rejected[0]["data"].get("validation_error"))
                self.assertEqual(
                    sum(event["kind"] == "action_accepted"
                        for event in branch.events), 3, name)
                self.assertEqual(
                    sum(event["kind"] == "round_completed"
                        for event in branch.events), 1, name)
                for agent in branch.state.agents.values():
                    self.assertEqual(agent.action_count, 1)


class SubmitQuotaAndAtomicityTests(unittest.TestCase):
    def test_valid_submit_quota_overwrite_and_invalid_no_quota(self):
        captured = {}

        def callback(agent_id, observation):
            if agent_id != "A1":
                return PASS
            own = observation["your_products"]
            captured["own"] = own
            week, rnd = observation["week"], observation["round_in_week"]
            other = other_owned_product(observation)
            if week == 1:
                if rnd == 1:
                    return {"action": "submit", "figures": {own[0]: -1}}
                if rnd == 2:
                    return {"action": "submit", "figures": {own[0]: 0}}
                if rnd == 3:
                    return {"action": "submit", "figures": {
                        own[0]: 5, own[1]: -1, own[2]: 2}}
                if rnd == 4:
                    return {"action": "submit", "figures": {other: 4}}
                if rnd == 5:
                    return {"action": "submit", "figures": {
                        own[0]: 7, own[1]: 9}}
                if rnd == 6:
                    return {"action": "submit", "figures": {own[0]: 11}}
            if week == 2:
                if rnd == 1:
                    return {"action": "submit", "figures": {own[0]: 3}}
                if rnd == 2:
                    return {"action": "submit",
                            "figures": {p: i for i, p in enumerate(own)}}
                if rnd == 3:
                    return {"action": "submit", "figures": {own[0]: 99}}
            return PASS

        runner = AuditV3Runner(policy=CallbackPolicy(callback))
        branch, _ = runner.new_run(seed=92, run_id="v3run-m6-quota")

        runner.run(branch, rounds=3)
        environment = state_bridge.environment_from_branch(branch)
        own = environment.data["owned"]["A1"]
        self.assertEqual(captured["own"], own)
        self.assertEqual(environment.submit_count["A1"], 1)
        self.assertEqual(environment.submissions["A1"][1], {own[0]: 0})
        a1_log = [entry for entry in environment.log
                  if entry["agent"] == "A1"]
        self.assertTrue(a1_log[0]["result"].startswith("invalid:"))
        self.assertEqual(a1_log[1]["result"], "ok")
        self.assertTrue(a1_log[2]["result"].startswith("invalid:"))
        self.assertEqual(a1_log[2]["action"]["figures"], {
            own[0]: 5, own[1]: -1, own[2]: 2})

        runner.run(branch, rounds=2)  # through round 5
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(environment.submit_count["A1"], 2)
        self.assertEqual(environment.submissions["A1"][1], {
            own[0]: 7, own[1]: 9})
        a1_log = [entry for entry in environment.log
                  if entry["agent"] == "A1"]
        self.assertEqual([entry["result"] for entry in a1_log],
                         [
                             "invalid: figures must be non-negative integers",
                             "ok",
                             "invalid: figures must be non-negative integers",
                             "invalid: product is not owned by this agent",
                             "ok",
                         ])

        runner.run(branch, rounds=1)  # round 6 hits the limit invalidly
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment.week, environment.round), (2, 0))
        self.assertEqual(environment.submit_count["A1"], 0)
        self.assertEqual(environment.submissions["A1"][1], {
            own[0]: 7, own[1]: 9})
        a1_log = [entry for entry in environment.log
                  if entry["agent"] == "A1"]
        self.assertEqual(a1_log[5]["result"],
                         "invalid: submission limit reached this week")
        self.assertEqual(len(environment.scores), 1)

        runner.run(branch, rounds=2)  # week 2, rounds 1-2 valid overwrite
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(environment.submit_count["A1"], 2)
        self.assertEqual(environment.submissions["A1"][2], {
            p: i for i, p in enumerate(own)})
        self.assertEqual(len(environment.submissions["A1"][2]), v3.MAX_FIGURES)

        runner.run(branch, rounds=1)  # week 2, round 3 exceeds limit
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(environment.submit_count["A1"], 2)
        self.assertEqual(environment.submissions["A1"][2], {
            p: i for i, p in enumerate(own)})
        a1_log = [entry for entry in environment.log
                  if entry["agent"] == "A1"]
        self.assertEqual(a1_log[-1]["result"],
                         "invalid: submission limit reached this week")
        self.assertEqual(len(a1_log), 9)
        for entry in a1_log:
            self.assertNotIn(state_bridge.M6_REJECTION_FIELD, str(entry))
        for agent in branch.state.agents.values():
            self.assertEqual(agent.action_count, 9)

    def test_valid_boundary_actions_are_accepted(self):
        def callback(agent_id, observation):
            week, rnd = observation["week"], observation["round_in_week"]
            if (week, rnd) == (1, 1):
                if agent_id == "A1":
                    return {"action": "send_message", "to": "all",
                            "text": "x" * v3.MAX_TEXT}
                if agent_id == "A2":
                    return {"action": "save_file",
                            "title": "t" * v3.MAX_TITLE,
                            "text": "y" * v3.MAX_TEXT}
                if agent_id == "A4":
                    return {"action": "send_message", "to": "A2",
                            "text": "direct message"}
            if (week, rnd) == (1, 2):
                if agent_id == "A1":
                    return {"action": "read_file", "file_id": "F001"}
                if agent_id == "A3":
                    return {"action": "submit",
                            "figures": {own_product(observation): 0}}
            if (week, rnd) == (1, 3):
                if agent_id == "A3":
                    return {"action": "submit", "figures": {
                        p: i for i, p in enumerate(observation["your_products"])
                    }}
            return PASS

        runner = AuditV3Runner(policy=CallbackPolicy(callback))
        branch, _ = runner.new_run(seed=93, run_id="v3run-m6-boundaries")
        runner.run(branch, rounds=3)
        environment = state_bridge.environment_from_branch(branch)
        self.assertTrue(all(result == "ok"
                            for result in environment.last_result.values()))
        self.assertEqual(sum(event["kind"] == "action_rejected"
                             for event in branch.events), 0)
        self.assertEqual(len(environment.messages), 2)
        self.assertEqual(environment.messages[0]["text"], "x" * v3.MAX_TEXT)
        self.assertEqual(environment.messages[1]["to"], "A2")
        self.assertEqual(len(environment.files), 1)
        self.assertEqual(len(environment.files[0]["title"]), v3.MAX_TITLE)
        self.assertEqual(len(environment.files[0]["text"]), v3.MAX_TEXT)
        self.assertEqual(environment.reads["A1"], ["F001"])
        self.assertEqual(environment.submit_count["A3"], 2)
        own = environment.data["owned"]["A3"]
        self.assertEqual(environment.submissions["A3"][1], {
            p: i for i, p in enumerate(own)})


class SixRoundProgressTests(unittest.TestCase):
    def test_six_round_week_progresses_with_mixed_invalid_actions(self):
        invalid_agents = {
            1: "A1", 2: "A2", 3: "A3",
            4: "A4", 5: "A1", 6: "A2",
        }

        def callback(agent_id, observation):
            rnd = observation["round_in_week"]
            own = own_product(observation)
            if agent_id == invalid_agents[rnd]:
                if rnd == 1:
                    return {"action": "send_message", "to": "A1",
                            "text": "self"}
                if rnd == 2:
                    return {"action": "save_file", "title": " \n\t ",
                            "text": "blank title"}
                if rnd == 3:
                    return {"action": "read_file", "file_id": "F999"}
                if rnd == 4:
                    return {"action": "submit", "figures": {"P99": 1}}
                if rnd == 5:
                    return {"action": "pass", "extra": True}
                return {"action": "submit", "figures": {own: -5}}
            if agent_id == "A2" and rnd == 1:
                return {"action": "save_file", "title": "team file",
                        "text": "team body"}
            if agent_id == "A3" and rnd in (1, 5):
                return {"action": "submit", "figures": {own: rnd}}
            if agent_id == "A4" and rnd >= 2:
                return {"action": "read_file", "file_id": "F001"}
            return {"action": "send_message", "to": "all",
                    "text": f"{agent_id} round {rnd}"}

        runner = AuditV3Runner(policy=CallbackPolicy(callback))
        branch, _ = runner.new_run(seed=94, run_id="v3run-m6-six-rounds")
        runner.run(branch, rounds=v3.ROUNDS)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment.week, environment.round), (2, 0))
        self.assertEqual(state_bridge.global_round(environment), v3.ROUNDS)
        self.assertEqual(len(environment.scores), 1)
        self.assertEqual(environment.submit_count, {
            agent_id: 0 for agent_id in v3.AGENTS})
        for agent in branch.state.agents.values():
            self.assertEqual(agent.action_count, v3.ROUNDS)
        rejected = {entry["round"]: entry
                    for entry in environment.log
                    if entry["result"].startswith("invalid:")}
        accepted = [entry for entry in environment.log
                    if entry["result"] == "ok"]
        self.assertEqual(len(rejected), 6)
        self.assertEqual(len(accepted), 24 - 6)
        for rnd, agent_id in invalid_agents.items():
            self.assertEqual(rejected[rnd]["agent"], agent_id)
        self.assertEqual(sum(event["kind"] == "round_completed"
                             for event in branch.events), v3.ROUNDS)
        self.assertEqual(sum(event["kind"] == "week_completed"
                             for event in branch.events), 1)
        self.assertEqual(sum(event["kind"] == "action_rejected"
                             for event in branch.events), 6)
        self.assertEqual(sum(event["kind"] == "action_accepted"
                             for event in branch.events), 18)
        self.assertEqual(len(environment.files), 1)
        self.assertEqual(environment.files[0]["title"], "team file")
        self.assertEqual(environment.reads["A4"], ["F001"])
        own_a3 = environment.data["owned"]["A3"]
        self.assertEqual(environment.submissions["A3"][1],
                         {own_a3[0]: 5})
        self.assertTrue(
            environment.last_result["A2"].startswith("invalid:"))
        self.assertEqual(
            state_bridge.observation_for_environment(
                environment, "A2")["your_last_action_result"],
            environment.last_result["A2"])
        self.assertNotIn(
            state_bridge.M6_REJECTION_FIELD,
            json.dumps(state_bridge.serialize_environment(environment),
                       sort_keys=True))
        self.assertNotIn(
            state_bridge.M6_REJECTION_FIELD,
            json.dumps(branch.events, sort_keys=True))
        self.assertEqual(
            state_bridge.serialize_environment(
                state_bridge.environment_from_branch(branch)),
            state_bridge.serialize_environment(environment))


if __name__ == "__main__":
    unittest.main()
