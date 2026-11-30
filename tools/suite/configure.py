#!/usr/bin/env python3
"""Configure the pinned Q-PET companion suite without starting or contacting it.

Python 3.11+; standard library only.  See CONFIGURATION.md for the private input
contract and upstream schema references.  stdout is a single redacted JSON object.
Never put credentials in command-line arguments; use ``apply --stdin``.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import copy
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import sqlite3
import sys
import tempfile
import tomllib
import uuid
from typing import Any
from urllib.parse import urlsplit

SCHEMA_VERSION = 1
INSTANCE = "qpet-suite"
NTQQ = "@luckylillia-dev/plugin-nt-protocol"
ONEBOT = "@luckylillia-dev/plugin-onebot11"
MAI_PLUGIN = "maibot-team.snowluma-adapter"
MAI_PLUGIN_DIR = "MaiBot-SnowLuma-Adapter"
MAI_BRIDGE = "qpet.cooperation-bridge"
ASTR_PROVIDER = "qpet-suite"
ASTR_MODEL = "qpet-suite/model"
MAI_PROVIDER = "qpet-suite"
MAI_MODEL = "qpet-suite-model"
ASTR_PERSONA = "qpet-suite"
MAI_DEFAULT_PERSONALITY = "是女大学生，现在正在上网聊天。一般不包容且善良，但有时候有点一反常态，表现出锐利攻击性。善于用人类的角度思考问题，聊天比较日常。"
DENY_ALL = "qpet-suite:deny-all"
MAX_JSON_BYTES = 128 * 1024
MAX_CONFIG_BYTES = 8 * 1024 * 1024
MODEL_ROLES = {"vision": ("vlm", "llm"), "stt": ("voice", "asr"),
               "tts": ("tts", "tts"), "embedding": ("embedding", "embedding")}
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
            "agentBackend": "proxy",
        },
        "capabilities": {
            **{name: {"mode": "native", "modelId": ""} for name in MODEL_ROLES},
            "tts": {"mode": "native", "modelId": "", "voice": "alloy"},
            "urlReaderEnabled": True,
        },
        "persona": {"mode": "native", "name": "", "prompt": "", "voice": ""},
        "ports": dict(DEFAULT_PORTS),
        "cooperation": {
            "enabled": False, "dialogueAgent": "maibot", "toolAgent": "astrbot", "astrbotNativeEvents": False,
            "botQQ": "", "ownerQQ": "", "groups": [],
            "bridgeToken": secrets.token_hex(32),
            "astrbotAgentUrl": "http://127.0.0.1:6185/",
            "astrbotApiKey": "abk_" + secrets.token_urlsafe(32),
            "astrbotKeyId": str(uuid.uuid4()), "astrbotConfigId": "default",
        },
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


def supported_fields(value: Any, template: Any, *, reject_unknown: bool = False) -> Any:
    """Project saved fields, or enforce the recursive HTTP patch allowlist."""
    if not isinstance(value, dict) or not isinstance(template, dict):
        return copy.deepcopy(value)
    if reject_unknown and set(value) - set(template):
        raise ConfigError("统一配置输入包含不支持的字段。")
    return {key: supported_fields(item, template[key], reject_unknown=reject_unknown)
            for key, item in value.items() if key in template}


def merge_input(original: dict, patch: dict) -> dict:
    if not isinstance(patch, dict):
        raise ConfigError("输入必须是 JSON 对象。")
    patch = copy.deepcopy(patch)
    allowed = {
        "schemaVersion", "qq", "model", "ports", "onebotToken", "cooperation", "capabilities", "persona",
    }
    if set(patch) - allowed:
        raise ConfigError("统一配置包含不支持的顶层字段。")
    template = default_config()
    template["model"]["clearApiKey"] = False
    supported_fields(patch, template, reject_unknown=True)
    for section in ("qq", "model", "ports", "cooperation", "capabilities", "persona"):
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
    previous_model = original.get("model", {})
    if isinstance(model.get("baseUrl"), str) and previous_model.get("apiKey") and not model.get("apiKey") and not clear:
        try:
            old = urlsplit(previous_model.get("baseUrl", ""))
            new = urlsplit(model["baseUrl"])
        except (ValueError, TypeError):
            raise ConfigError("模型接口地址格式不正确。") from None
        if (old.scheme, old.netloc.lower()) != (new.scheme, new.netloc.lower()):
            raise ConfigError("接口主机或端口已更换，请重新填写对应 API Key，避免发送旧密钥。")
    cooperation = patch.get("cooperation", {})
    for key in ("bridgeToken", "astrbotApiKey", "astrbotKeyId", "astrbotConfigId"):
        if cooperation.get(key) in (None, ""):
            cooperation.pop(key, None)
    result = migrate_config(merge_dict(migrate_config(original), patch))
    # QQ identity has one source. Old cooperative snapshots stored a duplicate.
    result["cooperation"]["botQQ"] = result["qq"]["botQQ"]
    result["cooperation"]["ownerQQ"] = result["qq"]["ownerQQ"]
    result["cooperation"]["astrbotAgentUrl"] = f"http://127.0.0.1:{result['ports']['astrbotWeb']}/"
    return result


def migrate_config(config: dict) -> dict:
    """Fill new optional fields without replacing settings or existing keys."""
    result = copy.deepcopy(config)
    if not isinstance(result, dict):
        raise ConfigError("统一配置必须是对象。")
    # Check disk schema before applying a request. A schemaVersion=1 request
    # must not downgrade an unreadable future document to our current schema.
    if type(result.get("schemaVersion")) is not int or result["schemaVersion"] != SCHEMA_VERSION:
        raise ConfigError("统一配置版本不受支持。")
    defaults = default_config()
    for section in ("qq", "model", "ports", "cooperation", "capabilities", "persona"):
        target = object_at(result, section)
        for key, value in defaults[section].items():
            target.setdefault(key, value)
    for name in MODEL_ROLES:
        role = object_at(result["capabilities"], name)
        for key, value in defaults["capabilities"][name].items():
            role.setdefault(key, value)
    cooperation = result["cooperation"]
    for key in ("bridgeToken", "astrbotApiKey", "astrbotKeyId", "astrbotConfigId"):
        if cooperation.get(key) == "":
            cooperation[key] = defaults["cooperation"][key]
    return result


def runtime_config(saved: dict) -> dict:
    """Project an on-disk document onto the known schema before using it.

    Unknown fields belong to the user's persisted document, never to process
    options, generated upstream configuration or public HTTP responses. HTTP
    patches still pass the strict merge_input/validate_input path unchanged.
    """
    return supported_fields(saved, default_config())


def is_account(value: Any) -> bool:
    # Exactly the Q-PET QqBridge.AccountId contract, including leading zeroes.
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9]{1,20}", value)) and value != "0"


def validate_cooperation(config: dict) -> None:
    value = config["cooperation"]
    if not isinstance(value, dict):
        raise ConfigError("cooperation 必须是 JSON 对象。")
    expected = {"enabled", "dialogueAgent", "toolAgent", "astrbotNativeEvents", "botQQ", "ownerQQ", "groups", "bridgeToken",
                "astrbotAgentUrl", "astrbotApiKey", "astrbotKeyId", "astrbotConfigId"}
    if set(value) != expected:
        raise ConfigError("协作配置字段不完整或包含不支持的字段。")
    if type(value["enabled"]) is not bool or type(value["astrbotNativeEvents"]) is not bool:
        raise ConfigError("协作模式开关必须是布尔值。")
    if value["dialogueAgent"] not in ("qpet", "maibot", "astrbot") or value["toolAgent"] not in ("astrbot", "disabled"):
        raise ConfigError("对话引擎可选 Q-PET、MaiBot 或 AstrBot；工具引擎可选 AstrBot 或关闭。")
    for key in ("botQQ", "ownerQQ"):
        if not isinstance(value[key], str) or value[key] and not is_account(value[key]):
            raise ConfigError("协作 QQ 号格式不正确。")
    if (not isinstance(value["groups"], list) or len(value["groups"]) > 32
            or any(not is_account(item) for item in value["groups"])
            or len(set(value["groups"])) != len(value["groups"])):
        raise ConfigError("协作群列表格式不正确。")
    for key in ("bridgeToken", "astrbotApiKey", "astrbotKeyId", "astrbotConfigId"):
        text = value[key]
        if not isinstance(text, str) or not text or len(text) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in text):
            raise ConfigError("内部协作凭据格式不正确；请重新运行初始化。")
    if value["astrbotAgentUrl"] != f"http://127.0.0.1:{config['ports']['astrbotWeb']}/":
        raise ConfigError("内部 AstrBot 地址必须与套件管理端口一致。")
    if value["enabled"]:
        if not config["model"]["enabled"]:
            raise ConfigError("启用协作引擎前请开启实时模型并填写接口、模型和 API Key。")
        if value["dialogueAgent"] == "qpet" and value["toolAgent"] != "disabled":
            raise ConfigError("Q-PET 对话路线不调用 AstrBot 工具；需要工具协作请选择 MaiBot 或 AstrBot。")
        if (value["dialogueAgent"] != "qpet" or value["toolAgent"] != "disabled") and config["model"]["agentBackend"] != "proxy":
            raise ConfigError("MaiBot 和 AstrBot 使用统一 API；CLI 路线仅适用于 Q-PET 对话且关闭 AstrBot 工具时。")

def validate_input(config: dict) -> dict:
    result = copy.deepcopy(config)
    if set(result) != {"schemaVersion", "qq", "model", "ports", "onebotToken", "cooperation", "capabilities", "persona"}:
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
    if set(model) != {"enabled", "baseUrl", "id", "apiKey", "maxTokens", "allowEmptyApiKey", "agentBackend"}:
        raise ConfigError("model 配置字段不完整或包含不支持的字段。")
    if any(type(v) is not bool for v in (qq["enabled"], model["enabled"], model["allowEmptyApiKey"])):
        raise ConfigError("enabled 和 allowEmptyApiKey 必须是布尔值。")
    if model["agentBackend"] not in ("proxy", "pi", "codex"):
        raise ConfigError("Q-PET 模型路线可选统一 API、pi 或 Codex。")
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
    if qq["enabled"] and not (qq["ownerQQ"] or seen or result["cooperation"].get("groups")):
        raise ConfigError("启用 QQ 前至少配置主人 QQ 或一个分配给引擎的群。")
    path = qq["qqPath"]
    if not isinstance(path, str) or len(path) > 4096 or any(ord(c) < 32 for c in path):
        raise ConfigError("QQ 程序路径格式不正确。")
    if path and (not PureWindowsPath(path).is_absolute() or PureWindowsPath(path).suffix.lower() != ".exe"):
        raise ConfigError("QQ 程序路径须为空（自动检测）或完整的 Windows EXE 路径。")
    validate_cooperation(result)
    if set(ports) != set(DEFAULT_PORTS) or any(type(p) is not int or not 1024 <= p <= 65535 for p in ports.values()):
        raise ConfigError("七个组件端口须完整填写，范围为 1024 至 65535。")
    if len(set(ports.values())) != len(ports):
        raise ConfigError("组件的监听端口不能重复。")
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
                or (uri.scheme != "https" and not loopback) or port == 0):
            raise ValueError
    except ValueError:
        raise ConfigError("模型接口允许 HTTPS 或本机 HTTP，不能携带凭据、查询参数或片段。") from None
    # Q-PET LocalModel.LocalUri accepts literal loopback addresses only. Resolve
    # the spelling localhost without DNS, keeping the existing safety boundary.
    if host.lower() == "localhost":
        uri = uri._replace(netloc="127.0.0.1" + (f":{port}" if port is not None else ""))
    base = uri.geturl().rstrip("/")
    # Add /v1 only for a bare origin. Preserve provider-specific API roots.
    if uri.path.rstrip("/").endswith(("/chat/completions", "/models", "/responses")):
        raise ConfigError("请填写 API 根地址（如 /v1），不要填写 /chat/completions、/models 或 /responses。")
    model["baseUrl"] = base if uri.path.rstrip("/") else base + "/v1"
    for name, value, maximum in (("model.apiKey", model["apiKey"], 4096), ("onebotToken", result["onebotToken"], 2048)):
        if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 33 or ord(c) > 126 for c in value):
            raise ConfigError("API Key 和 OneBot Token 只能包含可打印 ASCII 字符，不能含空白或换行。")
        if name == "onebotToken" and not value:
            raise ConfigError("OneBot Token 不能为空，请先运行 init。")
    if model["enabled"] and not model["apiKey"] and not model["allowEmptyApiKey"]:
        raise ConfigError("启用实时模型前请填写 API Key；仅无鉴权本机接口可显式允许空 Key。")
    if model["allowEmptyApiKey"] and not model["apiKey"] and not loopback:
        raise ConfigError("空 API Key 仅允许用于本机接口。")
    validate_capabilities(result)
    return result


def validate_capabilities(config: dict) -> None:
    capabilities = config["capabilities"]
    if not isinstance(capabilities, dict) or set(capabilities) != {*MODEL_ROLES, "urlReaderEnabled"}:
        raise ConfigError("扩展能力配置字段不完整或不受支持。")
    if type(capabilities["urlReaderEnabled"]) is not bool:
        raise ConfigError("网页读取开关必须是布尔值。")
    for name in MODEL_ROLES:
        role = capabilities[name]
        if not isinstance(role, dict) or set(role) != ({"mode", "modelId", "voice"} if name == "tts" else {"mode", "modelId"}):
            raise ConfigError("扩展模型仅接受管理方式、模型 ID 和语音音色。")
        if role["mode"] not in ("native", "shared", "disabled"):
            raise ConfigError("扩展能力请选择保留原生设置、使用统一 API 或关闭。")
        mid = role["modelId"]
        if not isinstance(mid, str) or mid and (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+~\[\]-]{0,199}", mid)
                                                or mid.lower().startswith(("sk-", "abk_", "bearer"))):
            raise ConfigError("扩展模型 ID 无效，请填写对应能力的完整模型 ID，不要填写 API Key。")
        if role["mode"] == "shared" and not mid:
            raise ConfigError("使用统一 API 的扩展能力必须选择对应模型；留空请改选保留原生设置。")
        if name == "tts" and (not isinstance(role["voice"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,119}", role["voice"])):
            raise ConfigError("语音音色须为服务商支持的非空标识。")
    persona = config["persona"]
    if not isinstance(persona, dict) or set(persona) != {"mode", "name", "prompt", "voice"} or persona["mode"] not in ("native", "shared"):
        raise ConfigError("角色配置请选择保留原生设定或统一角色。")
    for key, maximum in (("name", 120), ("prompt", 12000), ("voice", 2000)):
        text = persona[key]
        if not isinstance(text, str) or len(text) > maximum or "\0" in text:
            raise ConfigError("角色名称、设定或表达风格格式不正确。")
    if persona["mode"] == "shared" and not all(persona[key].strip() for key in ("name", "prompt", "voice")):
        raise ConfigError("启用统一角色前请填写名称、角色设定和表达风格。")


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

    def view(self, relative: str) -> dict:
        """Inspect generated configuration without changing read-before-write semantics."""
        path = self.path(relative)
        if path not in self.pending:
            return self.read(relative)
        raw = self.pending[path]
        return tomllib.loads(raw.decode("utf-8")) if path.suffix == ".toml" else read_json_bytes(raw)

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


def configuration_versions(lock: dict) -> dict[str, str]:
    # New patch/minor releases are admitted only through the upstream workflow's
    # actual configuration, local-wheel and duplex runtime gates. A new major
    # still needs an explicit adapter migration rather than a version bump.
    minimums = {"llbot": (9, 0, 6), "astrbot": (4, 29, 4), "maibot": (1, 4, 8),
                "maiOneBot": (1, 3, 3), "ntqq": (1, 0, 5), "onebot11": (1, 0, 4)}
    if not isinstance(lock, dict) or lock.get("schemaVersion") != 1:
        raise ConfigError("组件版本锁格式不受当前配置生成器支持。")
    result = {}
    for name, minimum in minimums.items():
        spec = lock.get("components", {}).get(name, {})
        version = spec.get("version", "") if isinstance(spec, dict) else ""
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ConfigError("组件必须使用已固定的正式版本。")
        numbers = tuple(int(part) for part in version.split("."))
        if numbers[0] != minimum[0] or numbers < minimum:
            raise ConfigError("组件超出当前配置适配器支持的版本系列，需要先迁移适配代码。")
        if not isinstance(spec.get("sourceCommit"), str) or not re.fullmatch(r"[0-9a-f]{40}", spec["sourceCommit"]):
            raise ConfigError("组件源码必须固定到完整提交。")
        result[name] = version
    return result


def llbot_version() -> str:
    path = Path(__file__).resolve().parents[2] / "deploy" / "components.lock.json"
    try:
        lock = read_json_bytes(path.read_bytes())
        return configuration_versions(lock)["llbot"]
    except (OSError, KeyError, TypeError):
        raise ConfigError("找不到有效的 deploy/components.lock.json。") from None


def llbot_data_path(files: Files, version: str) -> str:
    working_directory = files.read("state/install.json").get("paths", {}).get("llbotWorkingDirectory")
    if not working_directory:
        return f"apps/llbot/{version}/bin/llbot/data"
    try:
        path = Path(working_directory)
        if not path.is_absolute():
            raise ValueError
        relative = path.relative_to(files.root)
        # Files.path additionally rejects symlinks/junctions and traversal.
        result = (relative / "data").as_posix()
        files.path(result + "/manager.json")
        return result
    except (ValueError, TypeError):
        raise ConfigError("LLBot 工作目录必须位于本套件目录中。") from None


def configure_llbot(files: Files, config: dict, version: str) -> None:
    base = llbot_data_path(files, version)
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
        "enable": qq["enabled"] and bool(qq["astrbotGroups"]) and not config["cooperation"]["enabled"],
        "url": f"ws://127.0.0.1:{ports['astrbotWs']}/ws",
    })
    trusted = list_at(plugins, "trusted")
    for package in (NTQQ, ONEBOT):
        if package not in trusted:
            trusted.append(package)
    files.put(plugins_path, plugins)


def read_persona() -> dict:
    path = Path(__file__).resolve().parents[2] / "personas" / "qpet.json"
    try:
        if path.stat().st_size > 16 * 1024:
            raise ConfigError("默认角色文件过大。")
        source = read_json_bytes(path.read_bytes())
        name, voice, rules = source["name"], source["voice"], source["rules"]
        identity = source.get("identity", "蓝发鲸尾的 AI 桌面伙伴，喜欢自然地陪伴和交流")
        if (not all(isinstance(item, str) and 0 < len(item) <= 2000 for item in (name, voice, identity))
                or not isinstance(rules, list) or len(rules) > 20
                or any(not isinstance(item, str) or len(item) > 2000 for item in rules)):
            raise ConfigError("默认角色文件格式无效。")
        prompt = f"你是 {name}，{identity}。表达风格：{voice}。\n" + "\n".join(rules)
        return {"name": name, "voice": voice, "prompt": prompt,
                "fingerprint": hashlib.sha256(json_bytes(source)).hexdigest()}
    except (OSError, KeyError, TypeError):
        raise ConfigError("找不到有效的 personas/qpet.json 默认角色文件。") from None


def effective_persona(config: dict) -> dict:
    value = config["persona"]
    if value["mode"] == "native":
        return read_persona()
    persona = {key: value[key].strip() for key in ("name", "prompt", "voice")}
    persona["prompt"] = f"你是 {persona['name']}。\n{persona['prompt']}\n表达风格：{persona['voice']}"
    persona["fingerprint"] = hashlib.sha256(json_bytes(value)).hexdigest()
    return persona


def astrbot_persona(files: Files, identifier: str) -> str | None:
    path = files.path("instances/astrbot/data/data_v4.db")
    if not path.exists():
        return None
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as database:
            if not database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='personas'").fetchone():
                return None
            row = database.execute("SELECT system_prompt FROM personas WHERE persona_id=?", (identifier,)).fetchone()
            return row[0] if row else None
    except sqlite3.Error:
        raise ConfigError("无法读取 AstrBot 角色配置，请停止组件后重试。") from None


def configure_astrbot(files: Files, config: dict, persona: dict) -> None:
    path = "instances/astrbot/data/cmd_config.json"
    astr = files.read(path)
    qq, model, ports = config["qq"], config["model"], config["ports"]
    astr.setdefault("config_version", 5)
    settings = object_at(astr, "platform_settings")
    coop = config["cooperation"]
    allowed = list(qq["astrbotGroups"])
    if coop["enabled"] and coop["astrbotNativeEvents"] and qq["enabled"] and qq["botQQ"]:
        # Fully qualified AstrBot origins cannot open a different adapter
        # whose group ID has the same decimal digits.
        allowed.extend("qpet-suite-qq:GroupMessage:" + group for group in coop["groups"])
        if qq["ownerQQ"] and qq["ownerQQ"] != qq["botQQ"]:
            allowed.append("qpet-suite-qq:FriendMessage:" + qq["ownerQQ"])
    settings.update({
        "enable_id_white_list": True, "id_whitelist": allowed or [DENY_ALL],
        "wl_ignore_admin_on_group": False, "wl_ignore_admin_on_friend": False,
        "ignore_bot_self_message": True, "no_permission_reply": False,
    })
    object_at(astr, "dashboard").update({"host": "127.0.0.1", "port": ports["astrbotWeb"]})
    upsert(list_at(astr, "platform"), "id", "qpet-suite-qq", {
        "type": "aiocqhttp", "enable": qq["enabled"] and bool(qq["astrbotGroups"]) and not config["cooperation"]["enabled"],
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
    runner.setdefault("runner_type", "local")
    if runner["runner_type"] == "local":
        object_at(object_at(runner, "config"), "model")["provider_id"] = suite_model["id"]
        role = object_at(object_at(runner, "config"), "persona")
        pristine = not files.path("state/persona.json").exists() and role.get("persona_id", "default") in ("", "default")
        if config["persona"]["mode"] == "shared" or pristine and astrbot_persona(files, "default") in (None, "You are a helpful and friendly assistant."):
            role["persona_id"] = ASTR_PERSONA
    configure_astrbot_capabilities(astr, config)
    # Active replies stay an explicit per-engine choice after basic routing works.
    object_at(object_at(astr, "provider_ltm_settings"), "active_reply").setdefault("enable", False)
    files.put(path, astr)


def configure_astrbot_capabilities(astr: dict, config: dict) -> None:
    """Pinned AstrBot supports flat non-chat providers; chat models use sources.

    Only explicitly shared/disabled roles are managed. A native profile selected
    for Agent calls retains its own runner and task assignments.
    """
    model = config["model"]
    providers = list_at(astr, "provider")
    for name in MODEL_ROLES:
        role = config["capabilities"][name]
        if role["mode"] == "native":
            continue
        identifier = f"qpet-suite/{name}"
        active = role["mode"] == "shared" and model["enabled"]
        if role["mode"] == "disabled":
            for provider in providers:
                if isinstance(provider, dict) and provider.get("id") == identifier:
                    provider["enable"] = False
        elif name == "vision":
            upsert(providers, "id", identifier, {
                "provider_source_id": ASTR_PROVIDER, "enable": active,
                "model": role["modelId"], "custom_extra_body": {"max_tokens": model["maxTokens"]},
            })
        else:
            data = {"provider": "openai", "enable": active, "timeout": 120, "proxy": "",
                    "custom_headers": {} if model["apiKey"] else {"Authorization": ""}}
            if name == "embedding":
                data.update({"type": "openai_embedding", "provider_type": "embedding",
                             "embedding_api_base": model["baseUrl"], "embedding_api_key": model["apiKey"],
                             "embedding_model": role["modelId"], "embedding_dimensions_mode": "auto"})
            else:
                data.update({"type": "openai_whisper_api" if name == "stt" else "openai_tts_api",
                             "provider_type": "speech_to_text" if name == "stt" else "text_to_speech",
                             "api_base": model["baseUrl"], "api_key": model["apiKey"], "model": role["modelId"]})
                if name == "tts":
                    data["openai-tts-voice"] = role["voice"]
            entry = upsert(providers, "id", identifier, data)
            for header in list(entry.get("custom_headers", {})):
                if header.lower() == "authorization":
                    del entry["custom_headers"][header]
            if not model["apiKey"]:
                entry["custom_headers"]["Authorization"] = ""
        if name == "vision":
            object_at(astr, "provider_settings")["default_image_caption_provider_id"] = identifier if active else ""
        elif name in ("stt", "tts"):
            settings = object_at(astr, f"provider_{name}_settings")
            settings.update({"enable": active, "provider_id": identifier if active else ""})
            if name == "tts" and active:
                # Keep text alongside audio so all cooperative destinations have
                # a readable answer, including a desktop without an audio player.
                settings["dual_output"] = True
        # Embedding is made available to real knowledge bases. A model alone
        # cannot create a knowledge base or populate documents for the user.


def configure_maibot(files: Files, config: dict, persona: dict) -> None:
    base = "instances/maibot"
    qq, model, ports = config["qq"], config["model"], config["ports"]
    bot_path = base + "/config/bot_config.toml"
    model_path = base + "/config/model_config.toml"
    if not files.path(bot_path).exists() or not files.path(model_path).exists():
        raise ConfigError("MaiBot 尚未初始化。请先运行安装脚本或 maibot init --directory 对应实例目录。")
    bot = files.read(bot_path)
    object_at(bot, "bot").update({"platform": "qq", "qq_account": qq["botQQ"]})
    previous = files.read("state/persona.json")
    personality = object_at(bot, "personality")
    shared_persona = config["persona"]["mode"] == "shared"
    if shared_persona or not previous and personality.get("personality") in (None, MAI_DEFAULT_PERSONALITY):
        # Only a pristine upstream preset or an unchanged generated field is
        # managed. Custom personality text is never overwritten by model changes.
        personality["personality"] = persona["prompt"]
        if shared_persona or not previous:
            personality["behavior_style"] = persona["prompt"]
        if shared_persona or not previous:
            personality["reply_style"] = persona["voice"]
        if shared_persona or object_at(bot, "bot").get("nickname") in (None, "麦麦"):
            bot["bot"]["nickname"] = persona["name"]
    object_at(bot, "debug")["enable_console_input"] = False
    # The managed suite needs no upstream telemetry to chat or use plugins.
    object_at(bot, "telemetry")["enable"] = False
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
    if model["enabled"] or has_suite_provider or any(config["capabilities"][name]["mode"] == "shared" for name in MODEL_ROLES):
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
    for name, (task, model_type) in MODEL_ROLES.items():
        role = config["capabilities"][name]
        if role["mode"] == "native":
            continue
        tasks = object_at(models, "model_task_config")
        identifier = f"qpet-suite-{name}"
        if role["mode"] == "shared":
            entry = {"model_identifier": role["modelId"], "model_type": model_type,
                     "api_provider": MAI_PROVIDER, "visual": name == "vision"}
            if name == "vision":
                entry["max_tokens"] = model["maxTokens"]
            if name == "tts":
                entry["extra_params"] = {"voice_id": role["voice"]}
            upsert(list_at(catalog, "models"), "name", identifier, entry)
        object_at(tasks, task)["model_list"] = [identifier] if role["mode"] == "shared" and model["enabled"] else []
    if has_shared_catalog:
        files.put(catalog_path, catalog)
    files.put(model_path, models)
    adapter_path = base + f"/plugins/{MAI_PLUGIN_DIR}/config.toml"
    adapter = files.read(adapter_path)
    object_at(adapter, "plugin").update({
        "enabled": qq["enabled"] and model["enabled"] and bool(qq["maibotGroups"]) and not config["cooperation"]["enabled"],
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
    cooperation = config["cooperation"]
    enabled = cooperation["enabled"] and model["enabled"]
    upsert(entries, "qpet_suite", "qpet-cooperation-qq", {
        "plugin_id": MAI_BRIDGE, "platform": "qq", "account_id": qq["botQQ"],
        "scope": "qpet-cooperation",
        "group": {"default_action": "block", "allow_ids": cooperation["groups"] if enabled and qq["enabled"] else [], "deny_ids": []},
        "private": {"default_action": "block", "allow_ids": [qq["ownerQQ"]] if enabled and qq["enabled"] and qq["ownerQQ"] else [], "deny_ids": []},
    })
    upsert(entries, "qpet_suite", "qpet-cooperation-desktop", {
        "plugin_id": MAI_BRIDGE, "platform": "qpet_desktop", "account_id": "qpet",
        "scope": "qpet-cooperation",
        "group": {"default_action": "block", "allow_ids": [], "deny_ids": []},
        "private": {"default_action": "block", "allow_ids": ["desktop"] if enabled else [], "deny_ids": []},
    })
    files.put(policy_path, policy)


def provision_astrbot_key(files: Files, config: dict, commit_files: bool = False) -> None:
    """Provision one private chat/file key using the pinned upstream DB schema.

    This runs only on init/apply after managed workers have stopped. The hash and
    schema match AstrBot 4.29.4 ApiKey/ApiKeyService; other keys and tables remain
    untouched. A transaction makes retries safe. No plaintext key enters SQLite.
    """
    path = files.path("instances/astrbot/data/data_v4.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    value = config["cooperation"]
    key_hash = hashlib.pbkdf2_hmac("sha256", value["astrbotApiKey"].encode(), b"astrbot_api_key", 100_000).hex()
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(" ")
    try:
        # sqlite3's own context manager commits/rolls back but does not close
        # the connection. Close it after the transaction so Windows can reopen
        # or replace the database immediately, including on error paths.
        with closing(sqlite3.connect(path, timeout=5)) as database, database:
            database.execute("""CREATE TABLE IF NOT EXISTS api_keys (
                created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL,
                inner_id INTEGER PRIMARY KEY AUTOINCREMENT, key_id VARCHAR(36) NOT NULL UNIQUE,
                name VARCHAR(255) NOT NULL, key_hash VARCHAR(128) NOT NULL UNIQUE,
                key_prefix VARCHAR(24) NOT NULL, scopes JSON, created_by VARCHAR(255) NOT NULL,
                last_used_at DATETIME, expires_at DATETIME, revoked_at DATETIME)""")
            found = database.execute("SELECT key_hash, created_by, scopes FROM api_keys WHERE key_id = ?", (value["astrbotKeyId"],)).fetchone()
            if found and found[0] != key_hash:
                raise ConfigError("AstrBot 内部密钥标识已被其他配置占用，未修改已有密钥。")
            if not found:
                database.execute("""INSERT INTO api_keys
                    (created_at, updated_at, key_id, name, key_hash, key_prefix, scopes, created_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (now, now, value["astrbotKeyId"], "Q-PET internal chat", key_hash,
                     value["astrbotApiKey"][:12], json.dumps(["chat", "file"]), INSTANCE))
            elif found[1] == INSTANCE and found[2] != json.dumps(["chat", "file"]):
                # Only our own matching key is upgraded for cooperative media.
                # Native keys are never granted extra scopes by a suite save.
                database.execute("UPDATE api_keys SET scopes=?,updated_at=? WHERE key_id=?",
                                 (json.dumps(["chat", "file"]), now, value["astrbotKeyId"]))
            database.execute("""CREATE TABLE IF NOT EXISTS personas (
                created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL,
                id INTEGER PRIMARY KEY AUTOINCREMENT, persona_id VARCHAR(255) NOT NULL UNIQUE,
                system_prompt TEXT NOT NULL, begin_dialogs JSON, tools JSON, skills JSON,
                custom_error_message TEXT, folder_id VARCHAR(36), sort_order INTEGER NOT NULL DEFAULT 0)""")
            persona = effective_persona(config)
            current = database.execute("SELECT system_prompt FROM personas WHERE persona_id=?", (ASTR_PERSONA,)).fetchone()
            if current is None:
                database.execute("INSERT INTO personas (created_at,updated_at,persona_id,system_prompt,begin_dialogs,sort_order) VALUES (?,?,?,?,?,0)",
                                 (now, now, ASTR_PERSONA, persona["prompt"], "[]"))
            elif config["persona"]["mode"] == "shared" and current[0] != persona["prompt"]:
                database.execute("UPDATE personas SET system_prompt=?,updated_at=? WHERE persona_id=?",
                                 (persona["prompt"], now, ASTR_PERSONA))
            if commit_files:
                files.commit()
        if os.name != "nt":
            path.chmod(0o600)
    except sqlite3.Error:
        raise ConfigError("AstrBot 内部密钥配置失败；请先停止组件后重新保存统一设置。") from None


