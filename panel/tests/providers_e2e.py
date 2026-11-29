"""Exercise CC Switch import, credentials, model choice and all three wire protocols on loopback."""
import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request,urlopen

args=argparse.ArgumentParser()
args.add_argument("assembly",type=Path)
args.add_argument("--scratch",type=Path,required=True)
opt=args.parse_args()
dll=opt.assembly.resolve(strict=True)
opt.scratch.mkdir(parents=True,exist_ok=True)
key=secrets.token_urlsafe(24)
calls=[]
class Model(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def emit(self,status,doc):
        data=json.dumps(doc).encode()
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        self.emit(200,{"data":[{"id":"fresh-model"}]} if self.headers.get("Authorization")=="Bearer "+key else {})
    def do_POST(self):
        if self.headers.get("Transfer-Encoding","").lower()=="chunked":
            chunks=[]
            while size:=int(self.rfile.readline().split(b";",1)[0],16):
                chunks.append(self.rfile.read(size));self.rfile.readline()
            self.rfile.readline();body=json.loads(b"".join(chunks))
        else:body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append((self.path,self.headers.get("Authorization")=="Bearer "+key,self.headers.get("x-api-key")==key,body.get("model")))
        reply=json.dumps({"watch":True,"speak":True,"lines":[{"text":"7"}],"endRound":True})
        if self.path.endswith("/messages"):data={"content":[{"type":"text","text":reply}]}
        elif self.path.endswith("/responses"):data={
            "id":"resp_fixture","object":"response","status":"completed","model":body["model"],
            "error":None,"incomplete_details":None,
            "output":[{"id":"msg_fixture","type":"message","role":"assistant","status":"completed",
                       "content":[{"type":"output_text","text":reply,"annotations":[]}]}]}
        else:data={"choices":[{"message":{"content":reply}}]}
        self.emit(200,data)
with tempfile.TemporaryDirectory(dir=opt.scratch) as tmp:
    root=Path(tmp).resolve();server=ThreadingHTTPServer(("127.0.0.1",0),Model);threading.Thread(target=server.serve_forever,daemon=True).start()
    addr="http://127.0.0.1:"+str(server.server_port)
    db=root/"cc.db";con=sqlite3.connect(db)
    con.execute("create table providers(id text, app_type text, name text, settings_config text)")
    rows={"pi":{"baseUrl":addr,"api":"openai-completions","apiKey":key,"models":[{"id":"glm-5.4","contextWindow":900000}]},
          "claude":{"env":{"ANTHROPIC_BASE_URL":addr,"ANTHROPIC_AUTH_TOKEN":key,"ANTHROPIC_MODEL":"claude-fix"}},
          "codex":{"auth":{"OPENAI_API_KEY":key},"config":'model_provider="demo"\nmodel="codex-fix"\n[model_providers.demo]\nwire_api="responses"\nbase_url="'+addr+'/v1"'}}
    for app,config in rows.items():con.execute("insert into providers values(?,?,?,?)",("one",app,"测试",json.dumps(config)))
    con.commit();con.close();before=hashlib.sha256(db.read_bytes()).digest()
    env=dict(os.environ,Q_PET_DATA_DIR=str(root/"data"),Q_PET_SESSIONS_DIR=str(root/"sessions"),Q_PET_CC_SWITCH_DB=str(db))
    def api(path,body=None):
        content=None if body is None else json.dumps(body).encode()
        r=Request(url+path,data=content,headers={"Origin":url.rstrip("/"),"X-Q-Pet":"panel","Content-Type":"application/json"})
        with urlopen(r,timeout=30) as resp:raw=resp.read()
        assert key.encode() not in raw
        return json.loads(raw)
    try:
        url=subprocess.check_output(["dotnet",str(dll),"--url"],env=env,text=True).strip()
        assert not api("api/providers/clear",{})["entries"]
        imported=api("api/providers/import",{});assert len(imported["entries"])==3 and imported["selected"]=="pi:one"
        assert api("api/providers/import",{})==imported
        for app,model,route in [("pi","glm-5.4","/v1/chat/completions"),("claude","claude-fix","/v1/messages"),("codex","codex-fix","/v1/responses")]:
            api("api/providers/select",{"key":app+":one"});assert api("api/social/state")["model"]["defaultModel"]==model
            ans=api("api/providers/test",{"model":model});assert ans["ok"] and ans["reply"]=="7",ans
            assert calls[-1]==(route,True,False,model),calls[-1]
        assert api("api/social/models/refresh",{})["count"]==1
        api("api/providers/clear",{});assert not api("api/social/state")["model"]["available"]
        assert hashlib.sha256(db.read_bytes()).digest()==before
        assert not any(key.encode() in f.read_bytes() for f in (root/"data").rglob("*.json"))
        print("PASS cleared and reimported 3 providers, idempotence, 3 real HTTP formats, bearer authentication, model selection, refresh, no stored keys")
    finally:
        subprocess.run(["dotnet",str(dll),"--stop-panel"],env=env,stdout=subprocess.DEVNULL)
        server.shutdown();server.server_close()
