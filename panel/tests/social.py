"""Local OneBot v11 and Anthropic protocol fixtures; never connects to QQ or a production model."""
import argparse,datetime as dt,http.client,json,os,queue,secrets,subprocess,tempfile,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from websockets.sync.server import serve

p=argparse.ArgumentParser();p.add_argument('assembly',type=Path);p.add_argument('--scratch',type=Path,required=True);args=p.parse_args()
dll=str(args.assembly.resolve(strict=True));args.scratch.mkdir(parents=True,exist_ok=True)
checked=[]
def check(condition,label):
    if not condition:raise AssertionError(label)
    checked.append(label);print('PASS',label,flush=True)
def wait(predicate,limit=10):
    end=time.monotonic()+limit
    while time.monotonic()<end:
        result=predicate()
        if result:return result
        time.sleep(.09)
    raise AssertionError('timed out waiting for fixture condition')

class FakeModel(BaseHTTPRequestHandler):
    def do_GET(self):
        server=self.server
        bearer=self.headers.get('Authorization')=='Bearer '+server.key
        keyed=self.headers.get('x-api-key')==server.key
        auth='mixed' if bearer and keyed else 'bearer' if bearer else 'anthropic' if keyed else 'none'
        server.catalog_auth.append(auth)
        if auth not in ('bearer','anthropic') or (server.catalog_mode=='require-key' and auth!='anthropic'):
            self.send_error(401);return
        if (auth=='anthropic')!=(self.headers.get('anthropic-version')=='2023-06-01'):
            self.send_error(400);return
        if self.path not in ['/v1/models','/v1/models?after_id=fixture']:
            self.send_error(404);return
        if server.catalog_mode=='redirect':
            self.send_response(302);self.send_header('Location','/v1/forbidden');self.end_headers();return
        if server.catalog_mode=='partial' and '?' in self.path:
            self.send_error(503);return
        page={'data':[{'id':'fixture'}],'last_id':'fixture','has_more':True} if '?' not in self.path else {
            'data':[{'id':'glm-5.4'},{'id':'glm-5.4'},{'id':server.key},{'id':'bad\nid'}],'has_more':False}
        if auth=='anthropic' and server.catalog_mode!='require-key':page={'data':[{'id':'other-catalog'}]}
        body=json.dumps(page).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def do_POST(self):
        if self.path!='/v1/messages' or self.headers.get('x-api-key')!=self.server.key:self.send_error(403);return
        if self.headers.get('Transfer-Encoding','').lower()=='chunked':
            parts=[]
            while True:
                n=int(self.rfile.readline().split(b';')[0].strip(),16)
                if not n:self.rfile.readline();break
                parts.append(self.rfile.read(n));self.rfile.readline()
            body=b''.join(parts)
        else:body=self.rfile.read(int(self.headers['Content-Length']))
        req=json.loads(body);self.server.selections.append(req['model']);payload=json.loads(req['messages'][0]['content'])
        self.server.requests.append(payload);incoming=payload['message'];body=incoming['text'];ident=incoming['id']
        lines=[{'text':'我听着呢','replyTo':None}]
        if payload.get('purpose')=='proactive':lines=[{'text':'上次聊的鲸尾，后来弄懂了吗？','replyTo':None}]
        if '两句' in body:lines=[{'text':'第一句','replyTo':ident},{'text':'第二句','replyTo':'not-in-this-room'}]
        if '安静收尾' in body:lines=[]
        plan={'watch':'跳过观察' not in body,'speak':bool(lines),'lines':lines,'endRound':'继续聊' not in body,'nextCue':'下次接着聊鲸尾','gesture':'inspect'}
        out=json.dumps({'content':[{'type':'text','text':json.dumps(plan,ensure_ascii=False)}]},ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(out)));self.end_headers();self.wfile.write(out)
    def log_message(self,*a):pass

