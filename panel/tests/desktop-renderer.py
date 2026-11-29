"""Exercise the real desktop page in Chromium with isolated local API/host fixtures.

Requires Python Playwright and Chromium; no installed Q-PET service or Windows data.
Native Electron lifecycle/IPC is covered separately by desktop/main.test.cjs.
"""
import argparse
import json
import mimetypes
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--chromium", default=shutil.which("chromium"))
args = parser.parse_args()
repo = Path(__file__).resolve().parents[2]
startup = {"available": True, "enabled": False, "status": "Windows 登录时自动启动已关闭。"}
requests = []
startup_mode = "ok"
snapshot = {"settings": {"renderer": "sprite", "reducedMotion": True, "idleGestures": False},
            "activity": {"phase": "idle"}, "tasks": [
                {"id": "synthetic-task", "agent": "codex", "phase": "working", "title": "隔离测试任务", "detail": "检查桌宠菜单"}]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, status=200, content_type="application/json"):
        data = json.dumps(body, ensure_ascii=False).encode() if content_type == "application/json" else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        route = urlsplit(self.path).path
        if route == "/api/state":
            return self.reply(snapshot)
        if route == "/api/social/bubble":
            return self.reply({})
        if route == "/api/startup":
            requests.append(("GET", route))
            return self.reply(startup)
        if route == "/desktop":
            source = repo / "panel/www/desktop.html"
        elif route.startswith("/hd/"):
            source = repo / "art" / route.lstrip("/")
        elif route == "/assets/spritesheet.webp":
            source = repo / "pets/q-pet/spritesheet.webp"
        elif route == "/assets/gestures.webp":
            source = repo / "art/gestures.webp"
        else:
            source = repo / "panel/www" / route.lstrip("/")
        if not source.resolve().is_relative_to(repo) or not source.is_file():
            return self.reply({"error": "fixture asset missing"}, 404)
        return self.reply(source.read_bytes(), content_type=mimetypes.guess_type(source)[0] or "application/octet-stream")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        requests.append(("POST", self.path, body))
        if self.path == "/api/startup":
            if startup_mode == "error":
                return self.reply({"error": "测试：启动文件夹不可写。"}, 422)
            startup["enabled"] = bool(body["enabled"]) if startup_mode == "ok" else False
            startup["status"] = ("Windows 已禁用该项，可在任务管理器的「启动应用」中启用。" if startup_mode == "blocked"
                                 else "Windows 登录后启动分身和本地服务。" if startup["enabled"] else "Windows 登录时自动启动已关闭。")
            return self.reply(startup)
        return self.reply(snapshot)

    def log_message(self, *_):
        pass


