#!/usr/bin/env python3
"""Run the installed local MaiBot wheel, real SDK gateways and Planner against loopback fixtures."""
from __future__ import annotations
import argparse
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from runtime_versions import pinned_versions

REPOSITORY = next(p for p in Path(__file__).resolve().parents if (p / 'vendor/maibot').is_dir())
MODEL = 'cn/qpet-maibot-fixture'
FINAL = 'MAIBOT_QPET_INTEGRATION_OK'
TOOL_RESULT = 'ASTRBOT_TOOL_FIXTURE_OK'
MESSAGE_ID = 'qpet-smoke-inbound-1'

def reserve_ports(names, reservations):
    ports = {}
    for name in names:
        # Keep every socket bound: closing one before asking for the next port
        # lets the kernel return the same ephemeral port again.
        s = reservations.enter_context(socket.socket())
        s.bind(('127.0.0.1', 0))
        ports[name] = s.getsockname()[1]
    return ports


def diagnostic_excerpt(directory: Path, private: dict, model_key: str,
                       filenames=("init.log", "host-loader.log", "maibot.log")) -> list[str]:
    """Only expose bounded exception/frame lines from this generated fixture.

    MaiBot writes generated WebUI credentials during first start. Never publish
    complete logs, configuration, prompts or arbitrary stdout in CI diagnostics.
    """
    hidden = {model_key}

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if re.search(r"key|token|password|secret", key, re.I) and isinstance(item, str) and item:
                    hidden.add(item)
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(private)
    sensitive = re.compile(r"token|password|secret|api.?key|authorization|credential|密码|口令|令牌", re.I)
    relevant = re.compile(r"Traceback|^\s*File .+, line \d+|\b\w*(?:Error|Exception):|qpet\.cooperation-bridge.*(?:失败|failed|error)", re.I)
    result = []
    for name in filenames:
        path = directory / name
        if not path.is_file():
            continue
        # Read a bounded suffix, including when an upstream failure loops.
        with path.open("rb") as handle:
            handle.seek(max(0, path.stat().st_size - 128 * 1024))
            lines = handle.read(128 * 1024).decode("utf-8", errors="replace").splitlines()
        selected = []
        for line in lines:
            line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
            if sensitive.search(line) or not relevant.search(line):
                continue
            for item in hidden:
                line = line.replace(item, "<redacted>")
            line = line.replace(str(directory), "<private-smoke>")
            selected.append(line[:1000])
        result.extend(name + ": " + line for line in selected[-12:])
    return result[-30:]

