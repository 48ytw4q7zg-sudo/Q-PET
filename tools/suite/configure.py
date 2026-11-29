#!/usr/bin/env python3
"""Configure the pinned Q-PET companion suite without starting or contacting it.

Python 3.11+; standard library only.  See CONFIGURATION.md for the private input
contract and upstream schema references.  stdout is a single redacted JSON object.
Never put credentials in command-line arguments; use ``apply --stdin``.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import sys
import tempfile
import tomllib
from typing import Any
from urllib.parse import urlsplit

SCHEMA_VERSION = 1
INSTANCE = "qpet-suite"
NTQQ = "@luckylillia-dev/plugin-nt-protocol"
ONEBOT = "@luckylillia-dev/plugin-onebot11"
MAI_PLUGIN = "maibot-team.snowluma-adapter"
MAI_PLUGIN_DIR = "MaiBot-SnowLuma-Adapter"
ASTR_PROVIDER = "qpet-suite"
ASTR_MODEL = "qpet-suite/model"
MAI_PROVIDER = "qpet-suite"
MAI_MODEL = "qpet-suite-model"
DENY_ALL = "qpet-suite:deny-all"
MAX_JSON_BYTES = 128 * 1024
MAX_CONFIG_BYTES = 8 * 1024 * 1024
COOPERATION_PORTS = {"qpetBridge": 17670, "maiBridge": 17671}
DEFAULT_PORTS = {
    "llbotWeb": 3080, "onebot": 6700, "astrbotWeb": 6185,
    "astrbotWs": 6199, "maibotWeb": 8001, "qpetBridge": 17670, "maiBridge": 17671,
}


class ConfigError(Exception):
    """Only fixed, non-sensitive text belongs in this exception."""


def default_config() -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "qq": {
            "enabled": False, "botQQ": "", "ownerQQ": "",
            "qpetGroups": [], "astrbotGroups": [], "maibotGroups": [],
            "qqPath": "",
        },
        "model": {
            "enabled": False, "baseUrl": "http://127.0.0.1:8317/v1",
            "id": "", "apiKey": "", "maxTokens": 4096,
            "allowEmptyApiKey": False,
        },
        "ports": dict(DEFAULT_PORTS),
        "cooperation": {"enabled": False, "botQQ": "", "ownerQQ": "", "groups": [], "bridgeToken": secrets.token_hex(32), "astrbotAgentUrl": "http://127.0.0.1:6185/", "astrbotApiKey": "", "astrbotKeyId": "", "astrbotConfigId": ""},
        "onebotToken": secrets.token_hex(32),
    }


def object_at(data: dict, key: str) -> dict:
    value = data.setdefault(key, {})
    if not isinstance(value, dict):
        raise ConfigError("已有配置中的对象类型不正确；请先检查对应上游配置。")
    return value


def list_at(data: dict, key: str) -> list:
    value = data.setdefault(key, [])
    if not isinstance(value, list):
        raise ConfigError("已有配置中的列表类型不正确；请先检查对应上游配置。")
    return value


def merge_dict(original: dict, patch: dict) -> dict:
    result = copy.deepcopy(original)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_dict(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def merge_input(original: dict, patch: dict) -> dict:
    if not isinstance(patch, dict):
        raise ConfigError("输入必须是 JSON 对象。")
    patch = copy.deepcopy(patch)
    allowed = {
        "schemaVersion", "qq", "model", "ports", "onebotToken", "cooperation",
    }
    if set(patch) - allowed:
        raise ConfigError("统一配置包含不支持的顶层字段。")
    for section in ("qq", "model", "ports", "cooperation"):
        if section in patch and not isinstance(patch[section], dict):
            raise ConfigError("qq、model、ports 必须是 JSON 对象。")
    if patch.get("onebotToken") in (None, ""):
        patch.pop("onebotToken", None)
    model = patch.get("model", {})
    if model.get("apiKey") in (None, ""):
        model.pop("apiKey", None)
    clear = model.pop("clearApiKey", False)
    if type(clear) is not bool:
        raise ConfigError("model.clearApiKey 必须是布尔值。")
    if clear:
        model["apiKey"] = ""
    return merge_dict(original, patch)


def is_account(value: Any) -> bool:
    # Exactly the Q-PET QqBridge.AccountId contract, including leading zeroes.
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9]{1,20}", value)) and value != "0"


def validate_cooperation(config: dict) -> None:
    value = config["cooperation"]
    if not isinstance(value, dict):
        raise ConfigError("cooperation 必须是 JSON 对象。")
    expected = {"enabled", "botQQ", "ownerQQ", "groups", "bridgeToken",
                "astrbotAgentUrl", "astrbotApiKey", "astrbotKeyId", "astrbotConfigId"}
    if set(value) != expected:
        raise ConfigError("协作配置字段不完整或包含不支持的字段。")
    if type(value["enabled"]) is not bool:
        raise ConfigError("协作模式开关必须是布尔值。")
    for key in ("botQQ", "ownerQQ"):
        if not isinstance(value[key], str) or value[key] and not is_account(value[key]):
            raise ConfigError("协作 QQ 号格式不正确。")
    if not isinstance(value["groups"], list) or any(not isinstance(item, str) or not is_account(item) for item in value["groups"]):
        raise ConfigError("协作群列表格式不正确。")
    if value["enabled"]:
        if not value["botQQ"] or not value["ownerQQ"]:
            raise ConfigError("启用协作模式需要机器人 QQ 和主人 QQ。")
        if not value["bridgeToken"] or not value["astrbotApiKey"] or not value["astrbotKeyId"]:
            raise ConfigError("启用协作模式需要桥接令牌和 AstrBot API 凭据。")
        if not isinstance(value["astrbotAgentUrl"], str) or not value["astrbotAgentUrl"].startswith("http://127.0.0.1:"):
            raise ConfigError("AstrBot Agent 地址必须是本机 HTTP 地址。")

def validate_input(config: dict) -> dict:
    result = copy.deepcopy(config)
    if set(result) != {"schemaVersion", "qq", "model", "ports", "onebotToken", "cooperation"}:
        raise ConfigError("统一配置字段不完整或包含不支持的字段。")
    if type(result["schemaVersion"]) is not int or result["schemaVersion"] != SCHEMA_VERSION:
        raise ConfigError("统一配置版本不受支持。")
    qq = result["qq"]
    model = result["model"]
    ports = result["ports"]
    if not all(isinstance(section, dict) for section in (qq, model, ports)):
        raise ConfigError("qq、model、ports 必须是 JSON 对象。")
    if set(qq) != {"enabled", "botQQ", "ownerQQ", "qpetGroups", "astrbotGroups", "maibotGroups", "qqPath"}:
        raise ConfigError("qq 配置字段不完整或包含不支持的字段。")
    if set(model) != {"enabled", "baseUrl", "id", "apiKey", "maxTokens", "allowEmptyApiKey"}:
        raise ConfigError("model 配置字段不完整或包含不支持的字段。")
    if any(type(v) is not bool for v in (qq["enabled"], model["enabled"], model["allowEmptyApiKey"])):
        raise ConfigError("enabled 和 allowEmptyApiKey 必须是布尔值。")
    for key in ("botQQ", "ownerQQ"):
        if not isinstance(qq[key], str) or qq[key] and not is_account(qq[key]):
            raise ConfigError("QQ 账号须为 1 至 20 位 ASCII 数字，且不能为 0。")
    if qq["botQQ"] and qq["botQQ"] == qq["ownerQQ"]:
        raise ConfigError("桌宠 QQ 与主人 QQ 必须使用不同账号。")
    if qq["enabled"] and not qq["botQQ"]:
        raise ConfigError("启用 QQ 前请填写桌宠 QQ 账号。")
    seen: set[str] = set()
    for key in ("qpetGroups", "astrbotGroups", "maibotGroups"):
        groups = qq[key]
        if not isinstance(groups, list) or len(groups) > 32 or any(not is_account(g) for g in groups):
            raise ConfigError("每个引擎最多填写 32 个群号；群号须为 1 至 20 位 ASCII 数字且不能为 0。")
        if len(set(groups)) != len(groups) or seen.intersection(groups):
            raise ConfigError("三个引擎的群号必须互不重复，避免重复回复。")
        seen.update(groups)
    if qq["enabled"] and not (qq["ownerQQ"] or seen):
        raise ConfigError("启用 QQ 前至少配置主人 QQ 或一个分配给引擎的群。")
    path = qq["qqPath"]
    if not isinstance(path, str) or len(path) > 4096 or any(ord(c) < 32 for c in path):
        raise ConfigError("QQ 程序路径格式不正确。")
    if path and (not PureWindowsPath(path).is_absolute() or PureWindowsPath(path).suffix.lower() != ".exe"):
        raise ConfigError("QQ 程序路径须为空（自动检测）或完整的 Windows EXE 路径。")
    validate_cooperation(result)
    if set(ports) != set(DEFAULT_PORTS) or any(type(p) is not int or not 1024 <= p <= 65535 for p in ports.values()):
        raise ConfigError("五个组件端口须完整填写，范围为 1024 至 65535。")
    if len(set(ports.values())) != len(ports):
        raise ConfigError("五个组件的监听端口不能重复。")
    if type(model["maxTokens"]) is not int or not 256 <= model["maxTokens"] <= 32768:
        raise ConfigError("生成预算须为 256 至 32768 token。")
    mid = model["id"]
    if not isinstance(mid, str) or mid and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+~\[\]-]{0,199}", mid):
        raise ConfigError("模型 ID 格式不受支持；请原样使用模型列表中的完整 ID。")
    if model["enabled"] and not mid:
        raise ConfigError("启用实时模型前请填写模型 ID。")
    base = model["baseUrl"]
    if not isinstance(base, str) or not base or len(base) > 2048 or any(ord(c) < 33 for c in base) or "\\" in base:
        raise ConfigError("模型接口地址格式不正确。")
    try:
        uri = urlsplit(base)
        host = uri.hostname or ""
        port = uri.port  # Validate malformed/out-of-range ports without printing the URI.
        loopback = host.lower() in {"127.0.0.1", "::1", "localhost"}
        if (uri.scheme not in ("http", "https") or not host or uri.username is not None
                or uri.password is not None or uri.query or uri.fragment
                or not loopback or port == 0):
            raise ValueError
    except ValueError:
        raise ConfigError("模型接口只允许本机 127.0.0.1 或 ::1 的 HTTP(S) 地址，且不能携带凭据、查询参数或片段。") from None
    # Q-PET LocalModel.LocalUri accepts literal loopback addresses only. Resolve
    # the spelling localhost without DNS, keeping the existing safety boundary.
    if host.lower() == "localhost":
        uri = uri._replace(netloc="127.0.0.1" + (f":{port}" if port is not None else ""))
    base = uri.geturl().rstrip("/")
    # All three consumers use the same OpenAI-compatible /v1 API root.
    model["baseUrl"] = base if base.endswith("/v1") else base + "/v1"
    for name, value, maximum in (("model.apiKey", model["apiKey"], 4096), ("onebotToken", result["onebotToken"], 2048)):
        if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 33 or ord(c) > 126 for c in value):
            raise ConfigError("API Key 和 OneBot Token 只能包含可打印 ASCII 字符，不能含空白或换行。")
        if name == "onebotToken" and not value:
            raise ConfigError("OneBot Token 不能为空，请先运行 init。")
    if model["enabled"] and not model["apiKey"] and not model["allowEmptyApiKey"]:
        raise ConfigError("启用实时模型前请填写 API Key；仅无鉴权本机接口可显式允许空 Key。")
    if model["allowEmptyApiKey"] and not model["apiKey"] and not loopback:
        raise ConfigError("空 API Key 仅允许用于本机接口。")
    return result


def _json_pairs(pairs: list[tuple[str, Any]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError("JSON 对象包含重复字段。")
        result[key] = value
    return result


def read_json_bytes(raw: bytes) -> dict:
    def invalid_constant(_: str) -> None:
        raise ValueError
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_json_pairs, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ConfigError("配置不是有效的 UTF-8 JSON 对象。") from None
    if not isinstance(value, dict):
        raise ConfigError("配置必须是 JSON 对象。")
    return value


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def toml_bytes(value: dict) -> bytes:
    """A small lossless-value TOML writer; comments/layout are not preserved.

    Handles nested arrays of tables, inline tables, dates, quoted keys, and all
    scalar types returned by tomllib.  No upstream config code is executed.
    """
    def quote(text: str) -> str:
        return json.dumps(text, ensure_ascii=False)

    def key(text: str) -> str:
        return text if re.fullmatch(r"[A-Za-z0-9_-]+", text) else quote(text)

    def scalar(item: Any) -> str:
        if isinstance(item, str):
            return quote(item)
        if type(item) is bool:
            return "true" if item else "false"
        if type(item) is int:
            return str(item)
        if type(item) is float:
            if math.isnan(item):
                return "nan"
            if math.isinf(item):
                return "inf" if item > 0 else "-inf"
            return repr(item)
        if isinstance(item, (dt.datetime, dt.date, dt.time)):
            return item.isoformat()
        if isinstance(item, list):
            return "[" + ", ".join(scalar(v) for v in item) + "]"
        if isinstance(item, dict):
            return "{ " + ", ".join(key(k) + " = " + scalar(v) for k, v in item.items()) + " }"
        raise ConfigError("TOML 配置包含不支持的值类型。")

    lines = ["# Managed Q-PET suite fields; other values are retained on apply."]

    def table(node: dict, path: list[str], header: str = "") -> None:
        if header:
            lines.extend(["", header])
        for k, v in node.items():
            if isinstance(v, dict) or isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                continue
            lines.append(key(k) + " = " + scalar(v))
        for k, v in node.items():
            child = [*path, k]
            dotted = ".".join(key(part) for part in child)
            if isinstance(v, dict):
                table(v, child, "[" + dotted + "]")
            elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                for item in v:
                    table(item, child, "[[" + dotted + "]]")
    table(value, [])
    encoded = ("\n".join(lines) + "\n").encode("utf-8")
    try:
        tomllib.loads(encoded.decode("utf-8"))
    except tomllib.TOMLDecodeError:
        raise ConfigError("无法安全序列化已有 TOML 配置；未写入任何文件。") from None
    return encoded


class Files:
    def __init__(self, root: Path):
        self.root = Path(os.path.abspath(root.expanduser()))
        if self.root.is_symlink():
            raise ConfigError("套件目录不能是符号链接。")
        self.pending: dict[Path, bytes] = {}

    def path(self, relative: str) -> Path:
        path = self.root / relative
        if ".." in Path(relative).parts or Path(relative).is_absolute():
            raise ConfigError("配置路径超出套件目录。")
        cursor = path
        while cursor != self.root.parent:
            if cursor.is_symlink() or getattr(cursor, "is_junction", lambda: False)():
                raise ConfigError("配置目录含符号链接或连接点；请使用普通目录。")
            if cursor == self.root:
                break
            cursor = cursor.parent
        if path.exists() and not path.is_file():
            raise ConfigError("预期的配置文件被同名目录占用。")
        return path

    def read(self, relative: str) -> dict:
        path = self.path(relative)
        if not path.exists():
            return {}
        try:
            if path.stat().st_size > MAX_CONFIG_BYTES:
                raise ConfigError("已有配置文件过大，未进行修改。")
            raw = path.read_bytes()
            if path.suffix == ".toml":
                return tomllib.loads(raw.decode("utf-8-sig"))
            return read_json_bytes(raw)
        except (UnicodeError, tomllib.TOMLDecodeError):
            raise ConfigError("已有 TOML 配置无法解析；未写入任何文件。") from None

    def put(self, relative: str, content: dict) -> None:
        path = self.path(relative)
        self.pending[path] = toml_bytes(content) if path.suffix == ".toml" else json_bytes(content)

    def commit(self) -> None:
        # Parse/build all configs first. Stage atomically; retain originals only in
        # memory for ordinary write failures, never create credential backup files.
        originals: dict[Path, bytes | None] = {}
        staged: dict[Path, Path] = {}
        replaced: list[Path] = []
        try:
            for path, raw in self.pending.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                originals[path] = path.read_bytes() if path.exists() else None
                fd, temporary = tempfile.mkstemp(prefix=".qpet-config-", dir=path.parent)
                temp = Path(temporary)
                staged[path] = temp
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                if os.name != "nt":
                    temp.chmod(0o600)
            for path, temporary in staged.items():
                os.replace(temporary, path)
                replaced.append(path)
        except OSError:
            for path in reversed(replaced):
                try:
                    if originals[path] is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_bytes(originals[path])
                except OSError:
                    pass
            raise ConfigError("写入配置失败。请保持组件停止，检查目录权限并重新应用配置。") from None
        finally:
            for temporary in staged.values():
                temporary.unlink(missing_ok=True)


def upsert(items: list, key: str, value: str, patch: dict) -> dict:
    if any(not isinstance(item, dict) for item in items):
        raise ConfigError("已有配置列表包含非对象条目。")
    matches = [item for item in items if item.get(key) == value]
    if len(matches) > 1:
        raise ConfigError("已有配置中的套件条目重复，未进行修改。")
    current = matches[0] if matches else {key: value}
    merged = merge_dict(current, patch)
    if matches:
        items[items.index(current)] = merged
    else:
        items.append(merged)
    return merged


def llbot_version() -> str:
    path = Path(__file__).resolve().parents[2] / "deploy" / "components.lock.json"
    try:
        lock = read_json_bytes(path.read_bytes())
        versions = {k: v["version"] for k, v in lock["components"].items()}
        if any(versions.get(k) != v for k, v in {
            "llbot": "9.0.6", "astrbot": "4.29.4", "maibot": "1.4.8",
            "maiOneBot": "1.3.3", "ntqq": "1.0.5", "onebot11": "1.0.4",
        }.items()):
            raise ConfigError("组件版本与配置生成器不一致；更新组件时请同时更新配置适配代码。")
        return versions["llbot"]
    except (OSError, KeyError, TypeError):
        raise ConfigError("找不到有效的 deploy/components.lock.json。") from None


def configure_llbot(files: Files, config: dict, version: str) -> None:
    base = f"apps/llbot/{version}/bin/llbot/data"
    qq, ports, token = config["qq"], config["ports"], config["onebotToken"]
    manager = files.read(base + "/manager.json")
    manager["gateway"] = merge_dict(object_at(manager, "gateway"), {"host": "127.0.0.1", "port": ports["llbotWeb"]})
    manager["defaultInstance"] = INSTANCE
    object_at(manager, "instances").setdefault(INSTANCE, {})["autostart"] = True
    files.put(base + "/manager.json", manager)
    settings_path = base + f"/instances/{INSTANCE}/settings.json"
    settings = files.read(settings_path)
    settings.setdefault("log", True)
    settings.setdefault("logLevel", "info")
    settings["webui"] = merge_dict(object_at(settings, "webui"), {"enable": True, "host": "127.0.0.1", "port": ports["llbotWeb"]})
    files.put(settings_path, settings)
    plugins_path = base + f"/instances/{INSTANCE}/plugins.json"
    plugins = files.read(plugins_path)
    if plugins.get("version", 1) != 1:
        raise ConfigError("LLBot 插件配置版本不受支持。")
    plugins["version"] = 1
    entries = list_at(plugins, "entries")
    ntqq = upsert(entries, "id", "qpet-suite-ntqq", {
        "name": NTQQ, "disabled": False,
        "config": {"mode": "native", "protocol": "linux", "nativeQQ": {"qqPath": qq["qqPath"]}},
    })
    # LLBot itself sets this after a successful interactive login. Do not create
    # credentials, accept licenses, or force an account switch on the user's behalf.
    nt_settings = object_at(ntqq, "config")
    nt_settings.setdefault("autoLoginUin", "")
    if qq["botQQ"] and nt_settings["autoLoginUin"] and nt_settings["autoLoginUin"] != qq["botQQ"]:
        # A user-selected account change must not silently log into the previous
        # account. Leave the new account's authentication to LLBot's own UI.
        nt_settings["autoLoginUin"] = ""
    common = {"heartInterval": 60000, "token": token, "messageFormat": "array",
              "reportSelfMessage": False, "reportOfflineMessage": False, "debug": False}
    ob = upsert(entries, "id", "qpet-suite-onebot", {"name": ONEBOT, "disabled": False})
    connect = list_at(object_at(ob, "config"), "connect")
    upsert(connect, "name", "qpet-suite-forward", {
        **common, "type": "ws", "enable": qq["enabled"], "host": "127.0.0.1", "port": ports["onebot"],
    })
    upsert(connect, "name", "qpet-suite-astrbot", {
        **common, "type": "ws-reverse",
        "enable": qq["enabled"] and bool(qq["astrbotGroups"]),
        "url": f"ws://127.0.0.1:{ports['astrbotWs']}/ws",
    })
    trusted = list_at(plugins, "trusted")
    for package in (NTQQ, ONEBOT):
        if package not in trusted:
            trusted.append(package)
    files.put(plugins_path, plugins)


def configure_astrbot(files: Files, config: dict) -> None:
    path = "instances/astrbot/data/cmd_config.json"
    astr = files.read(path)
    qq, model, ports = config["qq"], config["model"], config["ports"]
    astr.setdefault("config_version", 5)
    settings = object_at(astr, "platform_settings")
    settings.update({
        "enable_id_white_list": True, "id_whitelist": qq["astrbotGroups"] or [DENY_ALL],
        "wl_ignore_admin_on_group": False, "wl_ignore_admin_on_friend": False,
        "ignore_bot_self_message": True, "no_permission_reply": False,
    })
    object_at(astr, "dashboard").update({"host": "127.0.0.1", "port": ports["astrbotWeb"]})
    upsert(list_at(astr, "platform"), "id", "qpet-suite-qq", {
        "type": "aiocqhttp", "enable": qq["enabled"] and bool(qq["astrbotGroups"]),
        "ws_reverse_host": "127.0.0.1", "ws_reverse_port": ports["astrbotWs"],
        "ws_reverse_token": config["onebotToken"],
    })
    upsert(list_at(astr, "provider_sources"), "id", ASTR_PROVIDER, {
        "provider": "openai", "type": "openai_chat_completion", "provider_type": "chat_completion",
        "enable": model["enabled"], "key": [model["apiKey"]], "api_base": model["baseUrl"],
        "timeout": 120, "proxy": "",
        # An explicit empty header avoids an invalid trailing-space "Bearer "
        # value in the OpenAI SDK when a loopback endpoint needs no credentials.
        "custom_headers": {} if model["apiKey"] else {"Authorization": ""},
    })
    suite_model = upsert(list_at(astr, "provider"), "id", ASTR_MODEL, {
        "provider_source_id": ASTR_PROVIDER, "enable": model["enabled"],
        "model": model["id"] or "qpet-unconfigured",
        "custom_extra_body": {"max_tokens": model["maxTokens"]},
    })
    # Remove a stale empty Authorization override when a key is later supplied;
    # upsert otherwise intentionally preserves unknown headers and extra fields.
    source = next(item for item in astr["provider_sources"] if item["id"] == ASTR_PROVIDER)
    for key in list(source.get("custom_headers", {})):
        if key.lower() == "authorization":
            del source["custom_headers"][key]
    if not model["apiKey"]:
        source["custom_headers"]["Authorization"] = ""
    object_at(astr, "provider_settings")["enable"] = model["enabled"]
    runner = object_at(astr, "agent_runner")
    runner["runner_type"] = "local"
    object_at(object_at(runner, "config"), "model")["provider_id"] = suite_model["id"]
    # Active replies stay an explicit per-engine choice after basic routing works.
    object_at(object_at(astr, "provider_ltm_settings"), "active_reply").setdefault("enable", False)
    files.put(path, astr)


def configure_maibot(files: Files, config: dict) -> None:
    base = "instances/maibot"
    qq, model, ports = config["qq"], config["model"], config["ports"]
    bot_path = base + "/config/bot_config.toml"
    model_path = base + "/config/model_config.toml"
    if not files.path(bot_path).exists() or not files.path(model_path).exists():
        raise ConfigError("MaiBot 尚未初始化。请先运行安装脚本或 maibot init --directory 对应实例目录。")
    bot = files.read(bot_path)
    object_at(bot, "bot").update({"platform": "qq", "qq_account": qq["botQQ"]})
    object_at(bot, "debug")["enable_console_input"] = False
    files.put(bot_path, bot)
    host_path = base + "/host/config.toml"
    host = files.read(host_path)
    object_at(host, "webui").update({"enabled": True, "hosts": ["127.0.0.1"], "port": ports["maibotWeb"]})
    files.put(host_path, host)
    models = files.read(model_path)
    catalog_path = base + "/host/model_catalog.toml"
    has_shared_catalog = files.path(catalog_path).exists()
    catalog = files.read(catalog_path) if has_shared_catalog else models
    if has_shared_catalog and catalog.get("inner", {}).get("version") != "3.0.0":
        raise ConfigError("MaiBot 公共模型目录版本不受支持。")
    has_suite_provider = any(isinstance(item, dict) and item.get("name") == MAI_PROVIDER
                             for item in list_at(catalog, "api_providers"))
    if model["enabled"] or has_suite_provider:
        upsert(list_at(catalog, "api_providers"), "name", MAI_PROVIDER, {
            "base_url": model["baseUrl"], "api_key": model["apiKey"],
            "client_type": "openai", "auth_type": "bearer" if model["apiKey"] else "none",
            "max_retry": 2, "timeout": 120,
        })
        upsert(list_at(catalog, "models"), "name", MAI_MODEL, {
            "model_identifier": model["id"] or "qpet-unconfigured", "model_type": "llm", "api_provider": MAI_PROVIDER,
            "max_tokens": model["maxTokens"], "visual": False,
        })
        if model["enabled"]:
            tasks = object_at(models, "model_task_config")
            for task in ("utils", "replyer", "planner"):
                object_at(tasks, task).update({"model_list": [MAI_MODEL], "max_tokens": model["maxTokens"]})
    if has_shared_catalog:
        files.put(catalog_path, catalog)
    files.put(model_path, models)
    adapter_path = base + f"/plugins/{MAI_PLUGIN_DIR}/config.toml"
    adapter = files.read(adapter_path)
    object_at(adapter, "plugin").update({
        "enabled": qq["enabled"] and model["enabled"] and bool(qq["maibotGroups"]),
        "config_version": "2.8.0",
    })
    object_at(adapter, "client").update({
        "client_type": "onebot_v11", "server": "127.0.0.1", "port": ports["onebot"],
        "token": config["onebotToken"], "connection_id": INSTANCE,
    })
    object_at(adapter, "debug")["ignore_self_message"] = True
    files.put(adapter_path, adapter)
    policy_path = base + "/config/adapter_policy.toml"
    policy = files.read(policy_path)
    defaults = object_at(policy, "defaults")
    for kind in ("group", "private"):
        object_at(defaults, kind).update({"default_action": "block", "allow_ids": [], "deny_ids": []})
    entries = list_at(policy, "adapters")
    # The marker is metadata ignored by the upstream selector; actual selection
    # uses the real plugin/platform/account fields. It survives account changes.
    upsert(entries, "qpet_suite", INSTANCE, {
        "plugin_id": MAI_PLUGIN, "platform": "qq", "account_id": qq["botQQ"],
        "group": {"default_action": "block", "allow_ids": qq["maibotGroups"], "deny_ids": []},
        "private": {"default_action": "block", "allow_ids": [], "deny_ids": []},
    })
    files.put(policy_path, policy)


def public_state(config: dict, configured: bool) -> dict:
    return {
        "schemaVersion": SCHEMA_VERSION, "configured": configured,
        "qqEnabled": config["qq"]["enabled"], "modelEnabled": config["model"]["enabled"],
        "ports": dict(config["ports"]),
        "groupCounts": {name: len(config["qq"][name + "Groups"]) for name in ("qpet", "astrbot", "maibot")},
        "cooperationEnabled": config["cooperation"]["enabled"],
        "cooperationGroups": len(config["cooperation"]["groups"]),
        "hasOwnerQQ": bool(config["qq"]["ownerQQ"]),
        "hasApiKey": bool(config["model"]["apiKey"]),
        "hasOnebotToken": bool(config["onebotToken"]),
        "llbotInstance": INSTANCE,
        "memory": "separate-per-engine",
    }


def ensure_fresh_instances(files: Files, version: str) -> None:
    """Never adopt a pre-existing running/custom workspace behind the user's back."""
    if files.path(f"apps/llbot/{version}/bin/llbot/data/manager.json").exists():
        raise ConfigError("检测到未由套件管理的 LLBot 实例；请使用新的套件安装目录。")
    astr = files.read("instances/astrbot/data/cmd_config.json")
    if astr.get("platform") or astr.get("provider_sources") or astr.get("provider"):
        raise ConfigError("检测到已有 AstrBot 连接或模型配置；请使用新的套件安装目录。")
    bot = files.read("instances/maibot/config/bot_config.toml")
    if object_at(bot, "bot").get("qq_account"):
        raise ConfigError("检测到已有 MaiBot QQ 账号；请使用新的套件安装目录。")
    if files.path("instances/maibot/host/model_catalog.toml").exists():
        raise ConfigError("检测到已有 MaiBot 工作区；请使用新的套件安装目录。")


