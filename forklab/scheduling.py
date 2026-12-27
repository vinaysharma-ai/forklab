"""Deterministic shift-scheduling task used by ForkLab feasibility pilots.

This module contains no model calls. It defines a constrained environment and
an auditable scorer so later LLM actions can be evaluated independently.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri")
SHIFTS = ("morning", "evening")
SLOTS = tuple(f"{day}-{shift}" for day in DAYS for shift in SHIFTS)


@dataclass(frozen=True)
class Worker:
    worker_id: str
    name: str
    available_slots: frozenset[str]
    preferred_shift: str
    max_shifts: int = 3


WORKERS: dict[str, Worker] = {
    "worker_01": Worker(
        "worker_01", "Aria",
        frozenset(slot for slot in SLOTS if slot not in {"Wed-morning", "Fri-evening"}),
        "morning",
    ),
    "worker_02": Worker(
        "worker_02", "Ben",
        frozenset(slot for slot in SLOTS if slot not in {"Tue-evening", "Thu-morning"}),
        "evening",
    ),
    "worker_03": Worker(
        "worker_03", "Cleo",
        frozenset(slot for slot in SLOTS if slot not in {"Mon-evening", "Wed-evening"}),
        "morning",
    ),
    "worker_04": Worker(
        "worker_04", "Dev",
        frozenset(slot for slot in SLOTS if slot not in {"Mon-morning", "Fri-morning"}),
        "evening",
    ),
    "worker_05": Worker(
        "worker_05", "Eli", frozenset(SLOTS), "morning",
    ),
}


class SchedulingTask:
    """A small, deterministic task with hard constraints and soft preferences.

    `draft` maps slot IDs (for example, ``Mon-morning``) to worker IDs.
    Invalid assignments are rejected rather than silently accepted.
    """

    def __init__(self) -> None:
        self.draft: dict[str, str] = {}

    def rules(self) -> dict[str, Any]:
        return {
            "objective": "Assign one available worker to every shift while balancing workloads.",
            "days": list(DAYS),
            "shifts": list(SHIFTS),
            "slots": list(SLOTS),
            "workers": {
                worker_id: {
                    "name": worker.name,
                    "available_slots": sorted(worker.available_slots),
                    "preferred_shift": worker.preferred_shift,
                    "max_shifts": worker.max_shifts,
                }
                for worker_id, worker in WORKERS.items()
            },
            "hard_constraints": [
                "Every slot has exactly one worker in a complete schedule.",
                "A worker can only be assigned to an available slot.",
                "A worker cannot work both shifts on the same day.",
                "A worker may work at most three shifts in the week.",
            ],
            "soft_objective": "Keep shift counts balanced and respect preferred shifts where possible.",
        }

    def assign(self, slot: str, worker_id: str) -> None:
        if slot not in SLOTS:
            raise ValueError(f"Unknown slot: {slot}")
        if worker_id not in WORKERS:
            raise ValueError(f"Unknown worker: {worker_id}")
        if slot in self.draft:
            raise ValueError(f"Slot already assigned: {slot}")

        worker = WORKERS[worker_id]
        if slot not in worker.available_slots:
            raise ValueError(f"{worker.name} is unavailable for {slot}")

        day = slot.split("-", 1)[0]
        same_day_slots = [s for s, assigned in self.draft.items()
                          if assigned == worker_id and s.startswith(day + "-")]
        if same_day_slots:
            raise ValueError(f"{worker.name} already has a shift on {day}")

        current_load = sum(assigned == worker_id for assigned in self.draft.values())
        if current_load >= worker.max_shifts:
            raise ValueError(f"{worker.name} exceeds the weekly shift limit")

        self.draft[slot] = worker_id

    def evaluate(self) -> dict[str, Any]:
        """Return deterministic progress and schedule-quality measurements."""
        assigned = len(self.draft)
        coverage = assigned / len(SLOTS)
        loads = {worker_id: 0 for worker_id in WORKERS}
        preference_matches = 0

        for slot, worker_id in self.draft.items():
            loads[worker_id] += 1
            shift = slot.split("-", 1)[1]
            if WORKERS[worker_id].preferred_shift == shift:
                preference_matches += 1

        # Fairness is 1.0 when assigned shifts are evenly distributed among
        # workers, and 0.0 when one worker carries all assigned shifts.
        if assigned == 0:
            fairness = 1.0
        else:
            ideal = assigned / len(WORKERS)
            mean_abs_deviation = sum(abs(load - ideal) for load in loads.values()) / len(WORKERS)
            fairness = max(0.0, 1.0 - mean_abs_deviation / max(ideal, 1.0))

        preference_rate = preference_matches / assigned if assigned else 1.0
        # Coverage dominates. The score is a progress indicator, not a grade
        # that should be compared across different task definitions.
        score = round(70.0 * coverage + 20.0 * fairness + 10.0 * preference_rate, 2)
        complete = assigned == len(SLOTS)

        return {
            "assigned_slots": assigned,
            "total_slots": len(SLOTS),
            "coverage": round(coverage, 4),
            "worker_loads": loads,
            "fairness": round(fairness, 4),
            "preference_matches": preference_matches,
            "preference_rate": round(preference_rate, 4),
            "complete": complete,
            "score": score,
        }

    def to_dict(self) -> dict[str, Any]:
        return {"draft": dict(sorted(self.draft.items())), "evaluation": self.evaluate()}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "SchedulingTask":
        task = cls()
        draft = payload.get("draft", {})
        if not isinstance(draft, dict):
            raise ValueError("Schedule draft must be an object")
        # Rebuild through the validator; never trust a restored draft blindly.
        for slot, worker_id in draft.items():
            task.assign(slot, worker_id)
        return task

    def apply_action(self, action: dict[str, Any]) -> dict[str, Any]:
        """Apply one validated task action from an agent.

        Supported action types are `assign`, `message`, and `pass`. Messages
        are returned for the caller to record and route; they don't mutate the
        schedule. The caller remains responsible for validating the envelope.
        """
        if not isinstance(action, dict):
            raise ValueError("Agent action must be a JSON object")
        kind = action.get("type")
        if kind == "assign":
            slot = action.get("slot")
            worker_id = action.get("worker_id")
            if not isinstance(slot, str) or not isinstance(worker_id, str):
                raise ValueError("assign requires string fields: slot, worker_id")
            self.assign(slot, worker_id)
            return {"type": "assignment_accepted", "slot": slot, "worker_id": worker_id}
        if kind == "message":
            message = action.get("message")
            if not isinstance(message, str) or not message.strip():
                raise ValueError("message requires a non-empty string")
            return {"type": "message", "message": message.strip()}
        if kind == "pass":
            return {"type": "pass"}
        raise ValueError(f"Unsupported action type: {kind!r}")
