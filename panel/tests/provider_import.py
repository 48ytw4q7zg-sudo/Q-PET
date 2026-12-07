#!/usr/bin/env python3
"""Q-PET · CC Switch 导入器回归夹具（仅标准库，绝不接触真实 CC Switch 数据）。

在临时目录构造合成 ``cc-switch.db``，以隔离模式（``python -I``）把
``panel/providers/cc-switch.py`` 当子进程运行，校验 list / resolve 的契约：

* 三种 app_type 全部列出；非默认行、不兼容Profile（OAuth/命令/协议/地址）也列出；
* pi 嵌套字段完整规整；list 输出不泄露任何凭据（含 userinfo/名称/凭据字段）；
* resolve 仅在指纹匹配且可导入时返回 {key,headers,authHeader}，指纹过期（凭据轮换）
  返回 matched:false；鉴权变体（x-api-key / Authorization / $ENV 占位符）正确。

运行：``python -I -B panel/tests/provider_import.py``
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

IMPORTER = Path(__file__).resolve().parent.parent / "providers" / "cc-switch.py"

# 合成凭据（绝非真实密钥），用于泄露断言。
CLAUDE_KEY = "sk-ant-api03-" + "A" * 24
CLAUDE_TOKEN = "sk-ant-oat01-" + "B" * 24
CODEX_KEY = "sk-proj-" + "C" * 24
PI_KEY = "sk-pi-" + "D" * 24
PI_OPENAI_KEY = "sk-oai-" + "E" * 20
PI_ENV_KEY = "sk-env-" + "Z" * 20
COMMANDS_KEY = "sk-cmd-" + "F" * 20
GOOGLE_KEY = "sk-goog-" + "G" * 20
INSECURE_KEY = "sk-insec-" + "H" * 20
USERINFO_SECRET = "s3cr3t-pass-" + "J" * 12
OAUTH_ID = "oauth-id-" + "K" * 20
OAUTH_ACCESS = "oauth-acc-" + "L" * 20

ANTHROPIC_HEADERS = {"anthropic-version": "2023-06-01"}

failures = []


def check(condition, label):
    if condition:
        print("PASS", label, flush=True)
    else:
        failures.append(label)
        print("FAIL", label, flush=True)


# --------------------------------------------------------------------------- #
# 夹具数据
# --------------------------------------------------------------------------- #
def _rows():
    claude_main = {"env": {
        "ANTHROPIC_BASE_URL": "https://api.anthropic.example.com",
        "ANTHROPIC_API_KEY": CLAUDE_KEY,
        "ANTHROPIC_MODEL": "claude-3-5-sonnet-20241022",
        "ANTHROPIC_SMALL_FAST_MODEL": "claude-3-5-haiku-20241022",
    }}
    claude_token = {"env": {
        "ANTHROPIC_BASE_URL": "https://proxy.example.com",
        "ANTHROPIC_AUTH_TOKEN": CLAUDE_TOKEN,
        "MODEL": "claude-sonnet-4",
    }}
    claude_insecure = {"env": {
        "ANTHROPIC_BASE_URL": "http://api.example.com",
        "ANTHROPIC_API_KEY": INSECURE_KEY,
        "ANTHROPIC_MODEL": "claude-x",
    }}
    claude_userinfo = {"env": {
        "ANTHROPIC_BASE_URL": "https://user:" + USERINFO_SECRET + "@api.example.com",
        "ANTHROPIC_API_KEY": INSECURE_KEY,
        "ANTHROPIC_MODEL": "claude-x",
    }}
    claude_commands = {"env": {
        "ANTHROPIC_BASE_URL": "https://api.anthropic.example.com",
        "ANTHROPIC_API_KEY": COMMANDS_KEY,
        "ANTHROPIC_MODEL": "claude-x",
    }, "commands": ["run", "--proxy"]}

    codex_toml = (
        'model = "gpt-5"\n'
        'model_provider = "custom"\n\n'
        '[model_providers.custom]\n'
        'name = "Custom"\n'
        'base_url = "https://api.openai.example.com/v1"\n'
        'wire_api = "responses"\n'
    )
    codex_main = {"config": codex_toml, "auth": {"OPENAI_API_KEY": CODEX_KEY}}
    codex_oauth_toml = (
        'model = "gpt-5"\n'
        'model_provider = "cg"\n\n'
        '[model_providers.cg]\n'
        'base_url = "https://chatgpt.com/backend"\n'
        'wire_api = "responses"\n'
    )
    codex_oauth = {"config": codex_oauth_toml, "auth": {
        "tokens": {"id_token": OAUTH_ID, "access_token": OAUTH_ACCESS, "refresh_token": "r"},
        "last_refresh": "2026-01-01",
    }}

    pi_main = {
        "baseUrl": "http://127.0.0.1:8317",
        "api": "anthropic-messages",
        "apiKey": PI_KEY,
        "defaultModel": "glm-5.4",
        "models": [{
            "id": "glm-5.4",
            "name": "GLM 5.4",
            "cost": {"input": 1.5, "output": 2.0, "cacheRead": 0.1, "cacheWrite": 0.2},
            "input": ["text", "image"],
            "reasoning": True,
            "contextWindow": 900000,
            "maxTokens": 65536,
            "thinkingLevelMap": {"max": "max", "high": "high"},
            "userSuppliedExtra": "drop-me",
        }],
    }
    pi_openai = {
        "baseUrl": "https://api.example.com/v1",
        "api": "openai-completions",
        "apiKey": PI_OPENAI_KEY,
        "models": [{"id": "gpt-4o-mini"}],
    }
    pi_env = {
        "baseUrl": "http://127.0.0.1:8317",
        "api": "anthropic-messages",
        "apiKey": "$Q_PET_TEST_PI_KEY",
        "defaultModel": "glm-5.4",
        "models": [{"id": "glm-5.4"}],
    }
    pi_google = {
        "baseUrl": "https://g.example.com",
        "api": "google-generative-ai",
        "apiKey": GOOGLE_KEY,
        "models": [{"id": "gemini-2"}],
    }
    pi_named_leak = {
        "baseUrl": "https://api.example.com",
        "api": "anthropic-messages",
        "apiKey": PI_KEY,
        "defaultModel": "glm-5.4",
        "models": [{"id": "glm-5.4"}],
    }

    return [
        ("claude-main", "claude", "Claude 主用 " + CLAUDE_KEY, claude_main),
        ("claude-token", "claude", "Claude Token", claude_token),
        ("claude-insecure", "claude", "Claude 非回环 http", claude_insecure),
        ("claude-userinfo", "claude", "Claude userinfo", claude_userinfo),
        ("claude-commands", "claude", "Claude 命令", claude_commands),
        ("codex-main", "codex", "Codex 主用", codex_main),
        ("codex-oauth", "codex", "Codex OAuth", codex_oauth),
        ("pi-main", "pi", "pi 主用", pi_main),
        ("pi-openai", "pi", "pi OpenAI", pi_openai),
        ("pi-env", "pi", "pi 环境变量占位", pi_env),
        ("pi-google", "pi", "pi 不支持协议", pi_google),
        ("pi-named-leak", "pi", "pi 名称含密钥 " + PI_ENV_KEY, pi_named_leak),
    ]


def build_db(path, rows, config_column="settings_config"):
    conn = sqlite3.connect(str(path))
    conn.execute("DROP TABLE IF EXISTS providers")
    conn.execute(
        "CREATE TABLE providers (id TEXT PRIMARY KEY, app_type TEXT NOT NULL, "
        "name TEXT NOT NULL, {} TEXT NOT NULL)".format(config_column)
    )
    for rid, app_type, name, config in rows:
        text = config if isinstance(config, str) else json.dumps(config, ensure_ascii=False)
        conn.execute(
            "INSERT INTO providers (id, app_type, name, {}) VALUES (?, ?, ?, ?)".format(config_column),
            (rid, app_type, name, text),
        )
    conn.commit()
    conn.close()


def run_importer(db_path, args, stdin=None, extra_env=None):
    env = {**os.environ, "Q_PET_CC_SWITCH_DB": str(db_path)}
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-I", "-B", str(IMPORTER), *args],
        input=stdin, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60,
    )


def do_list(db_path, extra_env=None):
    proc = run_importer(db_path, ["list"], extra_env=extra_env)
    if proc.returncode != 0:
        raise AssertionError("list 退出码 {}: {}".format(proc.returncode, proc.stderr))
    return json.loads(proc.stdout)


def do_resolve(db_path, app, rid, fingerprint, extra_env=None):
    request = json.dumps({"app": app, "id": rid, "fingerprint": fingerprint})
    proc = run_importer(db_path, ["resolve"], stdin=request, extra_env=extra_env)
    if proc.returncode != 0:
        raise AssertionError("resolve 退出码 {}: {}".format(proc.returncode, proc.stderr))
    return json.loads(proc.stdout)


# --------------------------------------------------------------------------- #
# 场景
# --------------------------------------------------------------------------- #
def scenario_core(root):
    db = root / "core.db"
    build_db(db, _rows())
    listing = do_list(db)
    by_id = {(e["app"], e["id"]): e for e in listing}

    check(isinstance(listing, list) and len(listing) == 12, "list 返回全部 12 行")
    check(set(by_id) == {(a, i) for (i, a, _n, _c) in _rows()}, "list 覆盖所有 app_type 与非默认行")

    apps = {e["app"] for e in listing}
    check(apps == {"claude", "codex", "pi"}, "三种 app_type 都出现")

    # 可用行字段完整且 reason 为空。
    main = by_id[("claude", "claude-main")]
    check(main["enabled"] is True and main["reason"] == "", "Claude 主用 enabled 且无 reason")
    check(main["api"] == "anthropic-messages", "Claude 协议 anthropic-messages")
    check(main["baseUrl"] == "https://api.anthropic.example.com", "Claude baseUrl 直连 https")
    check(main["defaultModel"] == "claude-3-5-sonnet-20241022", "Claude 默认模型来自 ANTHROPIC_MODEL")
    check(
        [m["id"] for m in main["models"]] == ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022"],
        "Claude 每族模型 id 齐全",
    )
    check(len(main["fingerprint"]) == 64, "fingerprint 为 64 位十六进制")

    # 不兼容 Profile：列出 + 中文原因 + enabled=false。
    oauth = by_id[("codex", "codex-oauth")]
    check(oauth["enabled"] is False and "OAuth" in oauth["reason"], "Codex OAuth 仅列出并说明")
    commands = by_id[("claude", "claude-commands")]
    check(commands["enabled"] is False and "命令" in commands["reason"], "含命令的 Profile 仅列出")
    google = by_id[("pi", "pi-google")]
    check(google["enabled"] is False and "协议" in google["reason"], "不支持的 pi 协议仅列出")
    insecure = by_id[("claude", "claude-insecure")]
    check(insecure["enabled"] is False and insecure["baseUrl"] is None, "非回环 http 拒绝且不暴露地址")
    userinfo = by_id[("claude", "claude-userinfo")]
    check(userinfo["enabled"] is False and userinfo["baseUrl"] is None, "含用户信息地址拒绝且不暴露")

    # 安全清晰状态：enabled 与 reason 自洽。
    for entry in listing:
        if entry["enabled"]:
            check(entry["reason"] == "", "enabled 行 reason 为空: " + entry["id"])
        else:
            check(bool(entry["reason"]), "禁用行有中文原因: " + entry["id"])

    # 完整性：pi 嵌套字段完整规整，未知字段丢弃。
    pi = by_id[("pi", "pi-main")]
    model = pi["models"][0]
    check(pi["defaultModel"] == "glm-5.4", "pi 默认模型保留")
    check(pi["baseUrl"] == "http://127.0.0.1:8317", "pi 本机回环地址保留")
    check(model["id"] == "glm-5.4" and model["name"] == "GLM 5.4", "pi 模型 id/name 保留")
    check(model["cost"] == {"input": 1.5, "output": 2.0, "cacheRead": 0.1, "cacheWrite": 0.2}, "pi cost 嵌套完整")
    check(model["input"] == ["text", "image"], "pi input 列表完整")
    check(model["reasoning"] is True, "pi reasoning 布尔保留")
    check(model["contextWindow"] == 900000 and model["maxTokens"] == 65536, "pi 上下文/上限保留")
    check(model["thinkingLevelMap"] == {"max": "max", "high": "high"}, "pi thinkingLevelMap 嵌套完整")
    check("userSuppliedExtra" not in model, "pi 未知用户字段被丢弃")
    check(set(model) <= {"id", "name", "cost", "input", "reasoning", "contextWindow", "maxTokens", "thinkingLevelMap"},
          "pi 模型仅含已知安全字段")

    # list 输出零泄露。
    blob = json.dumps(listing, ensure_ascii=False)
    secrets = [
        CLAUDE_KEY, CLAUDE_TOKEN, CODEX_KEY, PI_KEY, PI_OPENAI_KEY, PI_ENV_KEY,
        COMMANDS_KEY, GOOGLE_KEY, INSECURE_KEY, USERINFO_SECRET, OAUTH_ID, OAUTH_ACCESS,
    ]
    leaked = [s[:10] for s in secrets if s in blob]
    check(not leaked, "list 输出不含任何凭据（遗漏：{}）".format(leaked))
    check(USERINFO_SECRET not in blob and "user:" not in blob, "list 不暴露 URL 用户信息")
    return by_id


def scenario_resolve(root, by_id):
    db = root / "core.db"
    env = {"Q_PET_TEST_PI_KEY": PI_ENV_KEY}

    main = by_id[("claude", "claude-main")]
    res = do_resolve(db, "claude", main["id"], main["fingerprint"])
    check(res.get("key") == CLAUDE_KEY, "Claude API Key resolve 返回密钥")
    check(res.get("authHeader") == "x-api-key", "Claude API Key 用 x-api-key")
    check(res.get("headers") == ANTHROPIC_HEADERS, "Claude 仅带受控 anthropic-version 头")

    token = by_id[("claude", "claude-token")]
    res = do_resolve(db, "claude", token["id"], token["fingerprint"])
    check(res.get("key") == CLAUDE_TOKEN, "Claude Auth Token resolve 返回令牌")
    check(res.get("authHeader") == "Authorization", "Claude Auth Token 用 Authorization")
    check(res.get("headers") == ANTHROPIC_HEADERS, "Claude Auth Token 仍带 anthropic-version")

    codex = by_id[("codex", "codex-main")]
    res = do_resolve(db, "codex", codex["id"], codex["fingerprint"])
    check(res.get("key") == CODEX_KEY, "Codex resolve 返回 OpenAI Key")
    check(res.get("authHeader") == "Authorization", "Codex 用 Authorization")
    check(res.get("headers") == {}, "Codex 无额外头")

    pi = by_id[("pi", "pi-main")]
    res = do_resolve(db, "pi", pi["id"], pi["fingerprint"])
    check(res.get("key") == PI_KEY, "pi Anthropic resolve 返回密钥")
    check(res.get("authHeader") == "x-api-key", "pi Anthropic 用 x-api-key")
    check(res.get("headers") == ANTHROPIC_HEADERS, "pi Anthropic 带 anthropic-version")

    pi_oai = by_id[("pi", "pi-openai")]
    res = do_resolve(db, "pi", pi_oai["id"], pi_oai["fingerprint"])
    check(res.get("key") == PI_OPENAI_KEY and res.get("authHeader") == "Authorization", "pi OpenAI 用 Authorization")

    pi_env = by_id[("pi", "pi-env")]
    res = do_resolve(db, "pi", pi_env["id"], pi_env["fingerprint"], extra_env=env)
    check(res.get("key") == PI_ENV_KEY, "pi $ENV 占位符按显式变量解析")
    res = do_resolve(db, "pi", pi_env["id"], pi_env["fingerprint"])  # 不设环境变量
    check(res.get("matched") is False, "环境变量缺失时 resolve 不返回密钥")

    # OAuth / 命令 / 不支持协议：即便指纹正确也不返回凭据。
    for app, rid, entry in (("codex", "codex-oauth", by_id[("codex", "codex-oauth")]),
                            ("claude", "claude-commands", by_id[("claude", "claude-commands")]),
                            ("pi", "pi-google", by_id[("pi", "pi-google")])):
        res = do_resolve(db, app, rid, entry["fingerprint"])
        check(res.get("matched") is False and "key" not in res, "不兼容 Profile resolve 不返回密钥: " + rid)

    # 指纹错误 / 记录不存在。
    res = do_resolve(db, "claude", main["id"], "0" * 64)
    check(res.get("matched") is False and "key" not in res, "指纹不匹配 resolve 拒绝")
    res = do_resolve(db, "claude", "does-not-exist", main["fingerprint"])
    check(res.get("matched") is False, "记录不存在 resolve 拒绝")


def scenario_rotation(root):
    db = root / "rotate.db"
    first = {"env": {"ANTHROPIC_BASE_URL": "https://api.anthropic.example.com",
                     "ANTHROPIC_API_KEY": "sk-ant-api03-" + "M" * 24, "ANTHROPIC_MODEL": "m1"}}
    second = {"env": {"ANTHROPIC_BASE_URL": "https://api.anthropic.example.com",
                      "ANTHROPIC_API_KEY": "sk-ant-api03-" + "N" * 24, "ANTHROPIC_MODEL": "m1"}}
    build_db(db, [("rot", "claude", "轮换", first)])
    listing = do_list(db)
    fp1 = listing[0]["fingerprint"]
    res = do_resolve(db, "claude", "rot", fp1)
    check(res.get("key") == "sk-ant-api03-" + "M" * 24, "轮换前 resolve 返回旧密钥")

    build_db(db, [("rot", "claude", "轮换", second)])  # 凭据轮换，配置字节变化
    res = do_resolve(db, "claude", "rot", fp1)
    check(res.get("matched") is False and "key" not in res, "凭据轮换后旧指纹失效")
    fp2 = do_list(db)[0]["fingerprint"]
    check(fp2 != fp1, "轮换后指纹改变")
    res = do_resolve(db, "claude", "rot", fp2)
    check(res.get("key") == "sk-ant-api03-" + "N" * 24, "轮换后新指纹 resolve 返回新密钥")


def scenario_variants(root):
    db = root / "variants.db"
    # config 列 + 内嵌 settings_config（第二种封装）与 settings_config 列都能解析。
    wrapped = {"settings_config": {"env": {
        "ANTHROPIC_BASE_URL": "https://wrapped.example.com",
        "ANTHROPIC_API_KEY": CLAUDE_KEY, "ANTHROPIC_MODEL": "m",
    }}}
    build_db(db, [("wrapped", "claude", "wrapped", wrapped)], config_column="config")
    listing = do_list(db)
    entry = listing[0]
    check(entry["enabled"] is True and entry["baseUrl"] == "https://wrapped.example.com",
          "config 列内嵌 settings_config 也能解析")
    res = do_resolve(db, "claude", "wrapped", entry["fingerprint"])
    check(res.get("key") == CLAUDE_KEY, "内嵌封装 resolve 正常")


def scenario_edges(root):
    db = root / "edges.db"
    # 忽略非目标 app_type；坏 JSON 只列出。
    build_db(db, [
        ("gem", "gemini", "忽略我", {"baseUrl": "https://g.example.com", "api": "x"}),
        ("bad", "claude", "坏 JSON", "{ not json"),
    ])
    listing = do_list(db)
    ids = {e["id"] for e in listing}
    check("gem" not in ids, "非 codex/pi/claude 的行被忽略")
    check("bad" in ids, "坏 JSON 行仍被列出")
    bad = next(e for e in listing if e["id"] == "bad")
    check(bad["enabled"] is False and "JSON" in bad["reason"], "坏 JSON 有中文原因")

    # 缺失数据库：list 返回 []，resolve 拒绝，且不崩溃。
    missing = root / "nope" / "absent.db"
    proc = run_importer(missing, ["list"])
    check(proc.returncode == 0 and json.loads(proc.stdout) == [], "数据库缺失时 list 返回 []")
    proc = run_importer(missing, ["resolve"], stdin=json.dumps({"app": "claude", "id": "x", "fingerprint": "0" * 64}))
    check(proc.returncode == 0 and json.loads(proc.stdout).get("matched") is False, "数据库缺失时 resolve 拒绝")

    # resolve 请求不把凭据放 argv：stdin 之外的坏请求安全拒绝。
    proc = run_importer(db, ["resolve"], stdin="not-json")
    check(proc.returncode == 0 and json.loads(proc.stdout).get("matched") is False, "坏 resolve 请求安全拒绝")


def main():
    with tempfile.TemporaryDirectory(prefix="qpet-cc-switch-") as temp:
        root = Path(temp)
        by_id = scenario_core(root)
        scenario_resolve(root, by_id)
        scenario_rotation(root)
        scenario_variants(root)
        scenario_edges(root)
    if failures:
        print("FAILED {} checks:".format(len(failures)), flush=True)
        for label in failures:
            print("  -", label, flush=True)
        return 1
    print("ALL PASS", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