def run(python: Path, keep=False, load_only=False):
    versions = pinned_versions()
    inspected = subprocess.run([str(python), '-c', "import importlib.metadata,json,pathlib; d=importlib.metadata.distribution('maibot'); u=json.loads(d.read_text('direct_url.json') or '{}'); dashboard=importlib.metadata.distribution('maibot-dashboard'); print(json.dumps({'version':d.version,'localWheel':u.get('url','').startswith('file:') and u.get('url','').endswith('.whl'),'sdk':importlib.metadata.version('maibot-plugin-sdk'),'dashboard':dashboard.version}))"], capture_output=True, timeout=20)
    if inspected.returncode:
        raise RuntimeError('MaiBot, its local Dashboard and SDK must be installed in the supplied environment.')
    installation = json.loads(inspected.stdout)
    if installation != {'version': versions['maibot'], 'localWheel': True,
                        'sdk': versions['maiPluginSdk'], 'dashboard': versions['maiDashboard']}:
        raise RuntimeError('Requires the exact pinned local MaiBot + Dashboard wheels and plugin SDK.')
    spec = importlib.util.spec_from_file_location('qpet_configure_mai_smoke', REPOSITORY / 'tools/suite/configure.py')
    configure = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(configure)
    parent = REPOSITORY / '.runtime/maibot-runtime-smoke'
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='runtime-', dir=parent))
    root = directory / 'suite'
    instance = root / 'instances/maibot'
    instance.mkdir(parents=True)
    model_key = 'fixture_' + secrets.token_hex(24)
    private = {}
    calls, bindings, tool_requests, deliveries, errors = [], [], [], [], []
    ready = threading.Event()
    finished = threading.Event()
    process = log = server = None
    port_reservations = ExitStack()
    opener = build_opener(ProxyHandler({}))
    class Fixture(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *_): pass
        def send_json(self, body, status=200):
            raw=json.dumps(body,ensure_ascii=False).encode()
            self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self):
            if urlsplit(self.path).path == '/v1/models':
                self.send_json({'object':'list','data':[{'id':MODEL,'object':'model'}]})
            else: self.send_json({'error':'unsupported fixture route'},404)
        def do_POST(self):
            length=int(self.headers.get('Content-Length','0'))
            if not 0 < length <= 8*1024*1024:
                self.send_json({'error':'invalid request length'},400); return
            body=json.loads(self.rfile.read(length)); path=urlsplit(self.path).path
            if path.startswith('/bridge/v1/'):
                if self.headers.get('Authorization') != 'Bearer '+private['cooperation']['bridgeToken']:
                    errors.append('Actual Mai bridge did not use the private generated token.'); self.send_json({'error':'bad token'},401); return
                if body.get('protocol') != 'qpet-cooperation-v1':
                    errors.append('Bridge protocol mismatch.'); self.send_json({'error':'bad protocol'},400); return
                if path.endswith('/handshake'):
                    ready.set(); self.send_json({'ok':True,'protocol':'qpet-cooperation-v1'}); return
                if path.endswith('/streams/bind'):
                    if body.get('scope') != {'kind':'desktop','id':'desktop','botQQ':'qpet'}:
                        errors.append('Scope binding was not the requested desktop conversation.')
                    bindings.append(body); self.send_json({'ok':True}); return
                if path.endswith('/tools/astrbot'):
                    if not bindings or body.get('streamId') != bindings[-1].get('streamId'):
                        errors.append('Tool callback lost its trusted Host session.')
                    tool_requests.append(body); self.send_json({'ok':True,'content':TOOL_RESULT}); return
                if path.endswith('/deliveries'):
                    if not bindings or body.get('streamId') != bindings[-1].get('streamId'):
                        errors.append('Gateway output lost its actual Host session.')
                    if 'status' in body or 'qqMessageId' in body:
                        errors.append('Bridge claimed platform success before a send receipt.')
                    deliveries.append(body)
                    text=''.join(str(s.get('data',{}).get('text','')) for s in body.get('segments',[]) if s.get('type')=='text')
                    self.send_json({'status':'sent','qqMessageId':None})
                    if FINAL in text: finished.set()
                    return
                self.send_json({'error':'unsupported bridge route'},404); return
            if path != '/v1/chat/completions':
                self.send_json({'error':'unsupported model route'},404); return
            if self.headers.get('Authorization') != 'Bearer '+model_key:
                errors.append('Model request did not use the generated key.')
            if body.get('model') != MODEL:
                errors.append('Model request changed the complete model ID.')
            names=[t.get('function',{}).get('name') for t in body.get('tools',[])]
            messages=body.get('messages',[])
            has_tool_result=any(m.get('role')=='tool' and TOOL_RESULT in str(m.get('content','')) for m in messages)
            lookup_loaded='qpet_lookup' in names
            for candidate in messages:
                if candidate.get('role') != 'tool': continue
                try: result=json.loads(candidate.get('content',''))
                except (TypeError,ValueError): continue
                if isinstance(result,dict) and result.get('status')=='loaded' and 'qpet_lookup' in result.get('matched_tool_names',[]):
                    lookup_loaded=True
            calls.append({'tools':names,'toolResult':has_tool_result,'lookupLoaded':lookup_loaded,'stream':body.get('stream',False),'model':body.get('model'),
                          'persona':any('蓝发鲸尾' in str(m.get('content','')) for m in messages if m.get('role')=='system')})
            functions=[]
            # The real pinned Host defers plugin tools. Its built-in tool_search
            # loads their schema into tool-result context, not the top-level tools
            # array. Follow that public discovery path before invoking the tool.
            if lookup_loaded and not has_tool_result:
                functions=[{'id':'qpet_lookup_smoke','type':'function','function':{'name':'qpet_lookup','arguments':json.dumps({'query':'Q-PET integration check'})}}]
            elif not has_tool_result and 'tool_search' in names:
                functions=[{'id':'qpet_discovery_smoke','type':'function','function':{'name':'tool_search','arguments':json.dumps({'query':'qpet_lookup','limit':1})}}]
            elif 'reply' in names:
                functions=[{'id':'qpet_reply_smoke','type':'function','function':{'name':'reply','arguments':json.dumps({'msg_id':MESSAGE_ID,'chat_anlyze':'The owner requested an integration check, and the configured Agent tool returned the successful fixture result.','reply_style':'简短表达','after_reply':'wait'},ensure_ascii=False)}}]
            reason='tool_calls' if functions else 'stop'
            message={'role':'assistant','content':None if functions else FINAL}
            if functions: message['tool_calls']=functions
            if not body.get('stream'):
                self.send_json({'id':'chatcmpl-qpet-mai','object':'chat.completion','created':int(time.time()),'model':MODEL,
                                'choices':[{'index':0,'message':message,'finish_reason':reason}],
                                'usage':{'prompt_tokens':32,'completion_tokens':12,'total_tokens':44}}); return
            delta={'role':'assistant'}
            if functions: delta['tool_calls']=[{'index':0,**functions[0]}]
            else: delta['content']=FINAL
            common={'id':'chatcmpl-qpet-mai','object':'chat.completion.chunk','created':int(time.time()),'model':MODEL}
            frames=[{**common,'choices':[{'index':0,'delta':delta,'finish_reason':None}]},
                    {**common,'choices':[{'index':0,'delta':{},'finish_reason':reason}]},
                    {**common,'choices':[],'usage':{'prompt_tokens':32,'completion_tokens':12,'total_tokens':44}}]
            raw=(''.join('data: '+json.dumps(f)+'\n\n' for f in frames)+'data: [DONE]\n\n').encode()
            self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
    try:
        server=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        fixture_port=server.server_address[1]
        ports=reserve_ports((name for name in configure.DEFAULT_PORTS if name != 'qpetBridge'),port_reservations)
        ports['qpetBridge']=fixture_port
        if len(set(ports.values())) != len(ports): raise RuntimeError('Ephemeral ports collided, retry the smoke test.')
        env=os.environ.copy(); env.update({'Q_PET_SUITE_ROOT':str(root),'Q_PET_SUITE_CONFIG':str(root/'config/suite.json'),
            'DO_NOT_TRACK':'1','OTEL_SDK_DISABLED':'true','NO_PROXY':'127.0.0.1,localhost','PYTHONUNBUFFERED':'1',
            'PYTHONUTF8':'1','PYTHONIOENCODING':'utf-8','MAIBOT_INSTANCE_DIR':str(instance)})
        initialized=subprocess.run([str(python),'-m','src.cli.tool','init','--directory',str(instance)],cwd=instance,env=env,capture_output=True,timeout=60)
        (directory/'init.log').write_bytes(initialized.stdout+initialized.stderr)
        if initialized.returncode: raise RuntimeError('Real MaiBot CLI init failed; inspect private init.log.')
        files=configure.Files(root); files.put('state/install.json',{'sourceMode':'Vendor'}); files.commit()
        configure.run(root,'init')
        configure.run(root,'apply',{'ports':ports,'model':{'enabled':True,'id':MODEL,'apiKey':model_key,'baseUrl':f'http://127.0.0.1:{fixture_port}/v1'},
            'cooperation':{'enabled':True,'dialogueAgent':'maibot','toolAgent':'astrbot'}})
        private=json.loads((root/'config/suite.json').read_text())
        shutil.copytree(REPOSITORY/'integrations/maibot-qpet-bridge',instance/'plugins/qpet-cooperation-bridge',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        probe=subprocess.run([str(python),str(REPOSITORY/'tools/suite/tests/check_maibot_host_contract.py')],cwd=instance,env=env,capture_output=True,timeout=60)
        (directory/'host-loader.log').write_bytes(probe.stdout+probe.stderr)
        if probe.returncode: raise RuntimeError('Actual MaiBot Host registration/schema/Runner validation failed; inspect private host-loader.log.')
        if load_only:
            return {'ok':True,'runtime':f"MaiBot {versions['maibot']} local wheel",'actualHostPluginLoader':True,'realSdkComponents':True,
                    'hostRuntimeStarted':False,'qqStarted':False,'realProviderCalled':False,
                    **({'privateInstance':str(directory)} if keep else {})}
        # Configuration and Host-loader probes cannot reuse these ports. Hand
        # them to the actual Host only at its process-launch boundary.
        port_reservations.close()
        log=(directory/'maibot.log').open('wb')
        process=subprocess.Popen([str(python),'-m','src.cli.tool','run','--directory',str(instance)],cwd=instance,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=os.name!='nt')
        deadline=time.monotonic()+90
        while time.monotonic()<deadline and not ready.wait(0.25):
            if process.poll() is not None: raise RuntimeError('Actual MaiBot host exited before loading the cooperation plugin.')
        if not ready.is_set(): raise RuntimeError('Actual MaiBot host did not register the bridge and handshake within 90 seconds.')
        body={'protocol':'qpet-cooperation-v1','type':'message','taskId':'qpet-smoke-event-1','messageId':MESSAGE_ID,
            'scope':{'kind':'desktop','id':'desktop','botQQ':'qpet'},'sender':{'qq':'你','nickname':'QPet fixture'},
            'text':'请使用 qpet_lookup 验证协作工具，再回复检查结果。','addressed':True,'timestamp':time.time(),
            'segments':[{'type':'text','data':{'text':'请使用 qpet_lookup 验证协作工具，再回复检查结果。'}}]}
        endpoint=f"http://127.0.0.1:{ports['maiBridge']}/bridge/v1/events"
        accepted=None
        for _ in range(30):
            try:
                req=Request(endpoint,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+private['cooperation']['bridgeToken']})
                with opener.open(req,timeout=30) as response: accepted=json.loads(response.read(65536))
                break
            except HTTPError as error:
                if error.code != 503: raise RuntimeError(f'Actual Mai bridge rejected its authorized input with HTTP {error.code}.') from None
                time.sleep(0.2)
            except URLError: time.sleep(0.2)
        if not accepted or accepted.get('accepted') is not True: raise RuntimeError('Actual Host MessageGateway did not accept the desktop event.')
        deadline=time.monotonic()+90
        while time.monotonic()<deadline and not finished.wait(0.3):
            if process.poll() is not None: raise RuntimeError('Actual MaiBot exited before its gateway delivered a reply.')
        (directory/'fixture-evidence.json').write_text(json.dumps({'calls':calls,'bindings':bindings,'tools':tool_requests,'deliveries':deliveries,'errors':errors},ensure_ascii=False,indent=2))
        if not finished.is_set(): raise RuntimeError('Actual MaiBot Planner did not deliver the expected reply within 90 seconds.')
        if errors: raise RuntimeError('; '.join(sorted(set(errors))))
        if not tool_requests or not any(c['toolResult'] for c in calls): raise RuntimeError('Real MaiBot did not resume its Planner after the Q-PET/AstrBot tool result.')
        if not any(c['persona'] for c in calls): raise RuntimeError('Shared Q-PET persona did not reach the actual MaiBot prompt.')
        return {'ok':True,'runtime':f"MaiBot {versions['maibot']} local wheel",'sdk':versions['maiPluginSdk'],'realHostGatewayAccepted':True,'scopedToolCallbacks':len(tool_requests),
            'deferredToolDiscovery':any(c['lookupLoaded'] and 'qpet_lookup' not in c['tools'] for c in calls),
            'modelRequests':len(calls),'fullModelId':MODEL,'sharedPersona':True,'actualDuplexGatewayReply':True,'qqStarted':False,'realProviderCalled':False,
            **({'privateInstance':str(directory)} if keep else {})}
    except Exception:
        keep=True
        if log: log.flush()
        print(json.dumps({'smokeDiagnostics':{'exceptionFrames':diagnostic_excerpt(directory,private,model_key),
            'lastModelRequests':calls[-8:],'boundScopes':len(bindings),'toolCallbacks':len(tool_requests),'deliveries':len(deliveries),
            'fixtureErrors':sorted(set(errors))}},ensure_ascii=False),file=sys.stderr)
        print('Runtime smoke failed; private diagnostics retained at '+str(directory),file=sys.stderr)
        raise
    finally:
        # Also covers partial allocation, failed setup and --load-only returns.
        port_reservations.close()
        if process and process.poll() is None:
            try:
                # Use the actual Host control protocol first, allowing the worker
                # and SDK runner to close their databases and listeners.
                subprocess.run([str(python),'-m','src.cli.tool','host','shutdown','--directory',str(instance)],
                    cwd=instance,env=env,capture_output=True,timeout=15,check=False)
                process.wait(timeout=10)
            except (OSError,subprocess.TimeoutExpired):
                if process.poll() is None:
                    if os.name!='nt': os.killpg(process.pid,signal.SIGTERM)
                    else:
                        # Only this smoke's owned process tree is eligible. Never
                        # match a global Python/MaiBot process name.
                        subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=15,check=False)
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        if os.name!='nt': os.killpg(process.pid,signal.SIGKILL)
                        else: process.kill()
                        process.wait(timeout=5)
        if log: log.close()
        if server: server.shutdown(); server.server_close()
        if not keep: shutil.rmtree(directory)

def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--python',type=Path,required=True); parser.add_argument('--keep',action='store_true'); parser.add_argument('--load-only',action='store_true',help='Validate the real Host loader without starting native IPC (does not prove message delivery).'); args=parser.parse_args()
    try:
        print(json.dumps(run(args.python.absolute(),args.keep,args.load_only),ensure_ascii=False)); return 0
    except Exception as exc:
        print(json.dumps({'ok':False,'error':str(exc)},ensure_ascii=False),file=sys.stderr); return 1
if __name__=='__main__': raise SystemExit(main())
