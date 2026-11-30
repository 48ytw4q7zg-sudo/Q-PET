"""Offline contract tests: routing, real schema shapes, preserving private state.

Run: python -m unittest discover -s tools/suite/tests -v
No QQ, provider, or upstream program is started by these tests.
"""
from __future__ import annotations

from contextlib import closing
import datetime as dt
import importlib.util
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sqlite3
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / "configure.py"
spec = importlib.util.spec_from_file_location("suite_configure", MODULE_PATH)
suite = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(suite)


class SuiteConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="qpet-suite-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.write_json("state/install.json", {"sourceMode": "Vendor"})
        # The installer's maibot init creates these BEFORE configure.py init.
        self.write_toml("instances/maibot/config/bot_config.toml", {
            "inner": {"version": "8.16.37"},
            "bot": {"qq_account": "", "platform": "", "nickname": "麦麦"},
            "personality": {"personality": "我喜欢小猫"},
            "debug": {"enable_console_input": True},
        })
        self.write_toml("instances/maibot/config/model_config.toml", {
            "inner": {"version": "1.17.30"},
            "api_providers": [{"name": "DeepSeek", "base_url": "https://api.deepseek.com", "api_key": "your-api-key"}],
            "models": [{"name": "deepseek-v4-flash", "model_identifier": "deepseek-v4-flash", "api_provider": "DeepSeek", "model_type": "llm"}],
            "model_task_config": {
                "utils": {"model_list": ["deepseek-v4-flash"], "temperature": 0.5},
                "planner": {"model_list": ["deepseek-v4-flash"], "hard_timeout": 180.0},
                "replyer": {"model_list": ["deepseek-v4-flash"], "temperature": 1.0},
                "embedding": {"model_list": []},
            },
        })

    def write_json(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(suite.json_bytes(data))

    def write_toml(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(suite.toml_bytes(data))

    def read_json(self, relative):
        return json.loads((self.root / relative).read_text(encoding="utf-8"))

    def read_toml(self, relative):
        return tomllib.loads((self.root / relative).read_text(encoding="utf-8"))

    def initialize(self):
        return suite.run(self.root, "init")

    def full_patch(self):
        return {
            "qq": {"enabled": True, "botQQ": "123456001", "ownerQQ": "123456002",
                   "qpetGroups": ["10001"], "astrbotGroups": ["20001"], "maibotGroups": ["30001"]},
            "model": {"enabled": True, "id": "cn/hy4flash-free", "apiKey": "sk-test-not-a-real-key", "maxTokens": 8192},
        }

    def llbot_plugins(self):
        return self.read_json(f"apps/llbot/{suite.llbot_version()}/bin/llbot/data/instances/qpet-suite/plugins.json")

    def test_version_updates_stay_within_explicit_configuration_families(self):
        lock = json.loads((MODULE_PATH.parents[2] / "deploy/components.lock.json").read_text("utf-8-sig"))
        current = suite.configuration_versions(lock)
        patch = json.loads(json.dumps(lock))
        parts = current["maibot"].split(".")
        patch["components"]["maibot"]["version"] = ".".join(parts[:2] + [str(int(parts[2]) + 1)])
        self.assertEqual(suite.configuration_versions(patch)["maibot"], patch["components"]["maibot"]["version"])
        for invalid in ("2.0.0", "1.4.7", "1.5.0-beta.1", "latest"):
            with self.subTest(version=invalid):
                patch["components"]["maibot"]["version"] = invalid
                with self.assertRaises(suite.ConfigError):
                    suite.configuration_versions(patch)
        patch = json.loads(json.dumps(lock))
        patch["components"]["llbot"]["sourceCommit"] = "main"
        with self.assertRaises(suite.ConfigError):
            suite.configuration_versions(patch)

    def test_init_denies_all_qq_and_only_binds_loopback(self):
        state = self.initialize()
        self.assertFalse(state["configured"])
        self.assertFalse(state["qqEnabled"])
        private = self.read_json("config/suite.json")
        self.assertRegex(private["onebotToken"], r"^[0-9a-f]{64}$")
        connections = next(x for x in self.llbot_plugins()["entries"] if x["name"] == suite.ONEBOT)["config"]["connect"]
        self.assertTrue(all(not x["enable"] for x in connections))
        self.assertEqual(connections[0]["host"], "127.0.0.1")
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        settings = astr["platform_settings"]
        # AstrBot upstream intentionally treats [] as "no filter", hence nonempty.
        self.assertTrue(settings["enable_id_white_list"])
        self.assertTrue(settings["id_whitelist"])
        self.assertFalse(settings["wl_ignore_admin_on_group"])
        self.assertFalse(settings["wl_ignore_admin_on_friend"])
        self.assertFalse(astr["platform"][0]["enable"])
        self.assertEqual(astr["dashboard"]["host"], "127.0.0.1")
        mai = self.read_toml("instances/maibot/config/adapter_policy.toml")
        self.assertEqual(mai["defaults"]["private"]["default_action"], "block")
        self.assertEqual(mai["defaults"]["group"]["default_action"], "block")
        self.assertEqual(mai["adapters"][0]["private"]["allow_ids"], [])
        adapter = self.read_toml("instances/maibot/plugins/MaiBot-SnowLuma-Adapter/config.toml")
        self.assertFalse(adapter["plugin"]["enabled"])
        self.assertEqual(adapter["plugin"]["config_version"], "2.8.0")
        host = self.read_toml("instances/maibot/host/config.toml")
        self.assertEqual(host["webui"]["hosts"], ["127.0.0.1"])
        self.assertFalse(self.read_toml("instances/maibot/config/bot_config.toml")["telemetry"]["enable"])

    def test_apply_wires_all_three_with_same_token_and_distinct_groups(self):
        self.initialize()
        result = suite.run(self.root, "apply", self.full_patch())
        self.assertTrue(result["configured"])
        self.assertEqual(result["groupCounts"], {"qpet": 1, "astrbot": 1, "maibot": 1})
        config = self.read_json("config/suite.json")
        connections = next(x for x in self.llbot_plugins()["entries"] if x["name"] == suite.ONEBOT)["config"]["connect"]
        self.assertEqual([x["type"] for x in connections], ["ws", "ws-reverse"])
        self.assertTrue(all(x["enable"] for x in connections))
        self.assertEqual(connections[1]["url"], "ws://127.0.0.1:6199/ws")
        self.assertTrue(all(x["token"] == config["onebotToken"] for x in connections))
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        self.assertEqual(astr["platform_settings"]["id_whitelist"], ["20001"])
        self.assertEqual(astr["platform"][0]["ws_reverse_token"], config["onebotToken"])
        self.assertEqual(astr["provider"][0]["model"], "cn/hy4flash-free")
        self.assertEqual(astr["agent_runner"]["config"]["model"]["provider_id"], "qpet-suite/model")
        self.assertEqual(astr["provider_sources"][0]["key"], ["sk-test-not-a-real-key"])
        self.assertNotIn("Authorization", astr["provider_sources"][0]["custom_headers"])
        mai = self.read_toml("instances/maibot/config/model_config.toml")
        provider = next(x for x in mai["api_providers"] if x["name"] == suite.MAI_PROVIDER)
        self.assertEqual(provider["base_url"], "http://127.0.0.1:8317/v1")
        self.assertEqual(provider["api_key"], "sk-test-not-a-real-key")
        self.assertEqual(mai["model_task_config"]["replyer"]["model_list"], [suite.MAI_MODEL])
        self.assertEqual(mai["model_task_config"]["embedding"]["model_list"], [])
        policy = self.read_toml("instances/maibot/config/adapter_policy.toml")
        self.assertEqual(policy["adapters"][0]["group"]["allow_ids"], ["30001"])
        self.assertEqual(policy["adapters"][0]["private"]["allow_ids"], [])
        self.assertEqual(policy["adapters"][0]["account_id"], config["qq"]["botQQ"])

    def test_validate_reads_and_prepares_but_never_writes(self):
        self.initialize()
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        validated = suite.run(self.root, "validate", self.full_patch())
        self.assertTrue(validated["validated"])
        self.assertFalse(validated["applied"])
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_init_is_idempotent_and_does_not_reset_manual_config(self):
        self.initialize()
        suite.run(self.root, "apply", self.full_patch())
        path = "instances/astrbot/data/cmd_config.json"
        astr = self.read_json(path)
        astr["dashboard"]["username"] = "my-user"
        self.write_json(path, astr)
        before = (self.root / path).read_bytes()
        token = self.read_json("config/suite.json")["onebotToken"]
        result = self.initialize()
        self.assertTrue(result["unchanged"])
        self.assertEqual(before, (self.root / path).read_bytes())
        self.assertEqual(token, self.read_json("config/suite.json")["onebotToken"])

    def test_saved_extensions_survive_status_validate_apply_and_reinitialization(self):
        self.initialize()
        private = self.read_json("config/suite.json")
        extension = {"secret": "PRIVATE-saved-extension", "values": [None, False, 3, 2.5, {"keep": "设置"}]}
        private["personal_extension"] = extension
        for name in ("qq", "model", "ports", "cooperation", "persona", "capabilities"):
            private[name]["personal_extension"] = extension
        for name in suite.MODEL_ROLES:
            private["capabilities"][name]["personal_extension"] = extension
        self.write_json("config/suite.json", private)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        for command, request in (("status", None), ("validate", {"model": {"maxTokens": 8192}})):
            with self.subTest(command=command):
                result = suite.run(self.root, command, request)
                self.assertTrue(result["ok"])
                self.assertEqual(set(result["ports"]), set(suite.DEFAULT_PORTS))
                self.assertNotIn("PRIVATE-saved-extension", json.dumps(result))
                self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

        applied = suite.run(self.root, "apply", {"model": {"maxTokens": 8192}})
        private["model"]["maxTokens"] = 8192
        self.assertEqual(self.read_json("config/suite.json"), private)
        initialized = self.initialize()
        self.assertTrue(initialized["unchanged"])
        self.assertEqual(self.read_json("config/suite.json"), private)
        for state in (applied, initialized, self.read_json("state/configuration.json")):
            self.assertEqual(set(state["ports"]), set(suite.DEFAULT_PORTS))
            self.assertNotIn("PRIVATE-saved-extension", json.dumps(state))

    def test_api_patch_cannot_add_or_change_unknown_saved_fields(self):
        self.initialize()
        private = self.read_json("config/suite.json")
        private["personal_extension"] = {"keep": True}
        private["model"]["personal_extension"] = {"keep": True}
        self.write_json("config/suite.json", private)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        requests = [
            {"new_field": True}, {"personal_extension": {"keep": False}},
            {"model": {"personal_extension": {"keep": False}}},
            {"qq": {"unknown": True}}, {"ports": {"unknown": 17699}},
            {"cooperation": {"unknown": True}}, {"persona": {"unknown": True}},
            {"capabilities": {"unknown": True}},
            {"capabilities": {"tts": {"unknown": "PRIVATE-untrusted"}}},
            {"capabilities": {"vision": {"apiKey": "PRIVATE-untrusted"}}},
        ]
        for command in ("validate", "apply"):
            for request in requests:
                with self.subTest(command=command, request=request):
                    with self.assertRaises(suite.ConfigError) as error:
                        suite.run(self.root, command, request)
                    self.assertNotIn("PRIVATE-untrusted", str(error.exception))
                    self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertTrue(suite.run(self.root, "validate", {"model": {"maxTokens": 8192}})["validated"])

    def test_unsupported_saved_schema_cannot_be_downgraded_by_patch_or_write_files(self):
        self.initialize()
        private = self.read_json("config/suite.json")
        for version in (suite.SCHEMA_VERSION + 1, True, "1", None):
            private["schemaVersion"] = version
            for command in ("status", "init", "validate", "apply"):
                with self.subTest(version=version, command=command):
                    self.write_json("config/suite.json", private)
                    before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
                    with self.assertRaises(suite.ConfigError):
                        suite.run(self.root, command, {"schemaVersion": suite.SCHEMA_VERSION})
                    self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_empty_wrong_patch_types_are_rejected_without_writing(self):
        self.initialize()
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for request in ([], False, 0, ""):
            for command in ("validate", "apply"):
                with self.subTest(command=command, request=request), self.assertRaises(suite.ConfigError):
                    suite.run(self.root, command, request)
                self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_saved_extensions_do_not_hide_invalid_known_settings(self):
        self.initialize()
        private = self.read_json("config/suite.json")
        private["personal_extension"] = {"keep": True}
        private["model"]["maxTokens"] = 0
        self.write_json("config/suite.json", private)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for command in ("status", "init", "validate", "apply"):
            with self.subTest(command=command), self.assertRaises(suite.ConfigError):
                suite.run(self.root, command, {})
            self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_status_rejects_future_schema_even_without_cached_public_state(self):
        self.initialize()
        private = self.read_json("config/suite.json")
        private["schemaVersion"] = suite.SCHEMA_VERSION + 1
        self.write_json("config/suite.json", private)
        (self.root / "state/configuration.json").unlink()
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "status")
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_partial_patch_preserves_secret_unless_explicitly_cleared(self):
        self.initialize()
        suite.run(self.root, "apply", self.full_patch())
        before = self.read_json("config/suite.json")
        suite.run(self.root, "apply", {"model": {"apiKey": "", "maxTokens": 5000}, "onebotToken": None})
        after = self.read_json("config/suite.json")
        self.assertEqual(before["model"]["apiKey"], after["model"]["apiKey"])
        self.assertEqual(before["onebotToken"], after["onebotToken"])
        self.assertEqual(after["model"]["maxTokens"], 5000)
        suite.run(self.root, "apply", {"model": {"clearApiKey": True, "allowEmptyApiKey": True}})
        self.assertEqual(self.read_json("config/suite.json")["model"]["apiKey"], "")
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        self.assertEqual(astr["provider_sources"][0]["custom_headers"]["Authorization"], "")

    def test_apply_preserves_upstream_personality_credentials_and_other_entries(self):
        self.initialize()
        astr_path = "instances/astrbot/data/cmd_config.json"
        astr = self.read_json(astr_path)
        astr["dashboard"]["password_pbkdf2"] = "keep-existing-password-hash"
        astr["provider_sources"].append({"id": "custom-provider", "key": ["other-key"]})
        astr["agent_runner"]["config"]["custom_setting"] = {"enabled": True}
        self.write_json(astr_path, astr)
        plugin_path = f"apps/llbot/{suite.llbot_version()}/bin/llbot/data/instances/qpet-suite/plugins.json"
        plugins = self.llbot_plugins()
        plugins["entries"].append({"id": "my-plugin", "name": "custom", "config": {"hello": "world"}})
        self.write_json(plugin_path, plugins)
        auth = self.root / f"apps/llbot/{suite.llbot_version()}/bin/llbot/data/webui_token.txt"
        auth.write_text("unchanged-ui-password", encoding="utf-8")
        suite.run(self.root, "apply", self.full_patch())
        astr = self.read_json(astr_path)
        self.assertEqual(astr["dashboard"]["password_pbkdf2"], "keep-existing-password-hash")
        self.assertIn({"id": "custom-provider", "key": ["other-key"]}, astr["provider_sources"])
        self.assertEqual(astr["agent_runner"]["config"]["custom_setting"], {"enabled": True})
        self.assertEqual(auth.read_text(encoding="utf-8"), "unchanged-ui-password")
        self.assertEqual(self.llbot_plugins()["entries"][-1]["name"], "custom")
        bot = self.read_toml("instances/maibot/config/bot_config.toml")
        self.assertEqual(bot["personality"]["personality"], "我喜欢小猫")

    def test_shared_catalog_after_host_migration_is_updated_in_place(self):
        self.initialize()
        model_path = "instances/maibot/config/model_config.toml"
        models = self.read_toml(model_path)
        shared = {"inner": {"version": "3.0.0"}, "api_providers": models.pop("api_providers"), "models": models.pop("models"), "web": {"services": {}}}
        self.write_toml(model_path, models)
        self.write_toml("instances/maibot/host/model_catalog.toml", shared)
        suite.run(self.root, "apply", self.full_patch())
        local = self.read_toml(model_path)
        shared = self.read_toml("instances/maibot/host/model_catalog.toml")
        self.assertNotIn("api_providers", local)
        self.assertNotIn("models", local)
        self.assertIn(suite.MAI_MODEL, [x["name"] for x in shared["models"]])
        self.assertEqual(shared["inner"]["version"], "3.0.0")

    def test_updating_bot_account_does_not_leave_previous_allowlist(self):
        self.initialize()
        suite.run(self.root, "apply", self.full_patch())
        suite.run(self.root, "apply", {"qq": {"botQQ": "123456003", "maibotGroups": ["30002"]}})
        policy = self.read_toml("instances/maibot/config/adapter_policy.toml")
        managed = [x for x in policy["adapters"] if x.get("qpet_suite") == suite.INSTANCE]
        self.assertEqual(len(managed), 1)
        self.assertEqual(managed[0]["account_id"], "123456003")
        self.assertEqual(managed[0]["group"]["allow_ids"], ["30002"])

    def test_account_change_does_not_auto_login_the_old_llbot_account(self):
        self.initialize()
        suite.run(self.root, "apply", self.full_patch())
        plugins = self.llbot_plugins()
        nt = next(x for x in plugins["entries"] if x["name"] == suite.NTQQ)
        nt["config"]["autoLoginUin"] = "123456001"
        self.write_json(f"apps/llbot/{suite.llbot_version()}/bin/llbot/data/instances/qpet-suite/plugins.json", plugins)
        suite.run(self.root, "apply", {})
        nt = next(x for x in self.llbot_plugins()["entries"] if x["name"] == suite.NTQQ)
        self.assertEqual(nt["config"]["autoLoginUin"], "123456001")
        suite.run(self.root, "apply", {"qq": {"botQQ": "123456003"}})
        nt = next(x for x in self.llbot_plugins()["entries"] if x["name"] == suite.NTQQ)
        self.assertEqual(nt["config"]["autoLoginUin"], "")

    def test_malformed_late_config_does_not_partially_write_early_files(self):
        self.initialize()
        private = (self.root / "config/suite.json").read_bytes()
        manager_path = self.root / f"apps/llbot/{suite.llbot_version()}/bin/llbot/data/manager.json"
        manager = manager_path.read_bytes()
        path = self.root / "instances/maibot/config/adapter_policy.toml"
        path.write_text("invalid = [", encoding="utf-8")
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "apply", self.full_patch())
        self.assertEqual(private, (self.root / "config/suite.json").read_bytes())
        self.assertEqual(manager, manager_path.read_bytes())
        self.assertEqual(path.read_text(encoding="utf-8"), "invalid = [")

    def test_write_failure_rolls_back_changed_files_and_leaves_no_backups(self):
        self.initialize()
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        original_replace = os.replace
        count = 0

        def fail_once(src, dest):
            nonlocal count
            count += 1
            if count == 4:
                raise OSError("private-input-must-not-leak")
            return original_replace(src, dest)

        with patch.object(suite.os, "replace", fail_once), self.assertRaises(suite.ConfigError) as failure:
            suite.run(self.root, "apply", self.full_patch())
        self.assertNotIn("private-input", str(failure.exception))
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_validation_rejects_ambiguous_routing_and_precision_losing_ids(self):
        self.initialize()
        invalid = [
            {"qq": {"qpetGroups": ["10001"], "astrbotGroups": ["10001"]}},
            {"qq": {"ownerQQ": 123456}},
            {"qq": {"qpetGroups": [123456]}},
            {"qq": {"qpetGroups": ["0"]}},
            {"qq": {"qpetGroups": ["１２３４５"]}},
            {"qq": {"qpetGroups": [str(x) for x in range(1, 34)]}},
            {"ports": {"onebot": 3080}},
            {"ports": {"onebot": True}},
            {"model": {"id": "bad id"}},
            {"model": {"baseUrl": "http://example.com/v1"}},
            {"model": {"baseUrl": "http://127.0.0.2:8317/v1"}},
            {"model": {"baseUrl": "http://127.0.0.1:0/v1"}},
            {"model": {"baseUrl": "https://secret:password@example.com/v1"}},
            {"model": {"apiKey": "secret\nvalue"}},
            {"model": {"enabled": True, "id": "test"}},
            {"model": {"maxTokens": 255}},
            {"qq": {"enabled": True, "botQQ": "123456"}},
            {"qq": {"enabled": True, "botQQ": "123456", "ownerQQ": "123456"}},
            {"qq": {"unknownSetting": True}},
        ]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(suite.ConfigError):
                suite.run(self.root, "validate", value)

    def test_disk_extensions_survive_init_and_apply_without_becoming_runtime_options(self):
        self.initialize()
        original = self.read_json("config/suite.json")
        original["future_extension"] = {"secret": "PRIVATE-extension-key", "values": [1, {"keep": True}]}
        original["ports"]["future_private_port"] = {"secret": "PRIVATE-port-extension"}
        original["model"]["future_headers"] = {"Authorization": "PRIVATE-header"}
        original["capabilities"]["tts"]["future_voice"] = ["PRIVATE-voice"]
        self.write_json("config/suite.json", original)
        for command, patch_value in (("init", None), ("status", None), ("apply", {"model": {"maxTokens": 8192}})):
            result = suite.run(self.root, command, patch_value)
            stored = self.read_json("config/suite.json")
            self.assertEqual(stored["future_extension"], original["future_extension"])
            self.assertEqual(stored["ports"]["future_private_port"], original["ports"]["future_private_port"])
            self.assertEqual(stored["model"]["future_headers"], original["model"]["future_headers"])
            self.assertEqual(stored["capabilities"]["tts"]["future_voice"], ["PRIVATE-voice"])
            self.assertNotIn("PRIVATE-", json.dumps(result))
            self.assertEqual(set(result["ports"]), set(suite.DEFAULT_PORTS))
        self.assertEqual(stored["model"]["maxTokens"], 8192)
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        self.assertNotIn("PRIVATE-extension", json.dumps(astr))
        self.assertNotIn("PRIVATE-header", json.dumps(astr))
        for payload in ({"future_extension": {}}, {"model": {"future_headers": {}}},
                        {"ports": {"future_private_port": 9000}}, {"capabilities": {"tts": {"future_voice": "new"}}}):
            before = (self.root / "config/suite.json").read_bytes()
            with self.assertRaises(suite.ConfigError):
                suite.run(self.root, "apply", payload)
            self.assertEqual((self.root / "config/suite.json").read_bytes(), before)

    def test_qpet_model_id_contract_and_base_url_normalization(self):
        self.initialize()
        result = suite.run(self.root, "apply", {"model": {"id": "cn/vendor:model@rev+test~[1]", "baseUrl": "http://127.0.0.1:8317/"}})
        self.assertTrue(result["ok"])
        self.assertEqual(self.read_json("config/suite.json")["model"]["baseUrl"], "http://127.0.0.1:8317/v1")
        suite.run(self.root, "apply", {"model": {"baseUrl": "http://localhost:8317/"}})
        self.assertEqual(self.read_json("config/suite.json")["model"]["baseUrl"], "http://127.0.0.1:8317/v1")

    def test_remote_https_preserves_custom_api_root_and_rejects_empty_auth(self):
        self.initialize()
        suite.run(self.root, "apply", {"model": {"enabled": True, "baseUrl": "https://api.example.test/openai/v1", "id": "cn/hy4flash-free", "apiKey": "test-key"}})
        model = self.read_json("config/suite.json")["model"]
        self.assertEqual(model["baseUrl"], "https://api.example.test/openai/v1")
        self.assertEqual(model["id"], "cn/hy4flash-free")
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "validate", {"model": {"clearApiKey": True, "allowEmptyApiKey": True}})
        for suffix in ("/models", "/chat/completions", "/responses"):
            with self.subTest(suffix=suffix), self.assertRaises(suite.ConfigError):
                suite.run(self.root, "validate", {"model": {"baseUrl": "https://api.example.test/v1" + suffix}})

    def test_cooperation_bootstraps_desktop_without_qq_credentials(self):
        self.initialize()
        result = suite.run(self.root, "apply", {"model": {"enabled": True, "id": "cn/hy4flash-free", "apiKey": "test-key"}, "cooperation": {"enabled": True}})
        self.assertTrue(result["cooperationEnabled"])
        self.assertFalse(result["qqEnabled"])
        policy = self.read_toml("instances/maibot/config/adapter_policy.toml")
        desktop = next(entry for entry in policy["adapters"] if entry.get("qpet_suite") == "qpet-cooperation-desktop")
        self.assertEqual(desktop["plugin_id"], "qpet.cooperation-bridge")
        self.assertEqual(desktop["platform"], "qpet_desktop")
        self.assertEqual(desktop["private"]["allow_ids"], ["desktop"])
        self.assertEqual(desktop["group"]["allow_ids"], [])
        config = self.read_json("config/suite.json")
        with closing(sqlite3.connect(self.root / "instances/astrbot/data/data_v4.db")) as db, db:
            row = db.execute("SELECT key_hash,scopes,created_by FROM api_keys WHERE key_id=?", (config["cooperation"]["astrbotKeyId"],)).fetchone()
        expected = hashlib.pbkdf2_hmac("sha256", config["cooperation"]["astrbotApiKey"].encode(), b"astrbot_api_key", 100_000).hex()
        self.assertEqual(row, (expected, '["chat", "file"]', suite.INSTANCE))
        self.assertNotIn(config["cooperation"]["astrbotApiKey"].encode(), (self.root / "instances/astrbot/data/data_v4.db").read_bytes())

    def test_cooperation_disables_duplicate_direct_routes_and_scopes_bridge(self):
        self.initialize()
        value = self.full_patch()
        value["cooperation"] = {"enabled": True, "groups": ["10001", "20001", "30001"]}
        suite.run(self.root, "apply", value)
        connections = next(x for x in self.llbot_plugins()["entries"] if x["name"] == suite.ONEBOT)["config"]["connect"]
        self.assertTrue(connections[0]["enable"])
        self.assertFalse(connections[1]["enable"])
        self.assertFalse(self.read_json("instances/astrbot/data/cmd_config.json")["platform"][0]["enable"])
        self.assertFalse(self.read_toml("instances/maibot/plugins/MaiBot-SnowLuma-Adapter/config.toml")["plugin"]["enabled"])
        policy = self.read_toml("instances/maibot/config/adapter_policy.toml")
        bridge = next(entry for entry in policy["adapters"] if entry.get("qpet_suite") == "qpet-cooperation-qq")
        self.assertEqual(bridge["group"]["allow_ids"], ["10001", "20001", "30001"])
        self.assertEqual(bridge["private"]["allow_ids"], ["123456002"])
        config = self.read_json("config/suite.json")
        self.assertEqual(config["cooperation"]["botQQ"], config["qq"]["botQQ"])
        self.assertEqual(config["cooperation"]["ownerQQ"], config["qq"]["ownerQQ"])

    def test_opt_in_native_events_use_only_authorized_cooperative_qq_scopes(self):
        self.initialize()
        patch = self.full_patch()
        patch["cooperation"] = {"enabled": True, "groups": ["55501"], "dialogueAgent": "qpet", "toolAgent": "disabled"}
        file = "instances/astrbot/data/cmd_config.json"
        suite.run(self.root, "apply", patch)
        current = self.read_json(file)
        self.assertEqual(current["platform_settings"]["id_whitelist"], ["20001"])
        self.assertFalse(self.read_json("config/suite.json")["cooperation"]["astrbotNativeEvents"])
        suite.run(self.root, "apply", {"cooperation": {"astrbotNativeEvents": True}})
        current = self.read_json(file)
        self.assertEqual(current["platform_settings"]["id_whitelist"],
                         ["20001", "qpet-suite-qq:GroupMessage:55501", "qpet-suite-qq:FriendMessage:123456002"])
        self.assertFalse(next(row for row in current["platform"] if row["id"] == "qpet-suite-qq")["enable"])
        suite.run(self.root, "apply", {"cooperation": {"enabled": False}})
        self.assertEqual(self.read_json(file)["platform_settings"]["id_whitelist"], ["20001"])

    def test_internal_keys_are_stable_and_private_across_port_changes(self):
        self.initialize()
        before = self.read_json("config/suite.json")["cooperation"]
        suite.run(self.root, "apply", {"ports": {"astrbotWeb": 16185}, "cooperation": {"bridgeToken": "", "astrbotApiKey": ""}})
        after = self.read_json("config/suite.json")["cooperation"]
        self.assertEqual(before["bridgeToken"], after["bridgeToken"])
        self.assertEqual(before["astrbotApiKey"], after["astrbotApiKey"])
        self.assertEqual(before["astrbotKeyId"], after["astrbotKeyId"])
        self.assertEqual(after["astrbotAgentUrl"], "http://127.0.0.1:16185/")
        with closing(sqlite3.connect(self.root / "instances/astrbot/data/data_v4.db")) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM api_keys").fetchone()[0], 1)

    def test_sqlite_connections_close_after_success_early_return_and_conflict(self):
        connections = []
        connect = sqlite3.connect

        def record_connection(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connections.append(connection)
            self.addCleanup(connection.close)
            return connection

        with patch.object(suite.sqlite3, "connect", side_effect=record_connection):
            self.initialize()
            files = suite.Files(self.root)
            self.assertIsNone(suite.astrbot_persona(files, "absent-persona"))
            conflict = self.read_json("config/suite.json")
            conflict["cooperation"]["astrbotApiKey"] += "-conflict"
            with self.assertRaises(suite.ConfigError):
                suite.provision_astrbot_key(files, conflict)

        # Retain every connection object so GC cannot mask an open handle.
        # This verifies the Windows file-lock regression on every platform.
        self.assertGreaterEqual(len(connections), 3)
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

    def test_source_build_llbot_keeps_mutable_data_out_of_versioned_artifacts(self):
        self.write_json("state/install.json", {"sourceMode": "Vendor", "paths": {"llbotWorkingDirectory": str(self.root / "instances/llbot")}})
        self.initialize()
        self.assertTrue((self.root / "instances/llbot/data/manager.json").is_file())
        self.assertFalse((self.root / f"apps/llbot/{suite.llbot_version()}/bin/llbot/data").exists())
        self.write_json("state/install.json", {"sourceMode": "Vendor", "paths": {"llbotWorkingDirectory": str(self.root.parent / "outside")}})
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "validate", self.full_patch())

    def test_reinstall_reapplies_unchanged_private_settings_to_new_runtime_location(self):
        self.initialize()
        original = self.read_json("config/suite.json")
        self.write_json("state/install.json", {"sourceMode": "Vendor", "paths": {"llbotWorkingDirectory": str(self.root / "instances/llbot")}})
        result = self.initialize()
        self.assertTrue(result["reapplied"])
        self.assertEqual(self.read_json("config/suite.json"), original)
        self.assertTrue((self.root / "instances/llbot/data/manager.json").exists())
        self.assertTrue((self.root / "instances/llbot/data/instances/qpet-suite/plugins.json").exists())

    def test_release_install_cannot_claim_patched_cooperative_runtime(self):
        self.initialize()
        self.write_json("state/install.json", {"sourceMode": "Release"})
        values = self.full_patch()
        values["cooperation"] = {"enabled": True}
        with self.assertRaisesRegex(suite.ConfigError, "Vendor"):
            suite.run(self.root, "validate", values)
        values["cooperation"]["enabled"] = False
        self.assertTrue(suite.run(self.root, "validate", values)["validated"])

    def test_common_persona_initializes_pristine_presets_and_preserves_user_edits(self):
        bot = self.read_toml("instances/maibot/config/bot_config.toml")
        bot["personality"]["personality"] = suite.MAI_DEFAULT_PERSONALITY
        self.write_toml("instances/maibot/config/bot_config.toml", bot)
        self.initialize()
        expected = suite.read_persona()
        current = self.read_toml("instances/maibot/config/bot_config.toml")
        self.assertEqual(current["bot"]["nickname"], expected["name"])
        self.assertEqual(current["personality"]["personality"], expected["prompt"])
        self.assertEqual(current["personality"]["reply_style"], expected["voice"])
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        self.assertEqual(astr["agent_runner"]["config"]["persona"]["persona_id"], suite.ASTR_PERSONA)
        with closing(sqlite3.connect(self.root / "instances/astrbot/data/data_v4.db")) as db, db:
            self.assertEqual(db.execute("SELECT system_prompt FROM personas WHERE persona_id=?", (suite.ASTR_PERSONA,)).fetchone()[0], expected["prompt"])
            db.execute("UPDATE personas SET system_prompt=? WHERE persona_id=?", ("用户编辑的 AstrBot 人设", suite.ASTR_PERSONA))
        current["bot"]["nickname"] = "用户的桌宠"
        current["personality"]["personality"] = "用户编辑的 MaiBot 人设"
        self.write_toml("instances/maibot/config/bot_config.toml", current)
        suite.run(self.root, "apply", self.full_patch())
        current = self.read_toml("instances/maibot/config/bot_config.toml")
        self.assertEqual(current["bot"]["nickname"], "用户的桌宠")
        self.assertEqual(current["personality"]["personality"], "用户编辑的 MaiBot 人设")
        with closing(sqlite3.connect(self.root / "instances/astrbot/data/data_v4.db")) as db, db:
            self.assertEqual(db.execute("SELECT system_prompt FROM personas WHERE persona_id=?", (suite.ASTR_PERSONA,)).fetchone()[0], "用户编辑的 AstrBot 人设")
        self.assertEqual(self.read_json("state/persona.json")["fingerprint"], expected["fingerprint"])

    def test_migration_fills_new_routes_and_internal_credentials_without_losing_existing_key(self):
        self.initialize()
        old = self.read_json("config/suite.json")
        old["model"].pop("agentBackend")
        old["model"]["apiKey"] = "old-user-api-key"
        old["cooperation"].pop("dialogueAgent")
        old["cooperation"].pop("toolAgent")
        old["cooperation"]["astrbotApiKey"] = ""
        old["cooperation"]["astrbotKeyId"] = ""
        self.write_json("config/suite.json", old)
        result = self.initialize()
        self.assertTrue(result["migrated"])
        current = self.read_json("config/suite.json")
        self.assertEqual(current["model"]["apiKey"], "old-user-api-key")
        self.assertEqual(current["onebotToken"], old["onebotToken"])
        self.assertEqual(current["model"]["agentBackend"], "proxy")
        self.assertTrue(current["cooperation"]["astrbotApiKey"].startswith("abk_"))

    def test_cli_route_cannot_silently_replace_selected_maibot_or_astrbot(self):
        self.initialize()
        values = self.full_patch()
        values["model"]["agentBackend"] = "pi"
        values["cooperation"] = {"enabled": True, "dialogueAgent": "maibot"}
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "validate", values)
        values["cooperation"].update({"dialogueAgent": "qpet", "toolAgent": "disabled"})
        self.assertTrue(suite.run(self.root, "validate", values)["validated"])

    def test_clearing_key_also_clears_maibot_copy_when_realtime_is_disabled(self):
        self.initialize()
        suite.run(self.root, "apply", self.full_patch())
        suite.run(self.root, "apply", {"model": {"enabled": False, "clearApiKey": True}})
        providers = self.read_toml("instances/maibot/config/model_config.toml")["api_providers"]
        self.assertEqual(next(x for x in providers if x["name"] == suite.MAI_PROVIDER)["api_key"], "")
        adapter = self.read_toml("instances/maibot/plugins/MaiBot-SnowLuma-Adapter/config.toml")
        self.assertFalse(adapter["plugin"]["enabled"])

    def test_native_optional_roles_preserve_real_upstream_assignments_and_runner(self):
        self.initialize()
        path = "instances/astrbot/data/cmd_config.json"
        astr = self.read_json(path)
        runner = {"runner_type": "dify", "config": {"base_url": "https://native.example.test", "key": "native-private-key"}}
        astr["agent_runner"] = runner
        astr["provider_stt_settings"] = {"enable": True, "provider_id": "native-stt"}
        astr["provider_tts_settings"] = {"enable": True, "provider_id": "native-tts", "dual_output": False}
        astr["provider_settings"]["default_image_caption_provider_id"] = "native-vlm"
        self.write_json(path, astr)
        model_path = "instances/maibot/config/model_config.toml"
        mai = self.read_toml(model_path)
        assignments = {task: {"model_list": [f"native-{name}"], "temperature": 0.3} for name, (task, _) in suite.MODEL_ROLES.items()}
        mai["model_task_config"].update(assignments)
        self.write_toml(model_path, mai)
        suite.run(self.root, "apply", self.full_patch())
        current = self.read_json(path)
        self.assertEqual(current["agent_runner"], runner)
        self.assertEqual(current["provider_stt_settings"], astr["provider_stt_settings"])
        self.assertEqual(current["provider_tts_settings"], astr["provider_tts_settings"])
        self.assertEqual(current["provider_settings"]["default_image_caption_provider_id"], "native-vlm")
        tasks = self.read_toml(model_path)["model_task_config"]
        for task, value in assignments.items():
            self.assertEqual(tasks[task], value)
        state = suite.run(self.root, "status")
        self.assertEqual(state["capabilities"]["astrbotRunner"], "dify")
        self.assertNotIn("native-private-key", json.dumps(state))

    def test_shared_roles_use_typed_models_and_real_astrbot_and_maibot_fields(self):
        self.initialize()
        value = self.full_patch()
        value["capabilities"] = {name: {"mode": "shared", "modelId": f"provider/{name}-model"} for name in suite.MODEL_ROLES}
        value["capabilities"]["tts"]["voice"] = "coral"
        suite.run(self.root, "apply", value)
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        providers = {entry["id"]: entry for entry in astr["provider"]}
        self.assertEqual(providers["qpet-suite/stt"]["type"], "openai_whisper_api")
        self.assertEqual(providers["qpet-suite/stt"]["api_key"], value["model"]["apiKey"])
        self.assertEqual(providers["qpet-suite/tts"]["openai-tts-voice"], "coral")
        self.assertEqual(providers["qpet-suite/embedding"]["embedding_model"], "provider/embedding-model")
        self.assertNotIn("embedding_dimensions", providers["qpet-suite/embedding"])
        self.assertEqual(astr["provider_settings"]["default_image_caption_provider_id"], "qpet-suite/vision")
        self.assertTrue(astr["provider_tts_settings"]["dual_output"])
        mai = self.read_toml("instances/maibot/config/model_config.toml")
        models = {entry["name"]: entry for entry in mai["models"]}
        for name, (task, model_type) in suite.MODEL_ROLES.items():
            self.assertEqual(models[f"qpet-suite-{name}"]["model_type"], model_type)
            self.assertEqual(models[f"qpet-suite-{name}"]["model_identifier"], f"provider/{name}-model")
            self.assertEqual(mai["model_task_config"][task]["model_list"], [f"qpet-suite-{name}"])
        self.assertEqual(models["qpet-suite-tts"]["extra_params"]["voice_id"], "coral")
        self.assertTrue(models["qpet-suite-vision"]["visual"])
        self.assertFalse(models[suite.MAI_MODEL]["visual"])
        state = suite.run(self.root, "status")["capabilities"]
        self.assertTrue(all(item["maibotConfigured"] and item["astrbotConfigured"] and not item["tested"] for item in state["roles"].values()))
        self.assertEqual(state["verification"], "configuration-only")
        # Status observes subsequent native edits, not just the last generated snapshot.
        mai["model_task_config"]["voice"]["model_list"] = []
        self.write_toml("instances/maibot/config/model_config.toml", mai)
        self.assertFalse(suite.run(self.root, "status")["capabilities"]["roles"]["stt"]["maibotConfigured"])

    def test_empty_shared_roles_fail_before_writing_and_disabling_clears_tasks(self):
        self.initialize()
        for name in suite.MODEL_ROLES:
            before = (self.root / "config/suite.json").read_bytes()
            with self.subTest(name=name), self.assertRaises(suite.ConfigError):
                suite.run(self.root, "apply", {"capabilities": {name: {"mode": "shared", "modelId": ""}}})
            self.assertEqual(before, (self.root / "config/suite.json").read_bytes())
        value = self.full_patch()
        value["capabilities"] = {name: {"mode": "shared", "modelId": name + "-model"} for name in suite.MODEL_ROLES}
        suite.run(self.root, "apply", value)
        suite.run(self.root, "apply", {"capabilities": {name: {"mode": "disabled"} for name in suite.MODEL_ROLES}})
        mai = self.read_toml("instances/maibot/config/model_config.toml")
        astr = self.read_json("instances/astrbot/data/cmd_config.json")
        for task, _ in suite.MODEL_ROLES.values():
            self.assertEqual(mai["model_task_config"][task]["model_list"], [])
        self.assertFalse(astr["provider_stt_settings"]["enable"])
        self.assertFalse(astr["provider_tts_settings"]["enable"])
        self.assertEqual(astr["provider_settings"]["default_image_caption_provider_id"], "")
        self.assertTrue(all(not p["enable"] for p in astr["provider"] if p["id"] != suite.ASTR_MODEL))

    def test_explicit_shared_persona_updates_both_components_then_native_releases_ownership(self):
        self.initialize()
        persona = {"mode": "shared", "name": "小鲸", "prompt": "喜欢分享学习心得，回答先给结论。", "voice": "轻快简短，有时提问"}
        suite.run(self.root, "apply", {"persona": persona})
        expected = suite.effective_persona(self.read_json("config/suite.json"))
        bot = self.read_toml("instances/maibot/config/bot_config.toml")
        self.assertEqual(bot["bot"]["nickname"], "小鲸")
        self.assertEqual(bot["personality"]["personality"], expected["prompt"])
        self.assertEqual(suite.astrbot_persona(suite.Files(self.root), suite.ASTR_PERSONA), expected["prompt"])
        bot["personality"]["personality"] = "原生页后来单独编辑"
        self.write_toml("instances/maibot/config/bot_config.toml", bot)
        suite.run(self.root, "apply", {"persona": {"mode": "native"}})
        self.assertEqual(self.read_toml("instances/maibot/config/bot_config.toml")["personality"]["personality"], "原生页后来单独编辑")
        self.assertNotIn(persona["prompt"], json.dumps(suite.run(self.root, "status")))

    def test_chat_file_key_upgrade_only_changes_our_matching_key(self):
        self.initialize()
        config = self.read_json("config/suite.json")
        key_id = config["cooperation"]["astrbotKeyId"]
        path = self.root / "instances/astrbot/data/data_v4.db"
        with closing(sqlite3.connect(path)) as database, database:
            database.execute("UPDATE api_keys SET scopes=? WHERE key_id=?", ('["chat"]', key_id))
        suite.run(self.root, "apply", {})
        with closing(sqlite3.connect(path)) as database, database:
            self.assertEqual(database.execute("SELECT scopes FROM api_keys WHERE key_id=?", (key_id,)).fetchone()[0], '["chat", "file"]')
            database.execute("UPDATE api_keys SET scopes=?,created_by=? WHERE key_id=?", ('["chat"]', "native-user", key_id))
        suite.run(self.root, "apply", {})
        with closing(sqlite3.connect(path)) as database:
            self.assertEqual(database.execute("SELECT scopes FROM api_keys WHERE key_id=?", (key_id,)).fetchone()[0], '["chat"]')

    def test_private_capability_credentials_and_unknown_fields_are_rejected(self):
        self.initialize()
        for value in ({"vision": {"mode": "all"}}, {"stt": {"apiKey": "secret"}},
                      {"vision": {"modelId": "sk-should-not-be-a-model-id"}},
                      {"tts": {"voice": "bad\nvoice"}}, {"urlReaderEnabled": "yes"}):
            with self.subTest(value=value), self.assertRaises(suite.ConfigError):
                suite.run(self.root, "validate", {"capabilities": value})
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "validate", {"persona": {"mode": "shared"}})

    @unittest.skipIf(os.name == "nt", "Symlinks require privilege on Windows")
    def test_generated_config_never_follows_symlink(self):
        self.initialize()
        path = self.root / "instances/astrbot/data/cmd_config.json"
        outside = self.root.parent / (self.root.name + "-external.json")
        outside.write_bytes(path.read_bytes())
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        old = outside.read_bytes()
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(suite.ConfigError):
            suite.run(self.root, "apply", self.full_patch())
        self.assertEqual(outside.read_bytes(), old)

    def test_cli_json_is_redacted_and_stderr_does_not_echo_bad_values(self):
        self.initialize()
        run = subprocess.run([sys.executable, str(MODULE_PATH), "--root", str(self.root), "apply", "--stdin"], input=json.dumps(self.full_patch()), capture_output=True, text=True, encoding="utf-8", check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(json.loads(run.stdout)["ok"])
        secret = self.read_json("config/suite.json")["onebotToken"]
        output = run.stdout + json.dumps(suite.run(self.root, "status"))
        for value in (secret, "sk-test-not-a-real-key", "123456001", "30001"):
            self.assertNotIn(value, output)
        failed = subprocess.run([sys.executable, str(MODULE_PATH), "--root", str(self.root), "validate", "--stdin"], input=json.dumps({"model": {"apiKey": "NEVER_ECHO\nTHIS"}}), capture_output=True, text=True, encoding="utf-8", check=False)
        self.assertEqual(failed.returncode, 2)
        self.assertFalse(json.loads(failed.stderr)["ok"])
        self.assertNotIn("NEVER_ECHO", failed.stderr + failed.stdout)

    def test_initialization_refuses_to_adopt_existing_custom_instances(self):
        self.write_json("instances/astrbot/data/cmd_config.json", {"platform": [{"id": "existing", "enable": True}]})
        with self.assertRaises(suite.ConfigError):
            self.initialize()
        self.assertFalse((self.root / "config/suite.json").exists())

    def test_no_maibot_init_means_no_partial_suite_configuration(self):
        (self.root / "instances/maibot/config/model_config.toml").unlink()
        with self.assertRaises(suite.ConfigError):
            self.initialize()
        self.assertFalse((self.root / "apps").exists())

    def test_toml_value_roundtrip_for_nested_aot_unicode_and_dates(self):
        original = {
            "quoted.key": "你好\n\"world\"\\end", "path": r"C:\Users\Q\QQ.exe",
            "when": dt.datetime(2026, 11, 29, tzinfo=dt.timezone.utc),
            "empty": {}, "empty_list": [],
            "entries": [{"name": "first", "nested": {"x": 1}, "child": [{"kind": "a"}, {"kind": "b"}]}, {"name": "second", "nested": {"x": 2}}],
            "mixed": ["literal", {"inline": True}, 3],
        }
        self.assertEqual(tomllib.loads(suite.toml_bytes(original).decode("utf-8")), original)


if __name__ == "__main__":
    unittest.main()