def prepare(files: Files, config: dict, configured: bool) -> dict:
    version = llbot_version()
    configure_llbot(files, config, version)
    configure_astrbot(files, config)
    configure_maibot(files, config)
    state = public_state(config, configured)
    files.put("config/suite.json", config)
    files.put("state/configuration.json", state)
    return state


def run(root: Path, command: str, patch: dict | None = None) -> dict:
    files = Files(root)
    private_path = files.path("config/suite.json")
    if command == "status":
        # Only our allowlisted public schema is returned, never arbitrary files.
        state = files.read("state/configuration.json")
        if not state:
            return {"ok": True, "schemaVersion": SCHEMA_VERSION, "configured": False, "ports": dict(DEFAULT_PORTS)}
        allowlist = public_state(default_config(), False).keys()
        return {"ok": True, **{k: state[k] for k in allowlist if k in state}}
    if command == "init":
        if private_path.exists():
            config = validate_input(files.read("config/suite.json"))
            previous = files.read("state/configuration.json")
            return {"ok": True, **public_state(config, bool(previous.get("configured"))), "unchanged": True}
        ensure_fresh_instances(files, llbot_version())
        config = validate_input(default_config())
        state = prepare(files, config, False)
        files.commit()
        return {"ok": True, **state}
    if not private_path.exists():
        raise ConfigError("尚未初始化统一配置，请先运行安装脚本或 init。")
    config = validate_input(merge_input(files.read("config/suite.json"), patch or {}))
    state = prepare(files, config, True)
    if command == "apply":
        files.commit()
    elif command != "validate":
        raise ConfigError("不支持此配置命令。")
    return {"ok": True, **state, "validated": True, "applied": command == "apply"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "validate", "apply", "status"):
        command = commands.add_parser(name)
        if name in ("validate", "apply"):
            command.add_argument("--stdin", action="store_true", help="Read a partial JSON patch from stdin")
    args = parser.parse_args(argv)
    try:
        patch = None
        if getattr(args, "stdin", False):
            raw = sys.stdin.buffer.read(MAX_JSON_BYTES + 1)
            if len(raw) > MAX_JSON_BYTES:
                raise ConfigError("输入 JSON 过大。")
            patch = read_json_bytes(raw)
        result = run(args.root, args.command, patch)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except ConfigError as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        # Exception details may contain a credential or a user-selected path.
        print(json.dumps({"ok": False, "error": "无法读取或应用统一配置；请检查文件格式、权限和组件版本。"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