bridge = """(() => {
  const calls=[];let cursorListener,windowListener,sequence=0;
  const state={width:329/1.5,height:329/1.5*13/12,minWidth:329/1.5,maxWidth:1246.5/1.5,
    scaleFactor:1.5,sizeLevel:1,pinned:true,expanded:false,drawerMode:'chat',
    avatarLeft:90,avatarTop:90,cardLeft:0,cardTop:0,cardWidth:420};
  window.fixture={calls,state,emitCursor(x,y){cursorListener({x,y,sequence:++sequence});},
    refresh(){windowListener({...state});},lastHit(){return calls.filter(c=>c.name==='hit').at(-1)?.value.interactive;}};
  const log=(name,value)=>calls.push({name,value});
  window.qPetDesktop={getWindowState:async()=>({...state}),onWindowState:f=>{windowListener=f;},onCursor:f=>{cursorListener=f;},
    setHitTest:r=>log('hit',r),setInputCapture:r=>log('capture',r),setTaskCount:r=>log('tasks',r),
    setSizeLevel(level){state.sizeLevel=level;state.width=state.minWidth+(level-1)/199*(state.maxWidth-state.minWidth);
      state.height=state.width*13/12;windowListener({...state});log('level',level);},
    setSize:width=>log('width',width),startPointer:mode=>log('start',mode),updatePointer:()=>log('move'),endPointer:()=>log('end'),
    setExpanded(value,kind){state.expanded=value;state.drawerMode=kind;windowListener({...state});log('expanded',value);},
    setPinned:value=>log('pin',value),openSettings:()=>log('settings'),hide:()=>log('hide'),reconnect:()=>log('reconnect')};
})();"""


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    print("PASS " + label, flush=True)


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium or None, headless=True,
            args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 500, "height": 500}, device_scale_factor=1.5)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(bridge)
        page.goto(f"http://127.0.0.1:{server.server_port}/desktop")
        page.wait_for_function("document.querySelector('#stage').dataset.qualityWidth && document.querySelectorAll('.task-card').length===1")
        # Wait for the first rendered alpha mask, then discover both body and transparent pixels.
        page.wait_for_function("""() => {
          const r=document.querySelector('#stage').getBoundingClientRect();
          fixture.emitCursor(r.left+r.width/2,r.top+r.height/2);return fixture.lastHit()===true;
        }""")
        body = page.evaluate("""() => {
          const r=document.querySelector('#stage').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};
        }""")
        check(page.evaluate("fixture.lastHit()"), "real rendered character pixels accept clicks")
        page.evaluate("() => {const r=document.querySelector('#stage').getBoundingClientRect();fixture.emitCursor(r.left+1,r.top+1);}")
        check(page.evaluate("fixture.lastHit()===false"), "transparent stage corner passes through")
        page.evaluate("fixture.emitCursor(480,480)")
        check(page.evaluate("fixture.lastHit()===false"), "empty window area passes through")
        page.evaluate("fixture.emitCursor(60,20)")
        check(page.evaluate("fixture.lastHit()===true"), "task card stays clickable outside the character")
        page.evaluate("fixture.emitCursor(60,20);fixture.emitCursor(60,20)")
        check(page.evaluate("fixture.calls.filter(c=>c.name==='hit').slice(-2).every(c=>c.value.interactive)"), "stationary native cursor receives fresh hit replies after restore")

        # Real mouse drag must remain interactive after leaving the painted pixels.
        page.mouse.move(body["x"], body["y"])
        page.mouse.down()
        page.mouse.move(470, 470)
        page.evaluate("fixture.emitCursor(470,470)")
        check(page.evaluate("fixture.lastHit()===true"), "drag capture remains interactive outside the silhouette")
        page.mouse.up()
        page.evaluate("fixture.emitCursor(470,470)")
        check(page.evaluate("fixture.lastHit()===false"), "drag release restores transparent hit testing")

        page.locator("#stage").focus()
        page.keyboard.press("Space")
        page.wait_for_function("!document.querySelector('#startupEnabled').disabled")
        check(any(r[0] == "GET" for r in requests), "opening the menu reads actual autostart state")
        page.locator("#startupEnabled").check()
        page.wait_for_function("!document.querySelector('#startupEnabled').disabled && document.querySelector('#startupEnabled').checked")
        check(startup["enabled"], "autostart toggle persists and confirms enabled state")
        page.locator("#startupEnabled").uncheck()
        page.wait_for_function("!document.querySelector('#startupEnabled').disabled && !document.querySelector('#startupEnabled').checked")
        check(not startup["enabled"], "autostart can be disabled again")
        startup_mode = "blocked"
        page.locator("#startupEnabled").check()
        page.wait_for_function("!document.querySelector('#startupEnabled').disabled && document.querySelector('#startupStatus').textContent.includes('Windows 已禁用')")
        check(not page.locator("#startupEnabled").is_checked(), "Windows-disabled startup is shown as disabled with its reason")
        startup_mode = "error"
        page.locator("#startupEnabled").check()
        page.wait_for_function("!document.querySelector('#startupEnabled').disabled && document.querySelector('#startupStatus').textContent.includes('不可写')")
        check(not page.locator("#startupEnabled").is_checked(), "startup failure restores the confirmed checkbox and exposes the error")

        for level, expected in [(1, 329), (100, 329 + 99 / 199 * 917.5), (200, 1246.5)]:
            page.locator("#petWidth").evaluate("(slider,level)=>{slider.value=level;slider.dispatchEvent(new Event('input',{bubbles:true}));}", level)
            result = page.evaluate("({width:document.querySelector('#stage').getBoundingClientRect().width,label:document.querySelector('#widthLabel').textContent,level:fixture.state.sizeLevel})")
            check(abs(result["width"] * 1.5 - expected) < 0.05 and result["level"] == level,
                  f"slider {level} keeps fractional CSS size at 150% ({expected:.3f} physical pixels)")
        check("1246.5" in result["label"] and "四分之一" not in page.locator("#petWidth").get_attribute("title"), "size label retains half-pixel maximum and drops obsolete cap")
        page.locator("#hideBtn").click()
        check(page.evaluate("fixture.calls.some(c=>c.name==='hide') && document.querySelector('#petMenu').hidden"), "minimize-to-tray control closes menu and invokes the native host")
        check(not errors, "desktop page has no uncaught JavaScript errors: " + str(errors))
        browser.close()
finally:
    server.shutdown()
    server.server_close()
