export function bindProviders(doc,onChange){
  const q=id=>doc.getElementById(id), list=q('cc-provider'), note=q('cc-note'),answer=q('cc-answer');
  if(!list)return;
  const appNames={codex:'Codex',pi:'pi',claude:'Claude'};
  const buttons=['cc-import','cc-choose','cc-clear','cc-test'].map(q);
  let rows=[],pending=false,managed=false;
  const lock=()=>{
    buttons.forEach(b=>b.disabled=pending||managed);
    list.disabled=pending||managed;
  };
  async function api(path,body){
    const opt=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Q-Pet':'panel'},body:JSON.stringify(body)};
    const res=await fetch('/api/providers'+path,opt);
    const data=await res.json();if(!res.ok)throw new Error(data.error||'本机接口配置操作失败。');return data;
  }
  function render(data){
    managed=data.managedBySuite===true;
    rows=data.entries||[];const select=list.value;list.replaceChildren();
    for(const [app,label] of Object.entries(appNames)){
      const group=doc.createElement('optgroup');group.label=label;
      for(const row of rows.filter(r=>r.app===app)){const o=doc.createElement('option');o.value=row.key;
        o.textContent=row.name+(row.enabled?'':'（'+(row.reason||'需原应用登录')+'）');group.append(o);}
      if(group.children.length)list.append(group);
    }
    if(data.selected||select)list.value=data.selected||select;
    if(!list.options.length)list.append(new Option('尚未导入接口',''));
    note.textContent=managed?(data.message||'接口与模型由「统一组件」管理，请前往该页面设置。')
      :rows.length?Object.entries(appNames).map(([key,label])=>label+' '+rows.filter(r=>r.app===key).length+' 项').join(' · '):'可从本机 CC Switch 导入接口。';
    lock();
  }
  async function action(f){
    if(pending)return;pending=true;lock();
    try{await f();}catch(error){note.textContent=error instanceof TypeError?'无法连接本机服务。':error.message;}
    finally{pending=false;lock();}
  }
  q('cc-import').onclick=()=>action(async()=>{note.textContent='正在读取本机 CC Switch…';render(await api('/import',{}));answer.textContent='';await onChange();});
  q('cc-choose').onclick=()=>action(async()=>{const row=rows.find(r=>r.key===list.value);
    if(!row?.enabled){note.textContent=row?.reason||'请先导入可用接口。';return;}
    render(await api('/select',{key:row.key}));await onChange();note.textContent='正在使用 '+row.name;answer.textContent='';});
  q('cc-clear').onclick=()=>action(async()=>{
    if(!window.confirm('清空 Q-PET 的手动绑定、已导入接口与模型目录？CC Switch 原配置仍会保留。'))return;
    render(await api('/clear',{}));await onChange();answer.textContent='';});
  q('cc-test').onclick=()=>action(async()=>{const model=q('social-model-id').value;
    if(!model){answer.textContent='请先选择模型。';return;}
    answer.textContent='正在用测试问题连接 '+model+'…';
    const r=await api('/test',{model});answer.textContent=r.ok?r.model+' 回答：“'+r.reply+'”':r.model+' · '+r.status;});
  q('tab-social')?.addEventListener('click',()=>action(async()=>render(await api(''))));
  if(!q('panel-social').hidden)void action(async()=>render(await api('')));
}
