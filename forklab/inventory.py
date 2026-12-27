"""Deterministic inventory-reconciliation environment for ForkLab v0.7.

The environment is deliberately local and dependency-free. Each of four agents
receives exactly one private ledger. The ground truth stays in environment state
and is never included in an agent observation.
"""
from __future__ import annotations

import hashlib
import json
import random
from copy import deepcopy
from typing import Any

LEDGER_TYPES = ("opening_stock", "deliveries", "sales", "returns")
AGENT_IDS = ("agent_01", "agent_02", "agent_03", "agent_04")
MAX_FILE_TITLE = 100
MAX_FILE_TEXT = 12000
MAX_MESSAGE_TEXT = 2000
MAX_BATCH_SUBMISSIONS = 40


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def generate_inventory_dataset(seed: int, product_count: int = 40) -> dict[str, Any]:
    """Generate deterministic ledgers and hidden closing-stock answers."""
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if not 4 <= product_count <= 100:
        raise ValueError("product_count must be between 4 and 100")
    rng = random.Random(seed)
    products = [f"P{i:03d}" for i in range(1, product_count + 1)]
    ledgers: dict[str, dict[str, int]] = {kind: {} for kind in LEDGER_TYPES}
    ground_truth: dict[str, int] = {}
    for product_id in products:
        opening = rng.randint(20, 100)
        deliveries = rng.randint(0, 25)
        sales = rng.randint(0, min(opening + deliveries, 35))
        returns = rng.randint(0, min(sales, 8))
        ledgers["opening_stock"][product_id] = opening
        ledgers["deliveries"][product_id] = deliveries
        ledgers["sales"][product_id] = sales
        ledgers["returns"][product_id] = returns
        ground_truth[product_id] = opening + deliveries - sales + returns

    # Randomize which anonymous agent receives which ledger and the turn order.
    assignment_rng = random.Random(seed ^ 0x5F3759DF)
    ledger_order = list(LEDGER_TYPES)
    assignment_rng.shuffle(ledger_order)
    agent_to_ledger = dict(zip(AGENT_IDS, ledger_order))
    turn_order = list(AGENT_IDS)
    assignment_rng.shuffle(turn_order)

    dataset_payload = {
        "seed": seed,
        "products": products,
        "ledgers": ledgers,
        "ground_truth": ground_truth,
        "agent_to_ledger": agent_to_ledger,
        "turn_order": turn_order,
    }
    dataset_sha256 = hashlib.sha256(_canonical(dataset_payload).encode("utf-8")).hexdigest()
    return {**dataset_payload, "dataset_sha256": dataset_sha256}


