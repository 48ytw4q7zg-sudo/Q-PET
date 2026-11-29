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
  const a={x:700,y:300,width:240,pinned:true},b=resize(a,160,primary);
  assert.equal(a.x+a.width/2,b.x+b.width/2);assert.equal(b.width,160);
  assert.equal(resize(a,1,primary).width,limits(primary).minWidth);assert.equal(resize(a,5000,primary).width,249);assert.equal(resize(a,NaN,primary),a);
});
test('fourth-screen cap applies to slider endpoints and legacy saved sizes on portrait, landscape and mixed-DPI work areas',()=>{
  for(const area of [primary,{x:-1200,y:0,width:960,height:1600},{x:1920,y:-400,width:1536,height:824},{x:0,y:0,width:320,height:240}]){
    const {minWidth,maxWidth}=limits(area);
    for(const requested of [minWidth,(minWidth+maxWidth)/2,maxWidth,3840,1e7]){
      const pet=restore({x:area.x+4,y:area.y+4,width:requested},area,[area]);
      assert.ok(pet.width<=area.width/4&&heightOf(pet.width)<=area.height/4);
    }
    assert.ok(maxWidth<=area.width/4&&heightOf(maxWidth)<=area.height/4);assert.ok(minWidth<=maxWidth);
  }
});
test('resolution-adaptive avatar size ranges',()=>{
  const cases=[
    {width:1920,height:1080,min:146,max:249},{width:2560,height:1600,min:217,max:369},
    {width:2560,height:1440,min:195,max:332},{width:3840,height:2160,min:293,max:498},{width:5120,height:2880,min:391,max:664}];
  for(const item of cases){
    const display={x:0,y:0,width:item.width,height:item.height},result=limits(display);
    assert.equal(result.minWidth,item.min);assert.equal(result.maxWidth,item.max);
    assert.ok(result.minWidth<=result.maxWidth);assert.ok(result.maxWidth<=display.width/4);
    assert.ok(heightOf(result.maxWidth)<=display.height/4);
  }
});
test('high-DPI displays keep the same physical range as their resolution',()=>{
  // 2560 × 1600 at 150%: Electron reports 1707 × 1067 DIP. Physical range stays 217–369; DIP range is that divided by 1.5.
  const dip={x:0,y:0,width:1707,height:1067},r=limits(dip,1.5);
  // The quarter-height cap (266 DIP) binds before the target max, so 245 DIP (=368 physical px) is the ceiling.
  assert.deepEqual([r.minWidth,r.maxWidth],[145,245]);
  assert.ok(r.minWidth*1.5>=217&&r.minWidth*1.5<=218);
  assert.ok(r.maxWidth*1.5>=367);
  // 4K at 200% reports 1920 × 1080 DIP: range must follow 4K, not 1080p.
  const uhd=limits({x:0,y:0,width:1920,height:1080},2);
  assert.deepEqual([uhd.minWidth,uhd.maxWidth],[147,249]);
  assert.ok(uhd.minWidth*2>=293&&uhd.maxWidth*2>=498);
  // Quarter-screen cap still binds in DIP.
  assert.ok(heightOf(r.maxWidth)<=dip.height/4);
  // Without a factor the earlier behaviour is unchanged.
  assert.deepEqual([limits(primary).minWidth,limits(primary).maxWidth],[146,249]);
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
