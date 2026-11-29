'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {restore,resize,layout,reachable,heightOf,limits}=require('./window-geometry.cjs');
const primary={x:0,y:0,width:1920,height:1080}, left={x:-1600,y:-100,width:1600,height:1200};
test('first launch pins the avatar and restores an explicit choice',()=>{
  const first=restore(null,primary,[primary]);assert.equal(first.pinned,true);
  assert.deepEqual(restore({...first,pinned:false},primary,[primary]),{...first,pinned:false});
});
test('free dragging supports negative monitor origins and preserves a reachable head',()=>{
  const avatar={x:-1250,y:-45,width:240,pinned:true};assert.deepEqual(reachable(avatar,[primary,left]),avatar);
  const recovered=reachable(avatar,[primary]);assert.ok(recovered.x+120>=0&&recovered.y+65>=0);
});
test('opening the drawer and receiving tasks do not move or resize the saved character',()=>{
  const avatar={x:430,y:300,width:390,pinned:true};
  const a=layout(avatar,primary,false,2);assert.equal(a.bounds.y+a.notificationSpace,avatar.y);
  assert.equal(a.bounds.height-a.notificationSpace,heightOf(390));assert.equal(layout({...avatar,y:0},primary,false,2).notificationSide,'below');
  assert.ok(layout(avatar,primary,true,2).bounds.height>=510);assert.equal(avatar.width,390);
});
test('scaling preserves the centre and clamps only the supported width',()=>{
  const a={x:700,y:300,width:300,pinned:true},b=resize(a,350,primary);
  assert.equal(a.x+a.width/2,b.x+b.width/2);assert.equal(b.width,350);
  assert.equal(resize(a,1,primary).width,limits(primary).minWidth);assert.equal(resize(a,5000,primary).width,limits(primary).maxWidth);assert.equal(resize(a,NaN,primary),a);
});
test('slider endpoints and legacy saved sizes stay within the fixed range on any work area',()=>{
  for(const area of [primary,{x:-1200,y:0,width:960,height:1600},{x:1920,y:-400,width:1536,height:824},{x:0,y:0,width:320,height:240}]){
    const {minWidth,maxWidth}=limits(area);
    for(const requested of [minWidth,(minWidth+maxWidth)/2,maxWidth,3840,1e7]){
      const pet=restore({x:area.x+4,y:area.y+4,width:requested},area,[area]);
      const expected=Math.max(minWidth,Math.min(maxWidth,Math.round(requested)));
      assert.ok(Math.abs(pet.width-expected)<=1,pet.width+' vs '+expected);
    }
    assert.ok(minWidth<=maxWidth);
  }
});
test('range scales from the 2K baseline 329-1246.5 physical px; DIP = px ÷ scaleFactor',()=>{
  // 100% scaling: DIP range equals the physical range.
  const cases=[
    {width:1280,height:720,  min:148,max:561},
    {width:1920,height:1080,min:222,max:841},
    {width:2560,height:1600,min:329,max:1247},
    {width:2560,height:1440,min:296,max:1122},
    // 16:9 panels scale by height (2160/1600 = 1.35), not by width.
    {width:3840,height:2160,min:444,max:1683},
    {width:5120,height:2880,min:592,max:2244}];
  for(const item of cases){
    const r=limits({x:0,y:0,width:item.width,height:item.height});
    assert.deepEqual([r.minWidth,r.maxWidth],[item.min,item.max],item.width+'x'+item.height);
  }
  // 2K at 150% reports 1707 × 1067 DIP → 219–831 DIP = 329–1246.5 physical px.
  const r=limits({x:0,y:0,width:1707,height:1067},1.5);
  assert.deepEqual([r.minWidth,r.maxWidth],[219,831]);
  assert.equal(Math.round(r.minWidth*1.5),329);assert.equal(Math.round(r.maxWidth*1.5),1247);
  // Same physical size at 125% and 200%.
  for(const f of [1.25,2]){
    const w=Math.round(2560/f),h=Math.round(1600/f),x=limits({x:0,y:0,width:w,height:h},f);
    assert.ok(Math.abs(x.minWidth*f-329)<=1);assert.ok(Math.abs(x.maxWidth*f-1246.5)<=1);
  }
});
test('all card corners stay on-screen independently of a small avatar at every display edge',()=>{
  for(const display of [primary,left,{x:1920,y:180,width:1360,height:768}]){
    for(const x of [display.x,display.x+display.width-120])for(const y of [display.y,display.y+display.height-130]){
      const a={x,y,width:120,pinned:true},r=layout(a,display,false,3);
      assert.equal(r.cardWidth,420);assert.equal(r.bounds.x+r.avatarLeft,x);assert.equal(r.bounds.y+r.avatarTop,y);
      assert.ok(r.bounds.x+r.cardLeft>=display.x);assert.ok(r.bounds.x+r.cardLeft+r.cardWidth<=display.x+display.width);
      assert.ok(r.bounds.y+r.cardTop>=display.y);assert.ok(r.bounds.y+r.cardTop+r.notificationSpace<=display.y+display.height);
    }
  }
});
