"""Exercise the real panel server against disposable sessions, growth data and a local billing fixture."""
import argparse
import concurrent.futures
import datetime as dt
import http.client
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

parser=argparse.ArgumentParser()
parser.add_argument('assembly',type=Path)
parser.add_argument('--scratch',type=Path,required=True)
parser.add_argument('--core',type=Path)
args=parser.parse_args()
dll=str(args.assembly.resolve(strict=True))
args.scratch.mkdir(parents=True,exist_ok=True)
passed=[]
def check(ok,label):
    if not ok: raise AssertionError(label)
    passed.append(label)
    print('PASS '+label,flush=True)

class Proxy(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/redirect':
            self.send_response(302); self.send_header('Location','/billing'); self.end_headers();return
        payload={'currency':'CNY','balance':18.25,'spentToday':2.5,'lastTurnCost':.04,'lastTurnTokens':392} if self.path=='/billing' else {'wrong':True}
        data=json.dumps(payload).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass

with tempfile.TemporaryDirectory(dir=args.scratch,prefix='q-pet-') as temp:
    state=Path(temp)/'profile';sessions=Path(temp)/'sessions';now=dt.datetime.now().astimezone()
    day=sessions/now.strftime('%Y/%m/%d');day.mkdir(parents=True)
    log=day/'rollout-local-fixture.jsonl';log.touch()
    env={**os.environ,'Q_PET_DATA_DIR':str(state),'Q_PET_SESSIONS_DIR':str(sessions)}
    def cli(*opts,**kw):
        return subprocess.run(['dotnet',dll,*opts],env=env,check=True,text=True,encoding='utf-8',capture_output=True,timeout=24,**kw).stdout.strip()
    if args.core:cli('--use-core',str(args.core.resolve(strict=True)))
    proxy=ThreadingHTTPServer(('127.0.0.1',0),Proxy);threading.Thread(target=proxy.serve_forever,daemon=True).start()
    root=urlsplit(cli('--url')); origin=f'http://127.0.0.1:{root.port}'
    def call(path,body=None,extra=None):
        headers={'Origin':origin,'Content-Type':'application/json','X-Q-Pet':'panel',**(extra or {})}
        c=http.client.HTTPConnection('127.0.0.1',root.port,timeout=9)
        c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body).encode(),headers)
        r=c.getresponse();data=r.read();status=r.status;typ=r.headers.get('Content-Type','');c.close()
        return status,json.loads(data) if data and 'json' in typ else data
    def action(value):return call('/api/action',{'action':value})[1]
    def configure(**values):return call('/api/settings',values)
    def emit(kind,payload):
        with log.open('a',encoding='utf-8',newline='\n') as f:
            f.write(json.dumps({'timestamp':dt.datetime.now(dt.timezone.utc).isoformat(),'type':kind,'payload':payload})+'\n')
    def await_phase(phase,extra=lambda a:True):
        stop=time.monotonic()+9
        while time.monotonic()<stop:
            a=call('/api/state')[1]['activity']
            if a['phase']==phase and extra(a):return a
            time.sleep(.18)
        raise AssertionError((phase,a))
    try:
        check(root.hostname=='127.0.0.1' and cli('--url')==origin+'/','singleton loopback panel')
        requests=[('initialize',{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'fixture','version':'1'}}),('tools/list',{}),('tools/call',{'name':'open_q_pet','arguments':{}})]
        stream=''.join(json.dumps({'jsonrpc':'2.0','id':i,'method':m,'params':p})+'\n' for i,(m,p) in enumerate(requests))
        rpc=[json.loads(x)['result'] for x in cli('--mcp',input=stream).splitlines()]
        check(rpc[0]['protocolVersion']=='2025-06-18' and rpc[1]['tools'][0]['name']=='open_q_pet' and rpc[2]['content'][0]['text']==origin+'/','MCP initialize, discovery and opening the same panel')
        page=call('/')[1].decode();check('Q-PET' in page and 'data-action="cube"' in page,'main page contains character and gesture controls')
        snap=call('/api/state')[1];check(snap['growth']['experience']==0 and not snap['settings']['voiceEnabled'] and not snap['settings']['billingEnabled'],'fresh profile and private defaults')
        check(call('/api/settings',{}, {'Origin':'http://example.invalid'})[0]==403 and call('/api/action',{'action':'pat'},{'X-Q-Pet':''})[0]==403,'cross-origin and unsupported mutations denied')
        check(call('/api/state',extra={'Host':'example.invalid'})[0]==403 and call('/api/state',extra={'Sec-Fetch-Site':'cross-site'})[0]==403,'host and cross-site reads rejected')
        check(configure(billingEndpoint='https://example.invalid/balance')[0]==400 and configure(billingEndpoint='http://127.0.0.1:3020/balance?account=one')[0]==400,'proxy restricted to clean literal loopback URLs')
        assert action('pat')['growth']['pats']==1
        check(action('pat')['growth']['experience']==2,'head pat persists with repeat cooldown')
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(action,['checkin']*4))
        check(action('checkin')['growth']['checkIns']==1,'concurrent check-in only awarded once per day')
        for _ in range(4): fed=action('feed')
        check(fed['growth']['feeds']==3 and fed['growth']['experience']==27 and fed['growth']['diary'][0]['action']=='feed','feeding limit and newest-first diary')
        check(any(a['unlocked'] for a in fed['growth']['achievements']),'achievements reflect persisted progress')
        check(all(action(g)['gesture']==g for g in ('doze','stretch','coffee','inspect','snack','blush','cube','surprise')),'all eight authored gestures are reachable')
        for words,gesture in [('小鲸鱼在吗','stretch'),('蓝色大肥鱼','surprise'),('今天好累','doze'),('你偷吃 token 了','blush')]:
            code,reply=call('/api/talk',{'text':words});check(code==200 and reply['gesture']==gesture and 0<len(reply['feedback'])<=12,'local persona response '+gesture)
        check(call('/api/talk',{'text':'a'*121})[0]==400 and call('/api/action',{'action':'other'})[0]==400,'invalid local dialogue and actions rejected')
        check(call('/api/settings',{'theme':'other'})[0]==400 and '今天好累' not in (state/'pet-state.json').read_text(encoding='utf-8'),'social memory is separate from care data and settings are validated')
        check('静音' in action('testVoice')['feedback'],'voice master control')
        t=dt.datetime.now(); start=(t-dt.timedelta(minutes=4)).strftime('%H:%M'); end=(t+dt.timedelta(minutes=4)).strftime('%H:%M')
        configure(voiceEnabled=True,quietStart=start,quietEnd=end,volume=52)
        check('安静' in action('testVoice')['feedback'],'voice volume saved and quiet interval suppresses playback');configure(voiceEnabled=False)
        emit('event_msg',{'type':'task_started','turn_id':'t1'});await_phase('working')
        emit('response_item',{'type':'function_call','name':'read','call_id':'a'});await_phase('working',lambda a:a['activeTools']==1)
        emit('response_item',{'type':'function_call_output','call_id':'a','isError':True});await_phase('working',lambda a:a['toolFailed'])
        emit('response_item',{'type':'function_call','name':'request_user_input_async','call_id':'q'});emit('response_item',{'type':'function_call_output','call_id':'q'});await_phase('waiting')
        emit('event_msg',{'type':'user_message'});await_phase('working')
        emit('event_msg',{'type':'token_count','info':{'total_token_usage':{'total_tokens':129},'last_token_usage':{'total_tokens':129}}})
        emit('event_msg',{'type':'task_complete','turn_id':'t1'});await_phase('completed',lambda a:a['todayTokens']==129 and a['turnTokens']==129)
        emit('event_msg',{'type':'task_started','turn_id':'t2'});emit('event_msg',{'type':'turn_failed','turn_id':'t2'});await_phase('failed')
        check(True,'real file watcher drives work, pending async input, completion, failure and token counts')
        ep=f'http://127.0.0.1:{proxy.server_port}'
        configure(billingEnabled=True,billingEndpoint=ep+'/billing',showAmounts=False)
        hidden=action('refreshBilling')['billing'];check(hidden['balance'] is None and hidden['mood']=='余额充足','sensitive amounts hidden with tier visible')
        configure(showAmounts=True);b=action('refreshBilling')['billing'];check((b['balance'],b['spentToday'],b['lastTurnCost'],b['lastTurnTokens'])==(18.25,2.5,.04,392),'balance, day and turn values from controlled local proxy')
        check('18.25' in action('balance')['feedback'] and '2.50' in action('daily')['feedback'] and '392' in action('turn')['feedback'],'three local account bubbles select their own metric')
        configure(showAmounts=False);check('18.25' not in action('balance')['feedback'],'private bubble masks precise balance');configure(showAmounts=True)
        for route in ['redirect','malformed']:
            configure(billingEndpoint=ep+'/'+route);b=action('refreshBilling')['billing'];check(b['balance'] is None and '未返回' in b['status'],route+' proxy response cannot masquerade as fresh data')
        configure(billingEnabled=False,theme='light',watchCodex=False)
        if args.core:
            check(configure(renderer='live2d')[1]['live2dReady'],'licensed local Core loads authored model')
            for route in ['/live/q-pet.model3.json','/live/q-pet.moc3','/live/textures/q-pet.png','/vendor/live2dcubismcore.min.js']:
                check(call(route)[0]==200,'serves '+route)
            check(call('/live/not-a-resource.txt')[0]==404,'model file allowlist')
        cli('--stop-panel');time.sleep(.6);root=urlsplit(cli('--url'));origin=f'http://127.0.0.1:{root.port}'
        again=call('/api/state')[1];check(again['growth']['experience']==27 and again['settings']['theme']=='light' and not again['settings']['watchCodex'],'settings and growth persist through real server restart')
        replacement=Path(temp)/'next-release'
        replacement.mkdir()
        for resource in ('www','model','voice','persona'):
            shutil.copytree(Path(dll).parent/resource,replacement/resource)
        for assembly_part in Path(dll).parent.glob('QPet.Panel.*'):
            if assembly_part.is_file():shutil.copy2(assembly_part,replacement)
        with (replacement/'www'/'index.html').open('ab') as f:f.write(b'<!-- q-pet-fixture-next-release -->')
        def next_release(*options):
            return subprocess.run(['dotnet',str((replacement/Path(dll).name).resolve()),*options],env=env,check=True,
                                  capture_output=True,text=True,encoding='utf-8',timeout=30).stdout.strip()
        previous_url=origin+'/'
        check(next_release('--url')==previous_url,'an already-open panel is shared across program directories')
        root=urlsplit(next_release('--activate-build'));origin=f'http://127.0.0.1:{root.port}'
        check(b'q-pet-fixture-next-release' in call('/')[1] and call('/api/state')[1]['growth']['experience']==27,
              'upgrading an open panel hands off to the requested build and keeps user data')
        check(next_release('--activate-build')==origin+'/' and cli('--url')==origin+'/',
              'repeated installation and old launchers resolve the active release')
    finally:
        cli('--stop-panel');proxy.shutdown();proxy.server_close();time.sleep(.4)
print(json.dumps({'passed':len(passed),'checks':passed},ensure_ascii=False,indent=2))
