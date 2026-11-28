"""Local OneBot v11 + Anthropic protocol regression for autonomous QQ companion behaviour.

Mock only: one fake gateway, two allowed groups, one fake model. Never contacts QQ, a real
model or any private profile. Same assembly/--scratch entry as panel/tests/social.py.

    python panel/tests/qq_companion.py panel/bin/verify/QPet.Panel.dll --scratch panel/bin/test-data

Open contract assumptions (reported to the parent, adjust if the implementation differs):
  * /api/social/settings merges partial updates and /api/social/state echoes them under
    qqGroupMode, qqGroupCooldownSeconds, qqPoke, qqStickers, proactiveGroups.
  * The model plan may carry a top-level `sticker` name; the pet decides whether to send it.
  * The model payload exposes an `addressed` (case-insensitive key) flag for the fake model.
"""
import argparse,base64,http.client,json,os,re,secrets,subprocess,tempfile,threading,time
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
def find_flag(value,name):
    """Depth-first search for a boolean-ish field, case-insensitive. None when absent."""
    if isinstance(value,dict):
        for key,item in value.items():
            if key.lower()==name and not isinstance(item,(dict,list)):return bool(item)
        for item in value.values():
            found=find_flag(item,name)
            if found is not None:return found
    elif isinstance(value,list):
        for item in value:
            found=find_flag(item,name)
            if found is not None:return found
    return None

class FakeModel(BaseHTTPRequestHandler):
    """Delays for SLOWA so a slow answer in one group overlaps a fast one elsewhere."""
    def do_GET(self):
        if self.headers.get('x-api-key')!=self.server.key and self.headers.get('Authorization')!='Bearer '+self.server.key:self.send_error(401);return
        body=json.dumps({'data':[{'id':'fixture'}],'has_more':False}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def do_POST(self):
        if self.path!='/v1/messages' or self.headers.get('x-api-key')!=self.server.key:self.send_error(403);return
        if self.headers.get('Transfer-Encoding','').lower()=='chunked':
            parts=[]
            while size:=int(self.rfile.readline().split(b';',1)[0],16):
                parts.append(self.rfile.read(size));self.rfile.readline()
            self.rfile.readline();req=json.loads(b''.join(parts))
        else:req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        payload=json.loads(req['messages'][0]['content']);server=self.server
        incoming=payload.get('message') or {};body=incoming.get('text','');ident=incoming.get('id')
        addressed=find_flag(payload,'addressed') is True
        sticker=None;delay=0
        if payload.get('purpose')=='proactive':
            lines=[{'text':'群里的鲸尾实验有进展吗','replyTo':None}]
        elif 'SLOWA' in body:
            delay=1.5;lines=[{'text':'慢慢想好了','replyTo':ident}]
        elif '发个表情' in body:
            sticker='happy';lines=[{'text':'给你一个表情','replyTo':ident if addressed else None}]
        elif addressed or 'COOLDOWN' in body or '戳' in body or find_flag(payload,'poke') is True:
            lines=[{'text':'我听着呢','replyTo':ident}]
        else:lines=[]
        with server.lock:server.arrivals.append((time.monotonic(),body))
        if delay:time.sleep(delay)
        plan={'watch':True,'speak':bool(lines),'lines':lines,'endRound':not ('OPEN' in body or '继续' in body),'nextCue':'下次接着聊','gesture':'inspect'}
        if 'ACK_CHECK' in body:plan['nextCue']=body
        if sticker:plan['sticker']=sticker
        out=json.dumps({'content':[{'type':'text','text':json.dumps(plan,ensure_ascii=False)}]},ensure_ascii=False).encode()
        with server.lock:server.requests.append(payload)
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(out)));self.end_headers();self.wfile.write(out)
    def log_message(self,*a):pass