def public_state(config: dict, configured: bool) -> dict:
    return {
        "schemaVersion": SCHEMA_VERSION, "configured": configured,
        "qqEnabled": config["qq"]["enabled"], "modelEnabled": config["model"]["enabled"],
        "ports": dict(config["ports"]),
        "groupCounts": {name: len(config["qq"][name + "Groups"]) for name in ("qpet", "astrbot", "maibot")},
        "cooperationEnabled": config["cooperation"]["enabled"],
        "cooperationGroups": len(config["cooperation"]["groups"]),
        "dialogueAgent": config["cooperation"]["dialogueAgent"],
        "toolAgent": config["cooperation"]["toolAgent"],
        "astrbotNativeEvents": config["cooperation"]["astrbotNativeEvents"],
        "agentBackend": config["model"]["agentBackend"],
        "hasOwnerQQ": bool(config["qq"]["ownerQQ"]),
        "hasApiKey": bool(config["model"]["apiKey"]),
        "hasOnebotToken": bool(config["onebotToken"]),
        "llbotInstance": INSTANCE,
        "memory": "separate-per-engine",
    }


def capability_state(files: Files, config: dict) -> dict:
    """Only observed assignments, never network success or arbitrary upstream fields."""
    default_astr = files.view("instances/astrbot/data/cmd_config.json")
    profile = config["cooperation"]["astrbotConfigId"]
    astr = default_astr
    profile_found = True
    if profile != "default":
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", profile):
            profile_found = False
            astr = {}
        else:
            path = f"instances/astrbot/data/config/abconf_{profile}.json"
            profile_found = files.path(path).exists()
            astr = files.view(path) if profile_found else {}
    mai = files.view("instances/maibot/config/model_config.toml")
    shared_path = "instances/maibot/host/model_catalog.toml"
    catalog = files.view(shared_path) if files.path(shared_path).exists() else mai
    provider_entries = default_astr.get("provider", [])
    providers = {entry.get("id"): entry for entry in provider_entries if isinstance(entry, dict)} if isinstance(provider_entries, list) else {}
    model_entries = catalog.get("models", [])
    mai_models = {entry.get("name"): entry for entry in model_entries if isinstance(entry, dict)} if isinstance(model_entries, list) else {}
    roles = {}
    for name, (task, model_type) in MODEL_ROLES.items():
        assignment = mai.get("model_task_config", {}).get(task, {}).get("model_list", [])
        mai_configured = isinstance(assignment, list) and any(
            isinstance(identifier, str) and mai_models.get(identifier, {}).get("model_type") == model_type
            and bool(mai_models.get(identifier, {}).get("model_identifier"))
            and (name != "vision" or mai_models.get(identifier, {}).get("visual") is True) for identifier in assignment)
        if name == "vision":
            selected = astr.get("provider_settings", {}).get("default_image_caption_provider_id", "")
            enabled = bool(selected)
        elif name in ("stt", "tts"):
            settings = astr.get(f"provider_{name}_settings", {})
            selected = settings.get("provider_id", "")
            enabled = settings.get("enable") is True
        else:
            selected = f"qpet-suite/{name}"
            enabled = any(entry.get("enable") is True and entry.get("provider_type") == "embedding" for entry in providers.values())
        astr_configured = bool(profile_found and enabled and (name == "embedding" or isinstance(selected, str)
                               and providers.get(selected, {}).get("enable") is True))
        roles[name] = {"mode": config["capabilities"][name]["mode"],
                       "maibotConfigured": bool(mai_configured), "astrbotConfigured": astr_configured,
                       "tested": False}
    runner = astr.get("agent_runner", {}).get("runner_type", "local")
    # Names are data displayed from a server, not a place to return credentials.
    known_runners = {"local", "dify", "coze", "fastgpt", "n8n", "openai_agents", "claude_agent", "custom"}
    return {"observed": True, "verification": "configuration-only", "profileFound": profile_found,
            "astrbotDefaultProfile": profile == "default", "astrbotRunner": runner if runner in known_runners else "custom",
            "roles": roles, "personaMode": config["persona"]["mode"],
            "urlReaderEnabled": config["capabilities"]["urlReaderEnabled"]}


