from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("qpet_upstream_schedule", ROOT / "tools/upstream/set_schedule.py")
schedule = importlib.util.module_from_spec(spec)
spec.loader.exec_module(schedule)


class ScheduleTests(unittest.TestCase):
    def test_local_midnight_crosses_to_previous_utc_weekday(self):
        self.assertEqual(schedule.utc_cron("monday", 11, 17, "Asia/Singapore"), "17 3 * * 1")
        self.assertEqual(schedule.utc_cron("monday", 3, 25, "Asia/Shanghai"), "25 19 * * 0")
        self.assertEqual(schedule.utc_cron("sunday", 0, 0, "Asia/Singapore"), "0 16 * * 6")
        self.assertEqual(schedule.utc_cron("sunday", 23, 59, "UTC"), "59 23 * * 0")

    def test_policy_and_actual_schedule_change_together_or_rollback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            policy = root / "deploy/upstream-policy.json"
            workflow = root / ".github/workflows/upstream.yml"
            policy.parent.mkdir(parents=True)
            workflow.parent.mkdir(parents=True)
            policy.write_text(json.dumps({"schemaVersion": 1, "enabled": True, "autoMerge": True,
                                          "schedule": {"cron": "17 3 * * 1", "timezone": "UTC"}}))
            workflow.write_text("on:\n  schedule:\n    - cron: '17 3 * * 1'\n  workflow_dispatch:\n")
            schedule.configure(root, "friday", 21, 37, "Asia/Singapore", auto_merge=False)
            self.assertIn("'37 13 * * 5'", workflow.read_text())
            self.assertEqual(json.loads(policy.read_text())["schedule"]["cron"], "37 13 * * 5")
            self.assertFalse(json.loads(policy.read_text())["autoMerge"])
            originals = policy.read_bytes(), workflow.read_bytes()
            real_replace = schedule.os.replace
            def fail_workflow(source, target):
                if Path(target) == workflow:
                    raise OSError("simulated workflow write failure")
                return real_replace(source, target)
            with patch.object(schedule.os, "replace", side_effect=fail_workflow), self.assertRaises(OSError):
                schedule.configure(root, "tuesday", 12, 17, "Asia/Singapore")
            self.assertEqual((policy.read_bytes(), workflow.read_bytes()), originals)


if __name__ == "__main__":
    unittest.main()
