from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class AgentState:
    agent_id: str
    name: str
    goal: str
    role: str = "member"
    private_notes: list[str] = field(default_factory=list)
    inbox: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    action_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "AgentState":
        # Snapshots created before role metadata was introduced remain readable.
        payload = dict(value)
        payload.setdefault("role", "member")
        return cls(**payload)


@dataclass
class WorldState:
    run_id: str
    branch_id: str
    round_number: int
    agents: dict[str, AgentState]
    shared_messages: list[dict[str, Any]] = field(default_factory=list)
    schedule: dict[str, Any] = field(default_factory=dict)
    task_state: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "branch_id": self.branch_id,
            "round_number": self.round_number,
            "agents": {key: agent.to_dict() for key, agent in self.agents.items()},
            "shared_messages": self.shared_messages,
            "schedule": self.schedule,
            "task_state": self.task_state,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "WorldState":
        return cls(
            run_id=value["run_id"],
            branch_id=value["branch_id"],
            round_number=value["round_number"],
            agents={key: AgentState.from_dict(agent) for key, agent in value["agents"].items()},
            shared_messages=value.get("shared_messages", []),
            schedule=value.get("schedule", {}),
            task_state=value.get("task_state", {}),
            metadata=value.get("metadata", {}),
        )