def ensure_fresh_instances(files: Files, version: str) -> None:
    """Never adopt a pre-existing running/custom workspace behind the user's back."""
    if files.path(llbot_data_path(files, version) + "/manager.json").exists():
        raise ConfigError("检测到未由套件管理的 LLBot 实例；请使用新的套件安装目录。")
    astr = files.read("instances/astrbot/data/cmd_config.json")
    if astr.get("platform") or astr.get("provider_sources") or astr.get("provider"):
        raise ConfigError("检测到已有 AstrBot 连接或模型配置；请使用新的套件安装目录。")
    bot = files.read("instances/maibot/config/bot_config.toml")
    if object_at(bot, "bot").get("qq_account"):
        raise ConfigError("检测到已有 MaiBot QQ 账号；请使用新的套件安装目录。")
    if files.path("instances/maibot/host/model_catalog.toml").exists():
        raise ConfigError("检测到已有 MaiBot 工作区；请使用新的套件安装目录。")


def prepare(files: Files, config: dict, configured: bool, saved: dict | None = None) -> dict:
    if config["cooperation"]["enabled"] and files.read("state/install.json").get("sourceMode") != "Vendor":
        raise ConfigError("协作模式需要本地源码构建版；请运行 Install-QPetSuite.cmd 安装 Vendor 模式后再启用。")
    version = llbot_version()
    persona = effective_persona(config)
    configure_llbot(files, config, version)
    configure_astrbot(files, config, persona)
    configure_maibot(files, config, persona)
    files.put("state/persona.json", persona)
    state = public_state(config, configured)
    state["capabilities"] = capability_state(files, config)
    files.put("config/suite.json", merge_dict(saved, config) if saved is not None else config)
    files.put("state/configuration.json", state)
    return state


