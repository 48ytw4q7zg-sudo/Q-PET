const agents={codex:'Codex',pi:'pi',claude:'Claude',local:'本机'};
const states={working:'执行中',running:'执行中',thinking:'思考中',responding:'正在回复',started:'已开始',pending:'待处理',queued:'排队中',waiting:'等待输入',failed:'失败',completed:'已完成',cancelled:'已取消',canceled:'已取消'};
const tools={bash:'运行命令',shell:'运行命令',exec:'运行工具',exec_command:'运行命令',read:'读取文件',write:'写入文件',edit:'修改文件',apply_patch:'修改文件',grep:'检索内容',find:'查找文件',web_search:'搜索资料'};
const text=(tag,cls,value)=>{const el=document.createElement(tag);el.className=cls;el.textContent=value;return el;};
function labels(t){
  const agent=agents[t.agent]||t.agent||'本机',status=states[t.phase]||'处理中';
  const fallback=agent+' 会话 · '+String(t.id).replace(/\.jsonl$/,'').slice(-6);
  const title=!t.title||t.title==='本地任务'||/^<|^\/goal\s*Read the Codex/i.test(t.title)?fallback:t.title;
  return {agent,status,title,detail:t.detail||tools[String(t.tool).toLowerCase()]||status};
}
export function bindTaskCards(root,list,menuButton,open,resizeCount){
  let signature='',rows=[],detailId='',priorCount=-1,motion=true;
  const cards=new Map();
  function scrollLine(line){
    const track=line.firstElementChild;if(!track)return;
    const distance=Math.max(0,Math.ceil(track.scrollWidth-line.clientWidth));
    const shift=distance+'px';if(line.style.getPropertyValue('--travel')!==shift)line.style.setProperty('--travel',shift);
    line.style.setProperty('--seconds',Math.max(5,distance/53+2.4)+'s');
    line.classList.toggle('moving',motion&&distance>2&&line.clientWidth>0);
  }
  const observer=new ResizeObserver(entries=>entries.forEach(e=>scrollLine(e.target)));
  function line(css,value){const el=document.createElement('div');el.className='ticker '+css;el.append(text('span','ticker-text',value));observer.observe(el);return el;}
  function setLine(el,str){if(el.firstChild.textContent===str)return;el.classList.remove('moving');el.firstChild.textContent=str;requestAnimationFrame(()=>scrollLine(el));}
  function select(id){detailId=id;open();drawFull();list.scrollTop=0;}
  function drawFull(){
    const sorted=detailId?[...rows].sort((a,b)=>Number(b.id===detailId)-Number(a.id===detailId)):rows;
    const priorScroll=list.scrollTop;list.replaceChildren();
    for(const t of sorted){const v=labels(t),entry=document.createElement('article');entry.dataset.selected=String(t.id===detailId);
      entry.append(text('span','task-source',v.agent+' · '+v.status),text('h2','',v.title),text('p','',v.detail));
      if(Number.isFinite(Date.parse(t.updatedAt)))entry.append(text('time','',new Date(t.updatedAt).toLocaleTimeString('zh-CN',{hour12:false})));
      list.append(entry);}
    if(!rows.length)list.append(text('p','task-empty','当前没有正在进行的任务。'));
    list.scrollTop=priorScroll;
  }
  function update(source,reduced){
    motion=!reduced;rows=source;const shown=rows.slice(0,3);
    const sig=JSON.stringify([motion,rows.map(t=>[t.id,t.title,t.agent,t.phase,t.detail,t.tool,t.updatedAt])]);if(sig===signature)return;signature=sig;
    if(priorCount!==shown.length){priorCount=shown.length;resizeCount(priorCount);}
    for(const [id,card] of cards)if(!shown.some(t=>t.id===id)){card.querySelectorAll('.ticker').forEach(e=>observer.unobserve(e));card.remove();cards.delete(id);}
    shown.forEach((t,index)=>{
      const v=labels(t);let card=cards.get(t.id);
      if(!card){card=document.createElement('button');card.type='button';card.className='task-card';
        card.addEventListener('click',()=>select(t.id));const header=document.createElement('div');header.className='task-line';
        header.append(line('task-title',v.title),text('span','task-source',v.agent));card.append(header,line('task-activity',v.detail));cards.set(t.id,card);}
      const tag=card.querySelector('.task-source');tag.textContent=v.agent+' · '+v.status+(index===2&&rows.length>3?' · +'+(rows.length-3):'');
      setLine(card.querySelector('.task-title'),v.title);setLine(card.querySelector('.task-activity'),v.detail);
      card.dataset.phase=t.phase;card.title=v.title+'\n'+v.detail;card.setAttribute('aria-label',v.agent+'，'+v.title+'，'+v.detail+'。查看全部 '+rows.length+' 个任务');
      if(root.children[index]!==card)root.insertBefore(card,root.children[index]||null);
      requestAnimationFrame(()=>card.querySelectorAll('.ticker').forEach(scrollLine));
    });
    menuButton.textContent='智能体任务（'+rows.length+'）';drawFull();
  }
  menuButton.addEventListener('click',()=>select(''));
  return {update,dispose:()=>observer.disconnect()};
}
