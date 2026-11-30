"""Personal-data update checks using the real offline configuration generator.

Process startup is a fixture. Configuration merging, SQLite writes, private
file snapshots, activation pointers and rollback are the production paths.
No upstream process, QQ connection or model provider is contacted.
"""
from __future__ import annotations

from contextlib import closing
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import tomllib
import unittest

TESTS = Path(__file__).resolve().parent
REPOSITORY = TESTS.parents[2]
sys.path.insert(0, str(TESTS))
import test_local_update as fixture

local = fixture.local
write = fixture.write
spec = importlib.util.spec_from_file_location("local_update_real_configure", REPOSITORY / "tools/suite/configure.py")
configure = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(configure)


def write_toml(path: Path, value: dict):
    write(path, configure.toml_bytes(value))


def read_toml(path: Path):
    return tomllib.loads(path.read_text("utf-8-sig"))


def real_install(root: Path, home: Path, source: Path, revision="old"):
    fixture.install(root, home, source, revision)
    lock = local.read(REPOSITORY / "deploy/components.lock.json")
    write(source / "deploy/components.lock.json", lock)
    (root / "instances/maibot/plugins/adapter").rename(root / "instances/maibot/plugins" / configure.MAI_PLUGIN_DIR)
    record = local.read(root / "state/install.json")
    record["paths"]["llbotWorkingDirectory"] = str(root / "instances/llbot")
    local.atomic(root / "state/install.json", record)
    (root / "config/suite.json").unlink()
    (root / "state/configuration.json").unlink()
    write_toml(root / "instances/maibot/config/bot_config.toml", {
        "inner": {"version": "8.16.37"},
        "bot": {"qq_account": "", "platform": "", "nickname": "麦麦"},
        "personality": {"personality": "Native starter persona"},
    })
    write_toml(root / "instances/maibot/config/model_config.toml", {
        "inner": {"version": "1.17.30"}, "api_providers": [], "models": [],
        "model_task_config": {"utils": {}, "planner": {}, "replyer": {}, "embedding": {"model_list": []}},
    })
    configure.run(root, "init")


class RealConfigurationRuntime(fixture.FakeRuntime):
    def build(self, source, root):
        self.call("build", root)
        real_install(root, self.home, source, "new")

    def configure(self, source, root):
        self.call("configure", root)
        try:
            configure.run(root, "init")
        except configure.ConfigError:
            # The real worker maps a failed private configure subprocess to a
            # fixed error code rather than copying credentials into its report.
            raise local.LocalFailure("configuration_failed") from None


class PersonalDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="qpet-update-preservation-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.anchor, self.home = self.base / "suite", self.base / "qpet"
        real_install(self.anchor, self.home, self.base / "source")
        configure.run(self.anchor, "apply", {
            "qq": {"enabled": True, "botQQ": "123456001", "ownerQQ": "123456002",
                   "qpetGroups": ["10001"], "astrbotGroups": ["20001"], "maibotGroups": ["30001"]},
            "model": {"enabled": True, "baseUrl": "https://provider.example.test/v1", "id": "fixture/model",
                      "apiKey": "PRIVATE-offline-model-key", "maxTokens": 8192},
        })
        write(self.home / "social/private-preferences.json", {"future": {"settings": [1, "keep"]}})
        write(self.home / "chat/history.jsonl", b"private desktop history\n")
        self.runtime = RealConfigurationRuntime(self.anchor, self.home)
        self.locks = self.enterContext(local.LifecycleLocks(self.anchor, self.home))

    def transaction(self, number=1, rollback=False):
        return local.Transaction(self.anchor, self.home, f"{number:032x}", self.runtime, rollback, locks=self.locks)

    def prepare(self, transaction):
        transaction.source.mkdir(parents=True)
        transaction.report["toCommit"] = "b" * 40
        return {"stage": {"status": "ready"}}

    def add_native_state(self):
        astr_path = self.anchor / "instances/astrbot/data/cmd_config.json"
        astr = local.read(astr_path)
        astr["future_native"] = {"custom": [True, {"secret": "PRIVATE-native-setting"}]}
        astr["provider_sources"].append({"id": "native-source", "key": ["PRIVATE-native-key"], "arbitrary": 17})
        astr["agent_runner"]["config"]["persona"]["persona_id"] = "native-persona"
        astr["provider_sources"][0]["custom_headers"]["X-Private-Preference"] = "keep"
        write(astr_path, astr)
        bot_path = self.anchor / "instances/maibot/config/bot_config.toml"
        bot = read_toml(bot_path)
        bot["personality"] = {"personality": "Personal native persona", "reply_style": "Personal voice", "future_field": 23}
        bot["bot"]["nickname"] = "Personal name"
        bot["future_native"] = {"enabled": True}
        write_toml(bot_path, bot)
        model_path = self.anchor / "instances/maibot/config/model_config.toml"
        models = read_toml(model_path)
        models["model_task_config"]["embedding"] = {"model_list": ["native-embedding"], "future_option": 7}
        write_toml(model_path, models)
        catalog = {"inner": {"version": "3.0.0"}, "api_providers": copy.deepcopy(models["api_providers"]),
                   "models": copy.deepcopy(models["models"]), "future_native": {"custom": True}}
        catalog["api_providers"].append({"name": "native-provider", "api_key": "PRIVATE-native-catalog-key"})
        catalog["models"].append({"name": "native-embedding", "api_provider": "native-provider", "model_type": "embedding"})
        write_toml(self.anchor / "instances/maibot/host/model_catalog.toml", catalog)
        blobs = {
            "instances/astrbot/data/plugins/personal_plugin/main.py": b"# A personal plugin\n",
            "instances/astrbot/data/plugins/personal_plugin/config.json": b'{"private": "plugin-setting"}',
            "instances/astrbot/data/unknown-native/history.bin": b"opaque native history\0",
            "instances/maibot/plugins/personal_plugin/plugin.py": b"# Another personal plugin\n",
            "instances/maibot/data/files/0123456789abcdef0123456789abcdef.blob": b"private tool output\0",
            "instances/llbot/data/instances/qpet-suite/token.dat": b"PRIVATE-login-state",
            "unknown-personal-directory/future.bin": b"unknown private state\0",
        }
        for relative, value in blobs.items():
            write(self.anchor / relative, value)
        database = self.anchor / "instances/astrbot/data/data_v4.db"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("CREATE TABLE personal_history (id INTEGER PRIMARY KEY, body BLOB)")
            connection.execute("INSERT INTO personal_history VALUES (1, ?)", (b"private old conversation\0",))
        return astr, bot, catalog, blobs

    def assert_private_report(self):
        report = json.dumps(local.read(self.anchor / local.REPORT))
        self.assertNotIn("PRIVATE-", report)
        self.assertNotIn(str(self.home), report)
        self.assertNotIn("Personal native persona", report)

    def test_actual_init_preserves_native_settings_histories_custom_plugins_and_scopes(self):
        astr, bot, catalog, blobs = self.add_native_state()
        private = local.read(self.anchor / "config/suite.json")
        home_bytes = {path.relative_to(self.home): path.read_bytes() for path in local.files(self.home)}
        transaction = self.transaction()
        transaction.execute(self.prepare)
        new = transaction.new
        self.assertEqual(local.read(new / "config/suite.json"), private)
        self.assertEqual(local.read(new / "instances/astrbot/data/cmd_config.json"), astr)
        self.assertEqual(read_toml(new / "instances/maibot/config/bot_config.toml"), bot)
        self.assertEqual(read_toml(new / "instances/maibot/host/model_catalog.toml"), catalog)
        self.assertEqual(read_toml(new / "instances/maibot/config/model_config.toml")["model_task_config"]["embedding"],
                         {"model_list": ["native-embedding"], "future_option": 7})
        for relative, value in blobs.items():
            self.assertEqual((new / relative).read_bytes(), value)
            self.assertEqual((self.anchor / relative).read_bytes(), value)
        for relative, value in home_bytes.items():
            self.assertEqual((self.home / relative).read_bytes(), value)
        with closing(sqlite3.connect(new / "instances/astrbot/data/data_v4.db")) as connection:
            self.assertEqual(connection.execute("SELECT body FROM personal_history").fetchall(), [(b"private old conversation\0",)])
        inventory = local.read(transaction.directory / "backup/inventory.json")
        for relative, value in blobs.items():
            self.assertEqual(inventory["suite"][relative]["sha256"], hashlib.sha256(value).hexdigest())
        self.assert_private_report()

    def test_unknown_suite_fields_survive_real_init_and_update_with_verified_original_snapshot(self):
        self.add_native_state()
        path = self.anchor / "config/suite.json"
        private = local.read(path)
        private["future_extension"] = {"secret": "PRIVATE-future-key", "nested": [1, {"keep": True}]}
        for section in ("qq", "model", "ports", "cooperation", "persona", "capabilities"):
            private[section]["future_extension"] = {"values": [None, False, 3.5, "PRIVATE-nested"]}
        private["capabilities"]["tts"]["future_extension"] = {"keep": True}
        write(path, private)
        before = path.read_bytes()
        transaction = self.transaction()
        transaction.execute(self.prepare)
        self.assertEqual(local.active_root(self.anchor, self.home), transaction.new)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual((transaction.directory / "backup/suite/config/suite.json").read_bytes(), before)
        self.assertEqual(local.read(transaction.new / "config/suite.json"), private)
        inventory = local.read(transaction.directory / "backup/inventory.json")
        self.assertEqual(inventory["suite"]["config/suite.json"]["sha256"], hashlib.sha256(before).hexdigest())
        # The normal transaction still runs require_preserved before activation.
        self.assertEqual(local.read(self.anchor / local.REPORT)["status"], "completed")
        self.assert_private_report()

    def test_actual_init_retains_shared_persona_and_api_group_configuration(self):
        configure.run(self.anchor, "apply", {"persona": {
            "mode": "shared", "name": "Shared private name", "prompt": "Shared private persona", "voice": "Shared private voice"}})
        before = local.read(self.anchor / "config/suite.json")
        transaction = self.transaction()
        transaction.execute(self.prepare)
        self.assertEqual(local.read(transaction.new / "config/suite.json"), before)
        expected_persona = configure.effective_persona(before)["prompt"]
        bot = read_toml(transaction.new / "instances/maibot/config/bot_config.toml")
        self.assertEqual(bot["personality"]["personality"], expected_persona)
        self.assertEqual(bot["bot"]["nickname"], "Shared private name")
        with closing(sqlite3.connect(transaction.new / "instances/astrbot/data/data_v4.db")) as connection:
            self.assertEqual(connection.execute("SELECT system_prompt FROM personas WHERE persona_id=?", (configure.ASTR_PERSONA,)).fetchone(),
                             (expected_persona,))
        self.assert_private_report()

    def test_rollback_keeps_newer_settings_and_histories_available_without_overwriting_previous_snapshot(self):
        self.add_native_state()
        original = local.read(self.anchor / "config/suite.json")
        update = self.transaction()
        update.execute(self.prepare)
        configure.run(update.new, "apply", {
            "qq": {"qpetGroups": ["10002"]},
            "model": {"apiKey": "PRIVATE-newer-key", "id": "fixture/newer-model"},
            "persona": {"mode": "shared", "name": "New name", "prompt": "New private persona", "voice": "New voice"},
        })
        newer = local.read(update.new / "config/suite.json")
        write(update.new / "instances/maibot/new-conversation.json", {"body": "new private conversation"})
        write(self.home / "chat/after-update.json", {"body": "new desktop conversation"})
        rollback = self.transaction(2, rollback=True)
        rollback.execute()
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual(local.read(self.anchor / "config/suite.json"), original)
        self.assertEqual(local.read(update.new / "config/suite.json"), newer)
        self.assertEqual(local.read(update.new / "instances/maibot/new-conversation.json")["body"], "new private conversation")
        self.assertEqual(local.read(self.home / "chat/after-update.json")["body"], "new desktop conversation")
        self.assertFalse((self.anchor / "instances/maibot/new-conversation.json").exists())
        # The UI selects the previous snapshot; later settings remain in the
        # stopped newer generation, not silently copied into older schemas.
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(report["dataPolicy"], "previous-generation-snapshot")
        self.assertTrue(report["retainedNewerData"])
        self.assert_private_report()

    def test_failed_activation_preserves_real_configuration_database_and_verified_backup(self):
        self.add_native_state()
        private = (self.anchor / "config/suite.json").read_bytes()
        database = (self.anchor / "instances/astrbot/data/data_v4.db").read_bytes()
        self.runtime.fail = "panel"
        transaction = self.transaction()
        with self.assertRaises(local.LocalFailure) as error:
            transaction.execute(self.prepare)
        transaction.recover(error.exception.code)
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual((self.anchor / "config/suite.json").read_bytes(), private)
        self.assertEqual((self.anchor / "instances/astrbot/data/data_v4.db").read_bytes(), database)
        self.assertEqual((transaction.directory / "backup/suite/instances/astrbot/data/data_v4.db").read_bytes(), database)
        self.assertEqual(self.runtime.calls[-1], ("panel", self.anchor))
        self.assert_private_report()


if __name__ == "__main__":
    unittest.main()
