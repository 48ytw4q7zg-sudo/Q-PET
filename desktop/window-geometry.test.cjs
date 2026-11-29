'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {restore,resize,resizeLevel,layout,reachable,heightOf,limits,levelOf,widthForLevel,fit,integerBounds}=require('./window-geometry.cjs');
const primary={x:0,y:0,width:1920,height:1080}, left={x:-1600,y:-100,width:1600,height:1200};
const near=(actual,expected,tolerance=1e-9)=>assert.ok(Math.abs(actual-expected)<=tolerance,actual+' vs '+expected);
const display=(physicalWidth,physicalHeight,factor=1)=>({x:0,y:0,width:physicalWidth/factor,height:physicalHeight/factor});
const restoreOn=(saved,bounds,factor=1)=>restore(saved,bounds,[bounds],[bounds],[bounds],bounds,[factor],factor);
const integerRect=rect=>assert.ok(Object.values(rect).every(Number.isInteger),JSON.stringify(rect));

test('first launch uses the minimum level at every DPI and preserves an explicit pin choice',()=>{
  for(const factor of [1,1.25,1.5,1.75,2]){
    const bounds=display(2560,1600,factor),first=restoreOn(null,bounds,factor);
    assert.equal(first.pinned,true);assert.equal(first.sizeLevel,1);assert.equal(first.sizeVersion,2);
    near(first.width*factor,329);
    assert.deepEqual(restoreOn({...first,pinned:false},bounds,factor),{...first,pinned:false});
  }
});

test('free dragging supports negative monitor origins and preserves a reachable head',()=>{
  const avatar={x:-1250,y:-45,width:240,pinned:true,sizeLevel:30};
  assert.deepEqual(reachable(avatar,[primary,left]),avatar);
  const recovered=reachable(avatar,[primary]);
  assert.ok(recovered.x+120>=0&&recovered.y+65>=0);assert.equal(recovered.sizeLevel,30);
  assert.deepEqual(reachable(avatar,[]),avatar);
});

test('opening the drawer and receiving tasks do not move or resize the saved character',()=>{
  const avatar={x:430.25,y:300.75,width:390.125,pinned:true};
  const a=layout(avatar,primary,false,2);
  near(a.bounds.x+a.avatarLeft,avatar.x);near(a.bounds.y+a.avatarTop,avatar.y);
  near(a.bounds.y+a.cardTop+a.notificationSpace,avatar.y);
  assert.equal(layout({...avatar,y:0},primary,false,2).notificationSide,'below');
  assert.ok(layout(avatar,primary,true,2).bounds.height>=510);assert.equal(avatar.width,390.125);
  integerRect(a.bounds);integerRect(layout(avatar,primary,true,2).bounds);
});

test('scaling preserves both centre coordinates and records the new continuous level',()=>{
  const a={x:700.25,y:300.75,width:300,pinned:true},b=resize(a,350.125,primary);
  near(a.x+a.width/2,b.x+b.width/2);
  near(a.y+heightOf(a.width)/2,b.y+heightOf(b.width)/2);
  near(b.width,350.125);near(widthForLevel(b.sizeLevel,primary),b.width);
  assert.equal(resize(a,1,primary).sizeLevel,1);assert.equal(resize(a,5000,primary).sizeLevel,200);
  assert.equal(resize(a,NaN,primary),a);assert.equal(resizeLevel(a,NaN,primary),a);
});

test('legacy DIP sizes migrate without changing their width and future restores use the saved level',()=>{
  for(const area of [primary,{x:-1200,y:0,width:960,height:1600},{x:1920,y:-400,width:1536,height:824},{x:0,y:0,width:320,height:240}]){
    const {minWidth,maxWidth}=limits(area);
    for(const requested of [minWidth,(minWidth+maxWidth)/2,maxWidth,3840,1e7]){
      const pet=restore({x:area.x+4,y:area.y+4,width:requested},area,[area]);
      near(pet.width,Math.max(minWidth,Math.min(maxWidth,requested)));
      near(levelOf(pet.width,area),pet.sizeLevel);assert.equal(pet.sizeVersion,2);
    }
  }
  const dpi150=display(2560,1600,1.5),legacy=restoreOn({x:100,y:100,width:500,pinned:false},dpi150,1.5);
  near(legacy.width,500);assert.equal(legacy.pinned,false);
  const reloaded=restoreOn(JSON.parse(JSON.stringify(legacy)),display(2560,1600),1);
  near(reloaded.width,750);near(reloaded.sizeLevel,legacy.sizeLevel);
  // The legacy width field is retained for position/layout, but is no longer authoritative.
  near(restoreOn({...legacy,width:9000},display(2560,1600)).width,750);
});

test('all resolutions use the 329–1246.5 physical-pixel baseline without rounding DIP endpoints',()=>{
  const cases=[
    {width:1280,height:720,min:148.05,max:560.925},
    {width:1920,height:1080,min:222.075,max:841.3875},
    {width:2560,height:1600,min:329,max:1246.5},
    {width:2560,height:1440,min:296.1,max:1121.85},
    // 16:9 panels scale by height (2160/1600 = 1.35), not by width.
    {width:3840,height:2160,min:444.15,max:1682.775},
    {width:5120,height:2880,min:592.2,max:2243.7}];
  for(const item of cases)for(const factor of [1,1.25,1.5,1.75,2]){
    const bounds=display(item.width,item.height,factor),r=limits(bounds,factor);
    near(r.minWidth*factor,item.min);near(r.maxWidth*factor,item.max);
    for(const level of [1,50,100,150,200]){
      const expected=item.min+(level-1)/199*(item.max-item.min);
      const width=widthForLevel(level,bounds,factor);
      near(width*factor,expected);near(heightOf(width)*factor,expected*13/12);
      near(levelOf(width,bounds,factor),level);
    }
  }
  near(limits(display(2560,1600,1.5),1.5).minWidth,219+1/3);
});

