from pathlib import Path
import argparse,datetime,json,os,shutil,subprocess,tempfile
parser=argparse.ArgumentParser(description="Exercise the installed Electron runtime with an isolated Q-PET window and synthetic tasks.")
parser.add_argument("assembly",type=Path)
parser.add_argument("--scratch",type=Path,required=True)
args=parser.parse_args()
d=args.scratch.resolve();d.mkdir(parents=True,exist_ok=True)
repo=Path(__file__).resolve().parents[2];dll=args.assembly.resolve(strict=True)
fixture=tempfile.TemporaryDirectory(prefix='task-window-',dir=d,ignore_cleanup_errors=True);temp=Path(fixture.name)
temp.mkdir(exist_ok=True);local=temp/'local';root=local/'Q-PET';root.mkdir(parents=True,exist_ok=True)
bundle=root/'builds'/'test';shutil.copytree(dll.parent,bundle,dirs_exist_ok=True)
data=temp/'state';data.mkdir(exist_ok=True);sessions=temp/'sessions'
stamp=lambda:datetime.datetime.now(datetime.timezone.utc).isoformat()
today=datetime.datetime.now().strftime('%Y/%m/%d');sid='22f8eada-5d96-426d-ada5-1471a751b654'
def write(p,items):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in items),'utf-8')
def evt(typ,p):return dict(type=typ,timestamp=stamp(),payload=p)
command="Get-ChildItem -File (Join-Path $project 'review-*.json') | ForEach-Object { Get-Content -Raw -Encoding utf8 $_.FullName } | Select-Object -First 10"
write(temp/'session_index.jsonl',[dict(id=sid,thread_name='编译角色组件',updated_at=stamp())])
write(sessions/today/('rollout-2026-11-28T23-00-00-'+sid+'.jsonl'),[evt('event_msg',dict(type='turn_started',turn_id='t')),
    evt('event_msg',dict(type='user_message',message='<codex_internal_context source="user_goal">')),evt('response_item',dict(type='function_call',name='exec_command',call_id='c',arguments=json.dumps(dict(cmd=command))))])
pi=temp/'pi';claude=temp/'claude';feed=temp/'feed'
write(pi/'run.jsonl',[dict(type='session',id='pi-demo',timestamp=stamp()),dict(type='session_info',name='设计桌面动效',timestamp=stamp()),
     dict(type='message',timestamp=stamp(),message=dict(role='assistant',content=[dict(type='toolCall',name='bash',arguments=dict(command='node --test desktop/window-geometry.test.cjs'))],stopReason='toolUse'))])
write(claude/'project'/'run.jsonl',[dict(type='custom-title',sessionId='claude-demo',customTitle='核对中文文案',timestamp=stamp()),
     dict(type='assistant',sessionId='claude-demo',timestamp=stamp(),message=dict(content=[dict(type='tool_use',name='Bash',input=dict(command='git diff --check'))]))])
write(feed/'demo.jsonl',[dict(sessionId='other-demo',agent='studio',title='完成素材核验',phase='completed',timestamp=stamp())])
env=dict(os.environ,LOCALAPPDATA=str(local),Q_PET_DATA_DIR=str(data),Q_PET_SESSIONS_DIR=str(sessions),Q_PET_PI_SESSIONS_DIR=str(pi),Q_PET_CLAUDE_PROJECTS_DIR=str(claude),Q_PET_ACTIVITY_DIR=str(feed),QPET_UI_TEST_OUTPUT=str(d))
shell=temp/'desktop';shutil.copytree(repo/'desktop',shell,dirs_exist_ok=True,ignore=shutil.ignore_patterns('node_modules'))
(shell/'runtime.json').write_text(json.dumps(dict(assembly=str(bundle/dll.name),dotnet=shutil.which('dotnet.exe'))),'utf-8')
(root/'desktop-window.json').write_text('{"width":120,"x":740,"y":490,"pinned":true}','utf-8')
(temp/'package.json').write_text('{"name":"qpet-window-acceptance","version":"1.0.0","main":"harness.cjs"}','utf-8')
shutil.copyfile(Path(__file__).with_name('desktop-window.cjs'),temp/'harness.cjs')
exe=Path(os.environ['LOCALAPPDATA'])/'Q-PET/desktop/node_modules/electron/dist/electron.exe'
try:
    proc=subprocess.run([str(exe),str(temp)],cwd=temp,env=env,capture_output=True,timeout=60)
    if proc.returncode:raise RuntimeError((d/'task-window-error.txt').read_text('utf-8')[:700] if (d/'task-window-error.txt').exists() else str(proc.returncode))
    evidence=json.loads((d/'task-window-observed.json').read_text('utf-8'))
    print('PASS native notification geometry, four concurrent sources, full drawer, marquee, topmost, drag, resize, persistence:',evidence['native'])
finally:
    subprocess.run(['dotnet',str(bundle/dll.name),'--stop-panel'],env=env,stdout=subprocess.DEVNULL)
    fixture.cleanup()
