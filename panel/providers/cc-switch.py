#!/usr/bin/env python3
"""Q-PET · Windows 侧 CC Switch 服务商导入器（只读，仅标准库）。

在 Python 3.11+ 的隔离模式（``python -I``）下运行，只使用标准库：不联网、不执行
外部命令、不写入数据库、不打印日志、不把真实凭据放到命令行参数。

数据来源
--------
默认读取当前用户的 ``~/.cc-switch/cc-switch.db``；测试或受限环境用环境变量
``Q_PET_CC_SWITCH_DB`` 指向固定路径。数据库以 SQLite URI（``mode=ro``）只读打开，
并设置 ``PRAGMA query_only``，在显式事务中读取 ``providers`` 表，绝不修改库文件。
``-I`` 只屏蔽解释器自身的 ``PYTHON*`` 变量，不影响读取 ``Q_PET_CC_SWITCH_DB``。

providers 表约定（与 cc-switch 对应）
------------------------------------
* ``app_type`` 仅读取 ``codex`` / ``pi`` / ``claude``（大小写不敏感），其余忽略。
* 配置列为 JSON 文本。优先取 ``settings_config`` 列，其次 ``config`` 列；解析时同时
  兼容两种封装：列内直接是各应用配置，或列内再嵌一层 ``settings_config`` 对象。
* Codex：``{"config": "<config.toml 文本>", "auth": {...}}``。用 ``tomllib`` 解析
  TOML，读取命名服务商的 ``wire_api`` / ``base_url``、``model`` 及可选目录；凭据取
  ``auth.OPENAI_API_KEY``。ChatGPT OAuth（``auth`` 内含 tokens/id_token 等）只列出、
  绝不读取令牌。
* Claude：``{"env": {...}}``。读取 ``ANTHROPIC_BASE_URL``、``ANTHROPIC_API_KEY`` 或
  ``ANTHROPIC_AUTH_TOKEN``、``ANTHROPIC_MODEL``（或 ``MODEL``）。
* pi：``{"baseUrl","api","apiKey","models",...}``。模型对象按已知安全字段规整，
  丢弃其余用户自定义字段。

命令行
------
``python -I -B cc-switch.py list``
    向 stdout 输出 JSON 数组，每项
    ``{app,id,name,baseUrl,api,defaultModel,models,enabled,reason,fingerprint}``。
    ``models`` 为规整后的模型对象，仅含 id/name/cost/input/reasoning/contextWindow/
    maxTokens/thinkingLevelMap，不含任何 API Key 或凭据；``fingerprint`` 为配置字节的
    SHA-256（十六进制）。

``python -I -B cc-switch.py resolve``
    从 stdin 读 JSON ``{app,id,fingerprint}``，向 stdout 输出仅服务端使用的 JSON
    ``{key,headers,authHeader}``；仅当记录存在、配置未被改动（指纹匹配）且可导入时
    返回。指纹过期（如凭据轮换后）或配置不支持时输出 ``{"matched":false,"reason":...}``。
    ``$ENV_VAR`` 占位符仅按显式变量名从进程环境解析；不使用 shell。

authHeader 约定
---------------
* ``x-api-key``：把 ``key`` 原值放入 ``x-api-key`` 头（Anthropic Messages 风格）。
* ``Authorization``：以 ``Authorization: Bearer <key>`` 发送（OpenAI 风格）。
``headers`` 仅含受控安全头（当前允许 ``anthropic-version`` / ``anthropic-beta``）。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import sys
import tomllib
from urllib.parse import quote, urlsplit

DB_ENV = "Q_PET_CC_SWITCH_DB"
SUPPORTED_APPS = ("codex", "pi", "claude")
KNOWN_PROTOCOLS = ("anthropic-messages", "openai-responses", "openai-completions")
ANTHROPIC_VERSION = "2023-06-01"
SAFE_HEADER_ALLOWLIST = ("anthropic-version", "anthropic-beta")
CODEX_WIRE_API = {
    "responses": "openai-responses",
    "chat": "openai-completions",
    "completions": "openai-completions",
}
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
MAX_CONFIG_BYTES = 1 << 20
MAX_MODELS = 2000

_ID_EXTRA = set("-_.:/@+~[]")
_COMMAND_KEYS = ("commands", "command", "launch", "launchCommand", "exec")

_RE_SK = re.compile(r"sk-[A-Za-z0-9._-]{4,}")
_RE_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._-]+")
_RE_JWT = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_RE_LONG = re.compile(r"[A-Za-z0-9]{32,}")

_MISSING = object()


# --------------------------------------------------------------------------- #
# 输出与基础工具
# --------------------------------------------------------------------------- #
def _emit(obj) -> None:
    """只向 stdout 写一行 UTF-8 JSON；绕过本地编码，保证 -I 下中文不报错。"""
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.write(b"\n")
    sys.stdout.buffer.flush()


def redact_text(value):
    """屏蔽看起来像凭据的片段（sk-…、Bearer …、JWT、超长无分隔令牌）。"""
    if not isinstance(value, str):
        return value
    out = _RE_SK.sub("sk-***", value)
    out = _RE_BEARER.sub("Bearer ***", out)
    out = _RE_JWT.sub("***", out)
    out = _RE_LONG.sub("***", out)
    return out


def usable_id(value) -> bool:
    """与 QPet.Social 的 UsableId 对齐：1–200、首字符 ASCII 字母数字、其余受限。"""
    if not isinstance(value, str) or not (1 <= len(value) <= 200):
        return False
    if not (value[0].isascii() and value[0].isalnum()):
        return False
    return all((c.isascii() and c.isalnum()) or c in _ID_EXTRA for c in value)


def _as_list(value):
    return value if isinstance(value, list) else []


# --------------------------------------------------------------------------- #
# 目的地校验：仅本机回环 http 或 https；拒绝 userinfo/query/fragment
# --------------------------------------------------------------------------- #
def safe_destination(url):
    """返回 (ok, clean_url, reason)。clean_url 已去除用户信息并屏蔽路径内的凭据。"""
    if not isinstance(url, str) or not url.strip():
        return False, None, "缺少服务地址"
    raw = url.strip()
    try:
        parts = urlsplit(raw)
        port = parts.port  # 非法端口会抛 ValueError
    except ValueError:
        return False, None, "服务地址无效"
    if parts.username is not None or parts.password is not None or "@" in (parts.netloc or ""):
        return False, None, "服务地址包含用户信息，已拒绝"
    if parts.query or parts.fragment:
        return False, None, "服务地址包含查询字符串或片段，已拒绝"
    scheme = (parts.scheme or "").lower()
    host = parts.hostname  # 已小写、去括号，不含 userinfo/port
    if scheme == "https":
        ok = bool(host)
    elif scheme == "http":
        ok = host in LOOPBACK_HOSTS
    else:
        return False, None, "服务地址须为 https 或本机回环 http"
    if not ok:
        return False, None, "服务地址须为 https 或本机回环 http"
    hostpart = "[" + host + "]" if ":" in host else host
    clean = scheme + "://" + hostpart
    if port:
        clean += ":" + str(port)
    path = redact_text(parts.path or "")
    if path != parts.path or "\\" in raw or any(ord(c)<32 for c in raw):
        return False, None, "服务地址包含不适合导入的路径"
    if host=="localhost":
        clean=scheme+"://127.0.0.1"+(":"+str(port) if port else "")
    if path and path != "/":
        clean += path
    return True, clean, ""


# --------------------------------------------------------------------------- #
# OAuth / 命令特征
# --------------------------------------------------------------------------- #
def is_oauth_profile(data) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("oauth"):
        return True
    mode = data.get("auth_mode") or data.get("authMode") or data.get("authType")
    if isinstance(mode, str) and mode.lower() in ("oauth", "oauth2", "token", "subscription", "chatgpt"):
        return True
    for key in ("access_token", "refresh_token", "id_token", "tokens"):
        if data.get(key):
            return True
    return False


def has_command_marker(data) -> bool:
    if not isinstance(data, dict):
        return False
    return any(data.get(key) for key in _COMMAND_KEYS)


# --------------------------------------------------------------------------- #
# 模型规整：仅保留已知安全字段
# --------------------------------------------------------------------------- #
def normalize_model(item):
    if isinstance(item, str):
        mid = item.strip()
        if usable_id(mid):
            return {"id": redact_text(mid), "name": redact_text(mid)}
        return None
    if not isinstance(item, dict):
        return None
    out = {}
    mid = item.get("id")
    if isinstance(mid, str) and usable_id(mid.strip()):
        out["id"] = redact_text(mid.strip())
    if "id" not in out:
        return None
    name = item.get("name")
    if isinstance(name, str) and name.strip():
        out["name"] = redact_text(name.strip())
    cost = item.get("cost")
    if isinstance(cost, dict):
        clean = {}
        for key in ("input", "output", "cacheRead", "cacheWrite"):
            val = cost.get(key)
            if isinstance(val, bool):
                continue
            if isinstance(val, (int, float)):
                clean[key] = val
        if clean:
            out["cost"] = clean
    inputs = item.get("input")
    if isinstance(inputs, list):
        vals = [redact_text(x) for x in inputs if isinstance(x, str) and x.strip()]
        if vals:
            out["input"] = vals
    reasoning = item.get("reasoning")
    if isinstance(reasoning, bool):
        out["reasoning"] = reasoning
    for key in ("contextWindow", "maxTokens"):
        val = item.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            out[key] = val
    levels = item.get("thinkingLevelMap")
    if isinstance(levels, dict):
        clean = {}
        for key, val in levels.items():
            if isinstance(val, str) and val.strip():
                clean[str(key)] = redact_text(val.strip())
        if clean:
            out["thinkingLevelMap"] = clean
    return out


# --------------------------------------------------------------------------- #
# 分析结果
# --------------------------------------------------------------------------- #
class Analysis:
    __slots__ = ("api", "base_url", "default_model", "models", "enabled", "reason", "credential")

    def __init__(self):
        self.api = None
        self.base_url = None
        self.default_model = None
        self.models = []
        self.enabled = False
        self.reason = ""
        self.credential = None  # {"key","authHeader","headers"}，仅 resolve 使用


def _credential(key, auth_header, headers):
    safe = {k: v for k, v in headers.items() if k in SAFE_HEADER_ALLOWLIST}
    return {"key": key, "authHeader": auth_header, "headers": safe}


def _effective(root):
    inner = root.get("settings_config")
    return inner if isinstance(inner, dict) else root


def analyze(app, config_text):
    a = Analysis()
    if not isinstance(config_text, str):
        a.reason = "配置缺失"
        return a
    if len(config_text.encode("utf-8")) > MAX_CONFIG_BYTES:
        a.reason = "配置过大，已跳过"
        return a
    try:
        root = json.loads(config_text) if config_text.strip() else None
    except (ValueError, TypeError):
        a.reason = "配置不是有效 JSON"
        return a
    if not isinstance(root, dict):
        a.reason = "配置结构无效"
        return a
    sc = _effective(root)
    if is_oauth_profile(root) or is_oauth_profile(sc):
        a.reason = "该配置使用 OAuth 登录，未读取令牌"
        return a
    if has_command_marker(root) or has_command_marker(sc):
        a.reason = "该配置包含命令，未执行"
        return a
    if app == "claude":
        _analyze_claude(sc, a)
    elif app == "codex":
        _analyze_codex(sc, a)
    elif app == "pi":
        _analyze_pi(sc, a)
    else:
        a.reason = "未知应用类型"
    return a


def _analyze_claude(sc, a):
    env = sc.get("env") if isinstance(sc.get("env"), dict) else sc
    base = env.get("ANTHROPIC_BASE_URL")
    api_key = env.get("ANTHROPIC_API_KEY")
    auth_token = env.get("ANTHROPIC_AUTH_TOKEN")
    model = env.get("ANTHROPIC_MODEL")
    if model is None:
        model = env.get("MODEL")
    small = env.get("ANTHROPIC_SMALL_FAST_MODEL")
    a.api = "anthropic-messages"
    ok, clean, reason = safe_destination(base)
    if not ok:
        a.reason = reason
        return
    a.base_url = clean
    if isinstance(api_key, str) and api_key.strip():
        a.credential = _credential(api_key.strip(), "x-api-key", {"anthropic-version": ANTHROPIC_VERSION})
    elif isinstance(auth_token, str) and auth_token.strip():
        a.credential = _credential(auth_token.strip(), "Authorization", {"anthropic-version": ANTHROPIC_VERSION})
    else:
        a.reason = "未找到 Anthropic 凭据（ANTHROPIC_API_KEY 或 ANTHROPIC_AUTH_TOKEN）"
        return
    ids = []
    for cand in (model, small,env.get("ANTHROPIC_DEFAULT_OPUS_MODEL"),env.get("ANTHROPIC_DEFAULT_SONNET_MODEL"),env.get("ANTHROPIC_DEFAULT_HAIKU_MODEL")):
        if isinstance(cand, str) and usable_id(cand.strip()) and cand.strip() not in ids:
            ids.append(cand.strip())
    a.models = [m for m in (normalize_model({"id": i, "name": i}) for i in ids) if m]
    if isinstance(model, str) and model.strip() and usable_id(model.strip()):
        a.default_model = redact_text(model.strip())
    elif a.models:
        a.default_model = a.models[0].get("id")
    a.enabled = True
    a.reason = ""


def _analyze_codex(sc, a):
    toml_text = sc.get("config")
    auth = sc.get("auth") if isinstance(sc.get("auth"), dict) else {}
    if is_oauth_profile(auth):
        a.reason = "该配置使用 OAuth 登录，未读取令牌"
        return
    if not isinstance(toml_text, str) or not toml_text.strip():
        a.reason = "缺少 Codex 配置（TOML 文本）"
        return
    try:
        cfg = tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError:
        a.reason = "Codex 配置不是有效 TOML"
        return
    providers = cfg.get("model_providers")
    providers = providers if isinstance(providers, dict) else {}
    active = cfg.get("model_provider")
    pdef = {}
    if isinstance(active, str) and isinstance(providers.get(active), dict):
        pdef = providers[active]
    elif len(providers) == 1:
        pdef = next(iter(providers.values()))
    if not pdef:
        a.reason = "未找到 Codex 命名服务商"
        return
    wire = pdef.get("wire_api")
    proto = CODEX_WIRE_API.get(wire.lower()) if isinstance(wire, str) else None
    if proto is None:
        a.reason = "此 Codex 接口协议暂不支持"
        return
    a.api = proto
    ok, clean, reason = safe_destination(pdef.get("base_url"))
    if not ok:
        a.reason = reason
        return
    a.base_url = clean
    key = auth.get("OPENAI_API_KEY")
    if not (isinstance(key, str) and key.strip()):
        a.reason = "未找到 OpenAI API Key（OPENAI_API_KEY）"
        return
    a.credential = _credential(key.strip(), "Authorization", {})

    def add(value):
        if isinstance(value, str) and usable_id(value.strip()) and value.strip() not in ids:
            ids.append(value.strip())

    ids = []
    catalog = sc.get("modelCatalog")
    entries = _as_list(catalog.get("models")) if isinstance(catalog,dict) else _as_list(catalog)
    for entry in _as_list(cfg.get("models")) + _as_list(pdef.get("models")) + entries:
        if isinstance(entry, str):
            add(entry)
        elif isinstance(entry, dict):
            add(entry.get("id") or entry.get("slug"))
    model = cfg.get("model")
    add(model)
    a.models = [m for m in (normalize_model({"id": i, "name": i}) for i in ids) if m]
    if isinstance(model, str) and model.strip() and usable_id(model.strip()):
        a.default_model = redact_text(model.strip())
    elif a.models:
        a.default_model = a.models[0].get("id")
    a.enabled = True
    a.reason = ""


def _analyze_pi(sc, a):
    proto = sc.get("api") if isinstance(sc.get("api"), str) else None
    if proto not in KNOWN_PROTOCOLS:
        a.reason = "此 pi 接口协议暂不支持"
        return
    a.api = proto
    ok, clean, reason = safe_destination(sc.get("baseUrl"))
    if not ok:
        a.reason = reason
        return
    a.base_url = clean
    api_key = sc.get("apiKey")
    if not (isinstance(api_key, str) and api_key.strip()):
        a.reason = "未找到 pi 凭据（apiKey）"
        return
    if proto == "anthropic-messages":
        a.credential = _credential(api_key.strip(), "x-api-key", {"anthropic-version": ANTHROPIC_VERSION})
    else:
        a.credential = _credential(api_key.strip(), "Authorization", {})
    normalized = []
    for item in _as_list(sc.get("models"))[:MAX_MODELS]:
        model = normalize_model(item)
        if model:
            normalized.append(model)
    a.models = normalized
    for k,v in (sc.get("headers") or {}).items() if isinstance(sc.get("headers"),dict) else ():
        if k.lower() in SAFE_HEADER_ALLOWLIST and isinstance(v,str) and "\n" not in v and "\r" not in v:
            a.credential["headers"][k.lower()]=v
    if sc.get("authHeader") is True:
        a.credential["authHeader"]="Authorization"
    default = sc.get("defaultModel")
    if isinstance(default, str) and default.strip() and usable_id(default.strip()):
        a.default_model = redact_text(default.strip())
    elif normalized:
        a.default_model = normalized[0].get("id")
    a.enabled = True
    a.reason = ""


# --------------------------------------------------------------------------- #
# 数据库访问（只读 + 事务）
# --------------------------------------------------------------------------- #
def db_path():
    override = os.environ.get(DB_ENV)
    if override and override.strip():
        return override.strip()
    return os.path.join(os.path.expanduser("~"), ".cc-switch", "cc-switch.db")


def _connect(path):
    absolute = os.path.abspath(path).replace("\\", "/")
    uri = "file:" + quote(absolute, safe="/:") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, isolation_level=None)
    conn.execute("PRAGMA query_only = ON")
    return conn


def _columns(conn, table):
    return [row[1] for row in conn.execute("PRAGMA table_info({})".format(table)).fetchall()]


def _pick(columns, candidates):
    lowered = {c.lower(): c for c in columns}
    for candidate in candidates:
        if candidate in lowered:
            return lowered[candidate]
    return None


def _quote_ident(name):
    return '"' + name.replace('"', '""') + '"'


def _norm_app(value):
    if not isinstance(value, str):
        return None
    low = value.strip().lower()
    return low if low in SUPPORTED_APPS else None


def _field_map(columns):
    return {
        "id": _pick(columns, ("id",)),
        "app": _pick(columns, ("app_type", "app", "type")),
        "name": _pick(columns, ("name", "title", "label")),
        "config": _pick(columns, ("settings_config", "config", "provider_config", "settings")),
    }


def _collect(conn):
    fields = _field_map(_columns(conn, "providers"))
    if not (fields["id"] and fields["app"] and fields["config"]):
        return []
    select_cols = [fields["id"], fields["app"], fields["config"]]
    has_name = fields["name"] is not None
    if has_name:
        select_cols.append(fields["name"])
    sql = "SELECT {} FROM providers".format(", ".join(_quote_ident(c) for c in select_cols))
    entries = []
    sql+=" WHERE lower("+_quote_ident(fields["app"])+") IN (?,?,?)"
    for row in conn.execute(sql,SUPPORTED_APPS):
        rid, app_raw, config_text = row[0], row[1], row[2]
        name_raw = row[3] if has_name else rid
        app = _norm_app(app_raw)
        if app is None:
            continue
        entries.append(_entry(app, rid, name_raw, config_text))
    entries.sort(key=lambda e: (e["app"], e["id"]))
    return entries


def _entry(app, rid, name_raw, config_text):
    if not isinstance(config_text, str):
        config_text = "" if config_text is None else str(config_text)
    fingerprint = hashlib.sha256(config_text.encode("utf-8")).hexdigest()
    a = analyze(app, config_text)
    name = name_raw if isinstance(name_raw, str) else str(rid)
    shown = redact_text(name)
    if not shown:
        shown = app
    return {
        "app": app,
        "id": public_id(rid),
        "name": shown,
        "baseUrl": a.base_url,
        "api": a.api,
        "defaultModel": a.default_model,
        "models": a.models,
        "enabled": a.enabled,
        "reason": a.reason,
        "fingerprint": fingerprint,
    }


def public_id(rid):
    text=str(rid)
    return text if len(text)<=128 and redact_text(text)==text and not any(ord(c)<32 for c in text) else "ref-"+hashlib.sha256(text.encode()).hexdigest()[:20]

def _find(conn, app, rid):
    """返回配置文本，未命中返回 _MISSING。"""
    fields = _field_map(_columns(conn, "providers"))
    if not (fields["id"] and fields["app"] and fields["config"]):
        return _MISSING
    sql = "SELECT {} FROM providers".format(
        ", ".join(_quote_ident(c) for c in (fields["id"], fields["app"], fields["config"]))
    )
    sql+=" WHERE lower("+_quote_ident(fields["app"])+")=?"
    for row in conn.execute(sql,(app,)):
        row_id, app_raw, config_text = row
        if public_id(row_id) == rid and _norm_app(app_raw) == app:
            if isinstance(config_text, str):
                return config_text
            return "" if config_text is None else str(config_text)
    return _MISSING


def _resolve_placeholder(value):
    """仅解析显式的 ``$ENV_VAR`` 占位符；否则原样返回非空字符串。"""
    if isinstance(value, str) and value.startswith("$"):
        name = value[1:]
        if name and all((c.isascii() and c.isalnum()) or c == "_" for c in name):
            resolved = os.environ.get(name)
            if isinstance(resolved, str) and resolved:
                return resolved
        return None
    if isinstance(value, str) and value and not value.startswith(("!","$(")) and "\n" not in value and "\r" not in value:
        return value
    return None


def _resolve_row(app, config_text, fingerprint, expected=None):
    if config_text is _MISSING:
        return {"matched": False, "reason": "未找到记录"}
    if hashlib.sha256(config_text.encode("utf-8")).hexdigest() != fingerprint:
        return {"matched": False, "reason": "记录已变更，指纹不匹配"}
    a = analyze(app, config_text)
    if expected and (expected.get("baseUrl",a.base_url)!=a.base_url or expected.get("api",a.api)!=a.api):
        return {"matched":False,"reason":"服务地址或协议已变化"}
    if not a.enabled or not a.credential:
        return {"matched": False, "reason": a.reason or "该配置不支持导入"}
    key = _resolve_placeholder(a.credential["key"])
    if not key:
        return {"matched": False, "reason": "凭据不可用（环境变量未设置或为空）"}
    return {"key": key, "headers": a.credential["headers"], "authHeader": a.credential["authHeader"]}


# --------------------------------------------------------------------------- #
# 命令入口
# --------------------------------------------------------------------------- #
def cmd_list():
    entries = []
    conn = None
    try:
        conn = _connect(db_path())
        conn.execute("BEGIN")
        entries = _collect(conn)
        conn.execute("COMMIT")
    except sqlite3.Error:
        entries = []
    finally:
        if conn is not None:
            with contextlib.suppress(sqlite3.Error):
                conn.close()
    _emit(entries)
    return 0


def cmd_resolve():
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        request = json.loads(raw)
    except (ValueError, OSError, UnicodeDecodeError):
        _emit({"matched": False, "reason": "请求不是有效 JSON"})
        return 0
    if not isinstance(request, dict):
        _emit({"matched": False, "reason": "请求格式无效"})
        return 0
    app = _norm_app(request.get("app"))
    rid = request.get("id")
    fingerprint = request.get("fingerprint")
    if app is None or not isinstance(rid, str) or not isinstance(fingerprint, str):
        _emit({"matched": False, "reason": "请求缺少必需字段"})
        return 0
    conn = None
    try:
        conn = _connect(db_path())
        conn.execute("BEGIN")
        row = _find(conn, app, rid)
        result = _resolve_row(app, row, fingerprint,request)
        conn.execute("COMMIT")
    except sqlite3.Error:
        result = {"matched": False, "reason": "数据库不可用"}
    finally:
        if conn is not None:
            with contextlib.suppress(sqlite3.Error):
                conn.close()
    _emit(result)
    return 0


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("usage: cc-switch.py [list|resolve]\n")
        return 2
    command = argv[1]
    if command == "list":
        return cmd_list()
    if command == "resolve":
        return cmd_resolve()
    sys.stderr.write("unknown command: {}\n".format(command))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
