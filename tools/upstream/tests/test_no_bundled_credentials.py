"""Bundled provider templates and recorded events must contain no usable credentials."""
from pathlib import Path
import json
import re
import unittest

ROOT = Path(__file__).resolve().parents[3]


class BundledCredentialTests(unittest.TestCase):
    def test_provider_templates_require_the_users_own_key(self):
        text = (ROOT / "vendor/maibot/dashboard/src/routes/config/providerTemplates.ts").read_text("utf-8")
        values = [match[1] for match in re.findall(r"defaultApiKey\s*:\s*(['\"])(.*?)\1", text)]
        self.assertTrue(all(value == "" for value in values),
                        "A bundled provider template contains a credential; values are not printed.")

    def test_recorded_webhook_events_use_an_explicit_synthetic_token(self):
        files = sorted((ROOT / "vendor/astrbot/tests/test_kook/data").glob("*.json"))
        found = 0
        for path in files:
            data = json.loads(path.read_text("utf-8"))
            token = data.get("extra", {}).get("verifyToken")
            if token is not None:
                found += 1
                self.assertTrue(token == "fixture-token-00",
                                "A recorded webhook credential is not explicitly synthetic: " + path.name)
        self.assertGreater(found, 0, "The recorded webhook fixtures were not exercised.")


if __name__ == "__main__":
    unittest.main()
