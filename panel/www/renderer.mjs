import {createHdStage} from '/hd-stage.mjs';
import {createAlphaHitTest} from '/hit-test.mjs';
const gestures = ['doze', 'stretch', 'coffee', 'inspect', 'snack', 'blush', 'cube', 'surprise'];
const names = {pat:'blush', feed:'snack', checkin:'stretch', working:'inspect', waiting:'coffee', completed:'blush', failed:'surprise'};
const rows = {idle:[0,6],working:[7,6],waiting:[6,6],completed:[8,6],failed:[5,8]};
const gestureMs=1400;
const expressions={doze:'sleepy',inspect:'curious',cube:'curious',surprise:'curious',blush:'proud',stretch:'proud'};
const scripts = new Map();

function loadScript(path) {
  if (!scripts.has(path)) scripts.set(path, new Promise((resolve,reject) => {
    const el = document.createElement('script');
    el.src=path;
    el.onload=resolve;
    el.onerror=()=>{scripts.delete(path);el.remove();reject(new Error('本机 Cubism 运行库未加载。'));};
    document.head.append(el);
  }));
  return scripts.get(path);
}

export function createStage(mount) {
  let child,mode='',revision='',epoch=0,lastSnapshot=null,visible=true;
  const show=()=>child?.visible?.(visible&&!document.hidden);
  const observer=new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;show();});
  observer.observe(mount);document.addEventListener('visibilitychange',show);
  function update(snap){
    lastSnapshot=snap;
    const useCore=snap.settings?.renderer==='live2d'&&snap.live2dReady;
    const next=useCore&&!snap.builtInModel?'imported':'hd';
    if(next!==mode){epoch++;child?.dispose();mount.replaceChildren();mode=next;revision='';
      if(next==='imported')child=createImportedStage(mount);
      else{const canvas=document.createElement('canvas');canvas.style.cssText='display:block;width:100%;height:100%;pointer-events:none';
        mount.append(canvas);
        // createHdStage drops a failed WebGL setup and continues on a clean 2D canvas, so the
        // panel always keeps a live stage instead of an undefined child.
        child=createHdStage(mount,canvas);mount.dataset.renderer='sprite';delete mount.dataset.modelReady;show();}}
    if(next==='imported'){child.update(snap);return;}
    child.snapshot(snap);
    const wanted=useCore?String(snap.modelRevision||'built-in'):'';
    if(!wanted&&revision){epoch++;child.dispose();mode='';child=null;update(snap);return;}
    if(wanted&&revision!==wanted){
      revision=wanted;const token=++epoch;
      (async()=>{await loadScript('/vendor/live2dcubismcore.min.js?v='+encodeURIComponent(wanted));
        const res=await fetch('/live/q-pet.moc3?v='+encodeURIComponent(wanted));if(!res.ok)throw new Error('角色加载失败。');
        const bytes=await res.arrayBuffer();
        // A newer revision, a mode change or dispose() supersedes this attempt; the stage also
        // rejects a stale generation, so the model already drawing is never replaced by an old one.
        if(token!==epoch||!child)return;
        if(await child.useCore(window.Live2DCubismCore,bytes)&&token===epoch){mount.dataset.renderer='live2d';mount.dataset.modelReady='true';}
      })().catch(()=>{if(token===epoch){mount.dataset.renderer='sprite';delete mount.dataset.modelReady;}});
    }
  }
  function recover(){if(!lastSnapshot)return;child?.dispose();child=null;mode='';epoch++;update(lastSnapshot);}
  mount.addEventListener('qpet-render-recover',recover);
  return {update,hitTest:(x,y)=>child?.hitTest?.(x,y)===true,play(a){child?.play(mode==='hd'?(names[a]||a):a);},dispose(){epoch++;child?.dispose();observer.disconnect();
    mount.removeEventListener('qpet-render-recover',recover);document.removeEventListener('visibilitychange',show);}};
}