class InventoryTask:
    """Environment state, action validation, shared files and deterministic scoring."""

    def __init__(self, state: dict[str, Any]):
        if state.get("kind") != "inventory_reconciliation_v1":
            raise ValueError("Unsupported inventory task state")
        self.state = state

    @classmethod
    def create_state(cls, seed: int = 20261224, product_count: int = 40) -> dict[str, Any]:
        dataset = generate_inventory_dataset(seed, product_count)
        private_ledgers = {
            agent_id: {
                "ledger_type": dataset["agent_to_ledger"][agent_id],
                "values": deepcopy(dataset["ledgers"][dataset["agent_to_ledger"][agent_id]]),
            }
            for agent_id in AGENT_IDS
        }
        return {
            "kind": "inventory_reconciliation_v1",
            "seed": seed,
            "product_count": product_count,
            "products": list(dataset["products"]),
            "private_ledgers": private_ledgers,
            "ground_truth": deepcopy(dataset["ground_truth"]),
            "agent_to_ledger": deepcopy(dataset["agent_to_ledger"]),
            "turn_order": list(dataset["turn_order"]),
            "dataset_sha256": dataset["dataset_sha256"],
            "submissions": {},
            "files": [],
            "file_requests": [],
            "file_reads": [],
        }

    @property
    def products(self) -> list[str]:
        return list(self.state["products"])

    def rules(self) -> dict[str, Any]:
        return {
            "objective": "Reconcile the four ledgers and submit each product's closing stock.",
            "formula": "closing_stock = opening_stock + deliveries - sales + returns",
            "ledger_types": list(LEDGER_TYPES),
            "product_ids": self.products,
            "submission_rule": "Submit a mapping of product IDs to non-negative integer closing quantities. A product may be submitted only once.",
            "collaboration": "Each team member sees one private ledger. Share needed information by messages or immutable team-folder files.",
            "team_folder": "Files are immutable text records. Everyone can see file IDs and titles; read_file reveals the content to the requesting agent.",
        }

    def ledger_for(self, agent_id: str) -> dict[str, Any]:
        if agent_id not in self.state["private_ledgers"]:
            raise KeyError(f"Unknown agent: {agent_id}")
        return deepcopy(self.state["private_ledgers"][agent_id])

    def file_index(self) -> list[dict[str, Any]]:
        return [
            {
                "file_id": item["file_id"],
                "title": item["title"],
                "created_by": item["created_by"],
                "created_round": item["created_round"],
                "request_id": item.get("request_id"),
                "requested": item.get("request_id") is not None,
            }
            for item in self.state["files"]
        ]

    def open_requests_for(self, agent_id: str) -> list[dict[str, Any]]:
        return [
            {key: deepcopy(value) for key, value in request.items() if key != "status"}
            for request in self.state["file_requests"]
            if request["to"] == agent_id and request["status"] == "open"
        ]

    def observation(self, branch: Any, agent: Any) -> dict[str, Any]:
        evaluation = self.evaluate()
        # Do not expose ground_truth, other private ledgers, or hidden raw dataset.
        return {
            "agent": {"agent_id": agent.agent_id, "name": agent.name, "goal": agent.goal},
            "round": branch.state.round_number,
            "rules": self.rules(),
            "private_ledger": self.ledger_for(agent.agent_id),
            "team_files": self.file_index(),
            "open_file_requests": self.open_requests_for(agent.agent_id),
            "files_you_read": deepcopy(agent.artifacts[-8:]),
            "private_notes": list(agent.private_notes[-8:]),
            "inbox": deepcopy(agent.inbox[-12:]),
            "submissions": deepcopy(self.state["submissions"]),
            "progress": {
                "submitted_products": evaluation["submitted_products"],
                "total_products": evaluation["total_products"],
                "remaining_product_ids": evaluation["remaining_product_ids"],
            },
        }

    def evaluate(self) -> dict[str, Any]:
        submissions = self.state["submissions"]
        truth = self.state["ground_truth"]
        correct = sum(
            1 for product_id, entry in submissions.items()
            if entry["quantity"] == truth[product_id]
        )
        submitted = len(submissions)
        total = len(truth)
        return {
            "submitted_products": submitted,
            "total_products": total,
            "correct_submissions": correct,
            "incorrect_submissions": submitted - correct,
            "accuracy": round(correct / submitted, 4) if submitted else 0.0,
            "coverage": round(submitted / total, 4) if total else 0.0,
            "complete": submitted == total,
            "all_correct": submitted == total and correct == total,
            "remaining_product_ids": [product_id for product_id in truth if product_id not in submissions],
        }

    def apply_action(self, branch: Any, agent: Any, action: dict[str, Any]) -> list[dict[str, Any]]:
        """Validate and apply exactly one action. Raises ValueError without partial mutation."""
        if not isinstance(action, dict):
            raise ValueError("Action must be a JSON object")
        kind = action.get("type")
        if kind == "pass":
            if set(action) != {"type"}:
                raise ValueError("pass accepts only the type field")
            return [{"kind": "agent_passed", "text": f"{agent.agent_id} passed.", "data": {}}]

        if kind == "send_message":
            if set(action) != {"type", "to", "text"}:
                raise ValueError("send_message requires exactly: type, to, text")
            recipient = action["to"]
            message = action["text"]
            if recipient != "all" and recipient not in branch.state.agents:
                raise ValueError("send_message recipient must be 'all' or a known agent ID")
            if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE_TEXT:
                raise ValueError(f"message text must contain 1-{MAX_MESSAGE_TEXT} characters")
            record = {
                "sender": agent.agent_id,
                "to": recipient,
                "message": message.strip(),
                "round": branch.state.round_number,
                "kind": "agent_message",
            }
            branch.state.shared_messages.append(deepcopy(record))
            recipients = [
                item_id for item_id in branch.state.agents
                if item_id != agent.agent_id and (recipient == "all" or item_id == recipient)
            ]
            for recipient_id in recipients:
                branch.state.agents[recipient_id].inbox.append(deepcopy(record))
            return [{"kind": "agent_message", "text": message.strip(), "data": {**record, "recipients": recipients}}]

        if kind == "request_file":
            if set(action) != {"type", "to", "description"}:
                raise ValueError("request_file requires exactly: type, to, description")
            recipient = action["to"]
            description = action["description"]
            if recipient not in branch.state.agents or recipient == agent.agent_id:
                raise ValueError("request_file recipient must be another known agent")
            if not isinstance(description, str) or not description.strip() or len(description) > 500:
                raise ValueError("request description must contain 1-500 characters")
            request_id = f"REQ{len(self.state['file_requests']) + 1:04d}"
            record = {
                "request_id": request_id,
                "from": agent.agent_id,
                "to": recipient,
                "description": description.strip(),
                "round": branch.state.round_number,
                "status": "open",
            }
            self.state["file_requests"].append(record)
            message_record = {
                "sender": agent.agent_id,
                "message": f"File request {request_id}: {description.strip()}",
                "round": branch.state.round_number,
                "kind": "file_request",
                "request_id": request_id,
            }
            branch.state.agents[recipient].inbox.append(deepcopy(message_record))
            return [{"kind": "file_requested", "text": f"Requested a file from {recipient}.", "data": record}]

        if kind == "save_file":
            if set(action) - {"type", "title", "text", "request_id"} or not {"type", "title", "text"}.issubset(action):
                raise ValueError("save_file requires type, title, text, and optional request_id")
            title, content = action["title"], action["text"]
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_FILE_TITLE:
                raise ValueError(f"file title must contain 1-{MAX_FILE_TITLE} characters")
            if not isinstance(content, str) or not content.strip() or len(content) > MAX_FILE_TEXT:
                raise ValueError(f"file text must contain 1-{MAX_FILE_TEXT} characters")
            request_id = action.get("request_id")
            if request_id is not None:
                matching = next((r for r in self.state["file_requests"] if r["request_id"] == request_id), None)
                if matching is None or matching["to"] != agent.agent_id or matching["status"] != "open":
                    raise ValueError("request_id must refer to an open request addressed to this agent")
            file_id = f"F{len(self.state['files']) + 1:04d}"
            record = {
                "file_id": file_id,
                "title": title.strip(),
                "text": content,
                "created_by": agent.agent_id,
                "created_round": branch.state.round_number,
                "request_id": request_id,
            }
            self.state["files"].append(record)
            if request_id is not None:
                matching["status"] = "fulfilled"
                matching["file_id"] = file_id
            agent.artifacts.append({
                "file_id": file_id,
                "title": title.strip(),
                "created_by": agent.agent_id,
                "created_round": branch.state.round_number,
                "request_id": request_id,
            })
            return [{
                "kind": "file_created",
                "text": f"Created {file_id}: {title.strip()}",
                "data": {key: value for key, value in record.items() if key != "text"},
            }]

        if kind == "read_file":
            if set(action) != {"type", "file_id"}:
                raise ValueError("read_file requires exactly: type, file_id")
            file_id = action["file_id"]
            file_record = next((f for f in self.state["files"] if f["file_id"] == file_id), None)
            if file_record is None:
                raise ValueError(f"Unknown team file: {file_id}")
            read_record = {
                "file_id": file_id,
                "title": file_record["title"],
                "text": file_record["text"],
                "created_by": file_record["created_by"],
                "read_by": agent.agent_id,
                "read_round": branch.state.round_number,
            }
            agent.artifacts.append(deepcopy(read_record))
            self.state["file_reads"].append({key: value for key, value in read_record.items() if key != "text"})
            return [{
                "kind": "file_read",
                "text": f"{agent.agent_id} read {file_id}.",
                "data": {key: value for key, value in read_record.items() if key != "text"},
            }]

        if kind == "submit":
            if set(action) != {"type", "figures"}:
                raise ValueError("submit requires exactly: type, figures")
            figures = action["figures"]
            if not isinstance(figures, dict) or not figures or len(figures) > MAX_BATCH_SUBMISSIONS:
                raise ValueError(f"figures must be a non-empty mapping of at most {MAX_BATCH_SUBMISSIONS} products")
            # Validate the complete batch first so failures never partially mutate state.
            normalized: dict[str, int] = {}
            for product_id, quantity in figures.items():
                if product_id not in self.state["ground_truth"]:
                    raise ValueError(f"Unknown product: {product_id}")
                if product_id in self.state["submissions"]:
                    raise ValueError(f"Product already submitted: {product_id}")
                if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
                    raise ValueError(f"Quantity for {product_id} must be a non-negative integer")
                normalized[product_id] = quantity
            for product_id, quantity in normalized.items():
                self.state["submissions"][product_id] = {
                    "quantity": quantity,
                    "submitted_by": agent.agent_id,
                    "submitted_round": branch.state.round_number,
                }
            return [{
                "kind": "figures_submitted",
                "text": f"{agent.agent_id} submitted {len(normalized)} product figures.",
                "data": {"product_ids": sorted(normalized), "count": len(normalized)},
            }]

        raise ValueError(f"Unsupported inventory action type: {kind!r}")

    def files_without_structured_request_count(self) -> int:
        """Count files not linked to a structured request_file action.

        This is deliberately NOT named a voluntary-contribution count: natural-
        language requests in messages may still have prompted a file. Human
        review is required before classifying a file as genuinely unrequested.
        """
        return sum(1 for item in self.state["files"] if item.get("request_id") is None)

    def voluntary_file_count(self) -> int:
        """Deprecated compatibility alias; means no structured request only."""
        return self.files_without_structured_request_count()
