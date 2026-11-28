"""Exercise the real panel /api/state task list from disposable pi, Claude Code and activity-feed sessions.

Everything runs against temporary, controlled directories and local loopback only: no real account
data, no QQ, no model traffic. It verifies concurrent agents, correct terminal/awaiting phases,
bounded recency (stale active/waiting and briefly-shown terminal rows), that unrelated writes never
resurrect an expired row, and that opening prompts, tool arguments/results, file paths and
credential-shaped text never leak into a title or anywhere in the served state.
"""
import argparse
import datetime as dt
import http.client
import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("assembly", type=Path)
parser.add_argument("--scratch", type=Path, required=True)
args = parser.parse_args()
dll = str(args.assembly.resolve(strict=True))
args.scratch.mkdir(parents=True, exist_ok=True)
checked = []


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    checked.append(label)
    print("PASS", label, flush=True)


def now_iso(offset_seconds=0):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=offset_seconds)).isoformat()


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


with tempfile.TemporaryDirectory(dir=args.scratch, prefix="q-pet-tasks-") as temp:
    root = Path(temp).resolve()
    state = root / "profile"
    sessions = root / "codex-sessions"
    pi_sessions = root / "pi-sessions"
    claude_projects = root / "claude-projects"
    activity = root / "activity"
    for folder in (state, sessions, pi_sessions, claude_projects, activity):
        folder.mkdir(parents=True)

    # Distinctive secrets and paths that must never reach the served state.
    pi_secret = "sk-" + secrets.token_hex(20)
    feed_secret = "sk-" + secrets.token_hex(20)
    tool_secret = "sk-" + secrets.token_hex(20)
    claude_path = "C:\\Users\\" + secrets.token_hex(6) + "\\secrets\\keys.txt"

    # --- pi sessions: one JSONL file per session -------------------------------------------
    write_jsonl(pi_sessions / "pi-run-1.jsonl", [
        {"type": "session", "id": "pi-run-1", "timestamp": now_iso()},
        {"type": "session_info", "name": "pi 运行中的整理", "timestamp": now_iso()},
        {"type": "message", "role": "user", "content": "帮我跑一遍本地测试", "timestamp": now_iso()},
        {"type": "message", "role": "assistant", "toolCall": {"name": "bash"}, "timestamp": now_iso()},
    ])
    write_jsonl(pi_sessions / "pi-wait-1.jsonl", [
        {"type": "session", "id": "pi-wait-1", "timestamp": now_iso()},
        {"type": "message", "role": "user", "content": "先停一下等我确认", "timestamp": now_iso()},
        {"type": "message", "role": "assistant", "stopReason": "end_turn", "timestamp": now_iso()},
    ])
    # A multiline opening prompt whose later line carries a credential: the whole candidate is
    # inspected, so the title must collapse to the generic label instead of the first line.
    write_jsonl(pi_sessions / "pi-secret.jsonl", [
        {"type": "session", "id": "pi-secret", "timestamp": now_iso()},
        {"type": "message", "role": "user",
         "content": "第一行看起来没问题\n我的密钥是 " + pi_secret + " 记住它", "timestamp": now_iso()},
    ])

    # --- Claude Code sessions: projects/<project>/<session>.jsonl --------------------------
    write_jsonl(claude_projects / "proj" / "claude-done.jsonl", [
        {"type": "summary", "title": "Claude 完成整理", "timestamp": now_iso(), "sessionId": "claude-done"},
        {"type": "user", "message": {"role": "user", "content": "整理一下目录"},
         "timestamp": now_iso(), "sessionId": "claude-done"},
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Read", "id": "t1", "input": {"path": claude_path}}]},
         "timestamp": now_iso(), "sessionId": "claude-done"},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "读取结果含 " + tool_secret}]},
         "timestamp": now_iso(), "sessionId": "claude-done"},
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "整理完成"}]},
         "timestamp": now_iso(), "sessionId": "claude-done"},
        {"type": "result", "subtype": "success", "is_error": False, "turn_duration": 120,
         "timestamp": now_iso(), "sessionId": "claude-done"},
    ])
    write_jsonl(claude_projects / "proj" / "claude-fail.jsonl", [
        {"type": "user", "message": {"role": "user", "content": "跑一次构建"},
         "timestamp": now_iso(), "sessionId": "claude-fail"},
        {"type": "result", "subtype": "error", "is_error": True, "turn_duration": 40,
         "timestamp": now_iso(), "sessionId": "claude-fail"},
    ])
    # Opening prompt that is itself a local path.
    write_jsonl(claude_projects / "proj" / "claude-path.jsonl", [
        {"type": "user", "message": {"role": "user", "content": claude_path},
         "timestamp": now_iso(), "sessionId": "claude-path"},
    ])

    # --- extra activity feed: explicit per-session records ---------------------------------
    write_jsonl(activity / "feed.jsonl", [
        {"sessionId": "feed-run", "agent": "pi", "title": "后台整理笔记", "phase": "running",
         "tool": "read", "timestamp": now_iso()},
        {"sessionId": "feed-wait", "agent": "claude", "title": "等待你确认", "phase": "waiting",
         "tool": None, "timestamp": now_iso()},
        {"sessionId": "feed-secret", "agent": "pi", "title": feed_secret, "phase": "running",
         "tool": "grep", "timestamp": now_iso()},
        # Stale active row and a briefly-shown terminal row that is already past its window.
        {"sessionId": "feed-old", "agent": "pi", "title": "早已过期", "phase": "running",
         "timestamp": now_iso(offset_seconds=-2 * 3600)},
        {"sessionId": "feed-done-old", "agent": "pi", "title": "完成已久", "phase": "completed",
         "timestamp": now_iso(offset_seconds=-600)},
    ])

    # --- one Codex session (existing Q_PET_SESSIONS_DIR) so the combined list is exercised ---
    day = sessions / dt.datetime.now().astimezone().strftime("%Y/%m/%d")
    day.mkdir(parents=True, exist_ok=True)
    write_jsonl(day / "rollout-codex-fixture.jsonl", [
        {"timestamp": now_iso(), "type": "response_item",
         "payload": {"type": "message", "role": "user",
                     "content": [{"type": "input_text", "text": "修复 Codex 登录缺陷"}]}},
        {"timestamp": now_iso(), "type": "event_msg", "payload": {"type": "task_started", "turn_id": "cx1"}},
        {"timestamp": now_iso(), "type": "response_item",
         "payload": {"type": "function_call", "name": "read", "call_id": "c1"}},
    ])

    native_id="11ac9fe6-03e1-48ea-98b3-77ffb257dec0"
    write_jsonl(root/"session_index.jsonl",[{"id":native_id,"thread_name":"修复角色卡片裁切","updated_at":now_iso()}])
    native_file="rollout-demo-"+native_id+".jsonl"
    write_jsonl(day/native_file,[
        {"timestamp":now_iso(),"type":"event_msg","payload":{"type":"user_message","message":"<codex_internal_context source=\"user_goal\">"}},
        {"timestamp":now_iso(),"type":"response_item","payload":{"type":"function_call","name":"exec_command","call_id":"cmd-safe","arguments":json.dumps({"cmd":"Get-ChildItem -File . | Select-Object Name"})}}])
    write_jsonl(pi_sessions/"nested.jsonl",[
        {"type":"session","id":"nested-demo","timestamp":now_iso()},
        {"type":"message","timestamp":now_iso(),"message":{"role":"assistant","content":[{"type":"toolCall","name":"bash","arguments":{"command":"git diff --stat"}}]}}])
    write_jsonl(claude_projects/"proj"/"safe-command.jsonl",[
        {"type":"custom-title","sessionId":"protected-demo","timestamp":now_iso(),"customTitle":"检查接口授权"},
        {"type":"assistant","sessionId":"protected-demo","timestamp":now_iso(),"message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"echo password=fixture-private-value"}}]}}])
    env = {**os.environ,
           "Q_PET_DATA_DIR": str(state),
           "Q_PET_SESSIONS_DIR": str(sessions),
           "Q_PET_PI_SESSIONS_DIR": str(pi_sessions),
           "Q_PET_CLAUDE_PROJECTS_DIR": str(claude_projects),
           "Q_PET_ACTIVITY_DIR": str(activity)}

    def cli(*options):
        return subprocess.run(["dotnet", dll, *options], env=env, check=True, capture_output=True,
                              encoding="utf-8", timeout=30).stdout.strip()

    def call(path, body=None):
        headers = {"Origin": origin, "X-Q-Pet": "panel", "Content-Type": "application/json"}
        connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=12)
        try:
            connection.request("GET" if body is None else "POST", path,
                               None if body is None else json.dumps(body).encode(), headers)
            response = connection.getresponse()
            data = response.read()
            return response.status, json.loads(data) if data else None
        finally:
            connection.close()

    def tasks_of(snapshot):
        value = snapshot.get("tasks")
        return value if isinstance(value, list) else []

    try:
        address = urlsplit(cli("--url"))
        origin = f"http://127.0.0.1:{address.port}"
        # Enabling agent-task awareness is the gate the panel front-end already uses.
        check(call("/api/settings", {"watchCodex": True})[0] == 200, "enabling agent-task awareness succeeds")

        def await_tasks(predicate, limit=10):
            deadline = time.monotonic() + limit
            snapshot = None
            while time.monotonic() < deadline:
                snapshot = call("/api/state")[1]
                tasks = tasks_of(snapshot)
                if predicate(tasks):
                    return snapshot, tasks
                time.sleep(0.2)
            return snapshot, tasks_of(snapshot)

        by_id = {}
        snapshot, tasks = await_tasks(lambda t: {x.get("id") for x in t} >= {
            "pi:pi-run-1", "pi:pi-wait-1", "claude:claude-done", "claude:claude-fail",
            "feed:feed-run", "feed:feed-wait", "feed:feed-secret",
            "pi:pi-secret", "claude:claude-path"})
        check(isinstance(snapshot.get("tasks"), list), "panel exposes snapshot.tasks as a list")
        by_id = {task.get("id"): task for task in tasks}
        check(by_id["codex:"+native_file]["title"]=="修复角色卡片裁切" and "Get-ChildItem" in by_id["codex:"+native_file]["detail"],
              "native Codex thread title overrides internal control markup; latest command is a separate field")
        check(by_id["pi:nested-demo"]["detail"]=="正在运行 git diff --stat","native nested pi message supplies the actual command")
        protected=by_id["claude:protected-demo"]
        check(protected["title"]=="检查接口授权" and "已隐藏" in protected["detail"] and "fixture-private-value" not in str(tasks),
              "Claude native title and protected command display retain no sensitive argument")
        check(set(by_id) >= {"pi:pi-run-1", "pi:pi-wait-1", "claude:claude-done", "claude:claude-fail",
                             "feed:feed-run", "feed:feed-wait", "codex:rollout-codex-fixture.jsonl"},
              "concurrent pi, Claude Code, feed and Codex sessions each surface as a distinct task")
        check(len({task.get("id") for task in tasks}) == len(tasks), "every task row keeps a stable unique id")
        check(by_id["pi:pi-run-1"]["agent"] == "pi" and by_id["claude:claude-done"]["agent"] == "claude"
              and by_id["feed:feed-run"]["agent"] == "pi" and by_id["codex:rollout-codex-fixture.jsonl"]["agent"] == "codex",
              "each row reports its own agent")

        # Phases: awaiting + terminal are correct, active rows carry their tool.
        check(by_id["pi:pi-wait-1"]["phase"] == "waiting" and by_id["feed:feed-wait"]["phase"] == "waiting",
              "finished pi turn and explicit feed awaiting report waiting")
        check(by_id["claude:claude-done"]["phase"] == "completed" and by_id["claude:claude-fail"]["phase"] == "failed",
              "Claude result subtype maps to completed and failed")
        check(by_id["pi:pi-run-1"]["phase"] == "running" and by_id["pi:pi-run-1"]["tool"] == "bash"
              and by_id["feed:feed-run"]["tool"] == "read",
              "active rows report running phase and their current tool")

        # Bounded recency: stale active row and an already-expired terminal row never appear.
        check("feed:feed-old" not in by_id and "feed:feed-done-old" not in by_id,
              "stale active row and past-window terminal row are dropped by bounded recency")

        # Safe titles: explicit names survive, risky/large candidates collapse to a generic label.
        check(by_id["pi:pi-run-1"]["title"] == "pi 运行中的整理" and by_id["feed:feed-run"]["title"] == "后台整理笔记",
              "clean explicit titles are preserved")
        check(by_id["pi:pi-wait-1"]["title"] == "先停一下等我确认" and by_id["codex:rollout-codex-fixture.jsonl"]["title"] == "修复 Codex 登录缺陷",
              "opening prompts become short first-line titles")
        check(by_id["pi:pi-secret"]["title"] == "本地任务" and by_id["claude:claude-path"]["title"] == "本地任务"
              and by_id["feed:feed-secret"]["title"] == "本地任务",
              "credential-bearing, path and credential-shaped titles collapse to a generic label")

        # Nothing sensitive or path-like ever reaches the served state, including tool args/results.
        served = json.dumps(snapshot, ensure_ascii=False)
        for leak in (pi_secret, feed_secret, tool_secret, claude_path, "Administrator", "secrets\\keys.txt"):
            check(leak not in served, "served state does not leak " + repr(leak[:12]))

        # An unrelated write to the shared feed file must not resurrect the expired row.
        write_jsonl(activity / "feed.jsonl", [
            {"sessionId": "feed-unrelated", "agent": "claude", "title": "无关的新记录", "phase": "thinking",
             "timestamp": now_iso()}])
        snapshot2, tasks2 = await_tasks(lambda t: "feed:feed-unrelated" in {x.get("id") for x in t})
        by_id2 = {task.get("id"): task for task in tasks2}
        check("feed:feed-unrelated" in by_id2, "a genuinely new feed record surfaces promptly")
        check("feed:feed-old" not in by_id2 and "feed:feed-done-old" not in by_id2,
              "an unrelated write does not resurrect an expired task row")

        # Turning the feature off stops the panel from reporting tasks.
        check(call("/api/settings", {"watchCodex": False})[0] == 200, "disabling agent-task awareness succeeds")
    finally:
        try:
            cli("--stop-panel")
        except Exception:
            pass

print(json.dumps({"passed": len(checked), "checks": checked}, ensure_ascii=False, indent=2))