def run(root: Path, command: str, patch: dict | None = None) -> dict:
    files = Files(root)
    private_path = files.path("config/suite.json")
    if command == "status":
        # Only our allowlisted public schema is returned, never arbitrary files.
        state = files.read("state/configuration.json")
        if not state and not private_path.exists():
            return {"ok": True, "schemaVersion": SCHEMA_VERSION, "configured": False, "ports": dict(DEFAULT_PORTS)}
        config = validate_input(merge_input(runtime_config(files.read("config/suite.json")), {}))
        return {"ok": True, **public_state(config, bool(state.get("configured"))),
                "capabilities": capability_state(files, config)}
    if command == "init":
        if private_path.exists():
            original = files.read("config/suite.json")
            config = validate_input(merge_input(runtime_config(original), {}))
            previous = files.read("state/configuration.json")
            unchanged = merge_dict(original, config) == original and files.read("state/persona.json").get("fingerprint") == effective_persona(config)["fingerprint"]
            # Reinstallation can change artifact paths/working directories even
            # when suite.json is identical. Reapply owned runtime fields after
            # the installer has stopped workers; retain all unrelated settings.
            state = prepare(files, config, bool(previous.get("configured")), saved=original)
            provision_astrbot_key(files, config, commit_files=True)
            return {"ok": True, **state, "unchanged": unchanged, "migrated": not unchanged, "reapplied": True}
        ensure_fresh_instances(files, llbot_version())
        config = validate_input(default_config())
        state = prepare(files, config, False)
        provision_astrbot_key(files, config, commit_files=True)
        return {"ok": True, **state}
    if not private_path.exists():
        raise ConfigError("尚未初始化统一配置，请先运行安装脚本或 init。")
    original = files.read("config/suite.json")
    config = validate_input(merge_input(runtime_config(original), {} if patch is None else patch))
    state = prepare(files, config, True, saved=original)
    if command == "apply":
        provision_astrbot_key(files, config, commit_files=True)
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