def exercise(channel):
    with tempfile.TemporaryDirectory(dir=args.scratch,prefix='qq-companion-') as temp:
        root=Path(temp);account=root/'profile';soc=account/'social';soc.mkdir(parents=True);(root/'sessions').mkdir()
        fake=ThreadingHTTPServer(('127.0.0.1',0),FakeModel);fake.key=secrets.token_hex(18);fake.requests=[];fake.arrivals=[];fake.lock=threading.Lock()
        threading.Thread(target=fake.serve_forever,daemon=True).start()
        config={'name':'fixture','baseUrl':f'http://127.0.0.1:{fake.server_port}','api':'anthropic-messages','credentialRef':{'source':'env','id':'Q_PET_MODEL_KEY'},'defaultModel':'fixture','models':[{'id':'fixture'}]}
        (soc/'model-provider.json').write_text(json.dumps(config),encoding='utf-8')
        env={**os.environ,'Q_PET_DATA_DIR':str(account),'Q_PET_SESSIONS_DIR':str(root/'sessions'),'Q_PET_MODEL_KEY':fake.key,'Q_PET_ONEBOT_TOKEN':secrets.token_hex(12)}
        def cli(*cmd):return subprocess.run(['dotnet',dll,*cmd],check=True,env=env,capture_output=True,text=True,encoding='utf-8',timeout=25).stdout.strip()
        out=[];peers=[];mutex=threading.Lock();connected=threading.Event();reject=threading.Event();sent_ids=[]
        def onebot(ws):
            if ws.request.headers.get('Authorization')!='Bearer '+env['Q_PET_ONEBOT_TOKEN']:ws.close();return
            peers.append(ws);connected.set()
            try:
                for data in ws:
                    pkt=json.loads(data);ack=50000+len(sent_ids);sent_ids.append(str(ack))
                    with mutex:
                        accepted=not reject.is_set()
                        ws.send(json.dumps({'status':'ok' if accepted else 'failed','retcode':0 if accepted else 100,'echo':pkt['echo'],'data':{'message_id':ack} if accepted else {}}))
                        out.append((time.monotonic(),pkt))
            except Exception:pass
        gateway=serve(onebot,'127.0.0.1',0);threading.Thread(target=gateway.serve_forever,daemon=True).start();port=gateway.socket.getsockname()[1]
        url=urlsplit(cli('--url')); origin=f'http://127.0.0.1:{url.port}'
        def api(path,body=None):
            c=http.client.HTTPConnection('127.0.0.1',url.port,timeout=10);headers={'Origin':origin,'X-Q-Pet':'panel','Content-Type':'application/json'}
            c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body).encode(),headers);r=c.getresponse();data=r.read();s=r.status;c.close()
            return s,json.loads(data) if data else None
        def settings(**fields):return api('/api/social/settings',fields)
        def state(scope=None):return api('/api/social/state'+('?scope=qq-group:'+scope if scope else ''))[1]
        def event(mid,text=None,group=11101,mention=None,quote=None,raw=None,user=33301,private=False):
            seg=[]
            if quote is not None:seg.append({'type':'reply','data':{'id':str(quote)}})
            if mention:seg.append({'type':'at','data':{'qq':str(mention)}})
            if text is not None:seg.append({'type':'text','data':{'text':text}})
            e={'post_type':'message','message_type':'private' if private else 'group','user_id':user,'self_id':90001,'message_id':mid,'message':seg if raw is None else raw,'time':int(time.time())}
            if not private:e['group_id']=group
            with mutex:peers[-1].send(json.dumps(e,ensure_ascii=False))
        def poke(user=33301,target=90001,group=11101):
            e={'post_type':'notice','notice_type':'notify','sub_type':'poke','user_id':user,'self_id':90001,'target_id':target,'group_id':group,'time':int(time.time())}
            with mutex:peers[-1].send(json.dumps(e,ensure_ascii=False))
        def last_activity():
            with fake.lock:arrivals=[t for t,_ in fake.arrivals]
            with mutex:sent=[t for t,_ in out]
            return max(arrivals+sent+[start])
        def settle(quiet=.7,limit=8):
            """Bounded wait until no model arrival and no outbound message for `quiet` seconds."""
            began=time.monotonic();end=began+limit
            while time.monotonic()<end:
                if time.monotonic()-max(began,last_activity())>=quiet:return
                time.sleep(.05)
            raise AssertionError('outbound traffic did not settle')
        def sent(group=None,after=0):
            with mutex:packets=[pkt for t,pkt in out if t>after]
            return [x for x in packets if x['action']=='send_group_msg' and (group is None or str(x['params']['group_id'])==str(group))]
        def privates(after=0):
            with mutex:return [x for t,x in out if t>after and x['action']=='send_private_msg']
        def texts(pkt):
            m=pkt['params']['message']
            return [s['data'].get('text','') for s in m if isinstance(s,dict) and s['type']=='text'] if isinstance(m,list) else [m]
        def images(pkt):
            m=pkt['params']['message'];found=[]
            if isinstance(m,str):found=[{'file':f} for f in re.findall(r'\[CQ:image,file=([^\]]+)\]',m)]
            else:found=[s['data'] for s in m if s.get('type')=='image']
            for item in found:
                if item.get('file') and item['file'].startswith('base64://'):
                    item['bytes']=len(base64.b64decode(item['file'][9:],validate=True))
            return found
        def count():return len(fake.requests)
        start=time.monotonic()
        try:
            code,_=settings(qqEnabled=True,gateway=f'ws://127.0.0.1:{port}/',groups=['11101','11102'],ownerQq='22201',modelEnabled=True,modelId='fixture',channel=channel,
                proactiveEnabled=False,idleMinutes=1,cooldownMinutes=1,until='00:00',**{'from':'00:00'})
            check(code==200 and connected.wait(6),'authenticated local OneBot connection for companion fixture')
            s=state()['settings']
            check(all(k in s for k in ('qqGroupMode','qqGroupCooldownSeconds','qqPoke','qqStickers','proactiveGroups')),
                  'companion settings are exposed with the existing settings API')
            check(settings(qqGroupMode='balanced',qqGroupCooldownSeconds=0,qqPoke=False,qqStickers=False,proactiveGroups=[])[0]==200,'companion defaults accepted: balanced mode, poke and stickers off')
            # 1. addressing: literal CQ strings, escaping, extra attributes, combinations
            event(1001,raw='[CQ:at,qq=90001,name=小鲸鱼,sub=1] 在吗');settle()
            check(len(sent('11101'))==1,'valid CQ self-at with extra attributes is answered')
            mark=time.monotonic()
            event(1002,raw='&#91;CQ:at,qq=90001&#93; 在吗');event(1003,raw='&#91;CQ:at,qq=90001&#93;[CQ:at,qq=33301] 你们觉得呢')
            event(1004,raw='[CQ:at,qq=33301] 你觉得呢');event(1005,mention=33301,text='帮忙看看');event(1006,raw='[CQ:at,qq=all] 大家好')
            settle()
            check(not sent(after=mark),'escaped literal CQ bracket, @other and @all are not addressed to the pet')
            event(1007,raw='[CQ:at,qq=90001] &#91;CQ:at,qq=33301&#93; 在吗');settle()
            check(len(sent('11101',after=mark))==1,'a real self-at still counts next to an escaped literal')
            # 2. slow response in A overlaps a directed reply in B; nothing leaks across groups
            mark=time.monotonic();event(2001,'SLOWA 慢慢说',group=11101,mention=90001);time.sleep(.2);event(2002,'BONLY_MARK 帮我想想',group=11102,mention=90001)
            wait(lambda:len(sent(after=mark))>=2,limit=8);settle()
            first,second=sent(after=mark)[:2]
            check(str(first['params']['group_id'])=='11102' and str(second['params']['group_id'])=='11101','a directed reply in group B completes while group A still waits for a slow answer')
            quotes=[s['data'].get('id') for pkt in (first,second) for s in pkt['params']['message'] if s['type']=='reply']
            check(quotes==['2002','2001'],'each overlap reply quotes its own group message')
            foreign_ack=sent_ids[-2]
            a=json.dumps(state('11101'),ensure_ascii=False);b=json.dumps(state('11102'),ensure_ascii=False)
            check('BONLY_MARK' not in a and 'SLOWA' not in b,'group memories stay separate after overlapping rounds')
            n=count();event(2003,'接着说',group=11101,mention=90001);wait(lambda:count()>n,limit=6);settle()
            check('BONLY_MARK' not in json.dumps(fake.requests[-1],ensure_ascii=False),'group A model prompt carries no group B content')
            # 3. reply to someone else is not hijacked while a round is open
            mark=time.monotonic();n=count()
            event(2004,'这我不太同意',group=11101,quote='99001');event(2005,'同上',group=11101,quote=foreign_ack);event(2006,'嗯嗯',group=11101,quote=2002)
            settle()
            check(not sent(after=mark) and count()==n,'replies to other people (including a foreign-group message id) are ignored during an open round')
            # 4. duplicate inbound event
            n=count();mark=time.monotonic();event(3001,'今天天气不错',group=11101,mention=90001);event(3001,'今天天气不错',group=11101,mention=90001);settle(1)
            replies=sent('11101',after=mark)
            check(len(replies)==1 and count()==n+1,'duplicate inbound event produces exactly one response')
            old_cue=state('11101')['memory']['resumeCue']
            reject.set();mark=time.monotonic();event(3301,'ACK_CHECK 拒绝回执',group=11101,mention=90001)
            wait(lambda:bool(sent('11101',after=mark)));settle()
            check(state('11101')['memory']['resumeCue']==old_cue,'rejected QQ send does not commit a reply cue')
            reject.clear();event(3302,'ACK_CHECK 确认回执',group=11101,mention=90001)
            wait(lambda:state('11101')['memory']['resumeCue']=='ACK_CHECK 确认回执')
            check(state('11101')['memory']['resumeCue']=='ACK_CHECK 确认回执','successful QQ acknowledgement commits the new cue')
            # 5. native poke
            mark=time.monotonic();n=count();poke();settle()
            check(not sent(after=mark) and count()==n,'native poke to the bot is ignored while qqPoke is off')
            settings(qqPoke=True);mark=time.monotonic();poke();wait(lambda:bool(sent('11101',after=mark)),limit=6);settle()
            check(len(sent('11101',after=mark))==1 and count()>n,'native poke to the bot gets a natural response after enabling qqPoke')
            mark=time.monotonic();n=count();poke(user=90001,target=33301);settle()
            check(not sent(after=mark) and count()==n,'own poke echo is ignored')
            settings(qqPoke=False)
            # 6. built-in sticker: standalone, only on a direct request containing 发个表情, local base64
            mark=time.monotonic();event(4001,'发个表情',group=11101,mention=90001);settle()
            check(not [i for pkt in sent(after=mark) for i in images(pkt)],'sticker request without qqStickers sends no image')
            settings(qqStickers=True);mark=time.monotonic();event(4002,'发个表情',group=11101,mention=90001);settle(1)
            packets=sent('11101',after=mark);pics=[(pkt,i) for pkt in packets for i in images(pkt)];words=[pkt for pkt in packets if any(t.strip() for t in texts(pkt))]
            check(len(packets)==2 and len(words)==1 and len(pics)==1 and pics[0][0] is not words[0],'sticker is sent once, in a message separate from the text reply')
            item=pics[0][1]
            check(item.get('bytes',0)>200 and 'http' not in json.dumps(pics[0][0],ensure_ascii=False).lower(),'sticker uses local base64 data with no network image URL')
            mark=time.monotonic();event(4003,'路过，发个表情看看',group=11101);settle()
            check(not [i for pkt in sent(after=mark) for i in images(pkt)],'an indirect mention of 发个表情 sends no sticker')
            settings(qqStickers=False)
            # 7. group modes keep direct replies working
            for index,mode in enumerate(('quiet','balanced','lively')):
                settings(qqGroupMode=mode);check(state()['settings']['qqGroupMode']==mode,'qqGroupMode '+mode+' round-trips through state')
                mark=time.monotonic();event(5100+index,'在吗',group=11101,mention=90001);wait(lambda:bool(sent('11101',after=mark)),limit=6);settle()
                check(len(sent('11101',after=mark))==1,'directed reply arrives in '+mode+' mode')
            settings(qqGroupMode='balanced')
            # 8. per-group cooldown: limits group A, never blocks group B, expires
            settings(qqGroupCooldownSeconds=2)
            mark=time.monotonic();event(6001,'有人知道 COOLDOWN 怎么看？',group=11101);wait(lambda:bool(sent('11101',after=mark)),limit=6);settle(.4)
            event(6002,'有人知道 COOLDOWN 怎么读？',group=11101);event(6003,'有人知道 COOLDOWN 怎么选？',group=11102);wait(lambda:bool(sent('11102',after=mark)),limit=6);settle()
            check(len(sent('11101',after=mark))==1 and len(sent('11102',after=mark))==1,'qqGroupCooldownSeconds throttles group A without blocking group B')
            time.sleep(2.2);event(6004,'有人知道 COOLDOWN 怎么验？',group=11101)
            wait(lambda:len(sent('11101',after=mark))==2,limit=8)
            check(len(sent('11101',after=mark))==2,'group A answers again after the cooldown elapses')
            settings(qqGroupCooldownSeconds=0)
            # 9. proactive intention goes only to a listed proactive group
            event(7001,'我想弄明白私聊的暗号',user=22201,private=True);settle()
            event(7002,'我想弄明白群里的鲸尾实验',group=11101,mention=90001);settle()
            wait(lambda:bool(state('11101')['memory']['intents']))
            check(settings(proactiveEnabled=True,channel='desktop',proactiveGroups=['11101'])[0]==200,'group proactive scope explicitly enabled');mark=time.monotonic()
            msg=wait(lambda:(sent('11101',after=mark) or [None])[0],limit=75)
            check('鲸尾' in json.dumps(msg,ensure_ascii=False),'proactive intention is delivered to the listed proactive group')
            with fake.lock:group_requests=[p for p in fake.requests if p.get('purpose')=='proactive' and p.get('scope')=='本群']
            assert group_requests and '私聊的暗号' not in json.dumps(group_requests,ensure_ascii=False)
            settle(.5);check(len(sent(after=mark))==1 and not state('11101')['memory']['intents'],'only the group intention is sent once and consumed')
            check(not [x for t,x in out if t>mark and x['action']=='send_private_msg'],'proactiveGroups does not also message the owner privately')
        finally:
            cli('--stop-panel');gateway.shutdown();fake.shutdown();fake.server_close();time.sleep(.25)

exercise('qq')
print(json.dumps({'passed':len(checked),'mockOnly':True},ensure_ascii=False))