test('changing DPI, saving and reopening never compounds a size rounding error',()=>{
  for(const sizeLevel of [1,23.75,100,200]){
    const initial=restoreOn({sizeLevel,x:30,y:50},display(2560,1600));
    let pet=initial;
    for(let round=0;round<4;round++)for(const factor of [1.5,1.25,2,1.75,1]){
      const bounds=display(2560,1600,factor);
      pet=fit(pet,bounds,factor);
      pet=restoreOn(JSON.parse(JSON.stringify(pet)),bounds,factor);
      near(pet.width*factor,initial.width);near(pet.sizeLevel,sizeLevel);
    }
  }
});

test('integer DIP reports from Electron introduce less than one physical pixel of sizing uncertainty',()=>{
  for(const [physicalWidth,physicalHeight] of [[1280,720],[1920,1080],[2560,1600],[3840,2160]]){
    const base=display(physicalWidth,physicalHeight);
    for(const factor of [1,1.25,1.5,1.75,2]){
      const reported={x:0,y:0,width:Math.round(physicalWidth/factor),height:Math.round(physicalHeight/factor)};
      for(const level of [1,100,200])near(widthForLevel(level,reported,factor)*factor,widthForLevel(level,base),1);
    }
  }
});

test('moving between resolutions preserves level, and unplugging a monitor leaves the pet reachable',()=>{
  const base=display(2560,1600,1.5),other={...display(3840,2160,2),x:-1920,y:0};
  const initial=restoreOn({sizeLevel:87.5,x:500,y:100},base,1.5);
  const moved=fit({...initial,x:-1400,y:100},other,2);
  near(moved.width*2,initial.width*1.5*1.35);assert.equal(moved.sizeLevel,87.5);
  const restored=restore(moved,base,[base,other],[base,other],[base,other],base,[1.5,2],1.5);
  near(restored.width,moved.width);assert.equal(restored.sizeLevel,87.5);
  const recovered=reachable(fit(reachable(moved,[base]),base,1.5),[base]);
  near(recovered.width,initial.width);assert.equal(recovered.sizeLevel,87.5);
  assert.ok(recovered.x>=base.x&&recovered.y>=base.y);
});

test('native bounds always enclose fractional characters and preserve their visual offsets',()=>{
  for(const factor of [1,1.25,1.5,1.75,2])for(const sizeLevel of [1,100,200]){
    const bounds=display(2560,1600,factor);
    const avatar=fit({x:-420.375,y:80.125,sizeLevel,pinned:true},bounds,factor);
    for(const taskCount of [0,1,3]){
      const result=layout(avatar,{...bounds,x:-bounds.width},false,taskCount);
      integerRect(result.bounds);
      near(result.bounds.x+result.avatarLeft,avatar.x);near(result.bounds.y+result.avatarTop,avatar.y);
      assert.ok(result.avatarLeft>=0&&result.avatarTop>=0);
      assert.ok(result.avatarLeft+avatar.width<=result.bounds.width+1e-9);
      assert.ok(result.avatarTop+heightOf(avatar.width)<=result.bounds.height+1e-9);
    }
  }
  assert.deepEqual(integerBounds({x:-2.5,y:1.2,width:3.7,height:4.2}),{x:-3,y:1,width:5,height:5});
});

test('all card corners stay on-screen independently of a small avatar at every display edge',()=>{
  for(const bounds of [primary,left,{x:1920,y:180,width:1360,height:768},{x:0,y:0,width:320,height:240}]){
    for(const x of [bounds.x,bounds.x+bounds.width-120])for(const y of [bounds.y,bounds.y+bounds.height-130]){
      const a={x,y,width:120,pinned:true},r=layout(a,bounds,false,3);
      assert.equal(r.cardWidth,Math.min(420,bounds.width));near(r.bounds.x+r.avatarLeft,x);near(r.bounds.y+r.avatarTop,y);
      assert.ok(r.bounds.x+r.cardLeft>=bounds.x);assert.ok(r.bounds.x+r.cardLeft+r.cardWidth<=bounds.x+bounds.width);
      assert.ok(r.bounds.y+r.cardTop>=bounds.y);assert.ok(r.bounds.y+r.cardTop+r.notificationSpace<=bounds.y+bounds.height);
      integerRect(r.bounds);
    }
  }
});

test('clamped and invalid levels stay finite, including a display smaller than one logical pixel',()=>{
  for(const area of [primary,{x:0,y:0,width:1,height:1}]){
    for(const sizeLevel of [-10,1,200,1e7,NaN,Infinity]){
      const pet=fit({sizeLevel},area);
      assert.ok(Number.isFinite(pet.width)&&pet.width>=1);
      assert.ok(pet.sizeLevel>=1&&pet.sizeLevel<=200);
    }
    const bounded=fit({sizeLevel:250},area);assert.equal(bounded.sizeLevel,200);
  }
});