function createImportedStage(mount) {
  const nextIdleDelayMs=()=>6000+Math.random()*6000;
  const alphaHit=createAlphaHitTest(mount);
  const sprite = document.createElement('canvas');
  sprite.width=192; sprite.height=208;
  sprite.style.cssText='display:block;width:100%;height:100%;pointer-events:none';
  const ctx=sprite.getContext('2d');
  const message=document.createElement('span');
  message.className='stage-message'; message.setAttribute('role','status');
  mount.append(sprite,message);
  const loadImage=src=>{const im=new Image();im.src=src;im.onload=()=>paint();im.onerror=()=>{message.textContent='图集加载失败。';};return im;};
  const native=loadImage('/assets/spritesheet.webp'), art=loadImage('/assets/gestures.webp');
  let settings={}, phase='idle', targetX=0, targetY=0, x=0, y=0, pointerUntil=0;
  let manual='', manualUntil=0, started=performance.now(), nextIdle=started+nextIdleDelayMs();
  let spriteTimer=0, lastFrame='', live=null, liveKey='', generation=0, disposed=false, inView=true;
  const showing=()=>!disposed && !document.hidden && inView;
  const activeGesture=()=>manualUntil>performance.now()?manual:'';
  const px=(event)=>{
    const box=mount.getBoundingClientRect();
    targetX=Math.max(-1,Math.min(1,(event.clientX-box.left-box.width/2)/(box.width*.9)));
    targetY=Math.max(-1,Math.min(1,-(event.clientY-box.top-box.height/2)/(box.height*.9)));
    pointerUntil=performance.now()+900;
  };
  function chooseIdle(t) {
    if(['idle','working'].includes(phase)&&settings.idleGestures&&!settings.reducedMotion&&t>nextIdle&&!activeGesture()) {
      manual=gestures[Math.floor(Math.random()*gestures.length)]; started=t;manualUntil=t+gestureMs;nextIdle=t+nextIdleDelayMs();
    }
  }
  function paint() {
    clearTimeout(spriteTimer);
    if(!showing()||live)return;
    const t=performance.now();chooseIdle(t);
    const gesture=activeGesture();
    let sheet=native,row,col;
    if(gesture){sheet=art;row=gestures.indexOf(gesture);col=settings.reducedMotion?2:[0,1,2,3,2,1,0][Math.min(6,Math.floor((t-started)/200))];}
    else if(phase==='idle' && settings.followPointer && !settings.reducedMotion && t<pointerUntil && Math.hypot(targetX,targetY)>.14){
      const direction=(Math.round(Math.atan2(targetX,targetY)/(2*Math.PI)*16)+16)%16;
      row=9+Math.floor(direction/8);col=direction%8;
    } else {
      const [r,count]=rows[phase]||rows.idle;row=r;
      col=settings.reducedMotion?0:Math.floor((t-started)/(phase==='idle'?310:160))%count;
    }
    const frame=`${sheet===art?'g':'s'}-${row}-${col}`;
    if(sheet.complete&&sheet.naturalWidth&&frame!==lastFrame){
      ctx.clearRect(0,0,192,208);ctx.drawImage(sheet,col*192,row*208,192,208,0,0,192,208);lastFrame=frame;alphaHit.captureCanvas(sprite);
    }
    spriteTimer=setTimeout(paint,settings.reducedMotion?850:phase==='idle'&&!gesture?250:110);
  }
  function stopLive(){
    if(!live)return;
    live.resize?.disconnect();live.app.renderer.off('postrender',live.capture);live.app.stop();live.app.destroy(true,{children:true,texture:true,baseTexture:true});live=null;alphaHit.clear();
    sprite.hidden=false;sprite.style.display='block';lastFrame='';
  }
  async function mountModel(snapshot,token){
    const revision=encodeURIComponent(snapshot.modelRevision||'');
    await loadScript('/vendor/live2dcubismcore.min.js?v='+revision);
    await loadScript('/vendor/pixi.min.js');await loadScript('/vendor/cubism4.min.js');
    if(disposed||token!==generation)return;
    const P=window.PIXI, sdk=P?.live2d;
    if(!sdk||!P.utils.isWebGLSupported())throw new Error('此窗口的 WebGL 不可用。');
    sdk.config.sound=false;
    const canvas=document.createElement('canvas');
    canvas.addEventListener('webglcontextlost',()=>alphaHit.clear());
    const app=new P.Application({view:canvas,width:240,height:260,backgroundAlpha:0,antialias:true,autoDensity:true,
      resolution:window.devicePixelRatio||1,autoStart:false,sharedTicker:false,powerPreference:'low-power'});
    canvas.style.width='100%';canvas.style.height='100%';
    let model;
    try{
      model=await sdk.Live2DModel.from('/live/q-pet.model3.json?v='+revision,{autoInteract:false,autoUpdate:false,motionPreload:sdk.MotionPreloadStrategy.NONE});
      if(disposed||token!==generation){model.destroy();app.destroy(true);return;}
      const scale=.96*Math.min(240/model.width,260/model.height);
      if(!(scale>0&&Number.isFinite(scale)))throw new Error('模型尺寸无效。');
      model.anchor.set(.5);model.scale.set(scale);model.position.set(120,130);app.stage.addChild(model);
      const own=snapshot.builtInModel===true;
      let previousPose='',lastExpression='',clock=0;
      if(own){
        model.internalModel.on('beforeModelUpdate',()=>{
          const core=model.internalModel.coreModel;
          const gesture=activeGesture()||names[phase];const group=gestures.indexOf(gesture);
          const t=(performance.now()-started)/1000;
          const pose=group<0?0:1+4*group+(settings.reducedMotion?2:1.5-1.5*Math.cos(t*2*Math.PI/(gestureMs/1000)));
          core.setParameterValueById('ParamPose',pose);
          core.setParameterValueById('ParamAngleX',core.getParameterValueById('ParamAngleX')+x*23);
          core.setParameterValueById('ParamAngleY',core.getParameterValueById('ParamAngleY')+y*23);
          core.setParameterValueById('ParamEyeBallX',x);core.setParameterValueById('ParamEyeBallY',y);
          core.setParameterValueById('ParamBreath',settings.reducedMotion?0:(1-Math.cos(clock*2.3))*.5);
          core.setParameterValueById('ParamTail',settings.reducedMotion?0:Math.sin(clock*2)*.55);
        });
      }
      app.ticker.add(()=>{
        const t=performance.now();chooseIdle(t);clock+=app.ticker.deltaMS/1000;
        const follow=settings.followPointer&&!settings.reducedMotion && t<pointerUntil;
        const k=1-Math.exp(-app.ticker.deltaMS/125);
        x+=((follow?targetX:0)-x)*k;y+=((follow?targetY:0)-y)*k;
        if(own){
          const name=expressions[activeGesture()||names[phase]]||'';
          if(name!==lastExpression){lastExpression=name;
            if(name){void model.expression(name).then(ok=>{if(ok&&lastExpression===name)mount.dataset.expression=name;}).catch(()=>{});}
            else {model.internalModel.motionManager.expressionManager?.resetExpression();delete mount.dataset.expression;}
          }
        }else{
          const pose=activeGesture()||phase;
          if(pose!==previousPose){previousPose=pose;const available=Object.keys(model.internalModel.motionManager.definitions||{});
            const group=available.find(g=>g.toLowerCase()===pose.toLowerCase());
            if(group&&!settings.reducedMotion) void model.motion(group,0,sdk.MotionPriority.FORCE).catch(()=>{});
          }
          model.focus(120+x*120,130-y*130);
        }
        model.update(app.ticker.deltaMS);
      });
      app.ticker.maxFPS=settings.reducedMotion?8:60;
      const capture=()=>alphaHit.captureCanvas(canvas);
      app.renderer.on('postrender',capture);
      model.update(0);app.render();
      // Inline display also wins over the panel's canvas rule when hiding the
      // sprite; otherwise the fallback and imported model occupy two rows.
      mount.insertBefore(canvas,message);sprite.hidden=true;sprite.style.display='none';clearTimeout(spriteTimer);
      const originalW=model.width/model.scale.x,originalH=model.height/model.scale.y;
      const resize=new ResizeObserver(()=>{const box=mount.getBoundingClientRect(),w=Math.max(1,box.width),h=Math.max(1,box.height);
        app.renderer.resolution=window.devicePixelRatio||1;app.renderer.resize(w,h);canvas.style.width='100%';canvas.style.height='100%';
        model.scale.set(.96*Math.min(w/originalW,h/originalH));model.position.set(w/2,h/2);});
      resize.observe(mount);live={app,model,resize,capture};mount.dataset.renderer='live2d';mount.dataset.modelReady='true';message.textContent='';
      if(showing())app.start();
    }catch(error){if(model&&!model.destroyed)model.destroy();app.destroy(true);throw error;}
  }
  function visibility(){
    if(!showing()){clearTimeout(spriteTimer);live?.app.stop();return;}
    if(live)live.app.start();else paint();
  }
  const observer=new IntersectionObserver(entries=>{inView=entries[0]?.isIntersecting??true;visibility();});
  observer.observe(mount);document.addEventListener('visibilitychange',visibility);
  document.addEventListener('pointermove',px,{passive:true});
  return {
    hitTest:alphaHit.hitTest,
    update(snap){
      settings=snap.settings||{};const nextPhase=snap.activity?.phase||'idle';
      if(nextPhase!==phase){phase=nextPhase;if(!activeGesture())started=performance.now();nextIdle=performance.now()+nextIdleDelayMs();}
      const key=settings.renderer==='live2d'&&snap.live2dReady?'live-'+snap.modelRevision:'sprite';
      if(key!==liveKey){liveKey=key;const token=++generation;stopLive();mount.dataset.renderer='sprite';delete mount.dataset.modelReady;
        message.textContent='';if(key!=='sprite') void mountModel(snap,token).catch(()=>{if(token===generation){message.textContent='模型未载入，已显示图集。';paint();}});
      }
      if(live)live.app.ticker.maxFPS=settings.reducedMotion?8:60;
      paint();
    },
    play(action){const gesture=names[action]||action;if(!gestures.includes(gesture))return;
      manual=gesture;started=performance.now();manualUntil=started+gestureMs;nextIdle=started+nextIdleDelayMs();paint();},
    dispose(){disposed=true;generation++;clearTimeout(spriteTimer);stopLive();alphaHit.dispose();observer.disconnect();
      document.removeEventListener('pointermove',px);document.removeEventListener('visibilitychange',visibility);}
  };
}
