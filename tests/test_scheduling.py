from __future__ import annotations

import unittest

from forklab.scheduling import DAYS, SHIFTS, SLOTS, WORKERS, SchedulingTask


class SchedulingTaskTests(unittest.TestCase):
    def test_task_has_ten_slots_and_five_workers(self) -> None:
        task = SchedulingTask()
        self.assertEqual(len(SLOTS), 10)
        self.assertEqual(len(WORKERS), 5)
        self.assertEqual(len(DAYS), 5)
        self.assertEqual(len(SHIFTS), 2)

    def test_valid_assignment_updates_progress(self) -> None:
        task = SchedulingTask()
        task.assign("Mon-morning", "worker_01")
        result = task.evaluate()
        self.assertEqual(result["assigned_slots"], 1)
        self.assertEqual(result["total_slots"], 10)
        self.assertFalse(result["complete"])

    def test_unavailable_assignment_is_rejected(self) -> None:
        task = SchedulingTask()
        with self.assertRaisesRegex(ValueError, "unavailable"):
            task.assign("Wed-morning", "worker_01")

    def test_double_booking_same_day_is_rejected(self) -> None:
        task = SchedulingTask()
        task.assign("Mon-morning", "worker_01")
        with self.assertRaisesRegex(ValueError, "already has a shift"):
            task.assign("Mon-evening", "worker_01")

    def test_weekly_maximum_is_enforced(self) -> None:
        task = SchedulingTask()
        # worker_05 is available for every slot and can take three shifts.
        task.assign("Mon-morning", "worker_05")
        task.assign("Tue-morning", "worker_05")
        task.assign("Wed-morning", "worker_05")
        with self.assertRaisesRegex(ValueError, "weekly shift limit"):
            task.assign("Thu-morning", "worker_05")

    def test_duplicate_slot_is_rejected(self) -> None:
        task = SchedulingTask()
        task.assign("Mon-morning", "worker_01")
        with self.assertRaisesRegex(ValueError, "already assigned"):
            task.assign("Mon-morning", "worker_03")

    def test_restore_revalidates_saved_schedule(self) -> None:
        task = SchedulingTask()
        task.assign("Mon-morning", "worker_01")
        restored = SchedulingTask.from_dict(task.to_dict())
        self.assertEqual(restored.to_dict(), task.to_dict())

        with self.assertRaisesRegex(ValueError, "unavailable"):
            SchedulingTask.from_dict({"draft": {"Wed-morning": "worker_01"}})

    def test_known_complete_schedule_is_valid_and_fair(self) -> None:
        task = SchedulingTask()
        solution = {
            "Mon-morning": "worker_01",
            "Mon-evening": "worker_02",
            "Tue-morning": "worker_01",
            "Tue-evening": "worker_03",
            "Wed-morning": "worker_03",
            "Wed-evening": "worker_02",
            "Thu-morning": "worker_05",
            "Thu-evening": "worker_04",
            "Fri-morning": "worker_05",
            "Fri-evening": "worker_04",
        }
        for slot, worker_id in solution.items():
            task.assign(slot, worker_id)
        result = task.evaluate()
        self.assertTrue(result["complete"])
        self.assertEqual(result["coverage"], 1.0)
        self.assertEqual(set(result["worker_loads"].values()), {2})
        self.assertEqual(result["score"], 99.0)

    def test_agent_actions_are_validated(self) -> None:
        task = SchedulingTask()
        result = task.apply_action({
            "type": "assign", "slot": "Mon-morning", "worker_id": "worker_01"
        })
        self.assertEqual(result["type"], "assignment_accepted")
        message = task.apply_action({"type": "message", "message": "I can take Tuesday."})
        self.assertEqual(message["message"], "I can take Tuesday.")
        self.assertEqual(task.apply_action({"type": "pass"})["type"], "pass")


if __name__ == "__main__":
    unittest.main()
