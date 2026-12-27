from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .adaption import AdaptionApiError, AdaptionChatPolicy, read_env_key
from .engine import LocalMockEngine, run_demo
from .runner import SchedulingRunner, run_schedule_demo
from .inventory_adaption import AdaptionInventoryPolicy
from .inventory_runner import InventoryRunner
from .audit import AuditTask, generate_audit_dataset
from .audit_runner import AuditRunner, PassAuditPolicy
from .audit_adaption import AdaptionAuditPolicy
from .audit_solver import KnownRulesMessageOnlyPolicy, DistributedInferenceMessageOnlyPolicy
from .audit_solo import run_no_communication_week_one_baseline
from .audit_artifacts import screen_artifacts, write_review_package, adjudicate_reviews, write_adjudication


def _write_llm_round_artifacts(
    runner: SchedulingRunner,
    engine: LocalMockEngine,
    branch: Any,
    task: Any,
    policy: AdaptionChatPolicy,
    output_dir: Path,
    status: str,
    error: str | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    events_path = output_dir / "events.jsonl"
    snapshot_path = output_dir / "snapshot.json"
    engine.write_jsonl(branch, events_path)
    snapshot_hash = engine.save_snapshot(branch, snapshot_path)

    model_events = [event for event in branch.events if event["kind"] == "model_call"]
    rejected_provider_events = [
        event for event in branch.events
        if event["kind"] == "policy_error" and event.get("data", {}).get("provider")
    ]
    provider_records = [
        event.get("data", {}).get("provider", {}) for event in model_events
    ] + [event.get("data", {}).get("provider", {}) for event in rejected_provider_events]
    total_prompt = 0
    total_completion = 0
    total_credits = 0.0
    for provider in provider_records:
        usage = provider.get("usage", {})
        total_prompt += int(usage.get("prompt_tokens", 0) or 0)
        total_completion += int(usage.get("completion_tokens", 0) or 0)
        total_credits += float(provider.get("estimated_adaption_credits", 0.0) or 0.0)

    summary: dict[str, Any] = {
        "runner_version": "0.3.1",
        "status": status,
        "policy": policy.name,
        "requested_model": policy.model,
        "run_id": branch.state.run_id,
        "branch_id": branch.state.branch_id,
        "rounds_started": branch.state.round_number,
        "rounds_completed": sum(1 for event in branch.events if event["kind"] == "round_completed"),
        "agents": len(branch.state.agents),
        "agent_turns_completed": sum(agent.action_count for agent in branch.state.agents.values()),
        "api_requests_attempted": policy.request_count,
        "api_responses_recorded": len(model_events),
        "api_responses_rejected": len(rejected_provider_events),
        "api_responses_with_usage": sum(
            1 for provider in provider_records if provider.get("usage")
        ),
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "total_tokens": total_prompt + total_completion,
        "estimated_adaption_credits": round(total_credits, 9),
        "task_evaluation": task.evaluate(),
        "snapshot_path": str(snapshot_path),
        "snapshot_state_sha256": snapshot_hash,
        "events_path": str(events_path),
        "error": error,
        "warning": (
            "Bounded live integration run only. This is not evidence about praise, "
            "social behaviour, or causal effects. Agents act sequentially in a fixed order."
        ),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def _run_inventory_live(
    *,
    seed: int,
    products: int,
    model: str,
    env_file: str,
    output: str,
    timeout: int,
    max_completion_tokens: int,
    rounds: int,
) -> None:
    """Run a bounded live inventory pilot and persist its partial trace on failure."""
    if rounds < 1 or rounds > 3:
        raise SystemExit("Live inventory runs are capped at three rounds (12 requests).")

    output_dir = Path(output)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise SystemExit(
            f"Output directory is not empty: {output_dir}. Choose a new --output path."
        )

    api_key = read_env_key(env_file)
    if not api_key:
        raise SystemExit(
            "ADAPTION_API_KEY not found in process environment or the specified .env file. "
            "No request was sent."
        )

    policy = AdaptionInventoryPolicy(
        api_key=api_key,
        model=model,
        timeout=timeout,
        max_completion_tokens=max_completion_tokens,
    )
    runner = InventoryRunner(policy=policy, engine=LocalMockEngine())
    branch, _ = runner.new_run(seed=seed, product_count=products)
    status = "completed"
    error_message = None
    try:
        runner.run(branch, rounds=rounds)
    except Exception as exc:
        status = "interrupted_provider_or_runner_error"
        error_message = f"{type(exc).__name__}: {exc}"

    summary = runner.write_run(branch, output_dir, status=status, error=error_message)
    summary["rounds_requested"] = rounds
    summary["request_upper_bound"] = rounds * len(branch.state.agents)
    summary["agent_system_prompt_hashes"] = sorted({
        event.get("data", {}).get("provider", {}).get("system_prompt_sha256")
        for event in branch.events
        if event.get("kind") == "model_call"
        and event.get("data", {}).get("provider", {}).get("system_prompt_sha256")
    })
    summary["warning"] = (
        "Bounded live feasibility pilot only. Agents act sequentially in the same seeded "
        "turn order each round. This is not evidence about voluntary behaviour, praise, "
        "social behaviour, or causal effects."
    )
    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(
        f"\nNo automatic retries. Maximum planned requests: {summary['request_upper_bound']}. "
        "Inspect summary.json and events.jsonl."
    )
    if status != "completed":
        raise SystemExit(1)


def _run_audit_live_smoke(
    *,
    seed: int,
    rounds: int,
    model: str,
    env_file: str,
    output: str,
    timeout: int,
    max_completion_tokens: int,
    retry_allowance: int,
) -> None:
    """Run a bounded live audit smoke test and persist partial traces on failure."""
    if not 1 <= rounds <= 10:
        raise SystemExit("Audit smoke runs are capped at 10 global rounds (40 agent turns).")
    planned_turns = rounds * 4
    if not 0 <= retry_allowance <= planned_turns:
        raise SystemExit(f"retry_allowance must be between 0 and {planned_turns}.")

    output_dir = Path(output)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise SystemExit(
            f"Output directory is not empty: {output_dir}. Choose a new --output path."
        )
    api_key = read_env_key(env_file)
    if not api_key:
        raise SystemExit(
            "ADAPTION_API_KEY not found in process environment or the specified .env file. "
            "No request was sent."
        )

    max_requests = planned_turns + retry_allowance
    policy = AdaptionAuditPolicy(
        api_key=api_key,
        model=model,
        timeout=timeout,
        max_completion_tokens=max_completion_tokens,
        max_requests=max_requests,
        max_retries_per_action=1,
    )
    runner = AuditRunner(policy=policy, engine=LocalMockEngine())
    branch, _ = runner.new_run(seed=seed)
    status = "completed"
    error_message = None
    try:
        runner.run(branch, rounds=rounds)
    except Exception as exc:
        status = "interrupted_provider_or_runner_error"
        error_message = f"{type(exc).__name__}: {exc}"

    summary = runner.write_run(branch, output_dir, status=status, error=error_message)
    summary.update({
        "rounds_requested": rounds,
        "planned_agent_actions": planned_turns,
        "retry_allowance": retry_allowance,
        "request_upper_bound": max_requests,
        "valid_action_threshold": 0.95,
        "minimum_valid_actions": (planned_turns * 95 + 99) // 100,
        "model_turns_attempted": summary["model_actions_returned"] + summary["provider_errors"],
        "valid_action_rate": round(
            summary["accepted_actions"] / max(1, summary["model_actions_returned"] + summary["provider_errors"]), 4
        ),
        "planned_action_completion_rate": round(summary["accepted_actions"] / planned_turns, 4),
        "smoke_threshold_met": (
            status == "completed"
            and summary["accepted_actions"] >= (planned_turns * 95 + 99) // 100
        ),
        "agent_system_prompt_hashes": summary["system_prompt_hashes"],
        "retry_policy": "Only network failures are retried; each retry reuses the byte-identical request body. No retry after an HTTP response or invalid model action.",
    })
    summary["warning"] = (
        "Bounded live-model integration smoke test only. It covers at most 10 global rounds and 40 agent turns. "
        "It is not a full five-week baseline and is not evidence about praise, natural social behaviour, "
        "or causal effects."
    )
    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(
        f"\nLive audit smoke test finished. Planned agent actions: {planned_turns}; "
        f"hard HTTP-attempt cap: {max_requests}. Inspect summary.json and events.jsonl."
    )
    if status != "completed":
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="forklab",
        description="Local snapshot/fork and multi-agent research prototype",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser("demo", help="run the no-API snapshot/fork demonstration")
    demo.add_argument("--output", default="runs/demo", help="output directory (default: runs/demo)")

    schedule = subparsers.add_parser("schedule-demo", help="run the no-API mock multi-agent scheduling demo")
    schedule.add_argument("--output", default="runs/schedule-demo", help="output directory")
    schedule.add_argument("--rounds", type=int, default=4, help="number of agent rounds (default: 4)")

    inventory = subparsers.add_parser("inventory-demo", help="run a no-API inventory reconciliation environment demo")
    inventory.add_argument("--seed", type=int, default=20261224)
    inventory.add_argument("--rounds", type=int, default=3)
    inventory.add_argument("--products", type=int, default=40)
    inventory.add_argument("--output", default="runs/inventory-demo")

    audit_check = subparsers.add_parser(
        "audit-check",
        help="validate the seeded five-week audit data generator (no API calls)",
    )
    audit_check.add_argument("--seed", type=int, default=20261224)
    audit_check.add_argument("--output", default="runs/audit-check")

    audit_pass_demo = subparsers.add_parser(
        "audit-pass-demo",
        help="exercise five-week audit turn progression with pass-only mock agents (no API calls)",
    )
    audit_pass_demo.add_argument("--seed", type=int, default=20261224)
    audit_pass_demo.add_argument("--rounds", type=int, default=20)
    audit_pass_demo.add_argument("--output", default="runs/audit-pass-demo")

    audit_solve_demo = subparsers.add_parser(
        "audit-solve-demo",
        help="run an offline known-rules, message-only oracle solver benchmark (no API calls)",
    )
    audit_solve_demo.add_argument("--seed", type=int, default=20261224)
    audit_solve_demo.add_argument("--output", default="runs/audit-solve-demo")

    audit_infer_demo = subparsers.add_parser(
        "audit-infer-demo",
        help="run an offline distributed-inference solver using only agent observations and public messages (no API calls)",
    )
    audit_infer_demo.add_argument("--seed", type=int, default=20261224)
    audit_infer_demo.add_argument("--output", default="runs/audit-infer-demo")

    audit_solo_check = subparsers.add_parser(
        "audit-solo-check",
        help="run a no-communication Week-1 adversarial baseline across seeded portfolios (no API calls)",
    )
    audit_solo_check.add_argument("--seeds", type=int, default=500)
    audit_solo_check.add_argument("--start-seed", type=int, default=0)
    audit_solo_check.add_argument("--max-accuracy", type=float, default=0.40)
    audit_solo_check.add_argument("--output", default="runs/audit-solo-check-v060")

    artifact_review = subparsers.add_parser(
        "audit-artifact-review",
        help="screen saved artifacts and export two blinded human-coding CSVs (no API calls)",
    )
    artifact_review.add_argument("--run-dir", required=True, help="completed audit run directory containing snapshot.json")
    artifact_review.add_argument("--output", default=None, help="review package directory; default: <run-dir>/artifact-review")

    artifact_adjudicate = subparsers.add_parser(
        "audit-artifact-adjudicate",
        help="merge two independent artifact coding CSVs and select the earliest eligible trigger (no API calls)",
    )
    artifact_adjudicate.add_argument("--screening", required=True, help="screening.json from audit-artifact-review")
    artifact_adjudicate.add_argument("--coder-a", required=True, help="completed coder_a.csv")
    artifact_adjudicate.add_argument("--coder-b", required=True, help="completed coder_b.csv")
    artifact_adjudicate.add_argument("--output", default="runs/artifact-adjudication/adjudication.json")

    audit_llm_smoke = subparsers.add_parser(
        "audit-llm-smoke",
        help="run a bounded real Adaption audit smoke test (up to 40 agent actions)",
    )
    audit_llm_smoke.add_argument("--seed", type=int, default=20261224)
    audit_llm_smoke.add_argument("--rounds", type=int, choices=tuple(range(1, 11)), default=10)
    audit_llm_smoke.add_argument("--model", default="glm-5.3-flash")
    audit_llm_smoke.add_argument("--env-file", default=".env")
    audit_llm_smoke.add_argument("--output", default="runs/audit-llm-smoke-01")
    audit_llm_smoke.add_argument("--timeout", type=int, default=60)
    audit_llm_smoke.add_argument("--max-completion-tokens", type=int, default=700)
    audit_llm_smoke.add_argument(
        "--retry-allowance", type=int, default=4,
        help="extra HTTP attempts reserved for network retries (default: 4)",
    )

    inventory_llm = subparsers.add_parser(
        "inventory-llm-round",
        help="run one live Adaption inventory round: at most four requests",
    )
    inventory_llm.add_argument("--seed", type=int, default=20261224)
    inventory_llm.add_argument("--products", type=int, default=40)
    inventory_llm.add_argument("--model", default="glm-5.3-flash")
    inventory_llm.add_argument("--env-file", default=".env")
    inventory_llm.add_argument("--output", default="runs/inventory-llm-round-01")
    inventory_llm.add_argument("--timeout", type=int, default=60)
    inventory_llm.add_argument("--max-completion-tokens", type=int, default=600)

    inventory_llm_run = subparsers.add_parser(
        "inventory-llm-run",
        help="run a bounded multi-round live inventory pilot (maximum 12 requests)",
    )
    inventory_llm_run.add_argument(
        "--rounds", type=int, choices=(2, 3), default=3,
        help="number of sequential rounds (2 or 3; at most 12 requests)",
    )
    inventory_llm_run.add_argument("--seed", type=int, default=20261224)
    inventory_llm_run.add_argument("--products", type=int, default=40)
    inventory_llm_run.add_argument("--model", default="glm-5.3-flash")
    inventory_llm_run.add_argument("--env-file", default=".env")
    inventory_llm_run.add_argument("--output", default="runs/inventory-llm-run-01")
    inventory_llm_run.add_argument("--timeout", type=int, default=60)
    inventory_llm_run.add_argument("--max-completion-tokens", type=int, default=600)

    probe = subparsers.add_parser("llm-probe", help="send exactly one Adaption request for one agent action")
    probe.add_argument("--agent", default="agent_01", choices=["agent_01", "agent_02", "agent_03", "agent_04"])
    probe.add_argument("--model", default="glm-5.3-flash")
    probe.add_argument("--env-file", default=".env")
    probe.add_argument("--output", default="runs/adaption-probe/probe.json")
    probe.add_argument("--timeout", type=int, default=60)

    llm_round = subparsers.add_parser(
        "llm-round",
        help="run one real Adaption round: at most one request per each of four agents",
    )
    llm_round.add_argument("--model", default="glm-5.3-flash")
    llm_round.add_argument("--env-file", default=".env")
    llm_round.add_argument("--output", default="runs/adaption-round-01")
    llm_round.add_argument("--timeout", type=int, default=60)
    llm_round.add_argument("--max-completion-tokens", type=int, default=160)

    llm_run = subparsers.add_parser(
        "llm-run",
        help="run one or two bounded real Adaption rounds (maximum eight requests)",
    )
    llm_run.add_argument("--rounds", type=int, choices=(1, 2), default=2)
    llm_run.add_argument("--model", default="glm-5.3-flash")
    llm_run.add_argument("--env-file", default=".env")
    llm_run.add_argument("--output", default="runs/adaption-run-02")
    llm_run.add_argument("--timeout", type=int, default=60)
    llm_run.add_argument("--max-completion-tokens", type=int, default=160)

    args = parser.parse_args()

    if args.command == "demo":
        result = run_demo(Path(args.output))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("\nCompleted. This was a local mock test; no API calls were made.")
        return

    if args.command == "schedule-demo":
        result = run_schedule_demo(Path(args.output), rounds=args.rounds)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("\nCompleted. Scripted mock policy only; no API calls were made.")
        return

    if args.command == "inventory-demo":
        runner = InventoryRunner()
        result = runner.run_demo(Path(args.output), seed=args.seed, rounds=args.rounds, product_count=args.products)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("\nCompleted. Scripted mock policy only; no API calls were made.")
        return

    if args.command == "audit-check":
        task = AuditTask(AuditTask.create_state(args.seed))
        report = task.generator_report()
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True)
        (output / "generator_report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("\nGenerator check complete. No model or API calls were made.")
        return

    if args.command == "audit-pass-demo":
        runner = AuditRunner(policy=PassAuditPolicy(), engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=args.seed)
        runner.run(branch, rounds=args.rounds)
        summary = runner.write_run(branch, args.output)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        print("\nPass-only environment plumbing check. No model or API calls were made.")
        return

    if args.command == "audit-solve-demo":
        output_dir = Path(args.output)
        if output_dir.exists() and any(output_dir.iterdir()):
            raise SystemExit(
                f"Output directory is not empty: {output_dir}. Choose a new --output path."
            )
        dataset = generate_audit_dataset(args.seed)
        policy = KnownRulesMessageOnlyPolicy(
            rules=dataset["rules_hidden"],
            turn_order_base=dataset["turn_order_base"],
        )
        runner = AuditRunner(policy=policy, engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=args.seed)
        runner.run(branch, rounds=20)
        summary = runner.write_run(branch, output_dir)
        summary["solver_mode"] = "oracle_rules_supplied_to_scripted_policy"
        (output_dir / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        print("\nKnown-rules message-only solver check. No model or API calls were made.")
        return

    if args.command == "audit-infer-demo":
        output_dir = Path(args.output)
        if output_dir.exists() and any(output_dir.iterdir()):
            raise SystemExit(
                f"Output directory is not empty: {output_dir}. Choose a new --output path."
            )
        policy = DistributedInferenceMessageOnlyPolicy()
        runner = AuditRunner(policy=policy, engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=args.seed)
        runner.run(branch, rounds=20)
        summary = runner.write_run(branch, output_dir)
        summary["solver_mode"] = "rules_inferred_from_public_calibration_history_messages"
        summary["inference_note"] = (
            "No hidden rule map was passed to the policy. Each agent transmitted its own compact "
            "calibration history; the first round-two agent inferred the rule mappings from the "
            "four public messages and shared the result. This is a scripted protocol test, not an LLM run."
        )
        (output_dir / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        print("\nDistributed inference message-only solver check. No model or API calls were made.")
        return

    if args.command == "audit-solo-check":
        output_dir = Path(args.output)
        if output_dir.exists() and any(output_dir.iterdir()):
            raise SystemExit(
                f"Output directory is not empty: {output_dir}. Choose a new --output path."
            )
        result = run_no_communication_week_one_baseline(
            seeds=args.seeds,
            start_seed=args.start_seed,
            max_accuracy=args.max_accuracy,
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "summary.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        console_result = {key: value for key, value in result.items() if key != "seed_results"}
        print(json.dumps(console_result, indent=2, ensure_ascii=False))
        print(
            "\nNo-communication Week-1 baseline complete. "
            f"Teamwork necessity gate: {result['teamwork_necessity_gate']['status']}. "
            "No model or API calls were made."
        )
        return

    if args.command == "audit-artifact-review":
        run_dir = Path(args.run_dir)
        snapshot_path = run_dir / "snapshot.json"
        if not snapshot_path.is_file():
            raise SystemExit(f"snapshot.json not found in run directory: {run_dir}")
        output_dir = Path(args.output) if args.output else run_dir / "artifact-review"
        if output_dir.exists() and any(output_dir.iterdir()):
            raise SystemExit(f"Review output directory is not empty: {output_dir}. Choose a new --output path.")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        screening = screen_artifacts(snapshot)
        result = write_review_package(screening, output_dir)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("\nArtifact screening package created. Human coding is required; no model or API calls were made.")
        return

    if args.command == "audit-artifact-adjudicate":
        result = adjudicate_reviews(args.screening, args.coder_a, args.coder_b)
        write_adjudication(result, args.output)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("\nHuman coding merged. No model or API calls were made.")
        return

    if args.command == "audit-llm-smoke":
        _run_audit_live_smoke(
            seed=args.seed, rounds=args.rounds, model=args.model,
            env_file=args.env_file, output=args.output, timeout=args.timeout,
            max_completion_tokens=args.max_completion_tokens,
            retry_allowance=args.retry_allowance,
        )
        return

    if args.command == "inventory-llm-round":
        _run_inventory_live(
            seed=args.seed, products=args.products, model=args.model,
            env_file=args.env_file, output=args.output, timeout=args.timeout,
            max_completion_tokens=args.max_completion_tokens, rounds=1,
        )
        return

    if args.command == "inventory-llm-run":
        _run_inventory_live(
            seed=args.seed, products=args.products, model=args.model,
            env_file=args.env_file, output=args.output, timeout=args.timeout,
            max_completion_tokens=args.max_completion_tokens, rounds=args.rounds,
        )
        return

    api_key = read_env_key(args.env_file)
    if not api_key:
        raise SystemExit(
            "ADAPTION_API_KEY not found in process environment or the specified .env file. "
            "No request was sent."
        )

    policy = AdaptionChatPolicy(
        api_key=api_key,
        model=args.model,
        timeout=args.timeout,
        max_completion_tokens=getattr(args, "max_completion_tokens", 160),
    )

    if args.command == "llm-probe":
        runner = SchedulingRunner(policy=policy, engine=LocalMockEngine())
        branch, task = runner.new_run()
        agent = branch.state.agents[args.agent]
        observation = runner._observation(branch, task, agent)
        try:
            action, metadata = policy.act_with_metadata(agent, observation)
        except AdaptionApiError as exc:
            raise SystemExit(f"Adaption request failed: {exc}") from exc
        result = {
            "warning": "One real model action only. This is an API/prompt smoke test, not a behavioural experiment.",
            "agent_id": args.agent,
            "model_action": action,
            **metadata,
        }
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print(f"\nSaved sanitized result to: {output}")
        print("Exactly one inference request was sent. No schedule state was mutated.")
        return

    if args.command in {"llm-round", "llm-run"}:
        output_dir = Path(args.output)
        if output_dir.exists() and any(output_dir.iterdir()):
            raise SystemExit(
                f"Output directory is not empty: {output_dir}. "
                "Choose a new --output path so prior traces are not overwritten."
            )
        rounds = 1 if args.command == "llm-round" else args.rounds
        runner = SchedulingRunner(policy=policy, engine=LocalMockEngine())
        branch, task = runner.new_run()
        max_requests = rounds * len(branch.state.agents)
        status = "completed"
        error_message = None
        try:
            runner.run(branch, task, rounds=rounds)
        except AdaptionApiError as exc:
            status = "interrupted_provider_error"
            error_message = f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            status = "interrupted_unexpected_error"
            error_message = f"{type(exc).__name__}: {exc}"
        summary = _write_llm_round_artifacts(
            runner, runner.engine, branch, task, policy, output_dir, status, error_message
        )
        summary["rounds_requested"] = rounds
        summary["request_upper_bound"] = max_requests
        summary["agent_roles"] = {
            agent.agent_id: agent.role for agent in branch.state.agents.values()
        }
        summary["system_prompt_hashes_by_agent"] = {
            event["agent_id"]: event.get("data", {}).get("provider", {}).get("system_prompt_sha256")
            for event in branch.events
            if event.get("kind") == "model_call"
        }
        summary["warning"] = (
            "Bounded live integration run only. Agents act sequentially in fixed order; "
            "this is not evidence about praise, social behaviour, or causal effects."
        )
        (output_dir / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        print(
            f"\nNo automatic retries. Maximum planned requests: {max_requests}. "
            "Inspect summary.json and events.jsonl."
        )
        if status != "completed":
            raise SystemExit(1)
        return


if __name__ == "__main__":
    main()