def exercise(channel,full):
    with tempfile.TemporaryDirectory(dir=args.scratch,prefix='social-') as temp:
        root=Path(temp);account=root/'profile';soc=account/'social';soc.mkdir(parents=True);(root/'sessions').mkdir()
        fake=ThreadingHTTPServer(('127.0.0.1',0),FakeModel);fake.key=secrets.token_hex(18);fake.requests=[];fake.selections=[];fake.catalog_mode='ok';fake.catalog_auth=[]
        threading.Thread(target=fake.serve_forever,daemon=True).start()
        config={'name':'fixture','baseUrl':f'http://127.0.0.1:{fake.server_port}','api':'anthropic-messages','credentialRef':{'source':'env','id':'Q_PET_MODEL_KEY'},'defaultModel':'fixture','models':[{'id':'fixture'}]}
        (soc/'model-provider.json').write_text(json.dumps(config),encoding='utf-8')
        env={**os.environ,'Q_PET_DATA_DIR':str(account),'Q_PET_SESSIONS_DIR':str(root/'sessions'),'Q_PET_MODEL_KEY':fake.key,'Q_PET_ONEBOT_TOKEN':secrets.token_hex(12)}
        def cli(*cmd):return subprocess.run(['dotnet',dll,*cmd],check=True,env=env,capture_output=True,text=True,encoding='utf-8',timeout=25).stdout.strip()
        wires=queue.Queue();peers=[];mutex=threading.Lock();connected=threading.Event();sent_ids=[]
        def onebot(ws):
            if ws.request.headers.get('Authorization')!='Bearer '+env['Q_PET_ONEBOT_TOKEN']:ws.close();return
            peers.append(ws);connected.set()
            try:
                for data in ws:
                    pkt=json.loads(data);ack=50000+len(sent_ids);sent_ids.append(str(ack))
                    with mutex:ws.send(json.dumps({'status':'ok','retcode':0,'echo':pkt['echo'],'data':{'message_id':ack}}))
                    wires.put(pkt)
            except Exception:pass
        gateway=serve(onebot,'127.0.0.1',0);threading.Thread(target=gateway.serve_forever,daemon=True).start();port=gateway.socket.getsockname()[1]
        url=urlsplit(cli('--url')); origin=f'http://127.0.0.1:{url.port}'
        def api(path,body=None):
            c=http.client.HTTPConnection('127.0.0.1',url.port,timeout=10);headers={'Origin':origin,'X-Q-Pet':'panel','Content-Type':'application/json'}
            c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body).encode(),headers);r=c.getresponse();data=r.read();s=r.status;c.close()
            return s,json.loads(data) if data else None
        def event(mid,text,group=11101,mention=False,quote=None,owner=False,past=0):
            seg=[]
            if quote is not None:seg.append({'type':'reply','data':{'id':str(quote)}})
            if mention:seg.append({'type':'at','data':{'qq':'90001'}})
            seg.append({'type':'text','data':{'text':text}})
            e={'post_type':'message','message_type':'private' if owner else 'group','user_id':22201 if owner else 33301,'self_id':90001,'message_id':mid,'group_id':group,'message':seg,'time':int(time.time()-past)}
            with mutex:peers[-1].send(json.dumps(e,ensure_ascii=False))
        def archive():return [json.loads(f.read_bytes()) for f in (soc/'memory'/'archive').glob('**/*.json')]
        try:
            selection='fixture'
            if full:
                code,found=api('/api/social/models/refresh',{})
                check(code==200 and found['count']==2 and found['model']['models']==['fixture','glm-5.4'] and not fake.requests,
                      'paged model directory authenticates, filters non-IDs and consumes no generation')
                check(fake.catalog_auth==['bearer','bearer'],'directory prefers the provider-wide Bearer catalog across all pages')
                fake.catalog_mode='require-key';fake.catalog_auth.clear()
                code,fallback=api('/api/social/models/refresh',{})
                check(code==200 and fallback['count']==2 and fake.catalog_auth==['bearer','anthropic','anthropic'],
                      'a key-only provider retries once after an authentication rejection and paginates consistently')
                for mode in ('redirect','partial'):
                    fake.catalog_mode=mode
                    check(api('/api/social/models/refresh',{})[0]==502 and 'glm-5.4' in api('/api/social/state')[1]['model']['models'],
                          'last complete model directory survives '+mode)
                fake.catalog_mode='ok'
                selection='glm-5.4'
            code,_=api('/api/social/settings',{'qqEnabled':True,'gateway':f'ws://127.0.0.1:{port}/','groups':['11101','11102'],'ownerQq':'22201','modelEnabled':True,'modelId':selection,
                'channel':channel,'proactiveEnabled':False,'idleMinutes':1,'cooldownMinutes':1,'from':'00:00','until':'00:00'})
            check(code==200 and connected.wait(6),'authenticated local OneBot connection '+channel)
            if full:
                event(1,'未授权群信息',group=11199,mention=True);event(2,'他们俩在聊别的',quote='70001');event(3,'我喜欢蓝罐鱼干，告诉我两句',mention=True)
                first,second=wires.get(timeout=8),wires.get(timeout=8)
                check(fake.selections==['glm-5.4'] and api('/api/social/state')[1]['settings']['modelId']=='glm-5.4',
                      'newly discovered selection reaches the actual messages protocol')
                check(first['action']=='send_group_msg' and str(first['params']['group_id'])=='11101' and [q['type'] for q in first['params']['message']]==['reply','text'],'two separate group messages and a valid contextual quote')
                check([q['type'] for q in second['params']['message']]==['text'] and len(fake.requests)==1,'unknown quotes filtered and unrelated messages generate no model call')
                event(3,'我喜欢蓝罐鱼干，告诉我两句',mention=True);event(4,'还有呢',quote=sent_ids[-1]);third=wires.get(timeout=6)
                check(third['params']['message'][0]['data']['id']=='4' and len(fake.requests)==2,'reply to pet recognized and duplicate inbound suppressed')
                group=api('/api/social/state?scope=qq-group:11101')[1]['memory'];check(any('蓝罐' in x['text'] for x in group['card']) and bool(group['resumeCue']),'scope card and next-time cue persisted after ending a round')
                event(5,'在别的群引用旧号',group=11102,quote=sent_ids[0]);event(6,'你好',group=11102,mention=True);wires.get(timeout=6)
                check(len(fake.requests)==3 and '蓝罐' not in json.dumps(fake.requests[-1],ensure_ascii=False),'group scope and acknowledged message IDs isolated')
                event(601,'继续聊',mention=True)
                wires.get(timeout=6)
                n=len(fake.requests)
                event(602,'安静收尾',mention=False)
                wait(lambda:len(fake.requests)>n)
                time.sleep(.25)
                check(wires.empty() and api('/api/social/state?scope=qq-group:11101')[1]['memory']['resumeCue'],'an attended message can end silently with a saved continuation')
                ignored='有人知道吗，我喜欢紫罐饼干，跳过观察';event(603,ignored)
                wait(lambda:any(x.get('Text')==ignored and not x['Attended'] for x in archive()))
                check(wires.empty() and '紫罐' not in json.dumps(api('/api/social/state?scope=qq-group:11101')[1]['memory'],ensure_ascii=False),
                      'model can decline to observe a candidate and leave it only in the archive')
                event(604,'跳过观察，我喜欢红罐饼干',mention=True);direct=wires.get(timeout=6)
                check(direct['action']=='send_group_msg' and '红罐' in json.dumps(api('/api/social/state?scope=qq-group:11101')[1]['memory'],ensure_ascii=False),
                      'the named pet answers an explicit mention even when the model suggests silence')
                event(605,'跳过观察',owner=True)
                private=wires.get(timeout=6)
                check(private['action']=='send_private_msg' and str(private['params']['user_id'])=='22201',
                      'owner private conversation also answers when the model suggests silence')
                long='原始档案留存'+('字'*1250);event(7,long,quote='other');wait(lambda:any(x.get('Text')==long for x in archive()))
                sensitive='我的'+'sk-'+secrets.token_hex(24)+'在这里';n=len(fake.requests);event(8,sensitive,mention=True);wait(lambda:any(x.get('Text')=='[敏感内容已省略]' for x in archive()))
                check(n==len(fake.requests) and sensitive not in json.dumps(fake.requests,ensure_ascii=False),'Chinese-adjacent credential neither archived nor sent to the model')
                check(sensitive not in str(archive()) and not any(x.get('Text')=='未授权群信息' for x in archive()),'full-length archive, credential masking and rejected groups')
                code,_=api('/api/talk',{'text':'记住我喜欢柠檬茶'});card=api('/api/social/state')[1]['memory']['card'];note=next(x for x in card if '柠檬茶' in x['text'])
                api('/api/talk',{'text':'还记得吗'});check('柠檬茶' in json.dumps(fake.requests[-1]['activeCard'],ensure_ascii=False),'active card enters actual model protocol')
                api('/api/social/forget',{'id':note['id']});api('/api/talk',{'text':'再问一句'});check('柠檬茶' not in json.dumps(fake.requests[-1],ensure_ascii=False) and any('柠檬茶' in x.get('Text','') for x in archive()),'explicit forgetting evicts prompt while archive retains original')
                count=len(fake.requests);sim=api('/api/social/simulate',{'text':'说两句','addressed':True,'quoteOther':False})[1];check(len(sim['lines'])==2 and len(fake.requests)==count and wires.empty(),'simulator cannot send QQ messages or invoke paid model')
                check(api('/api/social/state?scope=qq-group:88888')[0]==400 and api('/api/social/archive')[0]==404,'archive and unlisted group are unavailable to normal web endpoints')
            event(888,'我想弄明白鲸尾为什么弯',owner=True,past=130);wires.get(timeout=6)
            wait(lambda:api('/api/social/preview',{})[1]['kind']!='none')
            api('/api/social/settings',{'proactiveEnabled':True})
            if channel=='desktop':
                bubble=wait(lambda:api('/api/social/bubble')[1]);check('鲸尾' in bubble['text'] and wires.empty(),'quiet-window proactive desktop bubble sourced from current owner memory')
            else:
                msg=wires.get(timeout=8);check(msg['action']=='send_private_msg' and str(msg['params']['user_id'])=='22201' and '鲸尾' in msg['params']['message'][-1]['data']['text'],'proactive private QQ delivery to configured mock owner only')
            check(api('/api/social/preview',{})[1]['kind']=='none','consumed intention is not sent twice '+channel)
        finally:
            cli('--stop-panel');gateway.shutdown();fake.shutdown();fake.server_close();time.sleep(.25)

exercise('desktop',True)
exercise('qq',False)
print(json.dumps({'passed':len(checked),'mockOnly':True},ensure_ascii=False))
